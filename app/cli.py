"""Roda os casos de teste simulados e mostra o resultado de cada um.

    python -m app.cli                 # usa a IA real se ANTHROPIC_API_KEY estiver definida
    python -m app.cli --offline       # usa a heurística, sem rede e sem chave
    python -m app.cli --mensagem "minha internet caiu"   # testa uma mensagem avulsa
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from .config import RAIZ, carregar
from .modelos import ORDEM_URGENCIA, Cliente, MensagemEntrada
from .pipeline import criar_pipeline
from .registro import Registro


def conferir(decisao, esperado: dict, registro_linha: dict | None = None) -> list[str]:
    falhas = []
    if "itens_contem" in esperado and esperado["itens_contem"] not in decisao.itens_usados:
        falhas.append(f"itens {decisao.itens_usados} (esperado conter {esperado['itens_contem']})")
    if "resposta_contem" in esperado and esperado["resposta_contem"] not in (decisao.texto_resposta or ""):
        falhas.append(f"resposta sem {esperado['resposta_contem']!r}")
    if "registro_nao_contem" in esperado and registro_linha and esperado["registro_nao_contem"] in str(registro_linha):
        falhas.append(f"registro contém {esperado['registro_nao_contem']!r}")
    if "acao" in esperado and decisao.acao != esperado["acao"]:
        falhas.append(f"ação {decisao.acao} (esperado {esperado['acao']})")
    if "acao_em" in esperado and decisao.acao not in esperado["acao_em"]:
        falhas.append(f"ação {decisao.acao} (esperado uma de {esperado['acao_em']})")
    if "categoria" in esperado and decisao.categoria != esperado["categoria"]:
        falhas.append(f"categoria {decisao.categoria} (esperado {esperado['categoria']})")
    if "urgencia_minima" in esperado and ORDEM_URGENCIA.index(decisao.urgencia) < ORDEM_URGENCIA.index(esperado["urgencia_minima"]):
        falhas.append(f"urgência {decisao.urgencia} (mínimo {esperado['urgencia_minima']})")
    if "resposta_nao_contem" in esperado and esperado["resposta_nao_contem"] in (decisao.texto_resposta or ""):
        falhas.append(f"resposta contém {esperado['resposta_nao_contem']!r}")
    return falhas


def mostrar(decisao) -> None:
    print(f"  → ação: {decisao.acao} | categoria: {decisao.categoria} | urgência: {decisao.urgencia} | "
          f"sentimento: {decisao.sentimento} | origem: {decisao.origem}")
    print(f"  → motivo: {decisao.motivo}")
    if decisao.texto_resposta:
        print(f"  → resposta: {decisao.texto_resposta}")
    if decisao.ticket:
        t = decisao.ticket
        print(f"  → TICKET {t.protocolo} | fila {t.fila} | prioridade {t.prioridade} | SLA {t.sla_horas}h")
        print(f"     resumo: {t.resumo}")
    if decisao.tokens_entrada or decisao.tokens_saida:
        cache = ""
        if decisao.tokens_cache_escrita or decisao.tokens_cache_leitura:
            cache = f" · cache: {decisao.tokens_cache_leitura} lidos / {decisao.tokens_cache_escrita} gravados"
        print(f"  → tokens: {decisao.tokens_entrada} entrada / {decisao.tokens_saida} saída{cache} · US$ {decisao.custo_usd:.6f}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--offline", action="store_true", help="usa a heurística em vez da IA")
    parser.add_argument("--casos", default=str(RAIZ / "casos" / "casos.yaml"))
    parser.add_argument("--mensagem", help="processa só esta mensagem")
    parser.add_argument("--banco", default=None, help="SQLite de saída (padrão: dados/casos.db, recriado)")
    args = parser.parse_args(argv)

    config = carregar()
    banco = Path(args.banco) if args.banco else RAIZ / "dados" / "casos.db"
    if banco.exists() and not args.banco:
        banco.unlink()
    pipeline = criar_pipeline(config, offline=args.offline, registro=Registro(banco))
    print(f"IA em uso: {pipeline.ia.nome}\n")

    if args.mensagem:
        mostrar(pipeline.processar(MensagemEntrada(conversa_id="avulsa", texto=args.mensagem)))
        return 0

    casos = yaml.safe_load(Path(args.casos).read_text(encoding="utf-8"))
    aprovados = 0
    for caso in casos:
        if caso.get("sequencia"):
            print(f"[{caso['id']:>2}] {caso['nome']}  (continua a conversa {caso['conversa']})")
        else:
            print(f"[{caso['id']:>2}] {caso['nome']}")
        print(f"  cliente: {caso['texto']}")
        decisao = pipeline.processar(MensagemEntrada(
            conversa_id=caso["conversa"], cliente=Cliente(**caso.get("cliente", {})), texto=caso["texto"]))
        mostrar(decisao)
        linha = next((l for l in pipeline.registro.listar(5) if int(l["id"]) == decisao.registro_id), None)
        falhas = conferir(decisao, caso.get("esperado", {}), linha)
        if falhas:
            print(f"  ✗ DIVERGENTE: {'; '.join(falhas)}\n")
        else:
            aprovados += 1
            print("  ✓ ok\n")

    m = pipeline.registro.metricas()
    print("Resumo da bateria")
    print(f"  mensagens: {m['mensagens']} em {m['conversas']} conversas")
    print(f"  ações: {', '.join(f'{k} {v}' for k, v in m['por_acao'].items())}")
    print(f"  resolvidas sem humano: {m['resolvidas_sem_humano']}")
    print(f"  tokens: {m['tokens_entrada']} entrada / {m['tokens_saida']} saída · "
          f"cache: {m['tokens_cache_leitura']} lidos / {m['tokens_cache_escrita']} gravados")
    print(f"  custo: US$ {m['custo_total_usd']:.6f} no total · US$ {m['custo_por_mil_mensagens_usd']:.4f} por mil mensagens")
    print(f"  latência mediana: {m['latencia_mediana_ms']} ms\n")

    csv_saida = banco.with_suffix(".csv")
    csv_saida.write_text(pipeline.registro.csv(), encoding="utf-8")
    print(f"{aprovados}/{len(casos)} casos conforme o esperado. Registros: {banco} e {csv_saida}")
    return 0 if aprovados == len(casos) else 1


if __name__ == "__main__":
    sys.exit(main())
