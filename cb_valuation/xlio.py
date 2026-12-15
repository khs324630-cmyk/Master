"""입력 템플릿 생성 / 입력 읽기 / 결과 엑셀 작성."""
from __future__ import annotations

from datetime import date, datetime

import numpy as np
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .engine import CBInput, OptionDate, refix_dates, sensitivity, valuate, option_price

FONT = "Noto Sans KR"
NUM = "#,##0;[Red](#,##0);-"
NUM2 = "#,##0.00;[Red](#,##0.00);-"
PCT = "0.00%;[Red](0.00%);-"
RAT = "0.000000"
DATE = "yyyy-mm-dd"
HEAD_FILL = PatternFill("solid", fgColor="002060")
SUM_FILL = PatternFill("solid", fgColor="FDE9D9")
SIDE = Side(style="thin", color="404040")
BORDER = Border(left=SIDE, right=SIDE, top=SIDE, bottom=SIDE)

# (키, 항목명, 형식, 예시값, 설명)
FIELDS = [
    ("기본", None),
    ("name", "평가대상", "t", "제3회 무기명식 이권부 무보증 사모 전환사채", ""),
    ("valuation_date", "평가기준일", "d", date(2026, 12, 31), ""),
    ("issue_date", "발행일", "d", date(2025, 3, 20), ""),
    ("maturity_date", "만기일", "d", date(2028, 3, 20), ""),
    ("face", "보유 액면총액", "n", 3_000_000_000, "원"),
    ("issue_price_pct", "발행가(액면 대비)", "p", 1.0, "참고용"),
    ("사채조건", None),
    ("coupon_rate", "표면이자율", "p", 0.0, ""),
    ("coupon_freq", "연 이자지급횟수", "i", 4, "0=무이표"),
    ("guaranteed_yield", "만기보장수익률", "p", 0.03, ""),
    ("redemption_pct", "만기상환율(액면 대비)", "r", None, "비우면 만기보장수익률로 계산"),
    ("compounding", "보장수익률 연 복리횟수", "i", 4, "분기복리=4"),
    ("기초자산 및 할인율", None),
    ("stock_price", "기초자산 주가", "n", 8_500, "원, 평가기준일 종가"),
    ("volatility", "변동성", "p", 0.45, "연율"),
    ("dividend_yield", "배당수익률", "p", 0.0, ""),
    ("rf", "무위험이자율(rf)", "p", 0.028, "커브 미사용 시 적용(잔존만기 국고채)"),
    ("risky_rate", "위험할인율(YTM)", "p", 0.085, "커브 미사용 시 적용(신용등급 회사채)"),
    ("rate_mode", "단일 수익률 복리방식", "t", "연속복리", "커브 미사용 또는 현물이자율 입력 시: 연복리 / 연속복리"),
    ("할인율 커브", None),
    ("use_curve", "금리커브 사용", "t", "Y", "Y=금리커브 시트 적용, N=단일 수익률"),
    ("curve_type", "커브 금리 형태", "t", "만기수익률", "만기수익률(붓스트래핑) / 현물이자율"),
    ("rf_cpn_months", "무위험 커브 이표주기(개월)", "i", 6, "국고채 6개월"),
    ("risky_cpn_months", "위험할인 커브 이표주기(개월)", "i", 3, "회사채 3개월"),
    ("전환 및 리픽싱", None),
    ("initial_cp", "최초 전환가격", "n", 10_000, "원"),
    ("current_cp", "현재 전환가격", "n", 10_000, "원, 평가기준일 현재"),
    ("conv_start", "전환청구 시작일", "d", date(2026, 3, 20), ""),
    ("conv_end", "전환청구 종료일", "d", date(2028, 2, 20), ""),
    ("refix_floor_pct", "리픽싱 하한(최초 전환가 대비)", "p", 0.70, ""),
    ("refix_months", "리픽싱 주기(개월)", "i", 3, "0=리픽싱 없음"),
    ("refix_start", "최초 리픽싱일", "d", date(2025, 6, 20), "비우면 발행일+주기"),
    ("이항트리", None),
    ("steps_per_year", "연간 노드 수", "i", 365, "일별=365, 월별=12"),
    ("use_report_tree", "보고서 u,d,p 사용", "t", "N", "Y/N"),
    ("u_report", "주가상승계수(u, 보고서)", "r", None, ""),
    ("d_report", "주가하락계수(d, 보고서)", "r", None, ""),
    ("p_report", "위험중립확률(p, 보고서)", "r", None, "비우면 u,d,rf로 계산"),
    ("tree_output", "트리 출력", "t", "Y", "Y/N"),
    ("tree_months", "트리 출력 간격(개월)", "i", 1, "0=모든 노드(200노드 이하일 때)"),
    ("매도청구권", None),
    ("call_ratio", "매도청구권 행사비율(액면 대비)", "p", 0.30, "옵션일정 시트에 일자 입력"),
]

