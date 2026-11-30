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
