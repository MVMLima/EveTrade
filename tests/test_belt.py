"""Testes do motor de cinturão: valores calculados à mão, sem rede.

O catálogo sintético imita o formato de ``evetrade.ore.load_catalog``; todos os
livros de compra são listas fixas, então qualquer divergência aqui é erro de
fórmula, não de dado.
"""
import pytest

from evetrade.core import belt

TRITANIUM = 34
PYERITE = 35
VELDSPAR = 1230
SCORDITE = 1228
VELDSPAR_II = 17470
VELDSPAR_ZERO = 17471
COMP_VELDSPAR = 2001
COMP_SCORDITE = 2002


def make_catalog():
    """Catálogo mínimo com os formatos de nome que o scanner costuma trazer."""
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
        VELDSPAR_ZERO: {
            "type_id": VELDSPAR_ZERO, "name": "Veldspar 0-Grade", "volume": 0.1,
            "portion_size": 100, "group_name": "Veldspar",
            "materials": {TRITANIUM: 100},
            "compressed_tid": 2003, "compressed_volume": 0.01,
        },
        SCORDITE: {
            "type_id": SCORDITE, "name": "Scordite", "volume": 0.15,
            "portion_size": 100, "group_name": "Scordite",
            "materials": {TRITANIUM: 100},
            "compressed_tid": COMP_SCORDITE, "compressed_volume": 0.015,
        },
    }
    names = {
        VELDSPAR: "Veldspar",
        VELDSPAR_II: "Veldspar II-Grade",
        VELDSPAR_ZERO: "Veldspar 0-Grade",
        SCORDITE: "Scordite",
        TRITANIUM: "Tritanium",
        PYERITE: "Pyerite",
        COMP_VELDSPAR: "Compressed Veldspar",
        COMP_SCORDITE: "Compressed Scordite",
    }
    name_to_tid = {
        "veldspar": VELDSPAR,
        "veldspar ii-grade": VELDSPAR_II,
        "veldspar 0-grade": VELDSPAR_ZERO,
        "scordite": SCORDITE,
    }
    return {"ores": ores, "name_to_tid": name_to_tid, "names": names}


def default_params(**overrides):
    """Parâmetros neutros do motor, com ajustes pontuais."""
    params = {
        "base_yield": 0.50, "reprocessing": 0, "efficiency": 0, "ore_skill": 0,
        "implant": 0.0, "refine_tax": 0.0, "sales_tax": 0.0,
    }
    params.update(overrides)
    return params


# ── reprocess_yield ──────────────────────────────────────────────────────────

def test_reprocess_yield_referencia_do_spec():
    # 0.50 * 1.15 * 1.10 * 1.10 * 0.95 = 0.6609625
    assert belt.reprocess_yield(0.50, 5, 5, 5, 0.0, 0.05) == pytest.approx(0.6609625)


def test_reprocess_yield_5_5_0_sem_e_com_tax():
    # 0.50 * 1.15 * 1.10 = 0.6325; com taxa de 5%: 0.6325 * 0.95 = 0.600875
    assert belt.reprocess_yield(0.50, 5, 5, 0, 0.0, 0.0) == pytest.approx(0.6325)
    assert belt.reprocess_yield(0.50, 5, 5, 0, 0.0, 0.05) == pytest.approx(0.600875)


def test_reprocess_yield_implant_e_skills_fora_da_faixa():
    # Implant soma multiplicativamente, não é clamp de skill.
    assert belt.reprocess_yield(0.50, implant=0.1) == pytest.approx(0.55)
    # Skill fora de 0–5 apenas entra na fórmula (quem chama valida).
    assert belt.reprocess_yield(0.50, reprocessing=10) == pytest.approx(0.65)


def test_base_yields_tem_as_bases_conhecidas():
    assert belt.BASE_YIELDS == {
        "npc": 0.50, "athanor": 0.51, "athanor_rig": 0.55,
        "tatara": 0.52, "tatara_rig": 0.56,
    }


# ── parse_survey ─────────────────────────────────────────────────────────────

def test_parse_linha_tab_distancia_quantidade_volume():
    text = "Veldspar\t12,345 m\t15,000\t150,000 m³\n"
    result = belt.parse_survey(text, make_catalog())
    assert result["lines"] == [
        {"type_id": VELDSPAR, "name": "Veldspar", "quantity": 15000}
    ]
    assert result["ignored"] == []