REPORT_ITEMS = ["주채무가치", "상환가치(조기상환청구권)", "전환가치(전환권)",
                "매도청구권가치", "복합금융상품가치"]

def _font(size=8, bold=False, color="000000"):
    return Font(name=FONT, size=size, bold=bold, color=color)


def _head(ws, row, values, col=1):
    for i, v in enumerate(values):
        c = ws.cell(row, col + i, v)
        c.font = _font(9, True, "FFFFFF")
        c.fill = HEAD_FILL
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = BORDER


def _cell(ws, row, col, v, fmt=None, bold=False, fill=None, size=8, align=None):
    c = ws.cell(row, col, v)
    c.font = _font(size, bold)
    c.border = BORDER
    if fmt:
        c.number_format = fmt
    if fill:
        c.fill = fill
    if align:
        c.alignment = Alignment(horizontal=align, vertical="center")
    return c


def _title(ws, text, sub=None):
    ws["A1"] = text
    ws["A1"].font = _font(10, True)
    if sub:
        ws["A2"] = sub
        ws["A2"].font = _font(8)


def _finish(ws, widths, landscape=False):
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def _fmt(kind):
    return {"d": DATE, "n": NUM, "p": PCT, "i": "0", "r": RAT}.get(kind)


# ---------------------------------------------------------------- 템플릿
def _opt_samples():
    from dateutil.relativedelta import relativedelta
    rows = []
    for k in range(8):   # 발행 1년 후부터 3개월마다 조기상환청구
        rows.append(("조기상환청구권", date(2026, 3, 20) + relativedelta(months=3 * k), None, 0.03))
    for k in range(5):   # 발행 1년 후부터 2년까지 매도청구권
        rows.append(("매도청구권", date(2026, 3, 20) + relativedelta(months=3 * k), None, 0.04))
    return rows


SAMPLE_CURVE = [(0.25, 0.0255, 0.0720), (0.5, 0.0258, 0.0760), (0.75, 0.0260, 0.0790),
                (1.0, 0.0262, 0.0820), (1.5, 0.0266, 0.0850), (2.0, 0.0270, 0.0880),
                (2.5, 0.0273, 0.0900), (3.0, 0.0276, 0.0920), (5.0, 0.0290, 0.0960)]


