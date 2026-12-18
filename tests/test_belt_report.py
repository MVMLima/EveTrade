"""Testes do CLI de relatório do cinturão (tools/belt_report.py), sem rede.

O resultado é montado com ``evetrade.core.belt.compute_belt`` sobre catálogo e
livros fixos; ``ore.analyze_text`` é substituído por um fake nos testes de
``main``. Nenhum teste toca SDE, ESI ou disco fora de ``tmp_path``.
"""
import importlib.util
import io
import json
from pathlib import Path

import pytest

from evetrade.core import belt

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "belt_report.py"


def _carregar_tool():
    """Carrega tools/belt_report.py como módulo, já que tools/ não é pacote."""
    spec = importlib.util.spec_from_file_location("belt_report", TOOL)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


belt_report = _carregar_tool()

TRITANIUM = 34
PYERITE = 35
VELDSPAR = 1230
SCORDITE = 1228
KERNITE = 1210
VELDSPAR_II = 17470
COMP_VELDSPAR = 2001
COMP_SCORDITE = 2002


def _catalogo():
    """Catálogo sintético no formato de ``ore.load_catalog``."""
    ores = {
        VELDSPAR: {
            "type_id": VELDSPAR, "name": "Veldspar", "volume": 0.1,
            "portion_size": 100, "group_name": "Veldspar",
            "materials": {TRITANIUM: 100},
            "compressed_tid": COMP_VELDSPAR, "compressed_volume": 0.01,
        },
        VELDSPAR_II: {
            "type_id": VELDSPAR_II, "name": "Veldspar II-Grade", "volume": 0.1,
            "portion_size": 100, "group_name": "Veldspar",
            "materials": {TRITANIUM: 100},
            "compressed_tid": None, "compressed_volume": None,
        },
        SCORDITE: {
            "type_id": SCORDITE, "name": "Scordite", "volume": 0.15,
            "portion_size": 100, "group_name": "Scordite",
            "materials": {TRITANIUM: 100, PYERITE: 50},
            "compressed_tid": COMP_SCORDITE, "compressed_volume": 0.015,
        },
        KERNITE: {
            "type_id": KERNITE, "name": "Kernite", "volume": 1.2,
            "portion_size": 100, "group_name": "Kernite",
            "materials": {PYERITE: 100},
            "compressed_tid": None, "compressed_volume": None,
        },
    }
    names = {
        VELDSPAR: "Veldspar",
        VELDSPAR_II: "Veldspar II-Grade",
        SCORDITE: "Scordite",
        KERNITE: "Kernite",
        TRITANIUM: "Tritanium",
        PYERITE: "Pyerite",
        COMP_VELDSPAR: "Compressed Veldspar",
        COMP_SCORDITE: "Compressed Scordite",
    }
    name_to_tid = {
        "veldspar": VELDSPAR,
        "veldspar ii-grade": VELDSPAR_II,
        "scordite": SCORDITE,
        "kernite": KERNITE,
    }
    return {"ores": ores, "name_to_tid": name_to_tid, "names": names}


def _params(**overrides):
    """Parâmetros default do CLI (taxas em fração)."""
    params = {
        "base_yield": 0.50, "reprocessing": 5, "efficiency": 4, "ore_skill": 0,
        "implant": 0.0, "refine_tax": 0.05, "sales_tax": 0.03375,
    }
    params.update(overrides)
    return params


def _resultado(lines=None, books=None, ignored=None, errors=None, **overrides):
    """Resultado sintético de ``compute_belt`` com os extras de analyze_text."""
    lines = lines if lines is not None else [
        {"type_id": VELDSPAR, "quantity": 1000},
        {"type_id": SCORDITE, "quantity": 1000},
    ]
    books = books if books is not None else {
        TRITANIUM: [(10.0, 5000)],
        PYERITE: [(20.0, 5000)],
        COMP_VELDSPAR: [(4.0, 1000)],
        COMP_SCORDITE: [(12.0, 1000)],
    }
    resultado = belt.compute_belt(lines, _catalogo(), books, _params(**overrides))
    resultado["ignored"] = ignored or []
    resultado["errors"] = errors or {}
    return resultado


# ── format_report ────────────────────────────────────────────────────────────

