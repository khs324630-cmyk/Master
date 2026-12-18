"""외부 평가 프로그램 계산 규칙(주간 노드, 30/360, 별도 매도청구권, 확정 전환가격 일정)과 질의서."""
from dataclasses import replace
from datetime import date

from openpyxl import load_workbook

from cb_valuation.curve import Curve
from cb_valuation.engine import CBInput, OptionDate, price_tree, tree_param, valuate, yf360


def _cb(**kw):
    base = dict(name="t", valuation_date=date(2026, 6, 26), issue_date=date(2025, 2, 3),
                maturity_date=date(2028, 2, 3), face=10000, issue_price_pct=1, coupon_rate=0,
                coupon_freq=0, guaranteed_yield=0.02, redemption_pct=1.061208, compounding=1,
                stock_price=4760, volatility=0.73, dividend_yield=0, rf=0.03, risky_rate=0.08,
                initial_cp=6420, current_cp=4726, conv_start=date(2026, 2, 3),
                conv_end=date(2028, 1, 3), refix_floor_pct=0.7, refix_months=0,
                refix_start=None, steps_per_year=365, rate_mode="연속복리")
    base.update(kw)
    return CBInput(**base)


def test_yearfrac_30_360_matches_excel_basis0():
    assert abs(yf360(date(2026, 6, 26), date(2028, 2, 3)) - 1.6027777777777779) < 1e-12
    assert abs(yf360(date(2026, 1, 31), date(2026, 3, 31)) - 60 / 360) < 1e-12


def test_weekly_nodes_and_30_360_step():
    tp = tree_param(_cb(step_days=7, day_count="30/360"))
    assert tp.n == 587 // 7
    assert abs(tp.dt - 1.6027777777777779 / 83) < 1e-12


def test_linear_short_end_extrapolation():
    cv = Curve([0.25, 0.5], [0.05, 0.06])
    cv.extrap = "선형"
    assert abs(float(cv.zero(0.0)) - 0.04) < 1e-12
    cv.extrap = "수평"
    assert abs(float(cv.zero(0.0)) - 0.05) < 1e-12


def test_standalone_call_is_separate_and_scaled_by_ratio():
    calls = [OptionDate(date(2026, 7, 3) + (date(2026, 8, 3) - date(2026, 7, 3)) * k, 1.03) for k in range(6)]
    c = _cb(calls=calls, call_ratio=0.3, call_type="별도", step_days=7)
    res = valuate(c)["res"]
    no_call = price_tree(replace(c, calls=[]))["V"]
    assert abs(res["복합금융상품가치"] - no_call) < 1e-9          # 복합상품가치는 매도청구권 제외
    assert res["매도청구권가치"] == 0
    full = valuate(replace(c, call_ratio=1.0))["res"]["별도 매도청구권가치"]
    assert full > 0 and abs(res["별도 매도청구권가치"] - 0.3 * full) < 1e-9


def test_cp_schedule_lowers_value_when_cp_rises():
    c = _cb(step_days=7)
    up = replace(c, cp_schedule=[(date(2026, 11, 3), 5000.0)])
    assert price_tree(up)["V"] < price_tree(c)["V"]


def test_updown_refix_not_above_down_only():
    c = _cb(refix_months=7, refix_start=date(2025, 9, 3), step_days=7, current_cp=4726)
    down = price_tree(c)["V"]
    updown = price_tree(replace(c, refix_type="상하향"))["V"]
    assert updown <= down + 1e-9


def test_inquiry_sheet_written_only_when_report_differs(tmp_path):
    from cb_valuation.xlio import write_result
    c = _cb(step_days=7, tree_output=False)
    v = valuate(c)["res"]
    same = {k: v[k] for k in ("주채무가치", "상환가치(조기상환청구권)", "전환가치(전환권)", "매도청구권가치", "복합금융상품가치")}
    write_result(replace(c, report=same), tmp_path / "a.xlsx")
    assert "질의서" not in load_workbook(tmp_path / "a.xlsx").sheetnames
    off = dict(same, 복합금융상품가치=same["복합금융상품가치"] - 50, 주채무가치=same["주채무가치"] - 20)
    write_result(replace(c, report=off), tmp_path / "b.xlsx")
    wb = load_workbook(tmp_path / "b.xlsx")
    assert "질의서" in wb.sheetnames
    text = " ".join(str(x) for row in wb["질의서"].iter_rows(values_only=True) for x in row if x)
    assert "주계약" in text and "시나리오" in text
    assert wb["평가결과"]["A1"].font.name == "맑은 고딕"


