"""Normalização de texto em português, usada pelas regras e pela busca na base."""

from __future__ import annotations

import re
import unicodedata

STOPWORDS = set(
    """
    a o as os um uma uns umas de da do das dos em na no nas nos por para pra pro com sem
    e ou mas que se me te lhe nos vos eu tu ele ela eles elas voce voces vc vcs meu minha
    meus minhas seu sua seus suas isso isto aquilo esse essa este esta aquele aquela ai la
    ja tambem muito mais menos ate como quando onde qual quais quanto quantos ser estar
    ter tem tenho tava ta to tou estou esta foi era sao e eh oi ola bom boa dia tarde noite
    obrigado obrigada valeu tudo bem blz beleza ok certo sim nao favor gostaria queria quero
    preciso pode podem poderia saber fazer faco ne entao so aqui
    """.split()
)


def sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def normalizar(texto: str) -> str:
    texto = sem_acento(texto.lower())
    texto = re.sub(r"[^a-z0-9\s]", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def palavras_uteis(texto: str) -> list[str]:
    return [p for p in normalizar(texto).split() if p not in STOPWORDS and len(p) > 1]


def numeros(texto: str) -> set[str]:
    """Números citados num texto, normalizados (99,90 e 99.90 viram 99.90; 1.000 vira 1000)."""
    achados = set()
    for bruto in re.findall(r"\d+(?:[.,]\d+)*", texto):
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", bruto):
            achados.add(bruto.replace(".", ""))
        else:
            achados.add(bruto.replace(",", "."))
    return achados


_CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
_TELEFONE = re.compile(r"(?<!\d)(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}(?!\d)")


def mascarar(texto: str | None) -> str | None:
    """Esconde CPF, e-mail e telefone antes de mandar o texto para a IA ou para o registro."""
    if not texto:
        return texto
    texto = _CPF.sub(lambda m: "***.***.***-" + re.sub(r"\D", "", m.group())[-2:], texto)
    texto = _EMAIL.sub("[e-mail]", texto)
    return _TELEFONE.sub("[telefone]", texto)
