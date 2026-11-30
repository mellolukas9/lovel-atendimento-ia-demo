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
    "tokens_entrada", "tokens_saida", "custo_usd", "tokens_cache_escrita", "tokens_cache_leitura",
]

STATUS_POR_ACAO = {
    "respondido": "resolvido_automaticamente",
    "transbordo": "aguardando_humano",
    "esclarecimento": "aguardando_cliente",
    "fora_escopo": "encerrado",
    "boas_vindas": "aguardando_cliente",
    "agradecimento": "encerrado",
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
        self._conn.execute("CREATE TABLE IF NOT EXISTS protocolos (id INTEGER PRIMARY KEY AUTOINCREMENT, criado TEXT)")
        # Banco criado por uma versão anterior: acrescenta as colunas novas.
        existentes = {linha[1] for linha in self._conn.execute("PRAGMA table_info(atendimentos)")}
        for coluna in COLUNAS:
            if coluna not in existentes:
                self._conn.execute(f"ALTER TABLE atendimentos ADD COLUMN {coluna} TEXT")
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
        """Reserva um número único, mesmo com várias conversas abrindo ticket ao mesmo tempo."""
        with self._trava:
            cur = self._conn.execute("INSERT INTO protocolos (criado) VALUES (?)",
                                     (datetime.now().isoformat(timespec="seconds"),))
            self._conn.commit()
            numero = int(cur.lastrowid)
        return f"AUR-{datetime.now():%Y%m%d}-{numero:04d}"

    def historico(self, conversa_id: str, limite: int = 4) -> list[dict]:
        """Últimos turnos da conversa (mensagem do cliente, resposta enviada, ação e itens usados)."""
        with self._trava:
            linhas = self._conn.execute(
                "SELECT mensagem, resposta, acao, itens_usados FROM atendimentos "
                "WHERE conversa_id = ? ORDER BY id DESC LIMIT ?",
                (conversa_id, limite),
            ).fetchall()
        turnos = []
        for l in reversed(linhas):
            t = dict(l)
            t["itens_usados"] = json.loads(t["itens_usados"]) if t["itens_usados"] else []
            turnos.append(t)
        return turnos

    def metricas(self) -> dict:
        linhas = self.listar(100_000)
        total = len(linhas)
        if not total:
            return {"mensagens": 0}
        por_acao: dict[str, int] = {}
        for l in linhas:
            por_acao[l["acao"]] = por_acao.get(l["acao"], 0) + 1
        def soma(campo, tipo=float):
            return sum(tipo(l[campo] or 0) for l in linhas)
        latencias = sorted(int(l["latencia_ms"] or 0) for l in linhas)
        custo = soma("custo_usd")
        return {
            "mensagens": total,
            "conversas": len({l["conversa_id"] for l in linhas}),
            "por_acao": {k: f"{v} ({v / total:.0%})" for k, v in sorted(por_acao.items(), key=lambda x: -x[1])},
            "resolvidas_sem_humano": f"{(por_acao.get('respondido', 0) + por_acao.get('agradecimento', 0) + por_acao.get('fora_escopo', 0)) / total:.0%}",
            "tokens_entrada": int(soma("tokens_entrada", int)),
            "tokens_saida": int(soma("tokens_saida", int)),
            "tokens_cache_escrita": int(soma("tokens_cache_escrita", int)),
            "tokens_cache_leitura": int(soma("tokens_cache_leitura", int)),
            "custo_total_usd": round(custo, 6),
            "custo_por_mil_mensagens_usd": round(custo / total * 1000, 4),
            "latencia_mediana_ms": latencias[len(latencias) // 2],
        }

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
