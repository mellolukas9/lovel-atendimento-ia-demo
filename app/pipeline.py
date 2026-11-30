"""Pipeline de atendimento: uma mensagem entra, uma Decisão sai.

Ordem (o que é regra fixa e o que é IA está marcado):
  0. [regra] código da demo sem texto            -> boas-vindas
     [regra] mascarar CPF, e-mail e telefone (a IA e o registro nunca veem esses dados)
     [regra] carregar os últimos turnos da conversa (contexto para perguntas de continuação)
  1. [regra] avaliar sinais (cancelamento, insatisfação, pedido de humano, manipulação,
             agradecimento, fora de escopo, ambiguidade)
  2. [regra] fora de escopo                      -> texto fixo
  3. [regra] vazio/ambíguo                       -> pergunta de esclarecimento (texto fixo)
  4. [IA]    classificar categoria, urgência e sentimento (saída validada)
  5. [regra] transbordo obrigatório: tentativa de manipulação, cancelamento/reembolso, alta insatisfação,
             reclamação com urgência alta/crítica
  6. [regra] buscar itens na base + itens usados nas últimas respostas da conversa;
             nenhum item                         -> transbordo "não coberto"
  7. [IA]    redigir resposta só com os itens recebidos, vendo os últimos turnos da conversa
  8. [regra] validar: itens citados existem e foram entregues, e todo número da resposta está
             nos itens citados; se falhar        -> transbordo "resposta não verificável"
  9. [regra] registrar tudo e, se houver ticket, notificar o webhook
"""

from __future__ import annotations

import json
import logging
import time
import urllib.request
from pathlib import Path

import yaml

from .base import Base
from .config import Config
from .ia import IA, FalhaIA
from .modelos import Classificacao, Decisao, MensagemEntrada, Ticket, maior_urgencia
from .regras import avaliar
from .registro import Registro
from .texto import mascarar, normalizar, numeros

log = logging.getLogger("atendimento")