def test_format_report_tabela_totais_minerais_e_avisos():
    ignoradas = [
        {"text": "Name\tDistance\tQuantity\tVolume", "reason": "sem_minerio"},
        {"text": "Veldspar", "reason": "sem_quantidade"},
        {"text": "Minério X 500", "reason": "sem_minerio"},
        {"text": "Quarta linha ignorada", "reason": "sem_minerio"},
    ]
    resultado = _resultado(ignored=ignoradas)
    texto = belt_report.format_report(resultado)

    assert "Jita 4-4 (ESI ao vivo)" in texto
    assert "rendimento" in texto and "%" in texto
    # Uma linha por minério, com a rota traduzida e na ordem do resultado.
    # Nome de minério NUNCA truncado.
    assert "Veldspar" in texto and "Scordite" in texto
    assert "REFINAR" in texto and "COMPRIMIR" in texto
    # Scordite comprime; Veldspar refina.
    linhas = texto.splitlines()
    linha_scordite = next(linha for linha in linhas if linha.startswith("Scordite"))
    linha_veldspar = next(linha for linha in linhas if linha.startswith("Veldspar"))
    assert "COMPRIMIR" in linha_scordite
    assert "REFINAR" in linha_veldspar
    # Colunas alinhadas: todas as linhas da tabela têm a mesma largura.
    tabela = [
        linha for linha in linhas
        if linha.startswith(("Minério", "---", "Scordite", "Veldspar", "TOTAL"))
    ]
    assert len(tabela) == 5
    assert len({len(linha) for linha in tabela}) == 1

    # Total em pt-BR: 15.353... arredonda para 17.286 (5691 + 11595).
    assert "TOTAL" in texto
    assert "17.286" in texto
    assert "100,0%" in texto
    # ISK/m³ com duas casas e vírgula decimal.
    assert "56,91" in texto

    assert "Refinar tudo renderia" in texto
    assert "vender comprimido," in texto
    # Minerais ordenados por quantidade: 1.178 de Tritanium e 294 de Pyerite.
    assert "Minerais (se refinar tudo): Tritanium 1.178 · Pyerite 294" in texto

    # Ignoradas: contagem e só as 3 primeiras linhas.
    linha_ignoradas = next(linha for linha in linhas if "Ignoradas:" in linha)
    assert "4 linha(s)" in linha_ignoradas
    assert ignoradas[0]["text"] in linha_ignoradas
    assert ignoradas[2]["text"] in linha_ignoradas
    assert ignoradas[3]["text"] not in linha_ignoradas
    assert "+1" in linha_ignoradas
    assert "Avisos:" in texto


def test_format_report_nome_longo_nao_e_truncado():
    resultado = _resultado(
        lines=[{"type_id": VELDSPAR_II, "quantity": 1000}],
        books={TRITANIUM: [(10.0, 5000)]},
    )
    texto = belt_report.format_report(resultado)
    linha = next(linha for linha in texto.splitlines() if "Veldspar II-Grade" in linha)
    assert linha.startswith("Veldspar II-Grade")
    assert "REFINAR" in linha


def test_format_report_avisos_de_sem_preco_incompleto_e_erros():
    resultado = _resultado(
        lines=[
            {"type_id": VELDSPAR, "quantity": 1000},
            {"type_id": KERNITE, "quantity": 500},
        ],
        books={TRITANIUM: [(10.0, 300)]},
        errors={PYERITE: "timeout", 999999: "falha HTTP"},
    )
    texto = belt_report.format_report(resultado)

    linha_sem_preco = next(linha for linha in texto.splitlines() if "Sem preço:" in linha)
    assert "Kernite" in linha_sem_preco
    linha_incompleta = next(
        linha for linha in texto.splitlines() if "Rota incompleta" in linha
    )
    assert "Veldspar" in linha_incompleta
    linha_erros = next(linha for linha in texto.splitlines() if "Erros ESI:" in linha)
    assert "Pyerite: timeout" in linha_erros
    assert "999999: falha HTTP" in linha_erros


def test_format_report_numeros_em_pt_br():
    assert belt_report._num(1234567) == "1.234.567"
    assert belt_report._num(56.914, 2) == "56,91"
    assert belt_report._pct_fixo(0.58995) in {"58,99%", "59,00%"}
    assert belt_report._pct_curto(0.03375) == "3,375%"


# ── main ─────────────────────────────────────────────────────────────────────

