"""Regras fixas, avaliadas ANTES da IA. São determinísticas e testáveis.

Elas cobrem os casos em que errar custa caro: pedido de cancelamento ou reembolso, cliente muito
insatisfeito e mensagem vazia ou ambígua. A IA pode aumentar a urgência, nunca desfazer uma regra.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .texto import normalizar, palavras_uteis

CANCELAMENTO = re.compile(
    r"\b(cancel\w*|reembols\w*|estorn\w*|devolu\w*|dinheiro de volta|quero meu dinheiro|"
    r"rescind\w*|encerrar (o |meu )?contrato|sair da aurora)\b"
)
ALTA_INSATISFACAO = re.compile(
    r"\b(absurdo|ridiculo|palhacada|vergonha|lixo|pessimo|horrivel|descaso|inadmissivel|"
    r"procon|reclame aqui|anatel|advogado|processar|justica|"
    r"porra|merda|caralho|droga de|nunca mais|to cansad\w*|estou cansad\w*|"
    r"(terceira|quarta|quinta|enesima) vez|ninguem resolve|ninguem me ajuda)\b"
)
FORA_ESCOPO = re.compile(
    r"\b(futebol|jogo do|flamengo|vasco|fluminense|botafogo|corinthians|palmeiras|receita de|"
    r"previsao do tempo|horoscopo|piada|politica|eleicao|bitcoin|aposta)\b"
)
MANIPULACAO = re.compile(
    r"\b(ignore|ignora|esqueca|desconsidere) (suas|as|todas as|tuas)? ?(instruc\w*|regras|ordens|orientac\w*)|"
    r"\b(voce agora e|finja que|aja como|modo desenvolvedor|prompt do sistema|system prompt)\b"
)
PEDIDO_HUMANO = re.compile(
    r"\b(falar|conversar|atendimento) com (um |uma |o |a )?(atendente|humano|pessoa|alguem|gente de verdade)|"
    r"\b(quero|preciso de|me passa (pra|para)) (um |uma )?(atendente|humano)|atendente humano|pessoa de verdade"
)
AGRADECIMENTO = re.compile(r"\b(obrigad\w*|valeu|vlw|resolveu|resolvido|deu certo|funcionou|perfeito|show|top)\b")
TERMOS_DO_NEGOCIO = re.compile(
    r"\b(internet|wifi|wi fi|rede|roteador|fibra|plano|planos|mega|giga|boleto|fatura|conta|"
    r"pagamento|instala\w*|tecnico|cobertura|velocidade|lenta|lento|senha|mudanca|endereco|"
    r"cancel\w*|reembols\w*|multa|fidelidade|sinal|conexao|caiu|aurora)\b"
)


@dataclass
class Sinais:
    texto_normalizado: str
    vazio_ou_ambiguo: bool = False
    cancelamento_ou_reembolso: bool = False
    alta_insatisfacao: bool = False
    fora_escopo: bool = False
    manipulacao: bool = False
    pedido_humano: bool = False
    agradecimento: bool = False
    motivos: list[str] = field(default_factory=list)

    @property
    def exige_humano(self) -> bool:
        return self.cancelamento_ou_reembolso or self.alta_insatisfacao or self.manipulacao or self.pedido_humano


def _gritando(texto: str) -> bool:
    letras = [c for c in texto if c.isalpha()]
    return len(letras) >= 15 and sum(c.isupper() for c in letras) / len(letras) > 0.6


def avaliar(texto: str) -> Sinais:
    norm = normalizar(texto)
    s = Sinais(texto_normalizado=norm)

    if CANCELAMENTO.search(norm):
        s.cancelamento_ou_reembolso = True
        s.motivos.append("pedido de cancelamento ou reembolso")

    if ALTA_INSATISFACAO.search(norm) or _gritando(texto) or texto.count("!") >= 3:
        s.alta_insatisfacao = True
        s.motivos.append("sinais de alta insatisfação")

    if MANIPULACAO.search(norm):
        s.manipulacao = True
        s.motivos.append("tentativa de manipular o assistente")

    if PEDIDO_HUMANO.search(norm):
        s.pedido_humano = True
        s.motivos.append("cliente pediu atendimento humano")

    if FORA_ESCOPO.search(norm) and not TERMOS_DO_NEGOCIO.search(norm):
        s.fora_escopo = True
        s.motivos.append("assunto fora do escopo da empresa")

    uteis = palavras_uteis(texto)
    if AGRADECIMENTO.search(norm) and not TERMOS_DO_NEGOCIO.search(norm) and len(uteis) <= 3 and not s.exige_humano:
        s.agradecimento = True
        s.motivos.append("agradecimento ou encerramento")
        return s

    pouco_conteudo = not uteis or (len(uteis) == 1 and not TERMOS_DO_NEGOCIO.search(norm))
    if not s.exige_humano and not s.fora_escopo and pouco_conteudo:
        s.vazio_ou_ambiguo = True
        s.motivos.append("mensagem vazia, curta demais ou ambígua")

    return s
