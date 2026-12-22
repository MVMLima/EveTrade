"""Testes do SELLING TOOL: régua de subcotação, plano e camada de dados.

Valores calculados à mão a partir da planilha SquadB v1.6 (aba 3.SELLING
TOOL): o degrau (coluna J) é FIXO por faixa (0,1% do piso da faixa) e a
receita é bruta.
"""
import json
import urllib.error
from pathlib import Path

import pytest

from evetrade import sell_tool
from evetrade.core.sell_tool import (
    assets_at_station,
    format_price,
    format_statement,
    min_sell_at_station,
    proposed_price,
    sell_plan,
    undercut_step,
)

STATION = 60003760
OTHER = 60008494


# ── régua de subcotação ─────────────────────────────────────────────────────

@pytest.mark.parametrize("preco,esperado", [
    (1_000_000_000, 1_000_000),
    (999_999_999.99, 100_000),
    (100_000_000, 100_000),
    (10_000_000, 10_000),
    (1_000_000, 1_000),
    (100_000, 100),
    (10_000, 10),
    (1_000, 1),
    (100, 0.1),
    (99.99, 0.01),
    (0.5, 0.01),
])
def test_undercut_step_faixas_da_planilha(preco, esperado):
    assert undercut_step(preco) == esperado


@pytest.mark.parametrize("preco", [100, 1_000, 10_000, 1_000_000, 1_000_000_000])
def test_undercut_nos_pisos_e_um_decimo_por_cento(preco):
    assert undercut_step(preco) == pytest.approx(preco * 0.001)


def test_degrau_e_fixo_na_faixa_nao_0_1_por_cento_do_preco():
    # 999.999 está na faixa [100 mil, 1 mi): degrau 100 = 0,01% do preço.
    # O IFS é degrau fixo por faixa (0,1% do piso), não 0,1% do preço.
    assert undercut_step(999_999) == 100
    assert undercut_step(999_999) / 999_999 < 0.0002


def test_proposed_price_exemplos():
    assert proposed_price(100_000) == 99_900
    assert proposed_price(250) == 249.9
    assert proposed_price(1_000_000) == 999_000
    assert proposed_price(1_250_000) == 1_249_000
    assert proposed_price(50) == 49.99
    assert proposed_price(100) == 99.9


def test_proposed_price_sem_referencia_ou_nao_positivo():
    assert proposed_price(None) is None
    assert proposed_price(0) is None
    assert proposed_price(-5) is None
    assert proposed_price(0.01) is None          # 0,01 - 0,01 = 0


# ── assets e livro da estação ───────────────────────────────────────────────

def test_assets_at_station_filtra_estacao_singleton_e_quantidade():
    assets = [
        {"type_id": 34, "quantity": 100, "location_id": STATION, "is_singleton": False},
        {"type_id": 34, "quantity": 50, "location_id": STATION},
        {"type_id": 34, "quantity": 999, "location_id": OTHER},
        {"type_id": 35, "quantity": 1, "location_id": STATION, "is_singleton": True},
        {"type_id": 36, "quantity": -1, "location_id": STATION},
        {"type_id": 37, "quantity": 0, "location_id": STATION},
        {"type_id": 38, "quantity": 4, "location_id": 1052142332335},
    ]
    assert assets_at_station(assets, STATION) == {34: 150}


def test_min_sell_at_station_ignora_compra_e_outras_estacoes():
    orders = [
        {"type_id": 34, "price": 5.5, "location_id": STATION, "is_buy_order": False},
        {"type_id": 34, "price": 5.0, "location_id": OTHER, "is_buy_order": False},
        {"type_id": 34, "price": 4.0, "location_id": STATION, "is_buy_order": True},
        {"type_id": 35, "price": 999.0, "location_id": STATION, "is_buy_order": "false"},
        {"type_id": 35, "price": 1000.0, "location_id": STATION, "is_buy_order": "false"},
        {"type_id": 36, "price": 0, "location_id": STATION, "is_buy_order": False},
        {"type_id": 37, "price": 12.0, "location_id": 1052142332335, "is_buy_order": "TRUE"},
    ]
    assert min_sell_at_station(orders, STATION) == {34: 5.5, 35: 999.0}


# ── plano e statement ───────────────────────────────────────────────────────

