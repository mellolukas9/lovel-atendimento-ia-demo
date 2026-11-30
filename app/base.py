"""Base de conhecimento: carga do YAML e busca dos itens mais relevantes.

A busca é lexical (palavras em comum, com peso maior para as tags). Para uma FAQ pequena ela é
previsível e explicável; numa base grande, este é o ponto para trocar por embeddings (pgvector).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from .texto import normalizar, palavras_uteis


@dataclass(frozen=True)
class Item:
    id: str
    categoria: str
    pergunta: str
    resposta: str
    tags: tuple[str, ...]

    def texto_para_ia(self) -> str:
        return f"[{self.id}] Pergunta: {self.pergunta}\nResposta oficial: {self.resposta.strip()}"


class Base:
    def __init__(self, caminho: Path):
        dados = yaml.safe_load(Path(caminho).read_text(encoding="utf-8"))
        self.empresa: dict = dados["empresa"]
        self.itens: list[Item] = [
            Item(
                id=i["id"],
                categoria=i["categoria"],
                pergunta=i["pergunta"],
                resposta=" ".join(i["resposta"].split()),
                tags=tuple(normalizar(t) for t in i.get("tags", [])),
            )
            for i in dados["itens"]
        ]
        self.por_id = {i.id: i for i in self.itens}

    def buscar(self, texto: str, limite: int = 3, minimo: float = 1.0) -> list[Item]:
        norm = normalizar(texto)
        palavras = set(palavras_uteis(texto))
        pontuados = []
        for item in self.itens:
            pontos = 0.0
            for tag in item.tags:
                if " " in tag and tag in norm:
                    pontos += 3  # expressão inteira, ex.: "segunda via"
                elif tag in palavras:
                    pontos += 2
            pontos += 0.5 * len(palavras & set(palavras_uteis(item.pergunta)))
            if pontos >= minimo:
                pontuados.append((pontos, item))
        pontuados.sort(key=lambda p: p[0], reverse=True)
        return [item for _, item in pontuados[:limite]]
