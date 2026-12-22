"""Cálculos puros do EVE Trade Suite (ver evetrade/__init__.py)."""

from .belt import (
    BASE_YIELDS,
    compute_belt,
    parse_survey,
    reprocess_yield,
    walk_buy_book,
)
from .budget import RISK_DAYS, allocate_budget
from .fees import calc_fee_rates
from .history import calc_lucro_dia, history_stats
from .industry import calculate_industry_cost, isk_per_hour, production_time_seconds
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
from .sell_tool import (
    STATEMENT_SEP,
    UNDERCUT_BRACKETS,
    UNDERCUT_FLOOR,
    assets_at_station,
    format_price,
    format_statement,
    min_sell_at_station,
    proposed_price,
    sell_plan,
    undercut_step,
)
from .viability import mineral_opportunity, plan_lot

__all__ = [
    "BASE_YIELDS",
    "MAX_INT32",
    "MM_MAX_ASK_VS_AVG",
    "MM_MIN_BID_VS_AVG",
    "MM_MIN_BUY_RATIO",
    "RISK_DAYS",
    "STATEMENT_SEP",
    "UNDERCUT_BRACKETS",
    "UNDERCUT_FLOOR",
    "allocate_budget",
    "arbitrage_opportunities",
    "assets_at_station",
    "build_order_index",
    "calc_fee_rates",
    "calc_lucro_dia",
    "calculate_industry_cost",
    "compute_belt",
    "execution_depth",
    "filter_blacklist",
    "find_routes",
    "format_price",
    "format_statement",
    "history_stats",
    "isk_per_hour",
    "margin_candidates",
    "match_orders_granular",
    "min_sell_at_station",
    "mineral_opportunity",
    "order_min_volume",
    "parse_survey",
    "plan_lot",
    "production_time_seconds",
    "proposed_price",
    "reprocess_yield",
    "select_by_volume",
    "sell_plan",
    "undercut_step",
    "walk_buy_book",
]
