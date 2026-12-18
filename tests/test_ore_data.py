"""Testes da camada de dados do cinturão (catálogo SDE + livros de compra ESI).

Tudo roda offline: os CSVs do SDE são sintéticos em ``tmp_path`` e a rede é
substituída por fakes em ``ore._http_get``/``urllib.request.urlopen``. Nenhum
teste depende do dump real de ``eve_data`` nem da ESI.
"""
import csv
import json
import os
import time
import urllib.request

import pytest

from evetrade import ore

STATION = 60003760
OTHER_STATION = 60000001


@pytest.fixture(autouse=True)
def _limpa_caches():
    """Isola os caches de catálogo/livros entre testes (não são públicos)."""
    ore._CATALOG_CACHE.clear()
    ore._BOOK_CACHE.clear()
    yield
    ore._CATALOG_CACHE.clear()
    ore._BOOK_CACHE.clear()


def _escrever_csv(path, header, rows):
    """Grava CSV no mesmo formato do Fuzzwork: BOM utf-8 e campos entre aspas."""
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, quoting=csv.QUOTE_ALL)
        writer.writerow(header)
        writer.writerows(rows)


def _criar_sde(base):
    """SDE sintético com os casos de borda do catálogo.

    Inclui: minério normal com comprimido, minério sem comprimido publicado,
    grupo Ice, tipo não publicado, Batch Compressed, Blueprint e minério sem
    receita em invTypeMaterials.
    """
    _escrever_csv(
        base / "invCategories.csv",
        ["categoryID", "categoryName", "iconID", "published"],
        [
            ["0", "#System", "", "0"],
            ["4", "Material", "", "1"],
            ["25", "Asteroid", "", "1"],
        ],
    )
    _escrever_csv(
        base / "invGroups.csv",
        ["groupID", "categoryID", "groupName", "iconID", "published"],
        [
            ["10", "4", "Mineral", "", "1"],
            ["18", "25", "Veldspar", "", "1"],
            ["465", "25", "Ice", "", "1"],
            ["900", "25", "Pyroxeres", "", "1"],
        ],
    )
    _escrever_csv(
        base / "invTypes.csv",
        ["typeID", "groupID", "typeName", "volume", "portionSize", "published"],
        [
            # minerais
            ["34", "10", "Tritanium", "0.01", "1", "1"],
            ["35", "10", "Pyerite", "0.01", "1", "1"],
            ["36", "10", "Mexallon", "0.01", "1", "1"],
            # Veldspar + comprimido publicado
            ["1230", "18", "Veldspar", "0.1", "100", "1"],
            ["62516", "18", "Compressed Veldspar", "0.001", "100", "1"],
            # Veldspar II-Grade + comprimido publicado
            ["17470", "18", "Veldspar II-Grade", "0.1", "100", "1"],
            ["62517", "18", "Compressed Veldspar II-Grade", "0.001", "100", "1"],
            # minério cujo comprimido não é publicado -> compressed_tid None
            ["5001", "900", "Pyroxeres", "0.3", "100", "1"],
            ["62520", "900", "Compressed Pyroxeres", "0.003", "100", "0"],
            # excluídos
            ["62518", "18", "Batch Compressed Veldspar", "0.001", "100", "1"],
            ["9000", "18", "Veldspar Blueprint", "0.01", "1", "1"],
            ["1231", "18", "Veldspar Unpublished", "0.1", "100", "0"],
            ["5003", "18", "NoReceipt Ore", "0.1", "100", "1"],
            ["16262", "465", "Dark Glitter", "10", "100", "1"],
            ["62521", "465", "Compressed Dark Glitter", "0.1", "100", "1"],
        ],
    )
    _escrever_csv(
        base / "invTypeMaterials.csv",
        ["typeID", "materialTypeID", "quantity"],
        [
            ["1230", "34", "415"],
            ["1230", "35", "110"],
            ["62516", "34", "415"],
            ["17470", "34", "420"],
            ["17470", "35", "120"],
            ["17470", "36", "10"],
            ["62518", "34", "415"],
            ["9000", "34", "10"],
            ["5001", "35", "100"],
            ["1231", "34", "1"],
            ["16262", "34", "100"],
            ["62520", "34", "100"],
        ],
    )


@pytest.fixture
def sde_dir(tmp_path):
    _criar_sde(tmp_path)
    return tmp_path


# ── catálogo ────────────────────────────────────────────────────────────────