def test_parse_lista_simples_separadores_milhar_e_unidades():
    text = "Scordite 15000\nScordite, 15.000 un\nScordite 12 345 units\n"
    result = belt.parse_survey(text, make_catalog())
    assert result["lines"] == [
        {"type_id": SCORDITE, "name": "Scordite", "quantity": 42345}
    ]
    assert result["ignored"] == []


def test_parse_ii_grade_vence_veldspar_e_0_grade_nao_confunde_digito():
    text = "Veldspar II-Grade 20000\nVeldspar 10000\nVeldspar 0-Grade 5000\n"
    result = belt.parse_survey(text, make_catalog())
    assert result["lines"] == [
        {"type_id": VELDSPAR_II, "name": "Veldspar II-Grade", "quantity": 20000},
        {"type_id": VELDSPAR, "name": "Veldspar", "quantity": 10000},
        {"type_id": VELDSPAR_ZERO, "name": "Veldspar 0-Grade", "quantity": 5000},
    ]
    assert result["ignored"] == []


def test_parse_agrega_duplicados_preservando_primeira_aparição():
    text = "Veldspar 10000\nScordite 500\nVeldspar 2500\n"
    result = belt.parse_survey(text, make_catalog())
    assert [line["type_id"] for line in result["lines"]] == [VELDSPAR, SCORDITE]
    assert [line["quantity"] for line in result["lines"]] == [12500, 500]


def test_parse_ignora_vazias_sem_quantidade_e_cabecalho():
    text = (
        "\n"
        "Name\tDistance\tQuantity\tVolume\n"
        "Veldspar\n"
        "Veldspar\t12 km\t100,000 m³\n"
        "   \n"
        "Minério Desconhecido 500\n"
    )
    result = belt.parse_survey(text, make_catalog())
    assert result["lines"] == []
    assert result["ignored"] == [
        {"text": "Name\tDistance\tQuantity\tVolume", "reason": "sem_minerio"},
        {"text": "Veldspar", "reason": "sem_quantidade"},
        {"text": "Veldspar\t12 km\t100,000 m³", "reason": "sem_quantidade"},
        {"text": "Minério Desconhecido 500", "reason": "sem_minerio"},
    ]


def test_parse_quantidade_antes_do_nome_como_fallback():
    text = "15.000 Scordite\n"
    result = belt.parse_survey(text, make_catalog())
    assert result["lines"] == [
        {"type_id": SCORDITE, "name": "Scordite", "quantity": 15000}
    ]


def test_parse_decimal_nbsp_e_zero_ignorado():
    text = "Veldspar\xa01500.7 un\nScordite 0\n"
    result = belt.parse_survey(text, make_catalog())
    assert result["lines"] == [
        {"type_id": VELDSPAR, "name": "Veldspar", "quantity": 1500}
    ]
    assert result["ignored"] == [{"text": "Scordite 0", "reason": "sem_quantidade"}]


def test_parse_ignora_nome_precedido_de_compressed():
    """Item 'Compressed X' não pode entrar como X cru (contagem é de comprimido)."""
    text = "Compressed Veldspar 1000\nBatch Compressed Veldspar 500\nVeldspar 200\n"
    result = belt.parse_survey(text, make_catalog())
    assert result["lines"] == [
        {"type_id": VELDSPAR, "name": "Veldspar", "quantity": 200}
    ]
    assert [i["reason"] for i in result["ignored"]] == ["sem_minerio", "sem_minerio"]


def test_parse_unidade_cirilica_de_distancia_e_volume():
    text = "Veldspar\t12 м\t5,000\t50,000 м³\nScordite 700 un\n"
    result = belt.parse_survey(text, make_catalog())
    # Distância "12 м" e volume "50,000 м³" são ignorados; sobra a quantidade.
    assert result["lines"][0] == {
        "type_id": VELDSPAR, "name": "Veldspar", "quantity": 5000
    }
    assert result["lines"][1] == {
        "type_id": SCORDITE, "name": "Scordite", "quantity": 700
    }


# ── walk_buy_book ────────────────────────────────────────────────────────────