def test_sell_plan_ordena_por_receita_e_separa_sem_preco():
    quantities = {34: 1000, 35: 500, 36: 10}
    min_sell = {34: 5.5, 35: 1000.0}
    names = {34: "Tritanium", 35: "Pyerite", 36: "Mexallon"}
    res = sell_plan(quantities, min_sell, names)
    assert [row["type_id"] for row in res["lines"]] == [35, 34, 36]
    pyerite = res["lines"][0]
    assert pyerite["price"] == 999.0
    assert pyerite["revenue"] == 499_500.0       # 999 × 500
    assert res["lines"][1]["price"] == 5.49
    assert res["lines"][1]["revenue"] == 5_490.0
    assert res["lines"][2]["price"] is None
    assert res["totals"] == {
        "itens": 3,
        "itens_sem_preco": 1,
        "unidades": 1510,
        "unidades_sem_preco": 10,
        "receita_bruta": 504_990.0,
    }


def test_sell_plan_sem_nome_usa_type_id():
    res = sell_plan({34: 1}, {34: 100}, names={})
    assert res["lines"][0]["name"] == "34"


def test_format_price_e_statement_coluna_m():
    assert format_price(999.0) == "999"
    assert format_price(5.49) == "5.49"
    assert format_price(0.1) == "0.1"
    lines = [
        {"name": "Pyerite", "price": 999.0},
        {"name": "Tritanium", "price": 5.49},
        {"name": "Mexallon", "price": None},
    ]
    assert format_statement(lines) == "Pyerite    999\nTritanium    5.49"
    assert format_statement(lines, "\t") == "Pyerite\t999\nTritanium\t5.49"
    assert format_statement([]) == ""


# ── camada de dados (sem rede de verdade) ───────────────────────────────────

class _Resp:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._body


def test_access_token_persiste_rotacao_do_refresh(tmp_path, monkeypatch):
    tok_file = tmp_path / "eve_esi.json"
    tok_file.write_text(json.dumps({"123": {
        "client_id": "abc", "nome": "Teste", "refresh_token": "velho", "scopes": []}}))
    tok_file.chmod(0o600)

    visto = {}

    def fake_urlopen(req, timeout=30):
        visto["url"] = req.full_url
        visto["data"] = req.data.decode()
        return _Resp({"access_token": "acc-1", "refresh_token": "novo", "expires_in": 1200})

    monkeypatch.setattr(sell_tool.urllib.request, "urlopen", fake_urlopen)
    assert sell_tool.access_token(123, tok_file) == "acc-1"
    assert "grant_type=refresh_token" in visto["data"]
    assert tok_file.read_text().count("novo") == 1
    assert json.loads(tok_file.read_text())["123"]["refresh_token"] == "novo"


def test_access_token_sem_rotacao_nao_reescreve(tmp_path, monkeypatch):
    tok_file = tmp_path / "eve_esi.json"
    tok_file.write_text(json.dumps({"123": {
        "client_id": "abc", "refresh_token": "mesmo"}}))

    def fake_urlopen(req, timeout=30):
        return _Resp({"access_token": "acc-2", "refresh_token": "mesmo"})

    monkeypatch.setattr(sell_tool.urllib.request, "urlopen", fake_urlopen)
    assert sell_tool.access_token(123, tok_file) == "acc-2"
    assert json.loads(tok_file.read_text())["123"]["refresh_token"] == "mesmo"


def test_ler_ordens_csv(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        "type_id,location_id,price,is_buy_order\n"
        "34,60003760,5.5,False\n"
        "35,60008494,999,true\n"
    )
    assert sell_tool.ler_ordens_csv(path) == [
        {"type_id": 34, "location_id": STATION, "price": 5.5, "is_buy_order": False},
        {"type_id": 35, "location_id": OTHER, "price": 999.0, "is_buy_order": True},
    ]


def test_fetch_min_sell_usa_cache_e_erro_por_tipo(monkeypatch):
    sell_tool.limpar_cache()
    chamadas = []

    def fake_min(region, station, tid, token=None):
        chamadas.append(tid)
        if tid == 99:
            raise RuntimeError("boom")
        return {34: 5.5, 35: 1000.0}.get(tid)

    monkeypatch.setattr(sell_tool, "_min_sell_tipo", fake_min)
    erros = {}
    out = sell_tool.fetch_min_sell(10000002, STATION, [34, 35, 99], workers=2, erros=erros)
    assert out == {34: 5.5, 35: 1000.0}
    assert 99 in erros

    chamadas.clear()
    out2 = sell_tool.fetch_min_sell(10000002, STATION, [34, 35], workers=2)
    assert out2 == out and chamadas == []         # cache: nada novo
    sell_tool.limpar_cache()


