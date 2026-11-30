"""Configuração lida do ambiente. Nada aqui tem valor secreto padrão."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Config:
    modelo: str
    chave_api: str | None
    caminho_base: Path
    caminho_politicas: Path
    caminho_banco: Path
    codigo_demo: str
    webhook_ticket: str | None
    avisar_no_transbordo: bool
    timeout_ia_s: float
    classificador: str
    chave_typesafe: str | None
    modelo_jev: str
    precos: dict  # US$ por milhão de tokens: {"claude": (entrada, saida), "jev": (entrada, saida)}
    precos_cache: dict  # US$ por milhão de tokens: {"claude": (escrita, leitura)}
    cache_claude: bool

    @property
    def tem_ia_real(self) -> bool:
        return bool(self.chave_api)


def _ler_env(caminho: Path) -> None:
    """Carrega o arquivo .env sem sobrescrever variáveis já definidas no ambiente."""
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


def carregar() -> Config:
    _ler_env(RAIZ / ".env")
    return Config(
        modelo=os.getenv("MODELO_IA", "claude-haiku-5-5"),
        chave_api=os.getenv("ANTHROPIC_API_KEY") or None,
        caminho_base=Path(os.getenv("BASE_CONHECIMENTO", RAIZ / "dados" / "base_conhecimento.yaml")),
        caminho_politicas=Path(os.getenv("POLITICAS", RAIZ / "dados" / "politicas.yaml")),
        caminho_banco=Path(os.getenv("BANCO", RAIZ / "dados" / "atendimentos.db")),
        codigo_demo=os.getenv("CODIGO_DEMO", "LOVEL"),
        webhook_ticket=os.getenv("WEBHOOK_TICKET") or None,
        avisar_no_transbordo=os.getenv("AVISAR_NO_TRANSBORDO", "true").lower() == "true",
        timeout_ia_s=float(os.getenv("TIMEOUT_IA_S", "20")),
        classificador=os.getenv("CLASSIFICADOR", "claude").lower(),
        chave_typesafe=os.getenv("TYPESAFE_API_KEY") or None,
        modelo_jev=os.getenv("MODELO_JEV", "jev-latest"),
        precos={
            "claude": (float(os.getenv("PRECO_CLAUDE_ENTRADA", "0.10")), float(os.getenv("PRECO_CLAUDE_SAIDA", "0.50"))),
            "jev": (float(os.getenv("PRECO_JEV_ENTRADA", "0.042")), float(os.getenv("PRECO_JEV_SAIDA", "0"))),
        },
        precos_cache={
            "claude": (float(os.getenv("PRECO_CLAUDE_CACHE_ESCRITA", "0.125")),
                       float(os.getenv("PRECO_CLAUDE_CACHE_LEITURA", "0.01"))),
        },
        cache_claude=os.getenv("CACHE_CLAUDE", "true").lower() == "true",
    )