def test_main_json_usa_analyze_text_e_arquivo(tmp_path, monkeypatch, capsys):
    resultado = _resultado()
    capturado = {}

    def fake_analyze(texto, params=None, **kwargs):
        capturado["texto"] = texto
        capturado["params"] = params
        capturado["kwargs"] = kwargs
        return resultado

    monkeypatch.setattr(belt_report.ore, "analyze_text", fake_analyze)
    entrada = tmp_path / "survey.txt"
    entrada.write_text("Veldspar 1000\nScordite 1000\n", encoding="utf-8")

    codigo = belt_report.main(["--json", str(entrada)])

    assert codigo == 0
    dados = json.loads(capsys.readouterr().out)
    assert "lines" in dados and "totals" in dados
    assert dados["totals"]["units"] == 2000
    assert len(dados["lines"]) == 2
    assert capturado["texto"].startswith("Veldspar 1000")
    assert capturado["params"]["base_yield"] == pytest.approx(0.50)
    assert capturado["params"]["refine_tax"] == pytest.approx(0.05)
    assert capturado["params"]["sales_tax"] == pytest.approx(0.03375)
    assert capturado["params"]["implant"] == pytest.approx(0.0)
    assert capturado["kwargs"]["station_id"] == 60003760
    assert capturado["kwargs"]["region_id"] == 10000002
    assert capturado["kwargs"]["ttl"] == 300


def test_main_imprime_relatorio_do_stdin_com_parametros(monkeypatch, capsys):
    resultado = _resultado()
    capturado = {}

    def fake_analyze(texto, params=None, **kwargs):
        capturado["params"] = params
        capturado["kwargs"] = kwargs
        return resultado

    monkeypatch.setattr(belt_report.ore, "analyze_text", fake_analyze)
    monkeypatch.setattr(belt_report.sys, "stdin", io.StringIO("Veldspar 1000\n"))

    codigo = belt_report.main([
        "--base", "athanor_rig", "--refine-tax", "2.5", "--sales-tax", "1",
        "--implant", "4", "--no-cache", "--station", "60000001",
    ])

    assert codigo == 0
    saida = capsys.readouterr()
    assert saida.err == ""
    assert "REFINAR" in saida.out and "COMPRIMIR" in saida.out
    assert "TOTAL" in saida.out
    assert capturado["params"]["base_yield"] == pytest.approx(belt.BASE_YIELDS["athanor_rig"])
    assert capturado["params"]["refine_tax"] == pytest.approx(0.025)
    assert capturado["params"]["sales_tax"] == pytest.approx(0.01)
    assert capturado["params"]["implant"] == pytest.approx(0.04)
    assert capturado["kwargs"]["ttl"] == 0
    assert capturado["kwargs"]["station_id"] == 60000001


def test_main_sem_minerio_retorna_2(tmp_path, monkeypatch, capsys):
    vazio = _resultado(lines=[])
    monkeypatch.setattr(belt_report.ore, "analyze_text", lambda *a, **k: vazio)
    entrada = tmp_path / "sem_minerio.txt"
    entrada.write_text("Texto qualquer sem minério 123\n", encoding="utf-8")

    codigo = belt_report.main([str(entrada)])

    assert codigo == 2
    saida = capsys.readouterr()
    assert saida.out == ""
    assert "minério" in saida.err.lower()


def test_main_texto_vazio_retorna_2_sem_chamar_analyze(monkeypatch, capsys):
    def nao_deveria_ser_chamado(*a, **k):
        raise AssertionError("analyze_text não deveria rodar com texto vazio")

    monkeypatch.setattr(belt_report.ore, "analyze_text", nao_deveria_ser_chamado)
    monkeypatch.setattr(belt_report.sys, "stdin", io.StringIO("   \n"))

    assert belt_report.main([]) == 2
    assert "minério" in capsys.readouterr().err.lower()


def test_main_excecao_do_analyze_retorna_1(monkeypatch, capsys):
    def explode(*a, **k):
        raise RuntimeError("ESI fora do ar")

    monkeypatch.setattr(belt_report.ore, "analyze_text", explode)
    monkeypatch.setattr(belt_report.sys, "stdin", io.StringIO("Veldspar 1000\n"))

    codigo = belt_report.main([])

    assert codigo == 1
    saida = capsys.readouterr()
    assert saida.out == ""
    assert "ESI fora do ar" in saida.err