def test_analyze_com_fontes_trocadas(monkeypatch):
    monkeypatch.setattr(sell_tool, "access_token", lambda *a, **k: "token")
    monkeypatch.setattr(sell_tool, "fetch_assets", lambda *a, **k: [
        {"type_id": 34, "quantity": 1000, "location_id": STATION},
        {"type_id": 35, "quantity": 10, "location_id": OTHER},
    ])
    monkeypatch.setattr(sell_tool, "nomes_dos_tipos",
                        lambda tids, data_dir=None: {34: "Tritanium", 35: "Pyerite"})
    monkeypatch.setattr(sell_tool, "fetch_min_sell",
                        lambda region, station, tids, **k: {34: 5.5})
    res = sell_tool.analyze(1, STATION, 10000002)
    assert res["lines"][0]["name"] == "Tritanium"
    assert res["lines"][0]["price"] == 5.49
    assert res["totals"]["receita_bruta"] == 5_490.0
    assert res["errors"] == {}


def test_core_sem_tkinter_nem_rede_no_fonte():
    """O módulo core não pode importar Tkinter nem rede."""
    fonte = (Path(sell_tool.__file__).resolve().parents[0] / "core" / "sell_tool.py").read_text()
    assert "import tkinter" not in fonte
    assert "from tkinter" not in fonte
    assert "urllib" not in fonte


def test_nomes_dos_tipos_le_invtypes_e_marca_ausente(tmp_path, monkeypatch):
    csv = tmp_path / "invTypes.csv"
    csv.write_text('"typeID","typeName"\n34,Tritanium\n', encoding="utf-8")
    monkeypatch.setattr(sell_tool, "ensure_sde_files",
                        lambda base: {"invTypes.csv": csv})
    sell_tool._cache_nomes.clear()
    try:
        assert sell_tool.nomes_dos_tipos([34, 99], data_dir=tmp_path) == {
            34: "Tritanium", 99: "99"}
    finally:
        sell_tool._cache_nomes.clear()


def test_nomes_esi_filtra_inventory_type(monkeypatch):
    class _RespPost:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps([
                {"category": "inventory_type", "id": 98229, "name": "Basic 'Brainfreeze' Cerebral Accelerator"},
                {"category": "character", "id": 2123923616, "name": "Big Marc L"},
            ]).encode()

    monkeypatch.setattr(sell_tool.urllib.request, "urlopen",
                        lambda req, timeout=30: _RespPost())
    assert sell_tool._nomes_esi([98229, 2123923616]) == {
        98229: "Basic 'Brainfreeze' Cerebral Accelerator"}


def test_is_estrutura_pelo_location_id():
    assert sell_tool._is_estrutura(60003760) is False
    assert sell_tool._is_estrutura(1053970513596) is True


def test_fetch_min_sell_estrutura_baixa_o_livro_uma_vez(monkeypatch):
    sell_tool.limpar_cache()
    chamadas = []

    def fake_estrutura(station, token, ttl=300):
        chamadas.append(station)
        return [
            {"type_id": 34, "price": 5.5, "location_id": station, "is_buy_order": False},
            {"type_id": 35, "price": 1000.0, "location_id": station, "is_buy_order": False},
        ], ""

    def nao_chamar(*a, **k):
        raise AssertionError("estrutura não deve consultar tipo a tipo")

    monkeypatch.setattr(sell_tool, "_estrutura_ordens", fake_estrutura)
    monkeypatch.setattr(sell_tool, "_min_sell_tipo", nao_chamar)
    out = sell_tool.fetch_min_sell(10000002, 1053970513596, [34, 35, 99], token="t")
    assert out == {34: 5.5, 35: 1000.0}
    assert chamadas == [1053970513596]
    sell_tool.limpar_cache()


def test_fetch_min_sell_estrutura_sem_acesso_reporta_erro(monkeypatch):
    sell_tool.limpar_cache()
    monkeypatch.setattr(sell_tool, "_estrutura_ordens",
                        lambda station, token, ttl=300: (None, "sem acesso ao livro da estrutura (HTTP 403)"))
    erros = {}
    out = sell_tool.fetch_min_sell(10000002, 1053970513596, [34, 35], token="t", erros=erros)
    assert out == {}
    assert "estrutura" in erros
    sell_tool.limpar_cache()


def test_min_sell_tipo_pagina_por_x_pages(monkeypatch):
    chamadas = []

    def fake(url, token=None, timeout=30):
        chamadas.append(url)
        if "page=1" in url:
            return [{"type_id": 34, "price": 10.0, "location_id": STATION,
                     "is_buy_order": False}], {"x-pages": "2"}
        return [{"type_id": 34, "price": 9.0, "location_id": STATION,
                 "is_buy_order": False}], {"x-pages": "2"}

    monkeypatch.setattr(sell_tool, "_http_get_json", fake)
    assert sell_tool._min_sell_tipo(10000002, STATION, 34) == 9.0
    assert len(chamadas) == 2