def test_walk_buy_book_consumo_parcial_e_media():
    levels = [(100.0, 500), (120.0, 200)]
    result = belt.walk_buy_book(levels, 250)
    assert result["filled"] == 250
    # 200 @ 120 = 24000; 50 @ 100 = 5000; total 29000; média 116.0
    assert result["proceeds"] == pytest.approx(29000.0)
    assert result["avg_price"] == pytest.approx(116.0)
    assert result["shortfall"] == 0


def test_walk_buy_book_shortfall_quando_livro_e_raso():
    levels = [(100.0, 500), (120.0, 200)]
    result = belt.walk_buy_book(levels, 1000)
    assert result["filled"] == 700
    assert result["proceeds"] == pytest.approx(74000.0)
    assert result["avg_price"] == pytest.approx(74000.0 / 700)
    assert result["shortfall"] == 300


def test_walk_buy_book_ignora_niveis_invalidos_e_ordena():
    levels = [(0.0, 100), (100.0, 0), (-5.0, 10), (10.0, 5), (25.0, 2)]
    result = belt.walk_buy_book(levels, 5)
    # 2 @ 25 = 50; 3 @ 10 = 30; total 80; média 16.0
    assert result["filled"] == 5
    assert result["proceeds"] == pytest.approx(80.0)
    assert result["avg_price"] == pytest.approx(16.0)
    assert result["shortfall"] == 0


def test_walk_buy_book_qty_zero_e_livro_vazio():
    assert belt.walk_buy_book([(100.0, 10)], 0) == {
        "proceeds": 0.0, "filled": 0, "avg_price": 0.0, "shortfall": 0,
    }
    empty = belt.walk_buy_book([], 50)
    assert empty["filled"] == 0
    assert empty["avg_price"] == 0.0
    assert empty["shortfall"] == 50


# ── compute_belt ─────────────────────────────────────────────────────────────

def test_compute_belt_cinturao_sintetico_rotas_mistas():
    catalog = make_catalog()
    lines = [
        {"type_id": VELDSPAR, "quantity": 1000},
        {"type_id": SCORDITE, "quantity": 1000},
    ]
    books = {
        TRITANIUM: [(10.0, 1000)],
        COMP_VELDSPAR: [(4.0, 1000)],
        COMP_SCORDITE: [(10.0, 1000)],
    }
    result = belt.compute_belt(lines, catalog, books, default_params(sales_tax=0.05))

    veldspar, scordite = result["lines"][1], result["lines"][0]
    assert scordite["type_id"] == SCORDITE and scordite["rank"] == 1
    assert veldspar["type_id"] == VELDSPAR and veldspar["rank"] == 2

    # Veldspar: 1000 un * 100/100 por lote * 0.5 = 500 Tritanium
    assert veldspar["units"] == 1000
    assert veldspar["raw_m3"] == pytest.approx(100.0)
    assert veldspar["compressed_m3"] == pytest.approx(10.0)
    assert veldspar["refine"]["minerals"][0]["units"] == 500
    assert veldspar["refine"]["isk"] == pytest.approx(4750.0)   # 5000 * 0.95
    assert veldspar["compressed"]["isk"] == pytest.approx(3800.0)  # 4000 * 0.95
    assert veldspar["route"] == "refine"
    assert veldspar["value"] == pytest.approx(4750.0)
    assert veldspar["isk_per_m3"] == pytest.approx(47.5)

    # Scordite: refino igual (4750), comprimido 10000 * 0.95 = 9500 vence
    assert scordite["refine"]["isk"] == pytest.approx(4750.0)
    assert scordite["compressed"]["isk"] == pytest.approx(9500.0)
    assert scordite["route"] == "compress"
    assert scordite["value"] == pytest.approx(9500.0)
    assert scordite["raw_m3"] == pytest.approx(150.0)
    assert scordite["isk_per_m3"] == pytest.approx(9500.0 / 150.0)

    totals = result["totals"]
    assert totals["units"] == 2000
    assert totals["raw_m3"] == pytest.approx(250.0)
    assert totals["compressed_m3"] == pytest.approx(25.0)
    assert totals["value"] == pytest.approx(14250.0)
    assert totals["value_refine"] == pytest.approx(9500.0)
    assert totals["value_compress"] == pytest.approx(13300.0)
    assert totals["minerals"] == {TRITANIUM: 1000}
    assert totals["best_ore"] == SCORDITE
    assert totals["missing_price"] == []
    assert totals["incomplete"] == []
    assert scordite["value_share"] == pytest.approx(9500.0 / 14250.0)
    assert veldspar["value_share"] == pytest.approx(4750.0 / 14250.0)
    assert result["params"]["yield_frac"] == pytest.approx(0.5)
    assert result["params"]["sales_tax"] == 0.05


