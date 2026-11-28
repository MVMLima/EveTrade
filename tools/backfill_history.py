#!/usr/bin/env python3
"""Preenche buracos no histórico de uma região (backfill).

O sync normal (`sync_history_db`) só baixa dias MAIS NOVOS que o último registro
de cada item. Item que entrou no banco com uma única linha — caso do notebook em
28/11/2026: 18.074 tipos com uma linha e 43 com uma semana de histórico — nunca
é completado, e todo cálculo de giro/média/stabilidade sai em cima de amostra de
um dia.

Este script busca a série inteira na ESI para os itens com menos de N linhas e
grava com `INSERT OR IGNORE`: só acrescenta, não reescreve o que já existe.

Uso:
    python3 tools/backfill_history.py --region 10000002 --min-rows 30
    python3 tools/backfill_history.py --region 10000002 --min-rows 30 --dry-run
"""
import argparse
import concurrent.futures
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import eve_trade as et  # noqa: E402


def _type_ids_da_regiao(region_id: int) -> set:
    """type_ids do livro da região (CSV) + os que já têm histórico."""
    ids = set()
    try:
        nome = next((n for n, rid in et.REGIONS.items() if rid == region_id), None)
        for o in et.load_orders_from_csv(nome) if nome else []:
            ids.add(int(o["type_id"]))
    except Exception as exc:                    # noqa: BLE001
        print(f"aviso: CSV da região indisponível ({exc}); usando só o banco")
    conn = et._get_db()
    for (tid,) in conn.execute("SELECT DISTINCT type_id FROM history WHERE region_id=?",
                               (region_id,)):
        ids.add(int(tid))
    return ids


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", type=int, default=10000002)
    ap.add_argument("--min-rows", type=int, default=30)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = et._get_db()
    contagem = dict(conn.execute(
        "SELECT type_id, COUNT(*) FROM history WHERE region_id=? GROUP BY type_id",
        (args.region,)).fetchall())

    todos = _type_ids_da_regiao(args.region)
    faltando = sorted(t for t in todos if contagem.get(t, 0) < args.min_rows)
    print(f"região {args.region}: {len(todos):,} tipos | "
          f"{len(faltando):,} com menos de {args.min_rows} linhas", flush=True)
    if args.dry_run or not faltando:
        return 0

    done = [0]
    ok   = [0]
    erro = [0]
    sem_negocio = [0]
    lock = threading.Lock()
    t0 = time.time()

    def _um(tid: int) -> None:
        try:
            remote = et.fetch_market_history(args.region, tid)
            if remote:
                et._db_write(args.region, tid, remote)
                with lock:
                    ok[0] += 1
            else:
                with lock:
                    sem_negocio[0] += 1     # [] = item sem negociação; None = falha
        except Exception as exc:            # noqa: BLE001
            with lock:
                erro[0] += 1
            et.log.warning("backfill %s/%s: %s", args.region, tid, exc)
        with lock:
            done[0] += 1
            if done[0] % 200 == 0:
                dt = time.time() - t0
                print(f"  {done[0]:,}/{len(faltando):,} | +{ok[0]:,} ok | "
                      f"{erro[0]} erro | {done[0]/dt:.1f} itens/s", flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.threads) as pool:
        list(pool.map(_um, faltando))

    dt = time.time() - t0
    novas = dict(et._get_db().execute(
        "SELECT type_id, COUNT(*) FROM history WHERE region_id=? GROUP BY type_id",
        (args.region,)).fetchall())
    completos = sum(1 for t in todos if novas.get(t, 0) >= args.min_rows)
    print(f"\nfim: {ok[0]:,} itens gravados, {sem_negocio[0]:,} sem negociação, "
          f"{erro[0]} erros em {dt/60:.1f} min", flush=True)
    print(f"tipos com >= {args.min_rows} linhas: {completos:,} de {len(todos):,}",
          flush=True)
    return 0 if erro[0] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