def test_min_sell_tipo_trata_404_como_sem_ordem(monkeypatch):
    def fake(url, token=None, timeout=30):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    monkeypatch.setattr(sell_tool, "_http_get_json", fake)
    assert sell_tool._min_sell_tipo(10000002, STATION, 34) is None


def test_estrutura_ordens_pagina_sem_type_id(monkeypatch):
    sell_tool.limpar_cache()
    urls = []

    def fake(url, token=None, timeout=30):
        urls.append(url)
        assert "type_id" not in url
        if "page=1" in url:
            return [{"type_id": 34, "price": 5.5, "location_id": 1053970513596,
                     "is_buy_order": False}], {"x-pages": "2"}
        return [{"type_id": 35, "price": 10.0, "location_id": 1053970513596,
                 "is_buy_order": False}], {"x-pages": "2"}

    monkeypatch.setattr(sell_tool, "_http_get_json", fake)
    ordens, msg = sell_tool._estrutura_ordens(1053970513596, "tok")
    assert msg == ""
    assert len(ordens) == 2
    assert len(urls) == 2
    sell_tool.limpar_cache()


def test_fetch_assets_usa_x_pages(monkeypatch):
    sell_tool.limpar_cache()
    paginas = []

    def fake(url, token=None, timeout=30):
        paginas.append(url)
        if "page=1" in url:
            return [{"type_id": 1, "quantity": 1, "location_id": 1}] * 1000, {"x-pages": "2"}
        return [{"type_id": 2, "quantity": 1, "location_id": 1}], {"x-pages": "2"}

    monkeypatch.setattr(sell_tool, "_http_get_json", fake)
    ativos = sell_tool.fetch_assets(7, "tok")
    assert len(ativos) == 1001
    assert len(paginas) == 2
    sell_tool.limpar_cache()


def test_http_get_json_retenta_420_e_429(monkeypatch):
    class Resp:
        def __init__(self, payload):
            self._body = json.dumps(payload).encode()
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self._body

    erros = [urllib.error.HTTPError("u", 420, "x", {"Retry-After": "0"}, None),
             urllib.error.HTTPError("u", 429, "x", {"Retry-After": "0"}, None)]
    tentativas = []

    def fake_urlopen(req, timeout=30):
        tentativas.append(1)
        if erros:
            raise erros.pop(0)
        return Resp({"ok": True})

    monkeypatch.setattr(sell_tool.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(sell_tool.time, "sleep", lambda *_: None)
    data, _ = sell_tool._http_get_json("https://exemplo")
    assert data == {"ok": True}
    assert len(tentativas) == 3


def test_personagens_ignora_entrada_torta(tmp_path):
    arquivo = tmp_path / "eve_esi.json"
    arquivo.write_text(json.dumps({
        "123": {"refresh_token": "a", "nome": "A"},
        "xx": {"refresh_token": "b"},
        "124": "nao-e-dict",
        "125": {"nome": "sem refresh"},
    }))
    assert sell_tool.personagens(arquivo) == [{"id": 123, "nome": "A"}]


def test_analyze_marca_item_com_erro_e_nao_conta_como_sem_preco(monkeypatch):
    monkeypatch.setattr(sell_tool, "access_token", lambda *a, **k: "token")
    monkeypatch.setattr(sell_tool, "fetch_assets", lambda *a, **k: [
        {"type_id": 34, "quantity": 1000, "location_id": STATION},
        {"type_id": 35, "quantity": 10, "location_id": STATION},
    ])
    monkeypatch.setattr(sell_tool, "nomes_dos_tipos",
                        lambda tids, data_dir=None: {34: "Tritanium", 35: "Pyerite"})

    def fake_min(region, station, tids, **k):
        erros = k.get("erros")
        if erros is not None:
            erros[35] = "HTTP 502"
        return {34: 100.0}

    monkeypatch.setattr(sell_tool, "fetch_min_sell", fake_min)
    res = sell_tool.analyze(1, STATION, 10000002)
    por_tid = {linha["type_id"]: linha for linha in res["lines"]}
    assert por_tid[34]["error"] is None
    assert por_tid[35]["error"] == "HTTP 502"
    assert res["totals"]["itens_com_erro"] == 1
    assert res["totals"]["itens_sem_preco"] == 0
    assert res["totals"]["unidades_sem_preco"] == 0