def make_template(path, values=None, opts=None, report=None, notes=None, log=None, curve=None):
    """values/opts/report를 주면 해당 값으로 채운다(PDF 추출 결과 등). 없으면 예시값."""
    wb = Workbook()
    ws = wb.active
    ws.title = "입력"
    _title(ws, "전환사채 공정가치 평가 입력", "평가보고서상 가정을 입력. 주가, 변동성 등 기초자산 검토는 별도 조서 참조")
    _head(ws, 4, ["구분", "항목", "입력값", "비고"])
    r, grp = 5, ""
    for f in FIELDS:
        if f[1] is None:
            grp = f[0]
            continue
        key, label, kind, val, note = f
        if values is not None:
            val = values.get(key)
            note = (notes or {}).get(key, note)
        _cell(ws, r, 1, grp)
        _cell(ws, r, 2, label)
        _cell(ws, r, 3, val, _fmt(kind), align="right" if kind != "t" else "left")
        _cell(ws, r, 4, note)
        r += 1
    _finish(ws, [16, 30, 40, 40])

    ws = wb.create_sheet("옵션일정")
    _title(ws, "조기상환청구권 및 매도청구권 일정", "상환율을 입력하면 우선 적용, 비우면 수익률(보장수익률 복리방식)로 계산")
    _head(ws, 4, ["구분", "행사일", "상환율(액면 대비)", "수익률(YTP, YTC)"])
    for i, (k, d, pr, y) in enumerate(_opt_samples() if opts is None else opts):
        _cell(ws, 5 + i, 1, k)
        _cell(ws, 5 + i, 2, d, DATE, align="center")
        _cell(ws, 5 + i, 3, pr, RAT)
        _cell(ws, 5 + i, 4, y, PCT)
    _finish(ws, [18, 14, 18, 18])

    ws = wb.create_sheet("금리커브")
    _title(ws, "금리커브(평가기준일)", "만기수익률은 이표채 수익률로 보고 붓스트래핑, 현물이자율이면 그대로 적용")
    _head(ws, 4, ["만기(년)", "무위험(국고채)", "위험할인(회사채)"])
    rows = SAMPLE_CURVE if curve is None else curve
    for i, (t, a, b) in enumerate(rows):
        _cell(ws, 5 + i, 1, t, "0.00", align="center")
        _cell(ws, 5 + i, 2, a, PCT)
        _cell(ws, 5 + i, 3, b, PCT)
    _finish(ws, [12, 18, 18])

    ws = wb.create_sheet("보고서결과")
    _title(ws, "평가보고서 결과(비교용)", "보유 액면총액 기준 금액 입력")
    _head(ws, 4, ["항목", "보고서 금액"])
    for i, k in enumerate(REPORT_ITEMS):
        _cell(ws, 5 + i, 1, k)
        _cell(ws, 5 + i, 2, (report or {}).get(k), NUM)
    _finish(ws, [28, 20])
    if log:
        write_log(wb, log)
    wb.save(path)


def write_log(wb, log):
    """PDF 추출 근거 시트."""
    ws = wb.create_sheet("PDF추출내역")
    _title(ws, "평가보고서 PDF 추출 내역", "상태가 미인식, 확인필요인 항목은 보고서 원문을 확인하여 입력 시트를 수정")
    _head(ws, 4, ["항목", "추출값", "상태", "페이지", "보고서 원문", "다른 후보"])
    for i, e in enumerate(log):
        r = 5 + i
        v = e["value"]
        if isinstance(v, float) and abs(v) < 10:
            fmt = PCT if e.get("kind") == "p" else RAT
        elif isinstance(v, date):
            fmt = DATE
        else:
            fmt = NUM
        _cell(ws, r, 1, e["label"])
        _cell(ws, r, 2, v, fmt, align="right")
        _cell(ws, r, 3, e["status"], align="center")
        _cell(ws, r, 4, e.get("page"), "0", align="center")
        _cell(ws, r, 5, e.get("text"))
        _cell(ws, r, 6, e.get("alt"))
    _finish(ws, [28, 16, 10, 8, 60, 30], landscape=True)


# ---------------------------------------------------------------- 읽기
def _to_date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str) and v.strip():
        return datetime.strptime(v.strip()[:10], "%Y-%m-%d").date()
    return None