def test_load_catalog_monta_minerios_e_comprimidos(sde_dir):
    catalog = ore.load_catalog(sde_dir)

    assert set(catalog["ores"]) == {1230, 17470, 5001}
    assert set(catalog["ores"][1230]) == {
        "type_id", "name", "volume", "portion_size", "group_name",
        "materials", "compressed_tid", "compressed_volume",
    }
    veld = catalog["ores"][1230]
    assert veld["name"] == "Veldspar"
    assert veld["volume"] == 0.1
    assert veld["portion_size"] == 100
    assert veld["group_name"] == "Veldspar"
    assert veld["materials"] == {34: 415, 35: 110}
    assert veld["compressed_tid"] == 62516
    assert veld["compressed_volume"] == 0.001

    grade = catalog["ores"][17470]
    assert grade["name"] == "Veldspar II-Grade"
    assert grade["compressed_tid"] == 62517
    assert grade["compressed_volume"] == 0.001

    pyro = catalog["ores"][5001]
    assert pyro["compressed_tid"] is None
    assert pyro["compressed_volume"] is None

    # grupo Ice, não publicado, Batch Compressed, Blueprint e sem receita fora
    for excluido in (16262, 62521, 1231, 62518, 9000, 5003):
        assert excluido not in catalog["ores"]
    assert all(o["group_name"] != "Ice" for o in catalog["ores"].values())


def test_load_catalog_name_to_tid_e_names(sde_dir):
    catalog = ore.load_catalog(sde_dir)

    assert catalog["name_to_tid"] == {
        "veldspar": 1230,
        "veldspar ii-grade": 17470,
        "pyroxeres": 5001,
    }
    names = catalog["names"]
    assert names[1230] == "Veldspar"
    assert names[17470] == "Veldspar II-Grade"
    assert names[62516] == "Compressed Veldspar"
    assert names[62517] == "Compressed Veldspar II-Grade"
    assert names[34] == "Tritanium"
    assert names[35] == "Pyerite"
    assert names[36] == "Mexallon"
    # comprimido não publicado e tipos excluídos não entram em names
    for excluido in (62520, 62518, 9000, 1231, 16262, 5003):
        assert excluido not in names


def test_load_catalog_usa_cache_por_data_dir(sde_dir, monkeypatch):
    primeiro = ore.load_catalog(sde_dir)

    def nao_deveria_rodar(*args, **kwargs):
        raise AssertionError("load_catalog em cache não pode reler o SDE")

    monkeypatch.setattr(ore, "ensure_sde_files", nao_deveria_rodar)
    segundo = ore.load_catalog(sde_dir)
    assert segundo is primeiro


# ── ensure_sde_files / HTTP ──────────────────────────────────────────────────

class _FakeResp:
    def __init__(self, body, headers=None):
        self._body = body
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_http_get_manda_user_agent_e_headers_minusculos(monkeypatch):
    capturado = {}

    def fake_urlopen(req, timeout=None):
        capturado["url"] = req.full_url
        capturado["ua"] = req.get_header("User-agent")
        capturado["timeout"] = timeout
        return _FakeResp(b"corpo", {"X-Pages": "3"})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    body, headers = ore._http_get("https://exemplo.invalid/dados")

    assert body == b"corpo"
    assert capturado["url"] == "https://exemplo.invalid/dados"
    assert capturado["ua"] == ore.UA
    assert headers["x-pages"] == "3"


def test_ensure_sde_files_nao_baixa_arquivos_frescos(sde_dir, monkeypatch):
    def sem_rede(*args, **kwargs):
        raise AssertionError("não deve acessar rede com arquivos frescos")

    monkeypatch.setattr(ore, "_http_get", sem_rede)
    paths = ore.ensure_sde_files(sde_dir)

    assert set(paths) == set(ore.SDE_FILES)
    assert all(path.exists() for path in paths.values())


def test_ensure_sde_files_baixa_ausentes_e_velhos(tmp_path, monkeypatch):
    chamadas = []
    conteudo = {
        "invTypes.csv": b'\xef\xbb\xbf"typeID","groupID"\r\n',
        "invGroups.csv": b'\xef\xbb\xbf"groupID","categoryID"\r\n',
        "invCategories.csv": b'\xef\xbb\xbf"categoryID","categoryName"\r\n',
        "invTypeMaterials.csv": b'\xef\xbb\xbf"typeID","materialTypeID"\r\n',
    }

    def fake_http(url, timeout=30):
        nome = url.rsplit("/", 1)[1]
        chamadas.append(url)
        return conteudo[nome], {}

    monkeypatch.setattr(ore, "_http_get", fake_http)
    paths = ore.ensure_sde_files(tmp_path)
    assert len(chamadas) == 4
    for nome, path in paths.items():
        assert path == tmp_path / nome
        assert path.read_bytes() == conteudo[nome]
        assert chamadas.count(ore.SDE_BASE + nome) == 1

    # Só o arquivo envelhecido deve ser rebaixado (arquivo velho > 30 dias).
    velho = tmp_path / "invGroups.csv"
    velho.write_bytes(conteudo["invGroups.csv"])
    antigo = time.time() - 40 * 86400
    os.utime(velho, (antigo, antigo))
    chamadas.clear()
    ore.ensure_sde_files(tmp_path, max_age_days=30)
    assert chamadas == [ore.SDE_BASE + "invGroups.csv"]


