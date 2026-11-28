"""Station Trader: a conta tem de usar o livro que o personagem alcança.

Cada teste fixa um defeito medido no scanner antigo (v15.0):

1. o filtro "Limit Buy to P.Low %" (-10) trocava o custo real por `p_low*0,9`;
   com um trade de 0,01 ISK no período o custo virava 0,009 e o ROI saía em
   bilhões por cento (medido: 231 de 904 linhas acima de 1.000%);
2. ordem de citadel e de outra estação do sistema entrava como preço da praça;
3. nenhuma guarda de isca: bid de 0,01 ISK virava "custo";
4. `bvs_ratio` contava ordens, não volume, e `buy/sell_units_day` recebiam o
   mesmo número;
5. o ciclo de taxa não aparecia em lugar nenhum da conta.
"""
from datetime import date, timedelta

import pytest

from conftest import STATION, et, order

OUTRA_ESTACAO = 60003761          # outra estação NPC de Jita (não a 4-4)
ESTRUTURA = 1023000000001         # citadel: não dá para atracar sem ACL


def hist(avg: float, volume: float, days: int = 30,
         low: float | None = None, high: float | None = None) -> list:
    """Histórico diário constante, do mais antigo para o mais novo."""
    hoje = date.today()
    lo = avg * 0.95 if low is None else low
    hi = avg * 1.10 if high is None else high
    return [{"date": (hoje - timedelta(days=d)).isoformat(),
             "average": avg, "highest": hi, "lowest": lo, "volume": volume}
            for d in range(days, 0, -1)]


def serie(*blocos) -> list:
    """Histórico a partir de (dias_atras, média, volume) — mais novo no fim."""
    out = []
    for idade, avg, vol in sorted(blocos, key=lambda x: -x[0]):
        d = date.today() - timedelta(days=idade)
        out.append({"date": d.isoformat(), "average": avg,
                    "highest": avg * 1.05, "lowest": avg * 0.95, "volume": vol})
    return out


@pytest.fixture
def historico(monkeypatch):
    """Substitui a query de histórico: dict type_id -> lista de dias."""
    dados: dict = {}
    monkeypatch.setattr(et, "_db_bulk_load_region", lambda region_id: dados)
    return dados


def _scan(orders, stats=None, **kw):
    base = dict(region_id=10000002, item_cache={}, broker_rel=0, accounting=0,
                station_id=STATION, avg_price_period=14,
                min_item_profit=0.0, min_order_margin=0.0, min_daily_tradable=0.0,
                min_period_roi=-1000.0, min_cycle_roi=0.0,
                min_bvs=0.0, max_bvs=9999.0)
    base.update(kw)
    return et.station_trader_scan(orders, stats=stats, **base)


# ── 1. custo é o bid real; o P.Low é filtro, não preço ───────────────────────