def read_input(path) -> CBInput:
    wb = load_workbook(path, data_only=True)
    ws = wb["입력"]
    by_label = {ws.cell(r, 2).value: ws.cell(r, 3).value for r in range(5, ws.max_row + 1)}
    kw = {}
    for f in FIELDS:
        if f[1] is None:
            continue
        key, label, kind = f[0], f[1], f[2]
        v = by_label.get(label)
        if kind == "d":
            v = _to_date(v)
        elif kind == "i":
            v = int(v or 0)
        elif kind in ("n", "p", "r"):
            v = float(v) if v not in (None, "") else None
        kw[key] = v
    kw["use_report_tree"] = str(kw.get("use_report_tree") or "N").upper().startswith("Y")
    kw["tree_output"] = str(kw.get("tree_output") or "Y").upper().startswith("Y")
    kw["dividend_yield"] = kw.get("dividend_yield") or 0.0
    kw["coupon_rate"] = kw.get("coupon_rate") or 0.0
    kw["call_ratio"] = 1.0 if kw.get("call_ratio") is None else kw["call_ratio"]
    kw["rate_mode"] = kw.get("rate_mode") or "연속복리"
    kw["use_curve"] = str(kw.get("use_curve") or "N").upper().startswith("Y")
    kw["curve_type"] = kw.get("curve_type") or "만기수익률"
    kw["rf_cpn_months"] = kw.get("rf_cpn_months") or 6
    kw["risky_cpn_months"] = kw.get("risky_cpn_months") or 3
    kw["rf_curve"], kw["risky_curve"] = [], []
    if "금리커브" in wb.sheetnames:
        ws = wb["금리커브"]
        for r in range(5, ws.max_row + 1):
            t, a, b = (ws.cell(r, k).value for k in (1, 2, 3))
            if t in (None, ""):
                continue
            if a not in (None, ""):
                kw["rf_curve"].append((float(t), float(a)))
            if b not in (None, ""):
                kw["risky_curve"].append((float(t), float(b)))
    kw["refix_floor_pct"] = kw.get("refix_floor_pct") or 0.0
    kw["issue_price_pct"] = kw.get("issue_price_pct") or 1.0

    puts, calls = [], []
    ws = wb["옵션일정"]
    for r in range(5, ws.max_row + 1):
        kind, d = ws.cell(r, 1).value, _to_date(ws.cell(r, 2).value)
        if not kind or not d:
            continue
        o = OptionDate(d, ws.cell(r, 3).value or None, ws.cell(r, 4).value)
        (puts if "조기" in kind or "풋" in kind else calls).append(o)
    rep = {}
    ws = wb["보고서결과"]
    for r in range(5, ws.max_row + 1):
        if ws.cell(r, 1).value and ws.cell(r, 2).value not in (None, ""):
            rep[ws.cell(r, 1).value] = float(ws.cell(r, 2).value)
    return CBInput(puts=puts, calls=calls, report=rep, **kw)


