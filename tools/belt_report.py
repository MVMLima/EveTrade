#!/usr/bin/env python3
"""Relatório de cinturão a partir do texto do Survey Scanner (CLI).

Lê o texto do Survey Scanner (stdin ou arquivo), consulta o catálogo do SDE e
os livros de compra do Jita 4-4 via ESI e imprime, por minério, a rota mais
lucrativa (refinar ou comprimir), totais, minerais e avisos.

Uso:
    echo "Veldspar 100000\\nScordite 20000" | python tools/belt_report.py
    python tools/belt_report.py survey.txt --base athanor_rig
    python tools/belt_report.py survey.txt --json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evetrade import ore  # noqa: E402

ROTAS = {"refine": "REFINAR", "compress": "COMPRIMIR", "none": "SEM PREÇO"}


def _num(valor, casas=0):
    """Formata número em pt-BR: milhar '.' e decimal ',' (inteiro sem decimal)."""
    if casas <= 0:
        texto = f"{round(float(valor)):,.0f}"
    else:
        texto = f"{float(valor):,.{casas}f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def _pct_fixo(fracao):
    """Fração 0–1 como percentual pt-BR com exatamente duas casas."""
    return f"{float(fracao) * 100:.2f}".replace(".", ",") + "%"


def _pct_curto(fracao):
    """Fração 0–1 como percentual pt-BR sem zeros decimais desnecessários."""
    texto = f"{float(fracao) * 100:.4f}".rstrip("0").rstrip(".")
    return (texto or "0").replace(".", ",") + "%"


def _nomes(resultado):
    """Monta o mapa type_id → nome a partir das linhas do resultado."""
    nomes = {}
    linhas = resultado.get("lines") or []
    for line in linhas:
        nomes[line["type_id"]] = line["name"]
    for line in linhas:
        for mineral in (line.get("refine") or {}).get("minerals") or []:
            nomes[mineral["type_id"]] = mineral["name"]
        comp = line.get("compressed") or {}
        if comp.get("type_id") is not None:
            nomes.setdefault(comp["type_id"], "Compressed " + line["name"])
    return nomes


def _nome_por_tid(nomes, tid):
    """Resolve o nome de um type_id, aceitando chave em número ou texto."""
    if tid in nomes:
        return nomes[tid]
    try:
        return nomes.get(int(tid), str(tid))
    except (TypeError, ValueError):
        return str(tid)


def _tabela(resultado):
    """Monta a tabela monoespaçada: cabeçalho, uma linha por minério e TOTAL."""
    totais = resultado.get("totals") or {}
    linhas = [("Minério", "Un", "m³ cru", "Rota", "ISK/m³", "Valor (ISK)", "Share (%)")]
    for line in resultado.get("lines") or []:
        linhas.append((
            line["name"],
            _num(line.get("units", 0)),
            _num(line.get("raw_m3", 0.0)),
            ROTAS.get(line.get("route"), "SEM PREÇO"),
            _num(line.get("isk_per_m3", 0.0), 2),
            _num(line.get("value", 0.0)),
            f"{float(line.get('value_share', 0.0)) * 100:.1f}%".replace(".", ","),
        ))
    valor_total = float(totais.get("value", 0.0))
    linhas.append((
        "TOTAL",
        _num(totais.get("units", 0)),
        _num(totais.get("raw_m3", 0.0)),
        "",
        "",
        _num(valor_total),
        "100,0%" if valor_total > 0 else "0,0%",
    ))
    larguras = [max(len(linha[col]) for linha in linhas) for col in range(len(linhas[0]))]
    alinhamento = ["<", ">", ">", ">", ">", ">", ">"]
    saida = []
    for indice, linha in enumerate(linhas):
        saida.append(" ".join(
            f"{valor:{alinhamento[col]}{larguras[col]}}"
            for col, valor in enumerate(linha)
        ).rstrip())
        if indice == 0:
            saida.append(" ".join("-" * largura for largura in larguras))
    return saida


def _avisos(resultado, nomes):
    """Lista as linhas de aviso (sem preço, incompletos, ignoradas, erros ESI)."""
    totais = resultado.get("totals") or {}
    avisos = []

    faltando = totais.get("missing_price") or []
    if faltando:
        avisos.append("Sem preço: " + ", ".join(_nome_por_tid(nomes, tid) for tid in faltando))

    incompletos = totais.get("incomplete") or []
    if incompletos:
        avisos.append(
            "Rota incompleta (livro raso): "
            + ", ".join(_nome_por_tid(nomes, tid) for tid in incompletos)
        )

    ignoradas = resultado.get("ignored") or []
    if ignoradas:
        amostra = "; ".join(
            f'"{item.get("text", "")}" ({item.get("reason", "?")})'
            for item in ignoradas[:3]
        )
        resto = f" (+{len(ignoradas) - 3})" if len(ignoradas) > 3 else ""
        avisos.append(f"Ignoradas: {len(ignoradas)} linha(s) — {amostra}{resto}")

    erros = resultado.get("errors") or {}
    if erros:
        detalhes = "; ".join(
            f"{_nome_por_tid(nomes, tid)}: {msg}" for tid, msg in erros.items()
        )
        avisos.append("Erros ESI: " + detalhes)

    return avisos


def format_report(resultado):
    """Renderiza o relatório textual (pt-BR) a partir do dict de analyze_text."""
    totais = resultado.get("totals") or {}
    params = resultado.get("params") or {}
    nomes = _nomes(resultado)

    agora = datetime.now().astimezone().strftime("%d/%m/%Y %H:%M %Z")
    saida = [
        f"Cinturão — Jita 4-4 (ESI ao vivo) · {agora}",
        (
            f"Base {_pct_curto(params.get('base_yield', 0.50))} · "
            f"Reprocessing {params.get('reprocessing', 0)} · "
            f"Efficiency {params.get('efficiency', 0)} · "
            f"skill {params.get('ore_skill', 0)} · "
            f"implant {_pct_curto(params.get('implant', 0.0))} · "
            f"imposto refino {_pct_curto(params.get('refine_tax', 0.0))} · "
            f"sales tax {_pct_curto(params.get('sales_tax', 0.0))} · "
            f"rendimento {_pct_fixo(params.get('yield_frac', 0.0))}"
        ),
        "",
    ]
    saida.extend(_tabela(resultado))
    saida.append("")
    saida.append(
        f"Refinar tudo renderia {_num(totais.get('value_refine', 0.0))} ISK · "
        f"vender comprimido, {_num(totais.get('value_compress', 0.0))} ISK"
    )

    minerais = totais.get("minerals") or {}
    if minerais:
        partes = [
            f"{_nome_por_tid(nomes, tid)} {_num(qty)}"
            for tid, qty in sorted(minerais.items(), key=lambda item: (-item[1], str(item[0])))
        ]
        saida.append("Minerais (se refinar tudo): " + " · ".join(partes))
    else:
        saida.append("Minerais (se refinar tudo): —")

    avisos = _avisos(resultado, nomes)
    if avisos:
        saida.append("")
        saida.append("Avisos:")
        saida.extend(f"  - {aviso}" for aviso in avisos)

    return "\n".join(saida)


def build_parser():
    """Monta o parser de argumentos do CLI."""
    parser = argparse.ArgumentParser(
        description="Relatório de cinturão a partir do Survey Scanner (Jita 4-4)."
    )
    parser.add_argument(
        "arquivo", nargs="?", default="-",
        help="arquivo com o texto do survey (default: '-' = stdin)",
    )
    parser.add_argument("--json", action="store_true", help="imprime o resultado bruto em JSON")
    parser.add_argument(
        "--base", choices=list(ore.BASE_YIELDS), default="npc",
        help="estrutura/base de refino (default: npc)",
    )
    parser.add_argument("--reprocessing", type=int, default=5, help="skill Reprocessing (0–5)")
    parser.add_argument(
        "--efficiency", type=int, default=4, help="skill Reprocessing Efficiency (0–5)"
    )
    parser.add_argument("--ore-skill", type=int, default=0, help="skill específico do minério")
    parser.add_argument(
        "--refine-tax", type=float, default=5.0, help="imposto de refino em %% (default: 5)"
    )
    parser.add_argument(
        "--sales-tax", type=float, default=3.375, help="sales tax em %% (default: 3.375)"
    )
    parser.add_argument(
        "--implant", type=float, default=0.0, help="implante de refino em %% (default: 0)"
    )
    parser.add_argument("--data-dir", default=None, help="diretório dos CSVs do SDE")
    parser.add_argument(
        "--station", type=int, default=ore.ESTACAO_JITA_444,
        help="estação dos livros de compra (default: 60003760)",
    )
    parser.add_argument(
        "--region", type=int, default=ore.REGIAO_JITA,
        help="região da ESI (default: 10000002)",
    )
    parser.add_argument(
        "--no-cache", action="store_true", help="ignora o cache dos livros de compra (ttl=0)"
    )
    return parser


def main(argv=None):
    """Lê o texto, analisa o cinturão e imprime o relatório; devolve o código de saída."""
    args = build_parser().parse_args(argv)
    try:
        if args.arquivo == "-":
            texto = sys.stdin.read()
        else:
            texto = Path(args.arquivo).read_text(encoding="utf-8")
        if not texto.strip():
            print("Nenhum minério reconhecido no texto.", file=sys.stderr)
            return 2
        params = {
            "base_yield": ore.BASE_YIELDS[args.base],
            "reprocessing": args.reprocessing,
            "efficiency": args.efficiency,
            "ore_skill": args.ore_skill,
            "implant": args.implant / 100.0,
            "refine_tax": args.refine_tax / 100.0,
            "sales_tax": args.sales_tax / 100.0,
        }
        resultado = ore.analyze_text(
            texto,
            params,
            data_dir=args.data_dir,
            region_id=args.region,
            station_id=args.station,
            ttl=0 if args.no_cache else 300,
        )
        if not resultado.get("lines"):
            print("Nenhum minério reconhecido no texto.", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(resultado, ensure_ascii=False, indent=2))
        else:
            print(format_report(resultado))
        return 0
    except Exception as exc:
        print(f"Erro ao analisar o cinturão: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