def test_ensure_sde_files_usa_csv_vencido_quando_a_rede_falha(tmp_path, monkeypatch):
    """Offline com dump vencido: o CSV existente continua servindo."""
    for nome in ore.SDE_FILES:
        (tmp_path / nome).write_bytes(b'x')
        antigo = time.time() - 40 * 86400
        os.utime(tmp_path / nome, (antigo, antigo))

    def sem_rede(*args, **kwargs):
        raise OSError("sem rede")

    monkeypatch.setattr(ore, "_http_get", sem_rede)
    paths = ore.ensure_sde_files(tmp_path, max_age_days=30)

    assert set(paths) == set(ore.SDE_FILES)
    assert all(path.exists() for path in paths.values())


def test_ensure_sde_files_sem_arquivo_e_sem_rede_levanta(tmp_path, monkeypatch):
    def sem_rede(*args, **kwargs):
        raise OSError("sem rede")

    monkeypatch.setattr(ore, "_http_get", sem_rede)
    with pytest.raises(OSError):
        ore.ensure_sde_files(tmp_path)


# ── livros de compra ESI ─────────────────────────────────────────────────────

def test_fetch_buy_books_filtra_estacao_agrega_e_pagina(monkeypatch):
    urls = []
    paginas = {
        "1": (
            [
                {"location_id": STATION, "price": 10.5, "volume_remain": 100},
                {"location_id": STATION, "price": 10.5, "volume_remain": 50},
                {"location_id": STATION, "price": 11.0, "volume_remain": 20},
                {"location_id": OTHER_STATION, "price": 99.0, "volume_remain": 5},
                {"location_id": STATION, "price": 9.0, "volume_remain": 30},
            ],
            {"x-pages": "2"},
        ),
        "2": (
            [
                {"location_id": STATION, "price": 9.0, "volume_remain": 40},
                {"location_id": OTHER_STATION, "price": 8.0, "volume_remain": 999},
            ],
            {"x-pages": "2"},
        ),
    }

    def fake_http(url, timeout=30):
        urls.append(url)
        pagina = url.rsplit("page=", 1)[1]
        ordens, headers = paginas[pagina]
        return json.dumps(ordens).encode(), headers

    monkeypatch.setattr(ore, "_http_get", fake_http)
    res = ore.fetch_buy_books([1230], ttl=0)

    assert res["errors"] == {}
    assert res["books"][1230] == [(11.0, 20), (10.5, 150), (9.0, 70)]
    assert isinstance(res["fetched_at"], float)
    assert len(urls) == 2
    assert all("order_type=buy" in u and "type_id=1230" in u for u in urls)
    assert urls[0].endswith(
        f"/latest/markets/{ore.REGIAO_JITA}/orders/?order_type=buy&type_id=1230&page=1"
    )
    assert urls[1].endswith("&page=2")


def test_fetch_buy_books_sem_ordens_na_estacao_nao_e_erro(monkeypatch):
    def fake_http(url, timeout=30):
        ordens = [{"location_id": OTHER_STATION, "price": 5.0, "volume_remain": 10}]
        return json.dumps(ordens).encode(), {}

    monkeypatch.setattr(ore, "_http_get", fake_http)
    res = ore.fetch_buy_books([42], ttl=0)

    assert res["books"] == {42: []}
    assert res["errors"] == {}


def test_fetch_buy_books_erro_de_rede_fica_em_errors(monkeypatch):
    def fake_http(url, timeout=30):
        if "type_id=77" in url:
            raise RuntimeError("ESI fora do ar")
        return b"[]", {}

    monkeypatch.setattr(ore, "_http_get", fake_http)
    res = ore.fetch_buy_books([77, 78], ttl=0)

    assert 77 in res["errors"]
    assert "ESI fora do ar" in res["errors"][77]
    assert 77 not in res["books"]
    assert res["books"] == {78: []}
    assert 78 not in res["errors"]


