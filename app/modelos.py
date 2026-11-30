"""Contratos de dados do serviço (validados com Pydantic)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Categoria = Literal[
    "duvida_comercial",
    "suporte_tecnico",
    "financeiro",
    "cancelamento",
    "reclamacao",
    "fora_escopo",
    "indefinida",
]
Urgencia = Literal["baixa", "media", "alta", "critica"]
Sentimento = Literal["positivo", "neutro", "negativo", "muito_negativo"]
Acao = Literal["respondido", "transbordo", "esclarecimento", "fora_escopo", "boas_vindas", "agradecimento"]

ORDEM_URGENCIA = ["baixa", "media", "alta", "critica"]


def maior_urgencia(a: str, b: str) -> str:
    return a if ORDEM_URGENCIA.index(a) >= ORDEM_URGENCIA.index(b) else b


class Cliente(BaseModel):
    nome: str | None = None
    telefone: str | None = None


class MensagemEntrada(BaseModel):
    conversa_id: str = Field(..., description="Id da conversa no canal (ex.: id do Chatwoot)")
    canal: str = "whatsapp"
    cliente: Cliente = Cliente()
    texto: str


class Classificacao(BaseModel):
    """Saída da IA de classificação. Qualquer coisa fora deste formato é rejeitada."""

    categoria: Categoria
    urgencia: Urgencia
    sentimento: Sentimento
    pedido_cancelamento_ou_reembolso: bool
    resumo: str = Field(..., max_length=400)


class RespostaIA(BaseModel):
    """Saída da IA de resposta: só pode citar itens que recebeu."""

    coberto_pela_base: bool
    itens_usados: list[str]
    resposta: str = Field("", max_length=1200)


class Ticket(BaseModel):
    protocolo: str
    fila: str
    prioridade: Urgencia
    sla_horas: int
    motivo: str
    categoria: Categoria
    sentimento: Sentimento
    resumo: str
    mensagem_cliente: str
    cliente: Cliente


class Decisao(BaseModel):
    """O que o canal deve fazer com a mensagem."""

    registro_id: int
    acao: Acao
    responder: bool
    texto_resposta: str | None
    categoria: Categoria
    urgencia: Urgencia
    sentimento: Sentimento
    motivo: str
    itens_usados: list[str] = []
    ticket: Ticket | None = None
    origem: Literal["regra", "ia", "regra+ia"]
    tokens_entrada: int = 0
    tokens_saida: int = 0
    custo_usd: float = 0.0
    tokens_cache_escrita: int = 0
    tokens_cache_leitura: int = 0