# ---------------------------------------------------------------- 결과
def write_result(c: CBInput, path, log=None):
    out = valuate(c)
    res, tp, cf = out["res"], out["tp"], out["cf"]
    wb = Workbook()

    # 1. 평가결과
    ws = wb.active
    ws.title = "평가결과"
    _title(ws, f"{c.name} 공정가치 평가 검토", f"평가기준일 {c.valuation_date:%Y-%m-%d}, 보유 액면총액 {c.face:,.0f}원, 보유자 관점")
    _head(ws, 4, ["구분", "재계산", "액면 대비", "보고서", "차이", "차이율"])
    rows = [("주채무가치", 1), ("상환가치(조기상환청구권)", 1), ("전환가치(전환권)", 1),
            ("매도청구권가치", 1), ("복합금융상품가치", 2)]
    r = 5
    for k, lvl in rows:
        fill = SUM_FILL if lvl == 2 else None
        _cell(ws, r, 1, k, bold=lvl == 2, fill=fill, size=9 if lvl == 2 else 8)
        _cell(ws, r, 2, round(res[k]) if lvl == 1 else f"=SUM(B5:B{r-1})", NUM, lvl == 2, fill)
        _cell(ws, r, 3, f"=B{r}/{c.face}", PCT, lvl == 2, fill)
        rv = c.report.get(k)
        if lvl == 2:
            _cell(ws, r, 4, f"=SUM(D5:D{r-1})" if rv is None and c.report else rv, NUM, True, fill)
        else:
            _cell(ws, r, 4, rv, NUM)
        _cell(ws, r, 5, f'=IF(D{r}="","",B{r}-D{r})', NUM, lvl == 2, fill)
        _cell(ws, r, 6, f'=IF(OR(D{r}="",D{r}=0),"",E{r}/D{r})', PCT, lvl == 2, fill)
        r += 1
    r += 1
    _head(ws, r, ["참고 지표", "금액"])
    ref = [("부채요소(TF)", res["부채요소(TF)"], NUM), ("자본요소(TF)", res["자본요소(TF)"], NUM),
           ("리픽싱 효과(복합금융상품가치에 포함)", res["리픽싱 효과"], NUM),
           ("주채무가치(트리 계산, 검증용)", res["주채무가치(트리)"], NUM),
           ("패리티(현재 주가 기준 전환가치)", res["패리티(현재 전환가치)"], NUM),
           ("전환가능주식수", res["전환가능주식수"], NUM),
           ("만기상환금액", res["만기상환금액"], NUM)]
    for k, v, f in ref:
        r += 1
        _cell(ws, r, 1, k)
        _cell(ws, r, 2, round(v), f)
    r += 2
    notes = [
        "평가모형: Tsiveriotis-Fernandes 이항모형(부채요소는 위험할인율, 자본요소는 무위험이자율로 할인)",
        "상환가치 = (사채+조기상환청구권) - 주채무가치, 전환가치 = (사채+풋+전환권) - (사채+풋)",
        "매도청구권가치 = 전체가치 - 매도청구권 제외 가치(보유자 입장에서 차감 항목), 행사비율로 가중",
        "리픽싱은 전환가격을 상태변수로 두어 경로별 하향조정(하한 적용)을 반영",
    ]
    for t in notes:
        ws.cell(r, 1, t).font = _font(8)
        r += 1
    _finish(ws, [36, 18, 12, 18, 16, 10])

    # 2. 가정
    ws = wb.create_sheet("평가가정")
    _title(ws, "평가 가정 및 트리 파라미터")
    _head(ws, 4, ["항목", "적용값", "변동성 기준 계산값", "비고"])
    trows = [
        ("평가기준일", c.valuation_date, None, DATE, ""),
        ("발행일", c.issue_date, None, DATE, ""),
        ("만기일", c.maturity_date, None, DATE, ""),
        ("잔존만기(년)", (c.maturity_date - c.valuation_date).days / 365, None, "0.0000", ""),
        ("기초자산 주가", c.stock_price, None, NUM, ""),
        ("변동성", c.volatility, None, PCT, ""),
        ("할인율 적용", "금리커브" if c.use_curve and c.rf_curve and c.risky_curve else "단일 수익률", None, None,
         ("만기수익률 붓스트래핑" if c.curve_type == "만기수익률" else "현물이자율 입력") if c.use_curve else c.rate_mode),
        ("무위험 현물이자율(만기, 연속)", float(tp.curves[0].zero(tp.n * tp.dt)), None, "0.0000%", "할인율커브 시트 참조"),
        ("위험할인 현물이자율(만기, 연속)", float(tp.curves[1].zero(tp.n * tp.dt)), None, "0.0000%", ""),
        ("배당수익률", c.dividend_yield, None, PCT, ""),
        ("표면이자율", c.coupon_rate, None, PCT, ""),
        ("만기보장수익률", c.guaranteed_yield, None, PCT, ""),
        ("최초 전환가격", c.initial_cp, None, NUM, ""),
        ("현재 전환가격", c.current_cp, None, NUM, ""),
        ("리픽싱 하한가격", c.initial_cp * c.refix_floor_pct, None, NUM, f"최초 전환가의 {c.refix_floor_pct:.0%}"),
        ("노드 수", tp.n, None, "#,##0", ""),
        ("노드 간격(dt, 년)", tp.dt, None, "0.000000", ""),
        ("주가상승계수(u)", tp.u, tp.u_calc, RAT, "보고서 값 사용" if c.use_report_tree else "CRR"),
        ("주가하락계수(d)", tp.d, tp.d_calc, RAT, ""),
        ("위험중립확률(p, 첫 구간)", tp.p, tp.p_calc, RAT, "구간별 포워드이자율로 매 구간 재계산"),
        ("주가하락확률(1-p, 첫 구간)", 1 - tp.p, 1 - tp.p_calc, RAT, ""),
        ("위험중립확률 범위", f"{tp.p_arr.min():.6f} ~ {tp.p_arr.max():.6f}", None, None, "할인율커브 시트 참조"),
        ("할인 방식", "연속복리", None, None, "구간 할인계수 = EXP(-포워드이자율 x dt)"),
        ("전환가격 상태 수", out["K"], None, "#,##0", "리픽싱 경로 상태"),
    ]
    for i, (k, v, v2, f, note) in enumerate(trows):
        _cell(ws, 5 + i, 1, k)
        _cell(ws, 5 + i, 2, v, f, align="right")
        _cell(ws, 5 + i, 3, v2, f)
        _cell(ws, 5 + i, 4, note)
    if c.use_report_tree and c.u_report:
        r = 5 + len(trows) + 1
        ws.cell(r, 1, "보고서 u, d와 변동성 기준 계산값 차이가 크면 노드 간격 또는 변동성 적용 일관성 확인 필요").font = _font(8)
    _finish(ws, [28, 18, 18, 30])

    # 3. 현금흐름(주채무)
    ws = wb.create_sheet("주채무가치")
    _title(ws, "주채무가치 계산", "옵션을 제외한 사채 현금흐름을 위험할인 커브 현물이자율(연속복리)로 할인, 할인계수 = EXP(-현물이자율 x 기간)")
    _head(ws, 4, ["일자", "구분", "현금흐름", "기간(년)", "현물이자율", "할인계수", "현재가치"])
    r = 5
    for row in cf:
        _cell(ws, r, 1, row["일자"], DATE, align="center")
        _cell(ws, r, 2, row["구분"])
        _cell(ws, r, 3, round(row["금액"]), NUM)
        _cell(ws, r, 4, round(row["기간(년)"], 8), "0.0000")
        _cell(ws, r, 5, round(row["현물이자율"], 10), "0.0000%")
        _cell(ws, r, 6, f"=EXP(-E{r}*D{r})", RAT)
        _cell(ws, r, 7, f"=C{r}*F{r}", NUM)
        r += 1
    _cell(ws, r, 1, "합계", bold=True, fill=SUM_FILL, size=9)
    for col in range(2, 7):
        _cell(ws, r, col, f"=SUM(C5:C{r-1})" if col == 3 else None, NUM, True, SUM_FILL)
    _cell(ws, r, 7, f"=SUM(G5:G{r-1})", NUM, True, SUM_FILL)
    _finish(ws, [14, 12, 18, 10, 12, 12, 18])

    write_curves(wb, c, tp)

    # 4. 일정
    ws = wb.create_sheet("옵션일정")
    _title(ws, "조기상환, 매도청구, 리픽싱 일정")
    _head(ws, 4, ["구분", "일자", "노드", "상환율(액면 대비)", "상환금액"])
    r = 5
    from .engine import step_of
    for kind, lst in (("조기상환청구권", c.puts), ("매도청구권", c.calls)):
        for o in lst:
            if o.when <= c.valuation_date:
                continue
            amt = option_price(c, o)
            _cell(ws, r, 1, kind)
            _cell(ws, r, 2, o.when, DATE, align="center")
            _cell(ws, r, 3, step_of(c, tp, o.when), "#,##0")
            _cell(ws, r, 4, amt / c.face, RAT)
            _cell(ws, r, 5, round(amt), NUM)
            r += 1
    for d in refix_dates(c):
        _cell(ws, r, 1, "리픽싱")
        _cell(ws, r, 2, d, DATE, align="center")
        _cell(ws, r, 3, step_of(c, tp, d), "#,##0")
        _cell(ws, r, 4, None)
        _cell(ws, r, 5, None)
        r += 1
    _cell(ws, r, 1, "만기상환")
    _cell(ws, r, 2, c.maturity_date, DATE, align="center")
    _cell(ws, r, 3, tp.n, "#,##0")
    _cell(ws, r, 4, res["만기상환금액"] / c.face, RAT)
    _cell(ws, r, 5, round(res["만기상환금액"]), NUM)
    _finish(ws, [16, 14, 10, 18, 18])

    # 5. 민감도
    sen = sensitivity(c)
    ws = wb.create_sheet("민감도")
    _title(ws, "복합금융상품가치 민감도", "행: 위험할인 커브 평행이동, 열: 변동성 변동 (CRR 트리 기준)")
    _head(ws, 4, ["할인율 \\ 변동성"] + [f"{c.volatility + v:.1%}" for v in sen["vol"]])
    for i, (dr, row) in enumerate(zip(sen["rate"], sen["grid"])):
        _cell(ws, 5 + i, 1, f"{dr * 100:+.2f}%p" if dr else "기준", align="center")
        for j, v in enumerate(row):
            base = sen["rate"][i] == 0 and sen["vol"][j] == 0
            _cell(ws, 5 + i, 2 + j, round(v), NUM, base, SUM_FILL if base else None)
    _finish(ws, [16] + [16] * len(sen["vol"]), landscape=True)

    if c.tree_output:
        write_trees(wb, c)
    if log:
        write_log(wb, log)
    for w in wb.worksheets:
        w.sheet_view.showGridLines = False
    wb.save(path)
    return out


