"""Cálculos puros do EVE Trade Suite (ver evetrade/__init__.py)."""

from .budget import RISK_DAYS, allocate_budget
from .fees import calc_fee_rates
from .history import calc_lucro_dia, history_stats
from .industry import calculate_industry_cost, isk_per_hour, production_time_seconds
from .item_class import (
    CLASSES,
    ESTOQUE,
    FILTRO_TODAS,
    LABELS,
    REVENDA,
    ItemClassStore,
    summary,
)
from .margin import (
    MM_MAX_ASK_VS_AVG,
    MM_MIN_BID_VS_AVG,
    MM_MIN_BUY_RATIO,
    margin_candidates,
    select_by_volume,
)
from .orders import build_order_index, filter_blacklist, order_min_volume
from .routes import (
    MAX_INT32,
    arbitrage_opportunities,
    execution_depth,
    find_routes,
    match_orders_granular,
)
from .viability import mineral_opportunity, plan_lot
from .wac import (
    DEFAULT_MARKUP_BANDS,
    WacLedger,
    markup_pct,
    merge_cost,
    net_margin_pct,
    target_price,
)

__all__ = [
    "CLASSES",
    "DEFAULT_MARKUP_BANDS",
    "ESTOQUE",
    "FILTRO_TODAS",
    "LABELS",
    "REVENDA",
    "ItemClassStore",
    "MAX_INT32",
    "MM_MAX_ASK_VS_AVG",
    "MM_MIN_BID_VS_AVG",
    "MM_MIN_BUY_RATIO",
    "RISK_DAYS",
    "WacLedger",
    "allocate_budget",
    "arbitrage_opportunities",
    "build_order_index",
    "calc_fee_rates",
    "calc_lucro_dia",
    "calculate_industry_cost",
    "execution_depth",
    "filter_blacklist",
    "find_routes",
    "history_stats",
    "isk_per_hour",
    "margin_candidates",
    "markup_pct",
    "match_orders_granular",
    "merge_cost",
    "mineral_opportunity",
    "net_margin_pct",
    "order_min_volume",
    "plan_lot",
    "production_time_seconds",
    "select_by_volume",
    "summary",
    "target_price",
]
