"""외부 평가 프로그램 엑셀(계약서, Time Rates, 복합상품, 별도콜 시트 구성) 읽기.

평가 조건과 그 프로그램의 계산 규칙(주간 노드, 30/360 할인기간, 단기구간 선형 연장,
노드별 조기상환/매도청구 금액, 확정 전환가격 일정, 별도 매도청구권)을 입력으로 옮기고,
'종합' 시트의 주당가치를 1좌 기준으로 환산해 비교값으로 둔다.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from openpyxl import load_workbook

from .engine import CBInput, OptionDate

SHEETS = ("계약서", "Time Rates", "복합상품")


def is_ext_model(path) -> bool:
    try:
        wb = load_workbook(path, read_only=True)
    except Exception:
        return False
    ok = all(s in wb.sheetnames for s in SHEETS)
    wb.close()
    return ok


def _d(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str) and v[:4].isdigit():
        return datetime.strptime(v[:10], "%Y-%m-%d").date()
    return None


def _f(v, default=0.0):
    try:
        return float(str(v).replace("%", "").replace(",", ""))
    except (TypeError, ValueError):
        return default


def _kv(ws, col=1):
    out = {}
    for row in ws.iter_rows(values_only=True):
        if row and row[0] not in (None, ""):
            v = [x for x in row[col:] if x not in (None, "")]
            out[str(row[0]).strip()] = (tuple(v) if len(v) > 1 else v[0]) if v else None
    return out


def load(path, unit=10000.0) -> tuple[CBInput, dict]:
    """(평가 입력, 참고정보). 참고정보: 주당발행금액, 외부 주당가치, 노드 수 등."""
    wb = load_workbook(path, data_only=True)
    ct = _kv(wb["계약서"])
    base = _kv(wb["평가 대상 기본 정보"]) if "평가 대상 기본 정보" in wb.sheetnames else {}
    cs = wb["복합상품"]
    cx = {cs.cell(r, 2).value: cs.cell(r, 3).value for r in range(1, 60) if cs.cell(r, 2).value}

    val = _d(cx.get("평가기준일")) or _d(base.get("평가기준일"))
    first = lambda v: v[0] if isinstance(v, tuple) else v
    issue, mat = _d(ct["발행일"]), _d(first(ct["만기일"]))
    face_total = _f(ct["발행금액(총액)"])
    per = _f(cx.get("주당발행금액"))                 # 주당 권면(외부 프로그램 평가 단위)
    cp_now = _f(cx.get("행사가격"))
    vol = _f(cx.get("변동성"))
    S0 = _f(cx.get("주가"))

    # 노드별 금리, 조기상환/매도청구 금액(주당 권면 기준)
    tr = wb["Time Rates"]
    head = [c.value for c in next(tr.iter_rows(min_row=1, max_row=1))]
    ix = {h: i for i, h in enumerate(head) if h}
    rows = [r for r in tr.iter_rows(min_row=2, values_only=True) if r[0] is not None and isinstance(r[0], (int, float))]
    n = int(max(r[0] for r in rows))
    days = (mat - val).days
    step_date = lambda i: val + timedelta(days=round(i * days / n))
    puts, calls = [], []
    for r in rows:
        i = int(r[0])
        if r[ix["Redemption_Possible"]] == 1:
            puts.append(OptionDate(step_date(i), r[ix["Redemption_Amount(WithCoupon)"]] / per))
        if r[ix["Call_Possible"]] == 1:
            calls.append(OptionDate(step_date(i), r[ix["Call_Amount(WithCoupon)"]] / per))
    rf_pts = sorted({(int(i * days / n + 1e-9) / 365, r[ix["RiskFree_Spot"]]) for i, r in ((int(r[0]), r) for r in rows)})
    rf_pts = [p for p in rf_pts if p[0] > 0] or rf_pts

    # 위험할인 커브: 만기수익률(분기 이표) 붓스트래핑 입력
    rk = []
    if "risky bootstrapping" in wb.sheetnames:
        for r in wb["risky bootstrapping"].iter_rows(min_row=2, values_only=True):
            if r[1] is not None and r[2] is not None:
                rk.append((float(r[1]), float(r[2]) / 100))

    # 전환비율(주당 권면 / 전환가격) 노드 일정 → 확정 전환가격 일정
    sched, prev = [], None
    for i in range(n + 1):
        v = cs.cell(1266, 7 + i).value
        if isinstance(v, (int, float)) and v and v != prev:
            if prev is not None:
                sched.append((step_date(i), per / v))
            prev = v

    cv_start, cv_end = _d(ct.get("전환권 행사기간 시작일")), _d(ct.get("전환권 행사기간 종료일"))
    red = _f(ct.get("만기 시 원금 상환 비율"), 100) / 100
    call_kind = str(ct.get("발행회사의 매도청구권 종류") or "")
    ratio = 0.0
    if "별도콜" in wb.sheetnames:   # 별도콜 시트 C27: 제3자콜 행사비율
        bc = wb["별도콜"]
        ratio = _f(next((bc.cell(r, 3).value for r in range(1, 60) if bc.cell(r, 2).value == "제3자콜 행사비율"), 0))
    c = CBInput(
        name=str(base.get("신용등급") and f"외부평가 재계산({path})" or path),
        valuation_date=val, issue_date=issue, maturity_date=mat,
        face=face_total, issue_price_pct=1.0, coupon_rate=_f(ct.get("표면이자율")) / 100,
        coupon_freq=12 // int(_f(ct.get("표면이자율 지급주기(개월)"))) if _f(ct.get("표면이자율 지급주기(개월)")) else 0,
        guaranteed_yield=_f(ct.get("만기보장수익률(만기이자율)")) / 100, redemption_pct=red, compounding=1,
        stock_price=S0, volatility=vol, dividend_yield=_f(cx.get("배당률")),
        rf=rf_pts[-1][1], risky_rate=rk[-1][1] if rk else 0.0,
        initial_cp=_f(ct.get("전환가액")) or cp_now, current_cp=cp_now,
        conv_start=cv_start or issue, conv_end=cv_end or mat,
        refix_floor_pct=0.0, refix_months=0, refix_start=None, steps_per_year=52,
        rate_mode="연속복리", use_curve=True,
        rf_curve=rf_pts, risky_curve=rk,
        step_days=7, day_count="30/360", curve_extrap="선형",
        puts=puts, calls=calls, call_ratio=ratio or 1.0,
        call_type="별도" if calls else "내재", cp_schedule=sched, unit=unit,
    )
    # 위험할인 커브는 만기수익률 붓스트래핑(수익률선형, 분기 이표), 무위험은 현물이자율 그대로
    c.curve_type, c.bootstrap_method, c.risky_cpn_months = "무위험 현물이자율", "수익률선형", 3
    info = {"주당발행금액": per, "노드 수": n, "매도청구권 종류": call_kind, "행사비율": ratio}
    if "종합" in wb.sheetnames:
        sm = {r[1]: r[2] for r in wb["종합"].iter_rows(values_only=True) if len(r) > 2 and isinstance(r[1], str)}
        k = unit / per
        rep = {"주채무가치": sm.get("주계약"), "상환가치(조기상환청구권)": sm.get("조기상환권"),
               "전환가치(전환권)": sm.get("전환권"), "매도청구권가치": 0.0,
               "복합금융상품가치": sm.get("합계(별도콜 제외)"), "별도 매도청구권가치": sm.get("별도콜옵션")}
        c.report = {a: (b or 0.0) * k for a, b in rep.items() if b is not None}
        info["외부 주당가치"] = sm
    return c, info


def to_template(c: CBInput, path, log=None):
    """평가 입력 파일로 저장(입력 시트에서 확인, 수정 후 run 가능)."""
    from .xlio import FIELDS, make_template
    yn = {True: "Y", False: "N"}
    vals = {}
    for f in FIELDS:
        if f[1] is None:
            continue
        v = getattr(c, f[0], None)
        vals[f[0]] = yn[v] if isinstance(v, bool) else v
    vals["step_days"] = c.step_days or None
    opts = [("조기상환청구권", o.when, o.price_pct, o.yld, o.end) for o in c.puts]
    opts += [("매도청구권", o.when, o.price_pct, o.yld, o.end) for o in c.calls]
    opts += [("전환가격", d, v, None, None) for d, v in c.cp_schedule]
    rf, rk = dict(c.rf_curve), dict(c.risky_curve)
    curve = [(t, rf.get(t), rk.get(t)) for t in sorted(set(rf) | set(rk))]
    notes = {"name": "외부 평가 프로그램 엑셀에서 가져옴", "curve_type": "무위험은 노드별 현물이자율, 위험할인은 만기수익률(분기 이표) 붓스트래핑",
             "call_type": "외부 프로그램: 제3자 지정 매도청구권을 별도 옵션으로 평가", "step_days": "외부 프로그램 노드 간격(잔존일수/7 내림)",
             "day_count": "외부 프로그램: 할인기간 30/360, 금리 조회는 경과일/365"}
    make_template(path, vals, opts, c.report, notes, log, curve)
