import math
from datetime import date
from statistics import NormalDist

from cb_valuation.engine import CBInput, price_tree


def test_matches_black_scholes():
    c = CBInput(name="t", valuation_date=date(2026, 1, 1), issue_date=date(2026, 1, 1),
                maturity_date=date(2029, 1, 1), face=10000, issue_price_pct=1, coupon_rate=0,
                coupon_freq=0, guaranteed_yield=0, redemption_pct=1.0, compounding=4,
                stock_price=9000, volatility=0.4, dividend_yield=0, rf=0.03, risky_rate=0.03,
                initial_cp=10000, current_cp=10000, conv_start=date(2026, 1, 2),
                conv_end=date(2029, 1, 1), refix_floor_pct=0.7, refix_months=0,
                refix_start=None, steps_per_year=365, rate_mode="연속복리")
    T, r, v, S, K = 1096 / 365, 0.03, 0.4, 9000, 10000
    n = NormalDist()
    d1 = (math.log(S / K) + (r + v * v / 2) * T) / (v * math.sqrt(T))
    bs = S * n.cdf(d1) - K * math.exp(-r * T) * n.cdf(d1 - v * math.sqrt(T))
    assert abs(price_tree(c)["V"] - (K * math.exp(-r * T) + bs)) < 2


def test_tree_root_matches_valuation():
    from cb_valuation.engine import build_trees, valuate
    from cb_valuation.xlio import _opt_samples
    from cb_valuation.engine import OptionDate
    c = CBInput(name="t", valuation_date=date(2026, 12, 31), issue_date=date(2025, 3, 20),
                maturity_date=date(2028, 3, 20), face=3e9, issue_price_pct=1, coupon_rate=0,
                coupon_freq=0, guaranteed_yield=0.03, redemption_pct=None, compounding=4,
                stock_price=8500, volatility=0.45, dividend_yield=0, rf=0.028, risky_rate=0.085,
                initial_cp=10000, current_cp=10000, conv_start=date(2026, 3, 20),
                conv_end=date(2028, 2, 20), refix_floor_pct=0.7, refix_months=3,
                refix_start=None, steps_per_year=120, call_ratio=0.3,
                puts=[OptionDate(d, None, y) for k, d, _, y in _opt_samples() if k.startswith("조기")],
                calls=[OptionDate(d, None, y) for k, d, _, y in _opt_samples() if k.startswith("매도")])
    root = build_trees(c)["nodes"][0]
    assert abs(root["V"][0] - valuate(c)["res"]["복합금융상품가치"]) < 1