# ---------------------------------------------------------------- 트리
TREES = [
    ("트리_주가", "주가", "S", NUM, "노드별 기초자산 주가"),
    ("트리_전환가격", "전환가격", "cp", NUM, "리픽싱 반영 전환가격(경로 가중평균)"),
    ("트리_전환가치", "전환가치", "conv", NUM, "전환주식수 x 주가"),
    ("트리_상환가치", "상환가치", "put", NUM, "조기상환일 상환금액, 만기일 만기상환금액"),
    ("트리_주채무가치", "주채무가치", "bond", NUM, "옵션 제외 사채 현금흐름의 위험할인율 현재가치"),
    ("트리_보유가치", "보유가치", "hold", NUM, "다음 노드 가치의 할인액(부채요소는 위험할인율, 자본요소는 rf)"),
    ("트리_복합금융상품", "복합금융상품가치", "V", NUM, "max(보유가치, 전환가치, 상환가치), 매도청구 반영"),
    ("트리_부채요소", "부채요소(TF)", "B", NUM, "현금으로 회수되는 부분"),
    ("트리_자본요소", "자본요소(TF)", "E", NUM, "주식으로 회수되는 부분"),
    ("트리_행사판단", "행사판단", "code", None, "노드별 보유자 의사결정"),
    ("트리_노드확률", "노드확률", "prob", "0.0000%", "위험중립 도달확률"),
]