class Pipeline:
    def __init__(self, config: Config, ia: IA, registro: Registro | None = None):
        self.config = config
        self.ia = ia
        self.base = Base(config.caminho_base)
        self.politicas = yaml.safe_load(Path(config.caminho_politicas).read_text(encoding="utf-8"))
        self.registro = registro or Registro(config.caminho_banco)

    # ------------------------------------------------------------------ entrada

    def processar(self, msg: MensagemEntrada) -> Decisao:
        inicio = time.monotonic()
        self._zerar_uso()
        original = self._sem_codigo(msg.texto)
        # LGPD: a IA e o registro só veem o texto com CPF, e-mail e telefone mascarados.
        texto = mascarar(original)
        conversa = self.registro.historico(msg.conversa_id)
        ultimo = conversa[-1] if conversa else None
        em_andamento = bool(ultimo and ultimo["acao"] == "respondido")

        if not texto:
            return self._finalizar(msg, msg.texto, inicio, acao="boas_vindas", origem="regra",
                                   resposta=self._texto("boas_vindas"), motivo="início da demonstração")

        # Depois de um pedido de esclarecimento, a nova mensagem é lida junto com a anterior.
        analise = texto
        if ultimo and ultimo["acao"] == "esclarecimento":
            analise = f"{ultimo['mensagem']} {texto}"

        sinais = avaliar(analise)

        if sinais.agradecimento:
            return self._finalizar(msg, texto, inicio, acao="agradecimento", origem="regra",
                                   resposta=self._texto("agradecimento"), motivo="; ".join(sinais.motivos))

        if sinais.fora_escopo:
            return self._finalizar(msg, texto, inicio, acao="fora_escopo", origem="regra",
                                   categoria="fora_escopo", resposta=self._texto("fora_escopo"),
                                   motivo="; ".join(sinais.motivos))

        # Mensagem curta só é ambígua quando não há conversa em andamento:
        # "e o de 500?" depois de uma resposta sobre planos tem contexto.
        if sinais.vazio_ou_ambiguo and not em_andamento:
            return self._finalizar(msg, texto, inicio, acao="esclarecimento", origem="regra",
                                   resposta=self._texto("esclarecimento"), motivo="; ".join(sinais.motivos))

        try:
            cls = self.ia.classificar(analise, [t["mensagem"] for t in conversa])
        except FalhaIA as erro:
            log.warning("classificação falhou: %s", erro)
            return self._transbordar(msg, texto, inicio, original=original, motivo=f"falha técnica na IA ({erro})",
                                     origem="regra", falha=True,
                                     cls=Classificacao(categoria="indefinida", urgencia="alta", sentimento="neutro",
                                                       pedido_cancelamento_ou_reembolso=False,
                                                       resumo=f"Mensagem não analisada pela IA: {texto[:200]}"))

        # A regra só aumenta a gravidade; a IA nunca desfaz uma regra.
        origem = "ia"
        if sinais.cancelamento_ou_reembolso:
            cls.categoria = "cancelamento"
            cls.pedido_cancelamento_ou_reembolso = True
            cls.urgencia = maior_urgencia(cls.urgencia, "alta")
            origem = "regra+ia"
        if sinais.alta_insatisfacao:
            cls.sentimento = "muito_negativo"
            cls.urgencia = maior_urgencia(cls.urgencia, "alta")
            origem = "regra+ia"

        if sinais.manipulacao:
            return self._transbordar(msg, texto, inicio, original=original, origem="regra+ia", cls=cls,
                                     motivo="tentativa de manipular o assistente (pedido revisado por humano)")
        if sinais.pedido_humano:
            return self._transbordar(msg, texto, inicio, original=original, origem="regra+ia", cls=cls,
                                     motivo="cliente pediu atendimento humano")

        if cls.categoria == "fora_escopo":
            return self._finalizar(msg, texto, inicio, acao="fora_escopo", origem="ia", cls=cls,
                                   resposta=self._texto("fora_escopo"), motivo="IA classificou como fora de escopo")
        # Categoria indefinida (ou de baixa confiança) não basta para pedir esclarecimento: se a busca
        # acha itens na base, a redação ainda tenta responder; se ela não confirmar, aí sim pergunta.
        itens = self._itens_candidatos(analise, conversa)
        if cls.categoria == "indefinida" and not em_andamento and not itens:
            return self._finalizar(msg, texto, inicio, acao="esclarecimento", origem="ia", cls=cls,
                                   resposta=self._texto("esclarecimento"), motivo="IA não identificou o pedido")

        motivo_humano = self._motivo_obrigatorio(cls, sinais.motivos)
        if motivo_humano:
            return self._transbordar(msg, texto, inicio, original=original, motivo=motivo_humano, origem=origem, cls=cls)

        if not itens:
            if cls.categoria == "indefinida":
                return self._finalizar(msg, texto, inicio, acao="esclarecimento", origem="ia", cls=cls,
                                       resposta=self._texto("esclarecimento"), motivo="sem contexto suficiente")
            return self._transbordar(msg, texto, inicio, original=original, origem=origem, cls=cls,
                                     motivo="dúvida não coberta pela base de conhecimento")

        try:
            resp = self.ia.responder(analise, itens, self.base.empresa["nome"], conversa)
        except FalhaIA as erro:
            return self._transbordar(msg, texto, inicio, original=original, motivo=f"falha técnica na IA ({erro})",
                                     origem=origem, cls=cls, falha=True)

        problema = self._validar(resp.coberto_pela_base, resp.itens_usados, resp.resposta, itens)
        if problema:
            if cls.categoria == "indefinida":
                return self._finalizar(msg, texto, inicio, acao="esclarecimento", origem="ia", cls=cls,
                                       resposta=self._texto("esclarecimento"), motivo=problema)
            return self._transbordar(msg, texto, inicio, original=original, motivo=problema, origem=origem, cls=cls)

        return self._finalizar(msg, texto, inicio, acao="respondido", origem=origem, cls=cls,
                               resposta=resp.resposta.strip(), itens=resp.itens_usados,
                               motivo="respondido com base nos itens " + ", ".join(resp.itens_usados))

    def _itens_candidatos(self, analise: str, conversa: list[dict]) -> list:
        """Itens achados para a mensagem + itens usados nas últimas respostas da conversa."""
        candidatos = list(self.base.buscar(analise))
        for turno in reversed(conversa[-2:]):
            if turno["acao"] != "respondido":
                continue
            for item_id in turno["itens_usados"]:
                item = self.base.por_id.get(item_id)
                if item and item not in candidatos:
                    candidatos.append(item)
        return candidatos[:4]

    # ------------------------------------------------------------------ regras de decisão

    def _motivo_obrigatorio(self, cls: Classificacao, motivos_regra: list[str]) -> str | None:
        if cls.categoria == "cancelamento" or cls.pedido_cancelamento_ou_reembolso:
            return "pedido de cancelamento ou reembolso (sempre tratado por humano)"
        if cls.sentimento == "muito_negativo":
            return "cliente com alta insatisfação" + (f" ({'; '.join(motivos_regra)})" if motivos_regra else "")
        if cls.categoria == "reclamacao" and cls.urgencia in ("alta", "critica"):
            return "reclamação com urgência " + cls.urgencia
        return None

    def _validar(self, coberto: bool, usados: list[str], resposta: str, entregues) -> str | None:
        if not coberto or not resposta.strip():
            return "dúvida não coberta pela base de conhecimento (avaliação da IA)"
        ids_entregues = {i.id for i in entregues}
        if not usados or not set(usados) <= ids_entregues:
            return "resposta não verificável: itens citados ausentes ou inexistentes"
        fonte = " ".join(self.base.por_id[i].resposta + " " + self.base.por_id[i].pergunta for i in usados)
        sobrando = numeros(resposta) - numeros(fonte)
        if sobrando:
            return f"resposta não verificável: números fora da base ({', '.join(sorted(sobrando))})"
        return None

    # ------------------------------------------------------------------ saídas

    def _transbordar(self, msg, texto, inicio, *, motivo: str, origem: str, cls: Classificacao,
                     original: str | None = None, falha: bool = False) -> Decisao:
        politicas = self.politicas["transbordo"]
        protocolo = self.registro.proximo_protocolo()
        ticket = Ticket(
            protocolo=protocolo,
            fila=politicas["filas"].get(cls.categoria, "Atendimento geral"),
            prioridade=cls.urgencia,
            sla_horas=int(politicas["sla_horas"][cls.urgencia]),
            motivo=motivo,
            categoria=cls.categoria,
            sentimento=cls.sentimento,
            resumo=cls.resumo,
            # O ticket vai para o atendente no mesmo canal em que o cliente escreveu: leva o texto original.
            mensagem_cliente=original or texto,
            cliente=msg.cliente,
        )
        aviso = None
        if self.config.avisar_no_transbordo:
            aviso = self._texto("falha_tecnica" if falha else "aviso_transbordo").format(protocolo=protocolo)
        decisao = self._finalizar(msg, texto, inicio, acao="transbordo", origem=origem, cls=cls,
                                  resposta=aviso, motivo=motivo, ticket=ticket)
        self._notificar(ticket)
        return decisao

    def _finalizar(self, msg: MensagemEntrada, texto: str, inicio: float, *, acao: str, origem: str,
                   resposta: str | None, motivo: str, cls: Classificacao | None = None,
                   categoria: str | None = None, itens: list[str] | None = None,
                   ticket: Ticket | None = None) -> Decisao:
        entrada, saida, cache_escrita, cache_leitura, custo = self._custo()
        categoria = categoria or (cls.categoria if cls else "indefinida")
        urgencia = cls.urgencia if cls else "baixa"
        sentimento = cls.sentimento if cls else "neutro"
        registro_id = self.registro.salvar({
            "canal": msg.canal, "conversa_id": msg.conversa_id, "cliente_nome": msg.cliente.nome,
            "cliente_telefone": msg.cliente.telefone, "mensagem": texto, "categoria": categoria,
            "urgencia": urgencia, "sentimento": sentimento, "acao": acao, "motivo": motivo,
            "origem": origem, "itens_usados": itens or [], "resposta": resposta,
            "protocolo": ticket.protocolo if ticket else None, "fila": ticket.fila if ticket else None,
            "resumo": cls.resumo if cls else None, "modelo": self.ia.nome,
            "latencia_ms": int((time.monotonic() - inicio) * 1000),
            "tokens_entrada": entrada, "tokens_saida": saida, "custo_usd": f"{custo:.8f}",
            "tokens_cache_escrita": cache_escrita, "tokens_cache_leitura": cache_leitura,
        })
        return Decisao(
            registro_id=registro_id, acao=acao, responder=resposta is not None, texto_resposta=resposta,
            categoria=categoria, urgencia=urgencia, sentimento=sentimento, motivo=motivo,
            itens_usados=itens or [], ticket=ticket, origem=origem,
            tokens_entrada=entrada, tokens_saida=saida, custo_usd=round(custo, 8),
            tokens_cache_escrita=cache_escrita, tokens_cache_leitura=cache_leitura,
        )

    # ------------------------------------------------------------------ utilidades

    def _zerar_uso(self) -> None:
        if hasattr(self.ia, "zerar_uso"):
            self.ia.zerar_uso()
        elif hasattr(self.ia, "uso"):
            self.ia.uso.clear()

    def _custo(self) -> tuple[int, int, int, int, float]:
        entrada = saida = escrita = leitura = 0
        custo = 0.0
        for chamada in getattr(self.ia, "uso", []):
            provedor = chamada["modelo"].split(":")[0]
            e, s, ce, cl = (chamada["entrada"], chamada["saida"],
                            chamada.get("cache_escrita", 0), chamada.get("cache_leitura", 0))
            entrada, saida, escrita, leitura = entrada + e, saida + s, escrita + ce, leitura + cl
            preco_e, preco_s = self.config.precos.get(provedor, (0.0, 0.0))
            preco_ce, preco_cl = self.config.precos_cache.get(provedor, (0.0, 0.0))
            custo += (e * preco_e + s * preco_s + ce * preco_ce + cl * preco_cl) / 1_000_000
        return entrada, saida, escrita, leitura, custo

    def _texto(self, chave: str) -> str:
        return " ".join(self.politicas["textos"][chave].split())

    def _sem_codigo(self, texto: str) -> str:
        codigo = normalizar(self.config.codigo_demo)
        partes = texto.strip().split(maxsplit=1)
        if partes and normalizar(partes[0]) == codigo:
            return partes[1].strip() if len(partes) > 1 else ""
        return texto.strip()

    def _notificar(self, ticket: Ticket) -> None:
        if not self.config.webhook_ticket:
            return
        try:
            req = urllib.request.Request(
                self.config.webhook_ticket, data=json.dumps(ticket.model_dump(), ensure_ascii=False).encode(),
                headers={"Content-Type": "application/json"}, method="POST",
            )
            urllib.request.urlopen(req, timeout=5).close()
        except Exception as erro:  # o ticket já está registrado; o webhook é um extra
            log.warning("webhook do ticket falhou: %s", erro)


def criar_pipeline(config: Config, offline: bool = False, registro: Registro | None = None) -> Pipeline:
    from .ia import ClassificadorJev, IAClaude, IAComposta, IAHeuristica

    base = Base(config.caminho_base)
    if offline or not config.tem_ia_real:
        ia = IAHeuristica()
    else:
        ia = IAClaude(config.chave_api, config.modelo, base.empresa["nome"], timeout=config.timeout_ia_s,
                      cache=config.cache_claude)
    if not offline and config.classificador == "jev":
        if not config.chave_typesafe:
            raise SystemExit("CLASSIFICADOR=jev exige TYPESAFE_API_KEY no .env")
        ia = IAComposta(ClassificadorJev(config.chave_typesafe, config.modelo_jev), ia)
    return Pipeline(config, ia, registro)
