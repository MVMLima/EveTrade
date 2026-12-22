"""Testes do CLI tools/sell_tool.py, sem rede.

Cobrem a resolução de local (estação/região nunca caem em default silencioso)
e a validação de --char contra os tokens disponíveis. O ``analyze`` é fake.
"""
import argparse
import importlib.util
import io
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "sell_tool.py"


def _carregar_tool():
    spec = importlib.util.spec_from_file_location("sell_tool_cli", TOOL)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


cli = _carregar_tool()


def _args(**kw):
    base = dict(praca=None, estacao=None, regiao=None)
    base.update(kw)
    return argparse.Namespace(**base)


def test_local_por_praca():
    assert cli._resolver_local(_args(praca="Jita 4-4")) == (60003760, 10000002)
    assert cli._resolver_local(_args(praca="Amarr VIII")) == (60008494, 10000043)
    assert cli._resolver_local(_args()) == (60003760, 10000002)


def test_local_estacao_de_hub_resolve_regiao():
    assert cli._resolver_local(_args(estacao=60008494)) == (60008494, 10000043)
    assert cli._resolver_local(_args(estacao=60005686)) == (60005686, 10000042)


def test_local_estacao_sobrepoe_praca_e_usa_regiao_do_hub():
    # --praca Jita + --estacao Amarr: a estação manda, região vira a de Amarr
    assert cli._resolver_local(_args(praca="Jita 4-4", estacao=60008494)) == (
        60008494, 10000043)


def test_local_estacao_desconhecida_exige_regiao():
    with pytest.raises(SystemExit):
        cli._resolver_local(_args(estacao=60003148))
    assert cli._resolver_local(_args(estacao=60003148, regiao=10000002)) == (
        60003148, 10000002)


def test_local_estrutura_dispensa_regiao():
    assert cli._resolver_local(_args(estacao=1053970513596)) == (1053970513596, 10000002)


def test_regiao_explicita_vence():
    assert cli._resolver_local(_args(estacao=60003760, regiao=10000043)) == (
        60003760, 10000043)


def test_char_numerico_precisa_ter_token(monkeypatch):
    monkeypatch.setattr(cli.sell_tool, "personagens",
                        lambda: [{"id": 123, "nome": "Alfa"}])
    assert cli._resolver_char("123") == 123
    assert cli._resolver_char("Alfa") == 123
    with pytest.raises(SystemExit):
        cli._resolver_char("999")


def test_main_json_imprime_statement(monkeypatch):
    monkeypatch.setattr(cli, "_resolver_local", lambda args: (60003760, 10000002))
    monkeypatch.setattr(cli, "_resolver_char", lambda valor: 123)
    monkeypatch.setattr(cli.sell_tool, "analyze", lambda *a, **k: {
        "char_id": 123, "station_id": 60003760, "region_id": 10000002,
        "lines": [{"type_id": 34, "name": "Tritanium", "quantity": 10,
                   "min_sell": 100.0, "step": 0.1, "price": 99.9, "revenue": 999.0}],
        "totals": {"itens": 1, "itens_sem_preco": 0, "unidades": 10,
                   "unidades_sem_preco": 0, "receita_bruta": 999.0, "itens_com_erro": 0},
        "errors": {}, "gerado": "22/12/2026 16:00:00"})
    saida = io.StringIO()
    monkeypatch.setattr("sys.stdout", saida)
    assert cli.main(["--char", "123", "--praca", "Jita 4-4", "--json"]) == 0
    import json
    dados = json.loads(saida.getvalue())
    assert dados["statement"] == "Tritanium    99.9"
    assert dados["lines"][0]["price"] == 99.9
