"""Ferramenta de venda — réplica do 3.SELLING TOOL da planilha SquadB v1.6.

O método, com os números conferidos na planilha (aba ``3.SELLING TOOL``):

  - pega o saldo do personagem na estação escolhida;
  - para cada item, lê o **menor preço de venda** na mesma estação;
  - o preço proposto é ``menor sell - degrau``, onde o degrau é **fixo por faixa**
    — 0,1% do PISO da faixa, não do preço (coluna ``MARK DOWN``: IFS com pisos
    de 0,01 a 1 mi; ≥ 1 bi → 1.000.000, ≥ 100 mi → 100.000, ≥ 10 mi → 10.000,
    ≥ 1 mi → 1.000, ≥ 100 mil → 100, ≥ 10 mil → 10, ≥ 1 mil → 1, ≥ 100 → 0,1,
    resto → 0,01). Ex.: 999.999 ISK cai na faixa ≥ 100 mil → degrau 100 (0,01%
    do preço); só nos pisos (100, 1.000, 10.000…) o degrau é 0,1% do preço;
  - a receita é **bruta** (``preço × quantidade``): a planilha não desconta
    broker fee nem sales tax em nenhuma fórmula.

Módulo puro: sem Tkinter, sem rede, sem estado global.
"""

# Faixas do IFS da planilha: (piso do preço, degrau). Todas dão 0,1% do piso.
UNDERCUT_BRACKETS = (
    (1_000_000_000.0, 1_000_000.0),
    (100_000_000.0, 100_000.0),
    (10_000_000.0, 10_000.0),
    (1_000_000.0, 1_000.0),
    (100_000.0, 100.0),
    (10_000.0, 10.0),
    (1_000.0, 1.0),
    (100.0, 0.1),
)
UNDERCUT_FLOOR = 0.01  # último ramo do IFS (TRUE, 0,01)

# Separador do texto pronto para colar, como a coluna M da planilha
# (`Nome & "    " & preço`).
STATEMENT_SEP = "    "


def undercut_step(min_sell: float) -> float:
    """Degrau de subcotação de um preço, em ISK (fixo por faixa, 0,1% do piso)."""
    price = float(min_sell)
    for limit, step in UNDERCUT_BRACKETS:
        if price >= limit:
            return step
    return UNDERCUT_FLOOR


def proposed_price(min_sell: float | None) -> float | None:
    """Preço de anúncio proposto: menor sell menos o degrau (2 casas).

    Devolve ``None`` quando não há preço de referência ou quando o resultado
    não é positivo (o livro do EVE não aceita preço ≤ 0).
    """
    if min_sell is None:
        return None
    price = float(min_sell)
    if price <= 0:
        return None
    out = round(price - undercut_step(price), 2)
    return out if out > 0 else None


def assets_at_station(assets, station_id: int) -> dict[int, int]:
    """Agrega os assets vendáveis na estação: ``{type_id: quantidade}``.

    Ignora naves montadas (``is_singleton``) e quantidades ≤ 0 (BPO vem -1).
    A estação tem de ser o ``location_id`` exato: item no hangar de outra
    estação (ou em estrutura) não é vendido ali.
    """
    station = int(station_id)
    out: dict[int, int] = {}
    for asset in assets or ():
        if asset.get("is_singleton"):
            continue
        if int(asset.get("location_id") or 0) != station:
            continue
        qty = int(asset.get("quantity") or 0)
        if qty <= 0:
            continue
        tid = int(asset.get("type_id") or 0)
        if tid:
            out[tid] = out.get(tid, 0) + qty
    return out


def _is_buy(order) -> bool:
    value = order.get("is_buy_order")
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return bool(value)


def min_sell_at_station(orders, station_id: int) -> dict[int, float]:
    """Menor preço de venda por type_id, só com ordens da estação indicada.

    Ordens de compra e ordens em outras estações (inclusive citadel) ficam de
    fora: a planilha usa ``MARKET_ORDERS_STATS(região, tipo, estação).sell.min``.
    """
    station = int(station_id)
    out: dict[int, float] = {}
    for order in orders or ():
        if _is_buy(order):
            continue
        if int(order.get("location_id") or 0) != station:
            continue
        price = float(order.get("price") or 0)
        if price <= 0:
            continue
        tid = int(order.get("type_id") or 0)
        if not tid:
            continue
        if tid not in out or price < out[tid]:
            out[tid] = price
    return out


def sell_plan(quantities: dict[int, int], min_sell: dict[int, float],
              names: dict[int, str] | None = None) -> dict:
    """Monta a lista de venda a partir do saldo e do menor sell por tipo.

    Itens sem ordem de venda na estação continuam na lista com ``price=None``
    (aparecem no resumo como «sem preço» e ficam fora do statement).
    """
    names = names or {}
    lines: list[dict] = []
    for tid, qty in quantities.items():
        if qty <= 0:
            continue
        low = min_sell.get(tid)
        price = proposed_price(low)
        step = undercut_step(low) if low is not None else None
        revenue = round(price * qty, 2) if price is not None else None
        lines.append({
            "type_id": int(tid),
            "name": names.get(int(tid)) or str(tid),
            "quantity": int(qty),
            "min_sell": low,
            "step": step,
            "price": price,
            "revenue": revenue,
        })
    # Receita decrescente; item sem preço vai para o fim, em ordem de nome.
    lines.sort(key=lambda row: (
        0 if row["revenue"] is not None else 1,
        -float(row["revenue"]) if row["revenue"] is not None else 0.0,
        str(row["name"]).lower(),
    ))
    com_preco = [row for row in lines if row["price"] is not None]
    sem_preco = [row for row in lines if row["price"] is None]
    totals = {
        "itens": len(lines),
        "itens_sem_preco": len(sem_preco),
        "unidades": int(sum(int(row["quantity"]) for row in lines)),
        "unidades_sem_preco": int(sum(int(row["quantity"]) for row in sem_preco)),
        "receita_bruta": round(sum(float(row["revenue"]) for row in com_preco), 2),
    }
    return {"lines": lines, "totals": totals}


def format_price(price: float) -> str:
    """Preço no formato do statement: inteiro sem casas, senão até 2 casas."""
    value = float(price)
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def format_statement(lines, sep: str = STATEMENT_SEP) -> str:
    """Texto ``Nome<sep>preço`` por linha, pronto para colar (coluna M)."""
    out = []
    for row in lines or ():
        if row.get("price") is None:
            continue
        out.append(f"{row['name']}{sep}{format_price(row['price'])}")
    return "\n".join(out)