def test_fetch_buy_books_usa_cache_e_respeita_ttl(monkeypatch):
    chamadas = []

    def fake_http(url, timeout=30):
        chamadas.append(url)
        return b'[{"location_id": 60003760, "price": 1.0, "volume_remain": 5}]', {}

    monkeypatch.setattr(ore, "_http_get", fake_http)
    a = ore.fetch_buy_books([1230], ttl=300)
    b = ore.fetch_buy_books([1230], ttl=300)

    assert len(chamadas) == 1
    assert a["books"][1230] == b["books"][1230] == [(1.0, 5)]
    assert b["fetched_at"] >= a["fetched_at"]

    # ttl=0 força nova consulta (mesmo tipo, mesma estação)
    ore.fetch_buy_books([1230], ttl=0)
    assert len(chamadas) == 2

    # chave de cache inclui estação: outra estação consulta de novo
    ore.fetch_buy_books([1230], station_id=OTHER_STATION, ttl=300)
    assert len(chamadas) == 3


# ── analyze_text (depende de evetrade.core.belt) ─────────────────────────────

def test_analyze_text_amarra_belt_e_devolve_campos_extras(sde_dir, monkeypatch):
    pytest.importorskip("evetrade.core.belt")

    parsed_fake = {
        "lines": [{"type_id": 1230, "name": "Veldspar", "quantity": 1000}],
        "ignored": [{"text": "cabecalho", "reason": "sem_minerio"}],
    }
    vistos = {}

    def fake_parse(text, catalog):
        vistos["text"] = text
        vistos["catalog"] = catalog
        return parsed_fake

    def fake_compute(lines, catalog, books, params):
        vistos["lines"] = lines
        vistos["books"] = books
        vistos["params"] = params
        return {"lines": [], "totals": {}, "params": {}}

    chamadas = []

    def fake_fetch(tids, region_id=ore.REGIAO_JITA, station_id=ore.ESTACAO_JITA_444,
                   ttl=300):
        chamadas.append((list(tids), ttl))
        if len(chamadas) == 1:
            vistos["tids"] = list(tids)
        return {
            "books": {tid: [] for tid in tids if tid != 34},
            "errors": {34: "falha"},
            "fetched_at": 1234.5,
        }

    monkeypatch.setattr(ore, "parse_survey", fake_parse)
    monkeypatch.setattr(ore, "compute_belt", fake_compute)
    monkeypatch.setattr(ore, "fetch_buy_books", fake_fetch)

    res = ore.analyze_text(
        "Veldspar 1000",
        params={"sales_tax": 0.1},
        data_dir=sde_dir,
    )

    assert vistos["text"] == "Veldspar 1000"
    assert set(vistos["catalog"]["ores"]) == {1230, 17470, 5001}
    # minerais da receita do Veldspar (34, 35) + comprimido (62516)
    assert set(vistos["tids"]) == {34, 35, 62516}
    assert vistos["lines"] == parsed_fake["lines"]
    assert vistos["params"] == {**ore.DEFAULT_PARAMS, "sales_tax": 0.1}
    assert res["ignored"] == parsed_fake["ignored"]
    assert res["errors"] == {34: "falha"}
    assert res["fetched_at"] == 1234.5
    assert res["station_id"] == ore.ESTACAO_JITA_444
    # falha persistente: a segunda chamada foi só para o tipo que falhou
    assert chamadas == [([34, 35, 62516], 300), ([34], 0)]


def test_analyze_text_repete_falha_transitoria_da_esi(sde_dir, monkeypatch):
    """Um timeout passageiro não pode derrubar a rota: reconsulta sem cache."""
    parsed_fake = {
        "lines": [{"type_id": 1230, "name": "Veldspar", "quantity": 1000}],
        "ignored": [],
    }
    vistos = {"books": None}
    chamadas = []

    def fake_fetch(tids, region_id=ore.REGIAO_JITA, station_id=ore.ESTACAO_JITA_444,
                   ttl=300):
        chamadas.append(list(tids))
        if len(chamadas) == 1:
            return {"books": {35: [], 62516: [(10.0, 50)]}, "errors": {34: "timeout"},
                    "fetched_at": 1.0}
        return {"books": {34: [(4.0, 5000)]}, "errors": {}, "fetched_at": 2.0}

    def fake_compute(lines, catalog, books, params):
        vistos["books"] = books
        return {"lines": [], "totals": {}, "params": {}}

    monkeypatch.setattr(ore, "parse_survey", lambda text, catalog: parsed_fake)
    monkeypatch.setattr(ore, "compute_belt", fake_compute)
    monkeypatch.setattr(ore, "fetch_buy_books", fake_fetch)

    res = ore.analyze_text("Veldspar 1000", data_dir=sde_dir)

    assert chamadas == [[34, 35, 62516], [34]]
    assert res["errors"] == {}
    assert res["fetched_at"] == 2.0
    assert vistos["books"][34] == [(4.0, 5000)]
    assert vistos["books"][62516] == [(10.0, 50)]