def test_bdt_vanilla_equals_curve_bond_and_put_nonnegative():
    from cb_valuation.bdt import calibrate, value
    from cb_valuation.engine import straight_bond
    import math
    import numpy as np
    c = _cb(valuation_date=date(2026, 9, 30), issue_date=date(2024, 4, 12), maturity_date=date(2027, 10, 12),
            coupon_rate=0.01, coupon_freq=4, redemption_pct=1.172364, current_cp=5000, initial_cp=5000,
            conv_start=date(2025, 4, 13), conv_end=date(2027, 9, 12), use_curve=True, curve_type="무위험 현물이자율",
            bootstrap_method="수익률선형", risky_curve=[(0.25, 0.08), (0.5, 0.09), (1.0, 0.10), (2.0, 0.11)],
            curve_extrap="선형", day_count="30/360", step_days=7,
            rate_vol=[(0.25, 0.16), (0.5, 0.11), (0.75, 0.14), (1.0, 0.2)])
    bd = value(c)
    assert abs(bd["주계약(BDT)"] - straight_bond(c)[0]) < 1e-8      # 커브에 맞춘 트리라 일반사채는 같음
    ds, ts, dts, rates, sig = calibrate(c)
    assert len(rates[-1]) == len(ds) - 1 and np.all(np.diff(rates[-1]) > 0)
    put = replace(c, puts=[OptionDate(date(2027, 4, 12), 1.12)])
    assert value(put)["조기상환권(BDT)"] > 0
    assert math.isclose(valuate(replace(put, bond_model="BDT"))["res"]["상환가치(조기상환청구권)"],
                        value(put)["조기상환권(BDT)"])


def test_call_rule_conversion_value_calls_before_conversion_window():
    """콜 시작이 전환청구 시작보다 빠르면 보유가치 기준은 전환 직전까지 콜을 미루고,
    전환가치 기준은 첫 콜일에 행사하여 가치가 콜가격 현재가치에 가깝다."""
    kw = dict(valuation_date=date(2025, 9, 30), issue_date=date(2024, 10, 14), maturity_date=date(2029, 4, 14),
              stock_price=864, volatility=0.234, initial_cp=500, current_cp=500, refix_floor_pct=0,
              conv_start=date(2027, 4, 15), conv_end=date(2029, 1, 14), risky_rate=0.18, rf=0.0263,
              redemption_pct=None, guaranteed_yield=0.045, compounding=4, coupon_rate=0.03, coupon_freq=4,
              steps_per_year=52, calls=[OptionDate(date(2026, 4, 14), None, 0.08, date(2029, 1, 14))])
    hold = valuate(_cb(**kw))["res"]
    conv = valuate(_cb(call_rule="전환가치", **kw))["res"]
    nocall = valuate(_cb(**{**kw, "calls": []}))["res"]
    assert hold["복합금융상품가치"] < conv["복합금융상품가치"] < nocall["복합금융상품가치"]
    assert abs(conv["전환권가치(전환사채가치-주채무가치)"] - (conv["복합금융상품가치"] - conv["주채무가치"])) < 1e-9


def test_separate_call_issuer_approach_equals_with_without_outside_conversion():
    """PDF 발행자 접근법: 콜 기간이 전환청구기간 밖이면 간접법(콜 제외 - 콜 반영)과 같다."""
    kw = dict(valuation_date=date(2025, 9, 30), issue_date=date(2024, 10, 14), maturity_date=date(2029, 4, 14),
              stock_price=864, volatility=0.234, initial_cp=500, current_cp=500, refix_floor_pct=0,
              conv_start=date(2027, 4, 15), conv_end=date(2029, 1, 14), risky_rate=0.18, rf=0.0263,
              redemption_pct=None, guaranteed_yield=0.045, compounding=4, coupon_rate=0.03, coupon_freq=4,
              steps_per_year=52, calls=[OptionDate(date(2026, 4, 14), None, 0.08, date(2026, 10, 14))])
    c = _cb(**kw)
    ww = price_tree(c, calls=False)["V"] - price_tree(c)["V"]
    r = valuate(replace(c, call_type="별도", call_sep_method="발행자접근", call_deduct=True))["res"]
    assert abs(r["별도 매도청구권가치"] - ww) < 1e-6
    assert abs(r["복합금융상품가치"] - (price_tree(c, calls=False)["V"] - ww)) < 1e-6
    r3 = valuate(replace(c, call_type="별도", call_sep_method="제3자접근", call_deduct=False))["res"]
    assert abs(r3["복합금융상품가치"] - price_tree(c, calls=False)["V"]) < 1e-6 and r3["별도 매도청구권가치"] > 0