def write_trees(wb, c: CBInput, thr=1e-6):
    from .engine import CODE_NAME, build_trees
    tr = build_trees(c)
    nodes, tp = tr["nodes"], tr["tp"]
    steps = sorted(nodes)
    # 표시 수준(상승횟수-하락횟수): 도달확률이 thr 이상인 범위
    lo, hi = 0, 0
    for i in steps:
        L = 2 * np.arange(i + 1) - i
        ok = L[nodes[i]["prob"] >= thr]
        lo, hi = min(lo, ok.min()), max(hi, ok.max())
    levels = list(range(hi, lo - 1, -1))
    ev = {}
    for i in tr["steps"]["put"]:
        ev[i] = ev.get(i, "") + "조기상환 "
    for i in tr["steps"]["call"]:
        ev[i] = ev.get(i, "") + "매도청구 "
    for i in tr["steps"]["refix"]:
        ev[i] = ev.get(i, "") + "리픽싱 "
    ev[tp.n] = ev.get(tp.n, "") + "만기"

    for sheet, label, key, fmt, desc in TREES:
        ws = wb.create_sheet(sheet)
        _title(ws, f"{label} 트리", f"{desc}. 노드 {tp.n:,}개 중 {len(steps)}개 시점 표시, 행은 주가수준(상승-하락 횟수), "
                                    f"도달확률 {thr:.0e} 미만 노드 생략")
        _head(ws, 4, ["구분"] + [nodes[i]["date"] for i in steps])
        for j in range(len(steps)):
            ws.cell(4, 2 + j).number_format = DATE
        _cell(ws, 5, 1, "노드", bold=True, align="center")
        _cell(ws, 6, 1, "기간(년)", bold=True, align="center")
        _cell(ws, 7, 1, "이벤트", bold=True, align="center")
        for j, i in enumerate(steps):
            _cell(ws, 5, 2 + j, i, "#,##0", align="center")
            _cell(ws, 6, 2 + j, round(i * tp.dt, 4), "0.0000", align="center")
            _cell(ws, 7, 2 + j, ev.get(i, "").strip(), align="center")
        for r, L in enumerate(levels):
            row = 8 + r
            _cell(ws, row, 1, L, "0;-0;0", align="center")
            for j, i in enumerate(steps):
                cell = ws.cell(row, 2 + j)
                jj = (L + i) // 2
                if (L + i) % 2 or abs(L) > i or nodes[i]["prob"][jj] < thr:
                    continue
                arr = nodes[i][key]
                if arr is None:
                    continue
                if key == "code":
                    v = CODE_NAME[int(arr[jj])]
                    if tr["call_ratio"] < 1 and int(arr[jj]) == 3:
                        v += f"({tr['call_ratio']:.0%})"
                    cell.value = v
                    cell.alignment = Alignment(horizontal="center")
                else:
                    cell.value = float(arr[jj]) if key == "prob" else round(float(arr[jj]))
                    cell.number_format = fmt
                cell.font = _font(8)
                cell.border = BORDER
                if L == 0 and i == 0:
                    cell.fill = SUM_FILL
        ws.freeze_panes = "B8"
        _finish(ws, [10] + [13] * len(steps), landscape=True)
        ws.page_setup.fitToHeight = 0


