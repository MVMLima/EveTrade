"""WAC: custo médio ponderado, markup por faixa e margem líquida."""
import pytest

from evetrade.core.wac import (
    DEFAULT_MARKUP_BANDS,
    WacLedger,
    markup_pct,
    merge_cost,
    net_margin_pct,
    target_price,
)


def tx(tid, type_id, qty, price, is_buy=True, date="2026-12-01T00:00:00Z"):
    return {
        "transaction_id": tid,
        "type_id": type_id,
        "quantity": qty,
        "unit_price": price,
        "is_buy": is_buy,
        "location_id": 60003760,
        "date": date,
    }


def test_merge_cost_media_ponderada():
    qty, cost = merge_cost(0, 0.0, 10, 100.0)
    assert (qty, cost) == (10, 1000.0)
    qty, cost = merge_cost(qty, cost, 10, 200.0)
    assert (qty, cost) == (20, 3000.0)
    assert cost / qty == pytest.approx(150.0)


def test_merge_cost_lote_assimetrico():
    # 3 unidades a 1000 + 1 unidade a 4000 => 7000/4 = 1750
    qty, cost = merge_cost(3, 3000.0, 1, 4000.0)
    assert qty == 4
    assert cost / qty == pytest.approx(1750.0)


@pytest.mark.parametrize(
    "cost,esperado",
    [
        (1_000.0, 45.0),
        (9_999_999.0, 45.0),
        (10_000_000.0, 32.0),  # piso é inclusivo
        (59_999_999.0, 32.0),
        (60_000_000.0, 26.0),
        (500_000_000.0, 26.0),
    ],
)
def test_markup_por_faixa(cost, esperado):
    assert markup_pct(cost) == esperado


def test_target_price_aplica_markup_da_faixa():
    assert target_price(1_000_000.0) == pytest.approx(1_450_000.0)
    assert target_price(20_000_000.0) == pytest.approx(26_400_000.0)
    assert target_price(100_000_000.0) == pytest.approx(126_000_000.0)


def test_net_margin_desconta_broker_e_tax():
    # skills 0: broker 3%, sales tax 7,5% sobre a venda
    # custo = 1.000.000 + 1.450.000*0.03 + 1.450.000*0.075 = 1.152.250
    margem = net_margin_pct(1_450_000.0, 1_000_000.0, broker_rel=0, accounting=0)
    assert margem == pytest.approx((1_450_000 - 1_152_250) / 1_152_250 * 100, rel=1e-9)


def test_net_margin_com_skills_5():
    # broker 1,5% (3% - 0,3*5) ; sales tax 7,5%*(1-0,55) = 3,375%
    margem = net_margin_pct(1_450_000.0, 1_000_000.0, broker_rel=5, accounting=5)
    custo = 1_000_000 + 1_450_000 * 0.015 + 1_450_000 * 0.03375
    assert margem == pytest.approx((1_450_000 - custo) / custo * 100, rel=1e-9)


def test_ledger_ingere_so_compras_e_e_idempotente():
    led = WacLedger()
    txs = [tx(1, 34, 10, 100.0), tx(2, 34, 10, 200.0), tx(3, 34, 5, 999.0, is_buy=False)]
    assert led.ingest(txs) == 2
    assert led.ingest(txs) == 0  # nada novo
    pos = led.wac(34)
    assert pos["qty"] == 20
    assert pos["wac"] == pytest.approx(150.0)


def test_ledger_separa_tipos_e_ordena_por_capital():
    led = WacLedger()
    led.ingest([tx(1, 10, 100, 1_000.0), tx(2, 20, 1, 500_000.0)])
    pos = led.positions()
    assert [p["type_id"] for p in pos] == [20, 10]
    assert led.wac(10)["wac"] == pytest.approx(1_000.0)
    assert led.wac(999) is None


def test_report_margem_contra_mercado_e_alvo():
    led = WacLedger()
    led.ingest([tx(1, 34, 10, 1_000_000.0)])
    linha = led.report(best_sell={34: 1_600_000.0})[0]
    assert linha["markup_pct"] == 45.0
    assert linha["target_price"] == pytest.approx(1_450_000.0)
    assert linha["market_sell"] == 1_600_000.0
    # alvo 1,45 mi está 9,375% abaixo do mercado de 1,6 mi
    assert linha["target_vs_market"] == pytest.approx(-9.375)
    assert linha["net_margin"] == pytest.approx(
        net_margin_pct(1_600_000.0, 1_000_000.0, 0, 0)
    )


def test_positions_filtra_por_janela():
    from datetime import datetime, timedelta, timezone

    agora = datetime.now(timezone.utc)
    recente = agora.strftime("%Y-%m-%dT%H:%M:%SZ")
    antigo = (agora - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    led = WacLedger()
    led.ingest([tx(1, 34, 10, 100.0, date=antigo), tx(2, 34, 10, 300.0, date=recente)])
    assert led.wac(34)["wac"] == pytest.approx(200.0)  # histórico inteiro
    assert led.wac(34, since_days=7)["wac"] == pytest.approx(300.0)  # só o recente
    assert led.wac(34, since_days=7)["qty"] == 10


def test_report_sem_mercado_nao_quebra():
    led = WacLedger()
    led.ingest([tx(1, 34, 10, 1_000_000.0)])
    linha = led.report()[0]
    assert linha["market_sell"] is None
    assert linha["net_margin"] is None
    assert linha["target_vs_market"] is None


def test_markup_bands_customizadas():
    bands = ((0.0, 10.0),)
    assert markup_pct(5_000_000.0, bands) == 10.0
    assert target_price(1_000.0, bands) == pytest.approx(1_100.0)
    assert DEFAULT_MARKUP_BANDS[0] == (0.0, 45.0)