def test_compute_belt_sem_livro_vira_route_none_e_missing_price():
    catalog = make_catalog()
    lines = [{"type_id": VELDSPAR, "quantity": 1000}]
    result = belt.compute_belt(lines, catalog, {}, default_params())
    line = result["lines"][0]
    assert line["route"] == "none"
    assert line["value"] == 0.0
    assert line["isk_per_m3"] == 0.0
    assert line["compressed"]["available"] is False
    assert line["compressed"]["reason"] == "sem livro de compra"
    assert line["compressed"]["isk"] is None
    assert line["compressed"]["isk_per_m3"] is None
    assert result["totals"]["value"] == 0.0
    assert result["totals"]["missing_price"] == [VELDSPAR]
    assert result["totals"]["best_ore"] == VELDSPAR
    assert result["totals"]["incomplete"] == []


def test_compute_belt_compressed_indisponivel_sem_versao():
    catalog = make_catalog()
    lines = [{"type_id": VELDSPAR_II, "quantity": 1000}]
    books = {TRITANIUM: [(10.0, 1000)]}
    result = belt.compute_belt(lines, catalog, books, default_params())
    line = result["lines"][0]
    assert line["compressed"]["available"] is False
    assert line["compressed"]["reason"] == "sem versão comprimida"
    assert line["compressed"]["type_id"] is None
    assert line["compressed"]["isk"] is None
    # Sem compressed_volume no catálogo, o volume comprimido cai em raw/100.
    assert line["raw_m3"] == pytest.approx(100.0)
    assert line["compressed_m3"] == pytest.approx(1.0)
    assert line["route"] == "refine"
    assert line["value"] == pytest.approx(5000.0)


def test_compute_belt_compressed_sem_livro_ainda_refina():
    catalog = make_catalog()
    lines = [{"type_id": VELDSPAR, "quantity": 1000}]
    books = {TRITANIUM: [(10.0, 1000)], COMP_VELDSPAR: []}
    result = belt.compute_belt(lines, catalog, books, default_params())
    line = result["lines"][0]
    assert line["compressed"]["available"] is False
    assert line["compressed"]["reason"] == "sem livro de compra"
    assert line["route"] == "refine"
    assert result["totals"]["value_compress"] == 0.0


def test_compute_belt_refino_incompleto_por_profundidade_e_shortfall():
    catalog = make_catalog()
    lines = [{"type_id": VELDSPAR_II, "quantity": 1000}]
    books = {TRITANIUM: [(10.0, 400)]}      # só 400 dos 500 minerais
    result = belt.compute_belt(lines, catalog, books, default_params())
    line = result["lines"][0]
    mineral = line["refine"]["minerals"][0]
    assert mineral["units"] == 500
    assert mineral["sold"] == 400
    assert mineral["shortfall"] == 100
    assert mineral["gross"] == pytest.approx(4000.0)
    assert mineral["net"] == pytest.approx(4000.0)
    assert line["refine"]["complete"] is False
    assert line["route"] == "refine"
    assert line["value"] == pytest.approx(4000.0)
    assert result["totals"]["incomplete"] == [VELDSPAR_II]
    assert result["totals"]["missing_price"] == []


def test_compute_belt_cinza_quando_rota_escolhida_e_incompleta():
    catalog = make_catalog()
    lines = [{"type_id": VELDSPAR, "quantity": 1000}]
    books = {TRITANIUM: [(10.0, 500)], COMP_VELDSPAR: [(10.0, 400)]}
    result = belt.compute_belt(lines, catalog, books, default_params())
    line = result["lines"][0]
    # Refino 5000 completo; comprimido 4000 (400 de 1000) — decide refino.
    assert line["compressed"]["complete"] is False
    assert line["compressed"]["shortfall"] == 600
    assert line["route"] == "refine"
    # A rota escolhida (refino) está completa; o shortfall do comprimido não
    # contamina ``incomplete``, que só olha a rota decidida.
    assert result["totals"]["incomplete"] == []


