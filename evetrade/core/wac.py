"""Margem por WAC (custo médio ponderado) para market making regional.

Modelo descrito por Eden (Oz & Eden Trade, 08/12/2026): o preço de venda sai do
custo médio ponderado de TODO o histórico de compra do item, mais um markup por
faixa de preço. FIFO foi rejeitado com um argumento concreto: quando o item sobe
em Jita, FIFO mostra lucro que na verdade é custo de reposição.

Módulo puro: sem Tkinter e sem rede. O histórico de compras entra por
``WacLedger.ingest(transactions)`` — dicts no formato de
``/characters/{id}/wallet/transactions/`` do ESI. Quem busca é o chamador.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

from .fees import calc_fee_rates

# Faixas de markup do modelo: (piso de custo em ISK, markup em %).
# O piso é comparado com o WAC do item, não com o preço de venda.
DEFAULT_MARKUP_BANDS: tuple[tuple[float, float], ...] = (
    (0.0, 45.0),  # itens baratos até 10 mi
    (10_000_000.0, 32.0),  # até 60 mi
    (60_000_000.0, 26.0),  # acima de 60 mi
)


def markup_pct(cost: float, bands=DEFAULT_MARKUP_BANDS) -> float:
    """Markup (em %) da faixa em que o custo unitário cai."""
    pct = bands[0][1]
    for floor, band_pct in bands:
        if cost >= floor:
            pct = band_pct
    return pct


def target_price(cost: float, bands=DEFAULT_MARKUP_BANDS) -> float:
    """Preço de venda alvo: WAC + markup da faixa."""
    return cost * (1.0 + markup_pct(cost, bands) / 100.0)


def merge_cost(qty: float, total_cost: float, new_qty: float, unit_price: float):
    """Acumula uma compra no custo médio ponderado. Retorna (qty, total_cost).

    WAC é média do histórico inteiro de compras — não é reduzido por venda,
    porque o que precisa ser reposto é a unidade vendida ao preço de hoje.
    """
    return qty + new_qty, total_cost + new_qty * unit_price


def net_margin_pct(
    sell_price: float, unit_cost: float, broker_rel: int = 0, accounting: int = 0
) -> float:
    """Margem líquida (%) vendendo a ``sell_price`` um item de custo ``unit_cost``.

    Mesma convenção de ``margin_candidates``: broker fee e sales tax incidem
    sobre a venda; a compra em Jita (pegando sell order) não paga broker.
    """
    rb, rt = calc_fee_rates(broker_rel, accounting)
    cost = unit_cost + sell_price * rb + sell_price * rt
    if cost <= 0:
        return 0.0
    return (sell_price - cost) / cost * 100.0


class WacLedger:
    """Livro de compras em SQLite com WAC por tipo.

    Só compras (``is_buy``) entram. Ingestão é idempotente pela
    ``transaction_id``: rodar de novo depois de uma sincronização não duplica
    nada, e transações que saíram da janela do ESI (~30 dias) seguem no banco.
    """

    def __init__(self, path: str = ":memory:"):
        self.path = path
        # consultado de thread de trabalho na aba WAC: conexão liberada para
        # outra thread, acesso serializado pelo lock
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS buy_tx (
                transaction_id INTEGER PRIMARY KEY,
                type_id        INTEGER NOT NULL,
                quantity       INTEGER NOT NULL,
                unit_price     REAL    NOT NULL,
                location_id    INTEGER,
                date           TEXT
            )
            """
        )
        self.conn.execute("CREATE INDEX IF NOT EXISTS ix_buy_tx_type ON buy_tx(type_id)")
        self.conn.commit()

    def ingest(self, transactions: Iterable[dict]) -> int:
        """Grava as compras novas. Retorna quantas entraram."""
        with self._lock:
            return self._ingest_locked(transactions)

    def _ingest_locked(self, transactions: Iterable[dict]) -> int:
        before = self.conn.total_changes
        self.conn.executemany(
            """
            INSERT OR IGNORE INTO buy_tx
                (transaction_id, type_id, quantity, unit_price, location_id, date)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    tx["transaction_id"],
                    tx["type_id"],
                    int(tx["quantity"]),
                    float(tx["unit_price"]),
                    tx.get("location_id"),
                    tx.get("date"),
                )
                for tx in transactions
                if tx.get("is_buy")
            ],
        )
        self.conn.commit()
        return self.conn.total_changes - before

    def positions(self, since_days: int | None = None) -> list[dict]:
        """WAC por tipo, do maior capital para o menor.

        ``since_days`` limita às compras dos últimos N dias — útil para olhar o
        que está em giro, já que consumo próprio antigo distorce o WAC.
        """
        sql = """
            SELECT type_id,
                   SUM(quantity)               AS qty,
                   SUM(quantity * unit_price)  AS total_cost
              FROM buy_tx
        """
        params: tuple = ()
        if since_days:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=since_days)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            sql += " WHERE date >= ?"
            params = (cutoff,)
        sql += " GROUP BY type_id ORDER BY total_cost DESC"
        with self._lock:
            rows = self.conn.execute(sql, params).fetchall()
        return [
            {
                "type_id": r["type_id"],
                "qty": r["qty"],
                "total_cost": r["total_cost"],
                "wac": r["total_cost"] / r["qty"] if r["qty"] else None,
            }
            for r in rows
        ]

    def wac(self, type_id: int, since_days: int | None = None) -> dict | None:
        for row in self.positions(since_days):
            if row["type_id"] == type_id:
                return row
        return None

    def report(
        self,
        best_sell: dict[int, float] | None = None,
        bands=DEFAULT_MARKUP_BANDS,
        broker_rel: int = 0,
        accounting: int = 0,
        min_units: int = 1,
        since_days: int | None = None,
        classes: dict[int, str] | None = None,
        only_class: str | None = None,
    ) -> list[dict]:
        """WAC, markup da faixa, preço alvo e margem contra o mercado.

        ``best_sell`` mapeia type_id -> menor sell atual no destino; item sem
        preço entra só com o alvo calculado (``market_sell`` None).

        ``classes`` (type_id -> "revenda"/"estoque"/"") anexa a classe em cada
        linha; ``only_class`` filtra por ela ("" = só os sem classe).
        """
        best_sell = best_sell or {}
        out = []
        for pos in self.positions(since_days):
            if pos["qty"] < min_units:
                continue
            wac = pos["wac"]
            pct = markup_pct(wac, bands)
            target = target_price(wac, bands)
            market = best_sell.get(pos["type_id"])
            out.append(
                {
                    "type_id": pos["type_id"],
                    "qty": pos["qty"],
                    "total_cost": pos["total_cost"],
                    "wac": wac,
                    "markup_pct": pct,
                    "target_price": target,
                    "market_sell": market,
                    # margem que o preço atual do mercado dá sobre o WAC
                    "net_margin": (
                        net_margin_pct(market, wac, broker_rel, accounting) if market else None
                    ),
                    # alvo acima/abaixo do menor sell atual (None = sem mercado)
                    "target_vs_market": (target / market - 1.0) * 100.0 if market else None,
                }
            )
        if classes is not None:
            out = [
                dict(r, classe=classes.get(r["type_id"], ""))
                for r in out
                if only_class is None or classes.get(r["type_id"], "") == only_class
            ]
        out.sort(key=lambda r: r["total_cost"], reverse=True)
        return out