# ---------------------------------------------------------------- 할인율 커브
def write_curves(wb, c: CBInput, tp):
    from dateutil.relativedelta import relativedelta
    rf, rk = tp.curves
    ws = wb.create_sheet("할인율커브")
    _title(ws, "할인율 커브: 붓스트래핑, 현물이자율, 포워드이자율(연속복리)",
           "현물이자율 z = -LN(할인계수)/t, 포워드이자율 f(t1,t2) = (z2 x t2 - z1 x t1)/(t2 - t1)")
    r = 4
    for cv, cpn in ((rf, c.rf_cpn_months), (rk, c.risky_cpn_months)):
        ws.cell(r, 1, f"{cv.name} 커브" + (f" 붓스트래핑(이표주기 {cpn}개월)" if cv.src else "")).font = _font(9, True)
        r += 1
        _head(ws, r, ["만기(년)", "만기수익률", "할인계수", "현물이자율(연속)", "구분"])
        r += 1
        rows = cv.src or [(t, None, float(cv.df(t)), z, "단일 수익률") for t, z in zip(cv.t, cv.z)]
        for t, y, df, z, tag in rows:
            _cell(ws, r, 1, round(t, 4), "0.00", align="center")
            _cell(ws, r, 2, y, "0.0000%")
            _cell(ws, r, 3, df, "0.00000000")
            _cell(ws, r, 4, f"=-LN(C{r})/A{r}", "0.0000%")
            _cell(ws, r, 5, tag, align="center")
            r += 1
        r += 1

    # 월별 포워드이자율과 위험중립확률(트리 구간 평균)
    ws.cell(r, 1, "기간별 포워드이자율 및 위험중립확률(월 단위 요약, 트리는 노드 구간마다 적용)").font = _font(9, True)
    r += 1
    _head(ws, r, ["시작일", "종료일", "시작(년)", "종료(년)", "무위험 포워드", "위험할인 포워드",
                  "무위험 할인계수", "위험할인 할인계수", "위험중립확률(p)"])
    r += 1
    r0, k, T = r, 0, tp.n * tp.dt
    while True:
        d1 = c.valuation_date + relativedelta(months=k)
        d2 = min(c.valuation_date + relativedelta(months=k + 1), c.maturity_date)
        if d1 >= c.maturity_date:
            break
        t1, t2 = (d1 - c.valuation_date).days / 365, min((d2 - c.valuation_date).days / 365, T)
        i1, i2 = int(round(t1 / tp.dt)), max(int(round(t2 / tp.dt)), int(round(t1 / tp.dt)) + 1)
        _cell(ws, r, 1, d1, DATE, align="center")
        _cell(ws, r, 2, d2, DATE, align="center")
        _cell(ws, r, 3, round(t1, 6), "0.0000")
        _cell(ws, r, 4, round(t2, 6), "0.0000")
        _cell(ws, r, 5, float(rf.fwd(t1, t2)), "0.0000%")
        _cell(ws, r, 6, float(rk.fwd(t1, t2)), "0.0000%")
        _cell(ws, r, 7, f"=EXP(-E{r}*(D{r}-C{r}))", "0.00000000")
        _cell(ws, r, 8, f"=EXP(-F{r}*(D{r}-C{r}))", "0.00000000")
        _cell(ws, r, 9, float(tp.p_arr[i1:i2].mean()), RAT)
        r += 1
        k += 1
    _cell(ws, r, 1, "누적", bold=True, fill=SUM_FILL, size=9)
    for col in range(2, 10):
        v = {7: f"=PRODUCT(G{r0}:G{r-1})", 8: f"=PRODUCT(H{r0}:H{r-1})"}.get(col)
        _cell(ws, r, col, v, "0.00000000", True, SUM_FILL)
    _finish(ws, [12, 12, 10, 10, 14, 14, 14, 14, 14], landscape=True)
