"""Classificação do item para o WAC: revenda x estoque/consumo.

WAC só decide preço de venda para o que está à venda. Insumo de indústria e
consumível têm histórico de compra, mas não entram em decisão de markup — daí a
classificação ficar no mesmo banco do ledger, por item.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable
from datetime import datetime, timezone

REVENDA = "revenda"
ESTOQUE = "estoque"
CLASSES = (REVENDA, ESTOQUE)

LABELS = {
    REVENDA: "Revenda",
    ESTOQUE: "Estoque/consumo",
    "": "Não classificado",
}

# valor usado nos filtros de UI: "todas" não filtra, "" filtra os sem classe
FILTRO_TODAS = "todas"


class ItemClassStore:
    """Classe por type_id em SQLite (pode ser o mesmo arquivo do WacLedger)."""

    def __init__(self, path: str = ":memory:"):
        self.path = path
        # a UI lê o relatório numa thread de trabalho: conexão precisa aceitar
        # uso fora da thread que a criou (acesso continua serializado pelo lock)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS item_class (
                type_id  INTEGER PRIMARY KEY,
                classe   TEXT NOT NULL,
                updated  TEXT
            )
            """
        )
        self.conn.commit()

    def set(self, type_id: int, classe: str) -> None:
        """Define a classe; string vazia remove a classificação."""
        with self._lock:
            if classe not in CLASSES:
                self.conn.execute("DELETE FROM item_class WHERE type_id = ?", (int(type_id),))
            else:
                self.conn.execute(
                    """
                    INSERT INTO item_class (type_id, classe, updated)
                    VALUES (?, ?, ?)
                    ON CONFLICT(type_id) DO UPDATE SET classe = excluded.classe,
                                                       updated = excluded.updated
                    """,
                    (
                        int(type_id),
                        classe,
                        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    ),
                )
            self.conn.commit()

    def set_many(self, type_ids: Iterable[int], classe: str) -> int:
        n = 0
        for tid in type_ids:
            self.set(tid, classe)
            n += 1
        return n

    def of(self, type_id: int) -> str:
        with self._lock:
            row = self.conn.execute(
                "SELECT classe FROM item_class WHERE type_id = ?", (int(type_id),)
            ).fetchone()
        return row[0] if row else ""

    def classes(self) -> dict[int, str]:
        with self._lock:
            return {
                int(tid): classe
                for tid, classe in self.conn.execute("SELECT type_id, classe FROM item_class")
            }

    def counts(self) -> dict[str, int]:
        out = {REVENDA: 0, ESTOQUE: 0, "": 0}
        with self._lock:
            linhas = list(
                self.conn.execute("SELECT classe, COUNT(*) FROM item_class GROUP BY classe")
            )
        for classe, n in linhas:
            out[classe] = n
        return out


def summary(rows: list[dict]) -> dict:
    """Capital e contagem por classe, para o rodapé da aba."""
    por_classe = {REVENDA: {"itens": 0, "capital": 0.0}, ESTOQUE: {"itens": 0, "capital": 0.0}}
    sem = {"itens": 0, "capital": 0.0}
    for row in rows:
        alvo = por_classe.get(row.get("classe", ""), sem)
        alvo["itens"] += 1
        alvo["capital"] += float(row.get("total_cost") or 0.0)
    return {"por_classe": por_classe, "sem_classe": sem, "total": len(rows)}