def test_compute_belt_reaagrega_linhas_duplicadas():
    catalog = make_catalog()
    lines = [
        {"type_id": VELDSPAR, "quantity": 600},
        {"type_id": VELDSPAR, "quantity": 400},
    ]
    books = {TRITANIUM: [(10.0, 1000)]}
    result = belt.compute_belt(lines, catalog, books, default_params())
    assert len(result["lines"]) == 1
    line = result["lines"][0]
    assert line["units"] == 1000
    assert line["refine"]["minerals"][0]["units"] == 500
    assert line["value"] == pytest.approx(5000.0)


def test_compute_belt_type_id_ausente_do_catalogo_levanta_value_error():
    catalog = make_catalog()
    with pytest.raises(ValueError):
        belt.compute_belt([{"type_id": 999999, "quantity": 10}], catalog, {})


def test_compute_belt_empate_prefere_completa_e_depois_refine():
    catalog = make_catalog()
    lines = [{"type_id": VELDSPAR, "quantity": 100}]

    # out_qty = floor(100 * 100 * 0.5 / 100) = 50. Empate em 400:
    # refino incompleto (40 vendidos) perde do comprimido completo.
    books_complete_compress = {
        TRITANIUM: [(10.0, 40)],      # 400, shortfall 10
        COMP_VELDSPAR: [(4.0, 100)],  # 400, completo
    }
    result = belt.compute_belt(lines, catalog, books_complete_compress, default_params())
    assert result["lines"][0]["refine"]["isk"] == pytest.approx(400.0)
    assert result["lines"][0]["compressed"]["isk"] == pytest.approx(400.0)
    assert result["lines"][0]["route"] == "compress"
    assert result["totals"]["incomplete"] == []

    # Empate com as duas completas: prefere "refine".
    books_tie = {
        TRITANIUM: [(10.0, 50)],      # 500, completo
        COMP_VELDSPAR: [(5.0, 100)],  # 500, completo
    }
    result = belt.compute_belt(lines, catalog, books_tie, default_params())
    assert result["lines"][0]["route"] == "refine"


def test_compute_belt_chaves_exatas_das_estruturas():
    catalog = make_catalog()
    lines = [{"type_id": VELDSPAR, "quantity": 1000}]
    books = {TRITANIUM: [(10.0, 1000)], COMP_VELDSPAR: [(4.0, 1000)]}
    result = belt.compute_belt(lines, catalog, books, default_params())

    line = result["lines"][0]
    assert set(line) == {
        "type_id", "name", "units", "raw_m3", "compressed_m3", "yield_frac",
        "refine", "compressed", "route", "value", "isk_per_m3", "rank",
        "value_share",
    }
    assert set(line["refine"]) == {"isk", "isk_per_m3", "complete", "minerals"}
    assert set(line["refine"]["minerals"][0]) == {
        "type_id", "name", "units", "sold", "avg_price", "gross", "net",
        "shortfall",
    }
    assert set(line["compressed"]) == {
        "available", "reason", "type_id", "isk", "isk_per_m3", "complete",
        "sold", "shortfall", "avg_price",
    }
    assert set(result["totals"]) == {
        "units", "raw_m3", "compressed_m3", "value", "value_refine",
        "value_compress", "minerals", "best_ore", "missing_price", "incomplete",
    }
    assert set(result["params"]) == {
        "base_yield", "reprocessing", "efficiency", "ore_skill", "implant",
        "refine_tax", "sales_tax", "yield_frac",
    }


def test_compute_belt_mineral_sem_nome_no_catalogo_usa_type_id():
    catalog = make_catalog()
    catalog["names"].pop(TRITANIUM)
    lines = [{"type_id": VELDSPAR, "quantity": 1000}]
    books = {TRITANIUM: [(10.0, 1000)]}
    result = belt.compute_belt(lines, catalog, books, default_params())
    assert result["lines"][0]["refine"]["minerals"][0]["name"] == str(TRITANIUM)
