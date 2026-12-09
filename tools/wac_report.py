#!/usr/bin/env python3
"""Relatório de margem por WAC a partir do seu histórico de compras no ESI.

Lê /characters/{id}/wallet/transactions/ de cada personagem, grava só as compras
em eve_data/wac_ledger.db e imprime WAC, markup da faixa, preço alvo e a margem
que o mercado atual dá sobre esse custo.

Uso:
    ~/venvs/evetrade/bin/python tools/wac_report.py
    ~/venvs/evetrade/bin/python tools/wac_report.py --region "Domain (Amarr)" --top 40
    ~/venvs/evetrade/bin/python tools/wac_report.py --broker 5 --accounting 5

Os tokens vêm de ~/.hermes/.secrets/eve_esi.json (mesmo arquivo dos outros
scripts EVE); use --tokens para apontar outro.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evetrade.core.wac import WacLedger  # noqa: E402

DEFAULT_TOKENS = Path.home() / ".hermes" / ".secrets" / "eve_esi.json"
DEFAULT_DB = ROOT / "eve_data" / "wac_ledger.db"
ESI = "https://esi.evetech.net"


def access_token(client_id: str, refresh_token: str) -> str:
    data = urllib.parse.urlencode(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
        }
    ).encode()
    req = urllib.request.Request(
        "https://login.eveonline.com/v2/oauth/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)["access_token"]


def fetch_transactions(char_id: str, token: str) -> list[dict]:
    req = urllib.request.Request(
        f"{ESI}/latest/characters/{char_id}/wallet/transactions/",
        headers={"Authorization": f"Bearer {token}", "User-Agent": "evetrade-wac"},
    )
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def item_names(type_ids: list[int]) -> dict[int, str]:
    """Nome do item: cache local primeiro, ESI só para os ids ausentes."""
    path = ROOT / "eve_data" / "cache_items.json"
    cache = json.loads(path.read_text()) if path.exists() else {}
    nomes = {int(tid): info.get("name", str(tid)) for tid, info in cache.items() if tid.isdigit()}
    faltando = [tid for tid in type_ids if tid not in nomes]
    if faltando:
        req = urllib.request.Request(
            f"{ESI}/latest/universe/names/",
            data=json.dumps(faltando).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "evetrade-wac"},
        )
        with urllib.request.urlopen(req) as resp:
            nomes.update({x["id"]: x["name"] for x in json.load(resp)})
    return nomes


def best_sells(region_name: str, refresh: bool = False) -> tuple[dict[int, float], str]:
    """Menor sell por tipo na praça principal, via CSV local do app.

    Filtra por estação: ordem de outra estação ou de citadel devolve spread que
    não existe onde o personagem atraca (fantasia clássica do CSV da região).
    """
    import eve_market as em  # import tardio: puxa eve_trade (Tkinter) e rede
    import eve_trade as et

    if refresh:
        et.download_region_orders(et.REGIONS[region_name], region_name)
    orders = em.load_orders(region_name)
    station_id, rotulo = et.HUB_STATIONS.get(region_name, (None, "região inteira"))
    out: dict[int, float] = {}
    for o in orders:
        if o.get("is_buy_order"):
            continue
        loc = o.get("location_id")
        if station_id is not None and loc != station_id:
            continue
        if station_id is None and loc and loc >= 10**12:  # estrutura privada
            continue
        tid = o["type_id"]
        price = float(o["price"])
        if tid not in out or price < out[tid]:
            out[tid] = price

    csv_path = ROOT / "eve_data" / f"market_orders_{region_name.replace(' ', '_')}.csv"
    if csv_path.exists():
        mtime = datetime.fromtimestamp(csv_path.stat().st_mtime)
        idade = (datetime.now() - mtime).days
        fonte = f"{rotulo}, CSV de {mtime:%d/%m} ({idade}d)"
    else:
        fonte = rotulo
    return out, fonte


def fmt_isk(v: float) -> str:
    for limite, sufixo in ((1e12, "tri"), (1e9, "bi"), (1e6, "mi"), (1e3, "k")):
        if abs(v) >= limite:
            return f"{v / limite:,.2f} {sufixo}"
    return f"{v:,.0f}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tokens", type=Path, default=DEFAULT_TOKENS)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--region", default="", help="região p/ comparar com o menor sell atual")
    ap.add_argument("--refresh", action="store_true", help="rebaixa as ordens da região antes")
    ap.add_argument("--broker", type=int, default=0, help="Broker Relations (0-5)")
    ap.add_argument("--accounting", type=int, default=0, help="Accounting (0-5)")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--min-units", type=int, default=1)
    ap.add_argument(
        "--since",
        type=int,
        default=0,
        help="só compras dos últimos N dias (0 = histórico inteiro)",
    )
    args = ap.parse_args()

    if not args.tokens.exists():
        print(f"tokens não encontrados: {args.tokens}", file=sys.stderr)
        return 2

    tokens = json.loads(args.tokens.read_text())
    args.db.parent.mkdir(parents=True, exist_ok=True)
    ledger = WacLedger(str(args.db))

    total_novas = 0
    for char_id, info in tokens.items():
        try:
            tok = access_token(info["client_id"], info["refresh_token"])
            txs = fetch_transactions(char_id, tok)
        except Exception as exc:  # rede/token: avisa e segue com os outros
            print(f"[{info.get('nome', char_id)}] falhou: {exc}", file=sys.stderr)
            continue
        novas = ledger.ingest(txs)
        total_novas += novas
        print(f"[{info.get('nome', char_id)}] {len(txs)} transações, {novas} compras novas")

    prices, fonte = best_sells(args.region, args.refresh) if args.region else ({}, "")
    linhas = ledger.report(
        best_sell=prices,
        broker_rel=args.broker,
        accounting=args.accounting,
        min_units=args.min_units,
        since_days=args.since or None,
    )
    if not linhas:
        print("Ledger vazio: nenhuma compra registrada.")
        return 0

    nomes = item_names([ln["type_id"] for ln in linhas])
    cab = (
        f"{'item':34s}{'un':>8s}{'custo total':>14s}{'WAC':>12s}"
        f"{'markup':>8s}{'alvo':>12s}{'mercado':>12s}{'margem':>9s}"
    )
    print()
    janela = f"últimos {args.since} dias" if args.since else "histórico inteiro"
    print(
        f"Top {min(args.top, len(linhas))} por capital"
        f" ({fonte or 'sem preço'} | {janela})"
    )
    print(cab)
    print("-" * len(cab))
    for ln in linhas[: args.top]:
        nome = nomes.get(ln["type_id"], str(ln["type_id"]))[:33]
        mercado = fmt_isk(ln["market_sell"]) if ln["market_sell"] else "—"
        margem = f"{ln['net_margin']:+.1f}%" if ln["net_margin"] is not None else "—"
        print(
            f"{nome:34s}{ln['qty']:>8d}{fmt_isk(ln['total_cost']):>14s}"
            f"{fmt_isk(ln['wac']):>12s}{ln['markup_pct']:>7.0f}%"
            f"{fmt_isk(ln['target_price']):>12s}{mercado:>12s}{margem:>9s}"
        )

    capital = sum(ln["total_cost"] for ln in linhas)
    print("-" * len(cab))
    print(f"{len(linhas)} itens no ledger | custo histórico acumulado {fmt_isk(capital)}")
    if prices:
        acima = [
            ln for ln in linhas
            if ln["target_vs_market"] is not None and ln["target_vs_market"] > 0
        ]
        print(f"alvo acima do menor sell atual em {len(acima)} itens (não venderia já)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