def test_custo_e_o_bid_real(historico):
    """Bid 1.000, ask 1.200, ciclo 10,5% => lucro 44/un (ROI 4,27%).

    O mínimo do período (10 ISK) é um trade de isca: se ele entrasse na conta
    como custo, o ROI sairia absurdo. Antes o custo era min(bid, p_low*0,9)=9.
    """
    historico[34] = hist(avg=1100, volume=1000, low=10.0)
    ordens = [order(34, 1000.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]

    r = _scan(ordens)
    assert len(r) == 1
    assert r[0]["now_buy_price"] == pytest.approx(1000.0)
    assert r[0]["now_profit"] == pytest.approx(44.0)      # 1200*0,895 - 1000*1,03
    assert r[0]["now_roi"] == pytest.approx(4.27, abs=0.01)


def test_p_low_isca_nao_infla_o_roi(historico):
    """O caso real: bid de 1,15 M com p_low de 0,03 ISK no período."""
    historico[35] = hist(avg=1150000, volume=50, low=0.03)
    ordens = [order(35, 1150000.0, 10, buy=True),
              order(35, 1500000.0, 40, buy=False)]

    r = _scan(ordens, min_daily_tradable=0.0)
    assert r and r[0]["now_roi"] < 100          # antes: 9,36 × 10^9 %


def test_limit_buy_plow_descarta_e_nao_reduz_o_custo(historico):
    """Com o filtro ligado (-10%) o item sai da lista — não vira custo menor."""
    historico[34] = hist(avg=1100, volume=1000, low=10.0)
    ordens = [order(34, 1000.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]

    stats = {}
    r = _scan(ordens, stats=stats, limit_buy_plow=-10.0)
    assert r == []
    assert stats.get("p_limites") == 1


def test_limit_aceita_item_no_piso(historico):
    """Bid abaixo do piso do período passa no mesmo filtro."""
    historico[34] = hist(avg=1100, volume=1000, low=1000.0)
    ordens = [order(34, 900.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]

    r = _scan(ordens, limit_buy_plow=-10.0)     # 900 <= 1000*0,9
    assert len(r) == 1
    assert r[0]["now_buy_price"] == pytest.approx(900.0)


# ── 2. praça: só a estação pedida, nunca estrutura ───────────────────────────

def test_ordem_de_estrutura_e_descartada(historico):
    historico[34] = hist(avg=1000, volume=1000)
    ordens = [order(34, 100.0, 5000, buy=True, location_id=ESTRUTURA),
              order(34, 5000.0, 5000, buy=False, location_id=ESTRUTURA)]

    stats = {}
    assert _scan(ordens, stats=stats) == []
    assert stats["estruturas"] == 2


def test_melhor_bid_de_outra_estacao_nao_entra(historico):
    """O spread tem de existir na MESMA estação — o de fora é filtrado."""
    historico[34] = hist(avg=1000, volume=1000)
    ordens = [order(34, 950.0, 100, buy=True, location_id=OUTRA_ESTACAO),
              order(34, 900.0, 100, buy=True),
              order(34, 1200.0, 500, buy=False)]

    stats = {}
    r = _scan(ordens, stats=stats)
    assert len(r) == 1
    assert r[0]["now_buy_price"] == pytest.approx(900.0)   # não 950
    assert stats["fora_estacao"] == 1


def test_regiao_inteira_ainda_descarta_estrutura(historico):
    """station_id=None mantém o livro da região, mas estrutura sai igual."""
    historico[34] = hist(avg=1000, volume=1000)
    ordens = [order(34, 900.0, 100, buy=True),
              order(34, 1200.0, 500, buy=False),
              order(34, 10.0, 9999, buy=True, location_id=ESTRUTURA)]

    r = _scan(ordens, station_id=None)
    assert r[0]["now_buy_price"] == pytest.approx(900.0)


# ── 3. guarda de isca nos dois lados ────────────────────────────────────────

def test_bid_de_isca_e_descartado(historico):
    historico[34] = hist(avg=1000, volume=1000)
    ordens = [order(34, 1.0, 10000, buy=True), order(34, 1200.0, 500, buy=False)]

    stats = {}
    assert _scan(ordens, stats=stats) == []
    assert stats["isca"] == 1
    # sem a guarda o item passa — a guarda é o que o derruba
    assert len(_scan(ordens, max_price_dev=0.0)) == 1


def test_ask_muito_acima_da_media_e_isca(historico):
    historico[34] = hist(avg=1000, volume=1000)
    ordens = [order(34, 900.0, 100, buy=True), order(34, 100000.0, 5, buy=False)]

    stats = {}
    assert _scan(ordens, stats=stats) == []
    assert stats["isca"] == 1


# ── 4. bvs por volume e profundidade ────────────────────────────────────────

def test_bvs_por_volume_nao_por_contagem(historico):
    historico[34] = hist(avg=1000, volume=1000)
    ordens = [order(34, 1000.0, 100, buy=True),
              order(34, 990.0, 50, buy=True),
              order(34, 1200.0, 1000, buy=False)]

    r = _scan(ordens)
    assert r[0]["bvs_ratio"] == pytest.approx(0.15)     # 150 un / 1.000 un


def test_compra_limitada_pela_profundidade_do_livro(historico):
    """Antes: min(oferta, giro×dias). Agora também a profundidade ±3%."""
    historico[34] = hist(avg=1000, volume=10000)
    ordens = [order(34, 1000.0, 10, buy=True),
              order(34, 990.0, 20, buy=True),
              order(34, 1200.0, 100, buy=False)]

    r = _scan(ordens, days_of_trade=3.0)
    assert r[0]["bid_depth"] == 30
    assert r[0]["ask_depth"] == 100
    assert r[0]["purchase_units"] == 30


# ── 5. ciclo e taxas ────────────────────────────────────────────────────────

def test_ciclo_padrao_vem_das_skills(historico):
    historico[34] = hist(avg=1100, volume=1000)
    ordens = [order(34, 1000.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]

    r = _scan(ordens)
    assert r[0]["ciclo_pct"] == pytest.approx(13.5, abs=0.01)   # 2*3% + 7,5%


def test_tax_medida_substitui_a_da_skill(historico):
    """Accounting V medido no journal: 3,375% — o ESI não sabe se é Alpha."""
    historico[34] = hist(avg=1100, volume=1000)
    ordens = [order(34, 1000.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]

    r = _scan(ordens, tax_rate=3.375)
    assert r[0]["ciclo_pct"] == pytest.approx(9.375, abs=0.01)
    assert r[0]["now_profit"] == pytest.approx(93.5)     # 1200*0,93625 - 1030
    assert r[0]["now_roi"] == pytest.approx(9.08, abs=0.01)


def test_piso_de_ciclo_filtra(historico):
    historico[34] = hist(avg=1100, volume=1000)
    ordens = [order(34, 1000.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]

    assert len(_scan(ordens, min_cycle_roi=2.0)) == 1        # ROI 4,27% > 2%
    stats = {}
    assert _scan(ordens, stats=stats, min_cycle_roi=5.0) == []
    assert stats.get("roi_ciclo") == 1


# ── 6. linhas que não existem ───────────────────────────────────────────────

def test_bid_zerado_nao_entra(historico):
    historico[34] = hist(avg=1000, volume=1000)
    ordens = [order(34, 0.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]
    assert _scan(ordens, max_price_dev=0.0) == []


def test_item_sem_historico_nao_vira_linha(historico):
    ordens = [order(34, 1000.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]
    stats = {}
    assert _scan(ordens, stats=stats) == []
    assert stats["sem_hist"] == 1


def test_stats_resume_a_triagem(historico):
    historico[34] = hist(avg=1100, volume=1000, low=10.0)
    historico[37] = hist(avg=1100, volume=1000)
    ordens = [
        order(34, 1000.0, 100, buy=True),                    # aprovado
        order(34, 1200.0, 500, buy=False),
        order(35, 100.0, 10, buy=True, location_id=ESTRUTURA),   # estrutura
        order(36, 100.0, 10, buy=True, location_id=OUTRA_ESTACAO),  # fora da praça
        order(37, 1.0, 10000, buy=True),                     # isca
        order(37, 1200.0, 500, buy=False),
    ]
    stats = {}
    r = _scan(ordens, stats=stats)
    assert len(r) == 1
    assert stats["ordens"] == 6
    assert stats["estruturas"] == 1
    assert stats["fora_estacao"] == 1
    assert stats["isca"] == 1
    assert stats["resultado"] == 1


# ── 7. janela de preço em dias corridos ─────────────────────────────────────

def test_giro_por_dia_corrido(historico):
    """7 dias com negócio numa janela de 14 => giro = 7.000/14, não /7."""
    historico[34] = hist(avg=1000, volume=1000, days=7)
    ordens = [order(34, 1000.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]

    r = _scan(ordens)
    assert r[0]["daily_tradable"] == pytest.approx(500.0)   # antes: 1.000


def test_historico_velho_sai_da_janela(historico):
    """Item cujo último negócio foi há 40 dias não tem preço no período."""
    historico[34] = serie((45, 1000, 1000), (40, 1000, 1000))
    historico[35] = hist(avg=1100, volume=1000)
    ordens = [order(34, 1000.0, 100, buy=True), order(34, 1200.0, 500, buy=False),
              order(35, 1000.0, 100, buy=True), order(35, 1200.0, 500, buy=False)]

    stats = {}
    r = _scan(ordens, stats=stats)
    assert [x["type_id"] for x in r] == [35]
    assert stats["sem_hist"] == 1


def test_banco_atrasado_cai_para_registros(historico):
    """Se TODO o histórico está fora da janela, usa registros e avisa em stats."""
    historico[34] = serie((60, 1000, 1000), (55, 1000, 1000), (50, 1000, 1000))
    ordens = [order(34, 900.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]

    stats = {}
    r = _scan(ordens, stats=stats)
    assert len(r) == 1
    assert stats["janela"] == "registros"


# ── 8. estabilidade med7/med30 ──────────────────────────────────────────────

def test_estabilidade_descarta_queda_em_curso(historico):
    """Últimos 7 dias pela metade da média de 30: med7/med30 = 0,5."""
    historico[34] = serie(*[(d, 500, 1000) for d in range(1, 8)],
                          *[(d, 1000, 1000) for d in range(8, 31)])
    ordens = [order(34, 600.0, 100, buy=True), order(34, 800.0, 500, buy=False)]

    stats = {}
    assert _scan(ordens, stats=stats, stab_min=0.85, stab_max=1.20) == []
    assert stats.get("estabilidade") == 1
    # sem o filtro o item passa (o bid está acima da guarda de isca)
    assert len(_scan(ordens)) == 1


def test_estabilidade_aceita_serie_estavel(historico):
    historico[34] = hist(avg=1100, volume=1000)
    ordens = [order(34, 1000.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]

    r = _scan(ordens, stab_min=0.85, stab_max=1.20)
    assert len(r) == 1
    assert r[0]["stab"] == pytest.approx(1.0)


def test_estabilidade_descarta_pico_recente(historico):
    """med7 três vezes a med30 é pico, não oportunidade."""
    historico[34] = serie(*[(d, 3000, 1000) for d in range(1, 8)],
                          *[(d, 1000, 1000) for d in range(8, 31)])
    ordens = [order(34, 2500.0, 100, buy=True), order(34, 2900.0, 500, buy=False)]
    stats = {}
    assert _scan(ordens, stats=stats, stab_min=0.85, stab_max=1.20) == []
    assert stats.get("estabilidade") == 1


# ── 9. ordem de NPC (duration == 365) ───────────────────────────────────────

def test_ordem_npc_filtrada(historico):
    historico[34] = hist(avg=1100, volume=1000)
    venda = order(34, 1200.0, 500, buy=False)
    venda["duration"] = "365"
    ordens = [order(34, 1000.0, 100, buy=True), venda]

    stats = {}
    assert _scan(ordens, stats=stats, exclude_npc=True) == []
    assert stats.get("npc") == 1


def test_ordem_npc_marcada_quando_nao_filtrada(historico):
    historico[34] = hist(avg=1100, volume=1000)
    venda = order(34, 1200.0, 500, buy=False)
    venda["duration"] = "365"
    ordens = [order(34, 1000.0, 100, buy=True), venda]

    r = _scan(ordens)
    assert r[0]["npc_top"] is True
    assert r[0]["risk_flag"].startswith("⚠ ordem NPC")


def test_ordem_de_jogador_nao_e_npc(historico):
    historico[34] = hist(avg=1100, volume=1000)
    venda = order(34, 1200.0, 500, buy=False)
    venda["duration"] = "90"
    ordens = [order(34, 1000.0, 100, buy=True), venda]

    r = _scan(ordens, exclude_npc=True)
    assert r[0]["npc_top"] is False


# ── 10. lucro por dia ───────────────────────────────────────────────────────

def test_lucro_dia_usa_captura_do_giro(historico):
    """Giro 10.000/dia, captura 10% => 1.000 un/dia × 44 = 44.000."""
    historico[34] = hist(avg=1100, volume=10000)
    ordens = [order(34, 1000.0, 5000, buy=True), order(34, 1200.0, 5000, buy=False)]

    r = _scan(ordens, capture=0.10)
    assert r[0]["unid_dia"] == 1000
    assert r[0]["lucro_dia"] == pytest.approx(44000.0)


def test_lucro_dia_limitado_pela_compra(historico):
    """Captura alta não inventa unidades: o teto é purchase_units."""
    historico[34] = hist(avg=1100, volume=10000)
    ordens = [order(34, 1000.0, 40, buy=True), order(34, 1200.0, 60, buy=False)]

    r = _scan(ordens, capture=1.0)
    assert r[0]["purchase_units"] == 40
    assert r[0]["unid_dia"] == 40
    assert r[0]["lucro_dia"] == pytest.approx(40 * 44.0)


def test_amostra_curta_nao_e_instabilidade(historico):
    """Duas linhas de histórico não provam estabilidade — contador separado."""
    historico[34] = serie((2, 1000, 1000), (1, 1000, 1000))
    ordens = [order(34, 900.0, 100, buy=True), order(34, 1200.0, 500, buy=False)]

    stats = {}
    assert _scan(ordens, stats=stats, stab_min=0.85, stab_max=1.20) == []
    assert stats.get("sem_amostra") == 1
    assert not stats.get("estabilidade")
