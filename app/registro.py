"""Registro estruturado de cada atendimento em SQLite, com exportação para CSV."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

COLUNAS = [
    "id", "data_hora", "canal", "conversa_id", "cliente_nome", "cliente_telefone", "mensagem",
    "categoria", "urgencia", "sentimento", "acao", "motivo", "origem", "itens_usados",
    "resposta", "status", "protocolo", "fila", "resumo", "modelo", "latencia_ms",
]

STATUS_POR_ACAO = {
    "respondido": "resolvido_automaticamente",
    "transbordo": "aguardando_humano",
    "esclarecimento": "aguardando_cliente",
    "fora_escopo": "encerrado",
    "boas_vindas": "aguardando_cliente",
}


class Registro:
    def __init__(self, caminho: Path | str):
        self._caminho = str(caminho)
        if self._caminho != ":memory:":
            Path(self._caminho).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._caminho, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._trava = threading.Lock()
        colunas = ", ".join(f"{c} TEXT" for c in COLUNAS if c != "id")
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS atendimentos (id INTEGER PRIMARY KEY AUTOINCREMENT, {colunas})")
        self._conn.commit()

    def salvar(self, dados: dict) -> int:
        linha = {c: dados.get(c) for c in COLUNAS if c != "id"}
        linha["data_hora"] = linha["data_hora"] or datetime.now().isoformat(timespec="seconds")
        linha["status"] = STATUS_POR_ACAO.get(linha["acao"], "registrado")
        if isinstance(linha["itens_usados"], list):
            linha["itens_usados"] = json.dumps(linha["itens_usados"])
        with self._trava:
            cur = self._conn.execute(
                f"INSERT INTO atendimentos ({', '.join(linha)}) VALUES ({', '.join('?' for _ in linha)})",
                [None if v is None else str(v) for v in linha.values()],
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def proximo_protocolo(self) -> str:
        with self._trava:
            total = self._conn.execute("SELECT COUNT(*) FROM atendimentos WHERE protocolo IS NOT NULL").fetchone()[0]
        return f"AUR-{datetime.now():%Y%m%d}-{total + 1:04d}"

    def historico(self, conversa_id: str, limite: int = 3) -> list[dict]:
        with self._trava:
            linhas = self._conn.execute(
                "SELECT mensagem, acao FROM atendimentos WHERE conversa_id = ? ORDER BY id DESC LIMIT ?",
                (conversa_id, limite),
            ).fetchall()
        return [dict(l) for l in reversed(linhas)]

    def listar(self, limite: int = 200) -> list[dict]:
        with self._trava:
            linhas = self._conn.execute("SELECT * FROM atendimentos ORDER BY id DESC LIMIT ?", (limite,)).fetchall()
        return [dict(l) for l in linhas]

    def csv(self) -> str:
        saida = io.StringIO()
        escritor = csv.DictWriter(saida, fieldnames=COLUNAS)
        escritor.writeheader()
        for linha in reversed(self.listar(10_000)):
            escritor.writerow(linha)
        return saida.getvalue()
