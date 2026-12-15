from datetime import date

from openpyxl import Workbook

from cb_valuation.engine import CBInput, OptionDate, build_trees
from cb_valuation.tree_check import consistency, load_external


def _cb():
    return CBInput(name="t", valuation_date=date(2026, 9, 30), issue_date=date(2024, 4, 12),
                   maturity_date=date(2027, 1, 12), face=10000, issue_price_pct=1, coupon_rate=0.01,
                   coupon_freq=4, guaranteed_yield=0.055, redemption_pct=1.15, compounding=4,
                   stock_price=5910, volatility=0.47, dividend_yield=0, rf=0.0378, risky_rate=0.12,
                   initial_cp=5000, current_cp=5000, conv_start=date(2025, 4, 13),
                   conv_end=date(2026, 12, 12), refix_floor_pct=0.7, refix_months=0, refix_start=None,
                   steps_per_year=365, equity_rate="단일 rf",
                   puts=[OptionDate(date(2026, 12, 28), 1.13, None)])


def _export(tr, path, offset=0.0):
    """재계산 트리를 KAP 형식(행=하락 횟수, 열=시점)으로 저장. offset은 일부 노드에 오류를 심는 용도."""
    wb = Workbook()
    wb.remove(wb.active)
    for name, key in (("전체가치", "V"), ("지분가치", "E"), ("부채가치", "B")):
        ws = wb.create_sheet(name)
        n = len(tr["nodes"]) - 1
        for i in range(n + 1):
            ws.cell(1, 2 + i, i)
            arr = tr["nodes"][i][key][::-1]
            for k in range(i + 1):
                v = float(arr[k])
                if offset and key in ("V", "B") and i == 10 and k == 0:
                    v -= offset
                ws.cell(2 + k, 2 + i, v)
    wb.save(path)


def test_consistency_passes_own_tree_and_flags_planted_error(tmp_path):
    c = _cb()
    tr = build_trees(c)
    p = tmp_path / "ok.xlsx"
    _export(tr, p)
    con = consistency(c, load_external(p), tol=0.01)
    assert all(r[2] == 0 and r[5] == 0 and r[6] == 0 for r in con["rows"])
    p2 = tmp_path / "bad.xlsx"
    _export(tr, p2, offset=300)
    con = consistency(c, load_external(p2), tol=0.01)
    flagged = {r[0] for r in con["rows"] if r[2]}
    assert 10 in flagged and 9 in flagged
