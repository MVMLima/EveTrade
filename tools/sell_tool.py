#!/usr/bin/env python3
"""SELLING TOOL — réplica do 3.SELLING TOOL da planilha SquadB (CLI).

Lê os assets do personagem na estação de venda, pega o menor preço de venda
na MESMA estação e devolve o preço proposto (menor sell − degrau fixo da
faixa, 0,1% do piso), a receita bruta e o statement ``Nome    preço``.

Uso:
    python tools/sell_tool.py --char "Big Marc L" --praca "Jita 4-4"
    python tools/sell_tool.py --char 2123923616 --estacao 60003760 --regiao 10000002
    python tools/sell_tool.py --char "Big Marc L" --praca "Amarr VIII" --orders ordens.csv --json
    python tools/sell_tool.py --char "Big Marc L" --estacao 60003760 --sep tab --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evetrade import sell_tool  # noqa: E402
from evetrade.core.sell_tool import format_statement  # noqa: E402

PRACAS = {
    "Jita 4-4": (60003760, 10000002),
    "Amarr VIII": (60008494, 10000043),
    "Dodixie IX-20": (60011866, 10000032),
    "Rens VI-8": (60004588, 10000030),
    "Hek VIII-12": (60005686, 10000042),
}
_POR_ESTACAO = {est: (nome, reg) for nome, (est, reg) in PRACAS.items()}


def _num(valor, casas=0):
    if casas <= 0:
        texto = f"{round(float(valor)):,.0f}"
    else:
        texto = f"{float(valor):,.{casas}f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def _resolver_char(valor: str | None) -> int:
    lista = sell_tool.personagens()
    if not lista:
        raise SystemExit("Nenhum personagem com token em ~/.hermes/.secrets/eve_esi.json")
    ids = {p["id"] for p in lista}
    if valor is None:
        if len(lista) == 1:
            return lista[0]["id"]
        nomes = ", ".join(f"{p['nome']} ({p['id']})" for p in lista)
        raise SystemExit(f"Informe --char (um de: {nomes})")
    texto = str(valor).strip().lower()
    if texto.isdigit():
        char_id = int(texto)
        if char_id not in ids:
            nomes = ", ".join(f"{p['nome']} ({p['id']})" for p in lista)
            raise SystemExit(f"Personagem {char_id} sem token (disponíveis: {nomes})")
        return char_id
    achados = [p for p in lista if texto in p["nome"].lower()]
    if len(achados) == 1:
        return achados[0]["id"]
    if not achados:
        raise SystemExit(f"Personagem não encontrado: {valor!r}")
    nomes = ", ".join(f"{p['nome']} ({p['id']})" for p in achados)
    raise SystemExit(f"Nome ambíguo ({nomes}); use o id")


def _resolver_local(args) -> tuple[int, int]:
    """(estação, região) a partir das flags; nunca cai em default silencioso.

    Regras: sem ``--estacao``, vale a ``--praca`` (default Jita 4-4). Com
    ``--estacao``:
      - hub conhecido → a região dele (mesmo que a praça do combo seja outra);
      - estrutura (≥ 10^12) → a região não entra na URL, fica The Forge;
      - estação desconhecida → exige ``--regiao`` (cair em The Forge devolveria
        a lista inteira «sem preço» sem explicação).
    ``--regiao`` sempre vence.
    """
    estacao = args.estacao
    if estacao is None:
        estacao, padrao_reg = PRACAS[args.praca or "Jita 4-4"]
        regiao = args.regiao if args.regiao is not None else padrao_reg
        return int(estacao), int(regiao)

    if args.regiao is not None:
        return int(estacao), int(args.regiao)
    if estacao in _POR_ESTACAO:
        return int(estacao), int(_POR_ESTACAO[estacao][1])
    if estacao >= 10 ** 12:
        return int(estacao), 10000002     # estrutura: livro é /markets/structures/{id}
    raise SystemExit(
        f"estação {estacao} não é um hub conhecido: informe --regiao (ou use --praca)")


def _tabela(linhas, top=None):
    linhas = linhas if top is None else linhas[:top]
    cab = ("Item", "Qtd", "Menor sell", "Degrau", "Preço", "Receita")
    rows = []
    for row in linhas:
        preco = "—" if row["price"] is None else _num(row["price"], 2).rstrip("0").rstrip(",")
        rows.append((
            row["name"],
            _num(row["quantity"]),
            "—" if row["min_sell"] is None else _num(row["min_sell"], 2).rstrip("0").rstrip(","),
            "—" if row["step"] is None else _num(row["step"], 2).rstrip("0").rstrip(","),
            preco,
            "—" if row["revenue"] is None else _num(row["revenue"]),
        ))
    larg = []
    for i in range(len(cab)):
        m = len(cab[i])
        for r in rows:
            m = max(m, len(r[i]))
        larg.append(m)
    larg[0] = min(larg[0], 44)
    out = ["  ".join(c[:larg[i]].ljust(larg[i]) for i, c in enumerate(cab))]
    for r in rows:
        out.append("  ".join((r[i][:larg[i]]).ljust(larg[i]) for i in range(len(cab))))
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--char", help="id ou nome do personagem")
    ap.add_argument("--praca", choices=list(PRACAS), help="hub (define estação e região)")
    ap.add_argument("--estacao", type=int,
                    help="station_id (default: Jita 4-4; hub conhecido resolve a região)")
    ap.add_argument("--regiao", type=int,
                    help="region_id (obrigatório para estação desconhecida fora de estrutura)")
    ap.add_argument("--orders", help="CSV de ordens do app (em vez de consultar a ESI)")
    ap.add_argument("--sep", choices=["planilha", "tab"], default="planilha",
                    help="separador do statement (4 espaços ou TAB)")
    ap.add_argument("--top", type=int, default=None, help="mostra só as N primeiras linhas")
    ap.add_argument("--json", action="store_true", help="saída JSON")
    args = ap.parse_args(argv)

    estacao, regiao = _resolver_local(args)
    char_id = _resolver_char(args.char)

    try:
        orders = sell_tool.ler_ordens_csv(args.orders) if args.orders else None
        res = sell_tool.analyze(char_id, estacao, regiao, orders=orders)
    except Exception as exc:  # noqa: BLE001 — erro vai para o stderr com contexto
        print(f"erro: {exc}", file=sys.stderr)
        return 1

    res["statement"] = format_statement(
        res["lines"], "\t" if args.sep == "tab" else "    ")
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    tot = res["totals"]
    print(f"SELLING TOOL — {len(res['lines'])} itens | {_num(tot['unidades'])} un | "
          f"receita bruta {_num(tot['receita_bruta'])} ISK | estação {estacao} | "
          f"região {regiao} | {res['gerado']}")
    if tot["itens_sem_preco"]:
        print(f"sem ordem de venda na estação: {tot['itens_sem_preco']} itens "
              f"({_num(tot['unidades_sem_preco'])} un)")
    if tot.get("itens_com_erro"):
        print(f"com erro de ESI (preço não lido): {tot['itens_com_erro']} item(ns)")
    if res.get("errors"):
        for chave, msg in list(res["errors"].items())[:5]:
            print(f"  erro {chave}: {msg}")
        if len(res["errors"]) > 5:
            print(f"  … e mais {len(res['errors']) - 5} erro(s)")
    print()
    print(_tabela(res["lines"], args.top))
    print()
    print("STATEMENT (cole na janela de venda):")
    print(res["statement"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
