"""API HTTP do atendimento.

POST /mensagem   recebe a mensagem do canal (WhatsApp via Chatwoot, ou qualquer outro) e devolve a Decisão
GET  /registros  tabela HTML com os atendimentos registrados (para a demonstração)
GET  /registros.csv  exportação em CSV
GET  /saude      verificação simples
"""

from __future__ import annotations

import html
import logging
import os

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse

from .config import carregar
from .modelos import Decisao, MensagemEntrada
from .pipeline import criar_pipeline

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

config = carregar()
pipeline = criar_pipeline(config, offline=os.getenv("MODO_OFFLINE", "false").lower() == "true")
TOKEN = os.getenv("TOKEN_API") or None

app = FastAPI(title="Atendimento com IA · Aurora Fibra (demonstração)")


def _checar_token(token: str | None) -> None:
    if TOKEN and token != TOKEN:
        raise HTTPException(status_code=401, detail="token inválido")


@app.get("/saude")
def saude() -> dict:
    return {"ok": True, "ia": pipeline.ia.nome, "itens_na_base": len(pipeline.base.itens)}


@app.post("/mensagem", response_model=Decisao)
def mensagem(msg: MensagemEntrada, x_token: str | None = Header(default=None)) -> Decisao:
    _checar_token(x_token)
    return pipeline.processar(msg)


@app.get("/metricas")
def metricas() -> dict:
    return pipeline.registro.metricas()


@app.get("/registros.csv", response_class=PlainTextResponse)
def registros_csv() -> str:
    return pipeline.registro.csv()


CORES = {"respondido": "#1f7a4d", "transbordo": "#b3261e", "esclarecimento": "#8a6d00",
         "fora_escopo": "#555", "boas_vindas": "#2b5fab", "agradecimento": "#1f7a4d"}


@app.get("/registros", response_class=HTMLResponse)
def registros() -> str:
    colunas = ["id", "data_hora", "conversa_id", "cliente_nome", "mensagem", "categoria", "urgencia", "sentimento",
               "acao", "status", "protocolo", "fila", "motivo", "itens_usados", "resposta", "latencia_ms",
               "tokens_entrada", "tokens_saida", "tokens_cache_leitura", "custo_usd"]
    linhas = []
    for r in pipeline.registro.listar(100):
        celulas = []
        for c in colunas:
            valor = html.escape(str(r.get(c) or ""))
            if c == "acao":
                valor = f'<b style="color:{CORES.get(r.get(c), "#333")}">{valor}</b>'
            celulas.append(f"<td>{valor}</td>")
        linhas.append("<tr>" + "".join(celulas) + "</tr>")
    cabecalho = "".join(f"<th>{c}</th>" for c in colunas)
    m = pipeline.registro.metricas()
    resumo = ""
    if m.get("mensagens"):
        resumo = (f"<p><b>{m['mensagens']}</b> mensagens em {m['conversas']} conversas · resolvidas sem humano: "
                  f"<b>{m['resolvidas_sem_humano']}</b> · custo: US$ {m['custo_total_usd']:.6f} "
                  f"(US$ {m['custo_por_mil_mensagens_usd']:.4f} por mil mensagens) · latência mediana: "
                  f"{m['latencia_mediana_ms']} ms · {html.escape(str(m['por_acao']))}</p>")
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="5"><title>Registros de atendimento</title>
<style>body{{font-family:system-ui,sans-serif;margin:24px;background:#fafafa;color:#222}}
table{{border-collapse:collapse;width:100%;font-size:13px;background:#fff}}
th,td{{border:1px solid #ddd;padding:6px;vertical-align:top;text-align:left}}
th{{background:#f0f0f0;position:sticky;top:0}}</style></head><body>
<h2>Registros de atendimento · Aurora Fibra (empresa fictícia)</h2>
<p>IA: {html.escape(pipeline.ia.nome)} · atualiza a cada 5 s · <a href="/registros.csv">baixar CSV</a> · <a href="/metricas">métricas (JSON)</a></p>
{resumo}
<table><thead><tr>{cabecalho}</tr></thead><tbody>{''.join(linhas)}</tbody></table></body></html>"""
