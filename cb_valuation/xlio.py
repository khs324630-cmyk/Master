"""입력 템플릿 생성 / 입력 읽기 / 결과 엑셀 작성."""
from __future__ import annotations

from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .engine import CBInput, OptionDate, refix_dates, sensitivity, valuate, option_price

FONT = "맑은 고딕"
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
    ("face", "보유 액면총액", "n", 3_000_000_000, "원(발행금액 또는 보유 액면)"),
    ("unit", "평가 단위(1좌 권면)", "n", 10_000, "결과와 트리는 1좌 기준 금액. 좌수 = 액면총액 / 1좌 권면"),
    ("issue_price_pct", "발행가(액면 대비)", "p", 1.0, "참고용"),
    ("사채조건", None),
    ("coupon_rate", "표면이자율", "p", 0.0, ""),
    ("coupon_freq", "연 이자지급횟수", "i", 4, "0=무이표"),
    ("coupon_anchor", "이자지급 기준일", "d", None, "비우면 발행일부터 주기마다"),
    ("put_coupon", "조기상환일 이자 수령", "t", "Y", "조기상환일과 이자지급일이 겹칠 때 Y=이자 지급, N=미지급"),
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
    ("curve_type", "커브 금리 형태", "t", "만기수익률", "만기수익률(붓스트래핑) / 현물이자율 / 무위험 현물이자율(위험할인만 붓스트래핑)"),
    ("curve_extrap", "첫 테너 이전 구간", "t", "수평", "수평 / 선형(첫 두 점 직선 연장)"),
    ("rf_cpn_months", "무위험 커브 이표주기(개월)", "i", 6, "국고채 6개월"),
    ("risky_cpn_months", "위험할인 커브 이표주기(개월)", "i", 3, "회사채 3개월"),
    ("bootstrap_method", "붓스트래핑 보간", "t", "logDF선형", "logDF선형(테너 사이 포워드 일정) / 수익률선형"),
    ("전환 및 리픽싱", None),
    ("initial_cp", "최초 전환가격", "n", 10_000, "원"),
    ("current_cp", "현재 전환가격", "n", 10_000, "원, 평가기준일 현재"),
    ("conv_start", "전환청구 시작일", "d", date(2026, 3, 20), ""),
    ("conv_end", "전환청구 종료일", "d", date(2028, 2, 20), ""),
    ("refix_floor_pct", "리픽싱 하한(최초 전환가 대비)", "p", 0.70, ""),
    ("refix_months", "리픽싱 주기(개월)", "i", 3, "0=리픽싱 없음"),
    ("refix_start", "최초 리픽싱일", "d", date(2025, 6, 20), "비우면 발행일+주기"),
    ("refix_type", "리픽싱 방향", "t", "하향", "하향 / 상하향(최초 전환가 한도 내에서 시가로 재조정)"),
    ("이항트리", None),
    ("steps_per_year", "연간 노드 수", "i", 365, "일별=365, 월별=12"),
    ("step_days", "노드 간격(일)", "i", None, "비우면 연간 노드 수 적용. 7=주간(노드 수 = 잔존일수/7 내림)"),
    ("day_count", "할인기간 일수계산", "t", "ACT/365", "ACT/365 / 30/360(금리 조회는 경과일/365)"),
    ("use_report_tree", "보고서 u,d,p 사용", "t", "N", "Y/N"),
    ("u_report", "주가상승계수(u, 보고서)", "r", None, ""),
    ("d_report", "주가하락계수(d, 보고서)", "r", None, ""),
    ("p_report", "위험중립확률(p, 보고서)", "r", None, "비우면 u,d,rf로 계산"),
    ("tree_output", "트리 출력", "t", "Y", "Y/N"),
    ("tree_range", "트리 출력 시점 범위", "t", None, "비우면 전체 시점. 노드가 많아 파일이 클 때 예: 0-300, 1100-1292"),
    ("equity_rate", "자본요소 할인 및 p 산정", "t", "커브 포워드", "커브 포워드 / 단일 rf(무위험이자율 칸 값)"),
    ("refix_method", "리픽싱 반영 방식", "t", "경로의존", "경로의존 / 노드주가(노드 주가로 단순 조정)"),
    ("매도청구권", None),
    ("call_ratio", "매도청구권 행사비율(액면 대비)", "p", 0.30, "옵션일정 시트에 일자 입력"),
    ("call_type", "매도청구권 평가 방식", "t", "내재", "내재(복합상품 안에서 행사) / 별도(제3자 지정, 복합상품과 분리된 옵션)"),
    ("call_sep_method", "별도 매도청구권 평가 방식", "t", "발행자접근",
     "별도 평가 시: 발행자접근(지분분 무위험, 부채분 위험할인) / 제3자접근(행사가격을 전환확률로 배분) / 가중할인(전환사채 자본, 부채 비중 가중 할인율)"),
    ("call_deduct", "별도 매도청구권 차감", "t", "Y", "Y=복합금융상품가치(보유자 가치)에서 별도 매도청구권가치 차감 / N=별도 표시만"),
    ("call_rule", "매도청구 행사 판단 기준", "t", "보유가치",
     "보유가치(계속보유가치 > 콜가격이면 행사) / 전환가치(노드 전환가치 > 콜가격이면 행사, 전환청구기간 전에도 적용)"),
    ("bond_model", "상환가치 산정 모형", "t", "확정금리", "확정금리(TF 트리) / BDT(금리커브 시트 금리변동성으로 금리 트리, 변동성 입력 시 참고값 표시)"),
]

REPORT_ITEMS = ["주채무가치", "상환가치(조기상환청구권)", "전환가치(전환권)",
                "매도청구권가치", "복합금융상품가치", "별도 매도청구권가치"]
SEP_LABEL = "별도 매도청구권가치(제3자 지정, 별도 파생상품)"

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
    _title(ws, "조기상환청구권, 매도청구권, 전환가격 일정",
           "상환율을 입력하면 우선 적용, 비우면 수익률(보장수익률 복리방식)로 계산. 구분이 전환가격이면 상환율 칸에 조정 후 전환가격(원) 입력")
    _head(ws, 4, ["구분", "행사일(기간 행사 시 시작일)", "상환율(액면 대비)", "수익률(YTP, YTC)", "행사종료일(언제든지 행사)"])
    for i, row in enumerate(_opt_samples() if opts is None else opts):
        k, d, pr, y = row[:4]
        _cell(ws, 5 + i, 1, k)
        _cell(ws, 5 + i, 2, d, DATE, align="center")
        _cell(ws, 5 + i, 3, pr, NUM2 if "전환가" in k else RAT)
        _cell(ws, 5 + i, 4, y, PCT)
        _cell(ws, 5 + i, 5, row[4] if len(row) > 4 else None, DATE, align="center")
    _finish(ws, [18, 24, 18, 18, 24])

    ws = wb.create_sheet("금리커브")
    _title(ws, "금리커브(평가기준일)", "만기수익률은 이표채 수익률로 보고 붓스트래핑, 현물이자율이면 그대로 적용. 금리변동성(연)은 BDT 금리 트리용(선택)")
    _head(ws, 4, ["만기(년)", "무위험(국고채)", "위험할인(회사채)", "위험할인 금리변동성(연)"])
    rows = SAMPLE_CURVE if curve is None else curve
    for i, row in enumerate(rows):
        t, a, b = row[:3]
        _cell(ws, 5 + i, 1, t, "0.00", align="center")
        _cell(ws, 5 + i, 2, a, PCT)
        _cell(ws, 5 + i, 3, b, PCT)
        _cell(ws, 5 + i, 4, row[3] if len(row) > 3 else None, PCT)
    _finish(ws, [12, 18, 18, 22])

    ws = wb.create_sheet("보고서결과")
    _title(ws, "평가보고서 결과(비교용)", "1좌(평가 단위 권면, 보통 10,000원) 기준 금액 입력. 보고서 평가결과 요약 표의 금액")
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
    kw["tree_range"] = str(kw.get("tree_range") or "").strip()
    kw["equity_rate"] = kw.get("equity_rate") or "커브 포워드"
    kw["put_coupon"] = not str(kw.get("put_coupon") or "Y").upper().startswith("N")
    kw["refix_method"] = kw.get("refix_method") or "경로의존"
    kw["dividend_yield"] = kw.get("dividend_yield") or 0.0
    kw["coupon_rate"] = kw.get("coupon_rate") or 0.0
    kw["call_ratio"] = 1.0 if kw.get("call_ratio") is None else kw["call_ratio"]
    kw["unit"] = kw.get("unit") or 10000.0
    kw["rate_mode"] = kw.get("rate_mode") or "연속복리"
    kw["use_curve"] = str(kw.get("use_curve") or "N").upper().startswith("Y")
    kw["curve_type"] = kw.get("curve_type") or "만기수익률"
    kw["bootstrap_method"] = kw.get("bootstrap_method") or "logDF선형"
    kw["rf_cpn_months"] = kw.get("rf_cpn_months") or 6
    kw["risky_cpn_months"] = kw.get("risky_cpn_months") or 3
    kw["rf_curve"], kw["risky_curve"], kw["rate_vol"] = [], [], []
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
            v = ws.cell(r, 4).value
            if v not in (None, ""):
                kw["rate_vol"].append((float(t), float(v)))
    kw["refix_floor_pct"] = kw.get("refix_floor_pct") or 0.0
    kw["step_days"] = kw.get("step_days") or 0
    kw["day_count"] = kw.get("day_count") or "ACT/365"
    kw["curve_extrap"] = kw.get("curve_extrap") or "수평"
    kw["refix_type"] = kw.get("refix_type") or "하향"
    kw["call_type"] = kw.get("call_type") or "내재"
    kw["call_rule"] = kw.get("call_rule") or "보유가치"
    kw["call_sep_method"] = kw.get("call_sep_method") or "발행자접근"
    kw["call_deduct"] = str(kw.get("call_deduct") or "Y").upper().startswith("Y")
    kw["bond_model"] = kw.get("bond_model") or "확정금리"
    kw["issue_price_pct"] = kw.get("issue_price_pct") or 1.0

    puts, calls, sched = [], [], []
    ws = wb["옵션일정"]
    for r in range(5, ws.max_row + 1):
        kind, d = ws.cell(r, 1).value, _to_date(ws.cell(r, 2).value)
        if not kind or not d:
            continue
        if "전환가" in kind:
            if ws.cell(r, 3).value not in (None, ""):
                sched.append((d, float(ws.cell(r, 3).value)))
            continue
        o = OptionDate(d, ws.cell(r, 3).value or None, ws.cell(r, 4).value, _to_date(ws.cell(r, 5).value))
        (puts if "조기" in kind or "풋" in kind else calls).append(o)
    rep = {}
    ws = wb["보고서결과"]
    for r in range(5, ws.max_row + 1):
        if ws.cell(r, 1).value and ws.cell(r, 2).value not in (None, ""):
            rep[ws.cell(r, 1).value] = float(ws.cell(r, 2).value)
    return CBInput(puts=puts, calls=calls, report=rep, cp_schedule=sched, **kw)


# ---------------------------------------------------------------- 결과
def per_unit(c: CBInput) -> tuple[CBInput, float]:
    """1좌(평가 단위 권면) 기준 입력과 좌수. 평가, 트리, 민감도는 모두 1좌 기준으로 계산."""
    from dataclasses import replace
    unit = c.unit or c.face
    return replace(c, face=unit), c.face / unit


def write_result(c: CBInput, path, log=None, ext=None, other=None):
    total_face = c.face
    c, nunit = per_unit(c)
    out = valuate(c)
    out["좌수"] = nunit
    res, tp, cf = out["res"], out["tp"], out["cf"]
    wb = Workbook()

    # 1. 평가결과
    ws = wb.active
    ws.title = "평가결과"
    _title(ws, f"{c.name} 공정가치 평가 검토",
           f"평가기준일 {c.valuation_date:%Y-%m-%d}, 1좌({c.face:,.0f}원) 기준, 액면총액 {total_face:,.0f}원 = {nunit:,.0f}좌, 보유자 관점")
    _head(ws, 4, ["구분", "재계산(1좌)", "액면 대비", "보고서(1좌)", "차이", "차이율", "총액 환산(재계산 x 좌수)"])
    rows = [("주채무가치", 1), ("상환가치(조기상환청구권)", 1), ("전환가치(전환권)", 1),
            ("매도청구권가치", 1), ("복합금융상품가치", 2)]
    r = 5
    small = c.face < 1e6                      # 액면 10,000원 기준 등 단위 금액이면 소수 둘째 자리
    NUMX = NUM2 if small else NUM
    rnd = (lambda v: round(v, 2)) if small else round
    for k, lvl in rows:
        fill = SUM_FILL if lvl == 2 else None
        _cell(ws, r, 1, k, bold=lvl == 2, fill=fill, size=9 if lvl == 2 else 8)
        _cell(ws, r, 2, rnd(res[k]) if lvl == 1 else f"=SUM(B5:B{r-1})", NUMX, lvl == 2, fill)
        _cell(ws, r, 3, f"=B{r}/{c.face}", PCT, lvl == 2, fill)
        rv = c.report.get(k)
        if lvl == 2:
            _cell(ws, r, 4, f"=SUM(D5:D{r-1})" if rv is None and c.report else rv, NUMX, True, fill)
        else:
            _cell(ws, r, 4, rv, NUMX)
        _cell(ws, r, 5, f'=IF(D{r}="","",B{r}-D{r})', NUMX, lvl == 2, fill)
        _cell(ws, r, 6, f'=IF(OR(D{r}="",D{r}=0),"",E{r}/D{r})', PCT, lvl == 2, fill)
        _cell(ws, r, 7, f"=B{r}*{nunit:.10g}", NUM, lvl == 2, fill)
        r += 1
    if "별도 매도청구권가치" in res:   # 복합상품 합계와 별도로 표시
        rv = c.report.get("별도 매도청구권가치")
        _cell(ws, r, 1, SEP_LABEL)
        _cell(ws, r, 2, rnd(res["별도 매도청구권가치"]), NUMX)
        _cell(ws, r, 3, f"=B{r}/{c.face}", PCT)
        _cell(ws, r, 4, rv, NUMX)
        _cell(ws, r, 5, f'=IF(D{r}="","",B{r}-D{r})', NUMX)
        _cell(ws, r, 6, f'=IF(OR(D{r}="",D{r}=0),"",E{r}/D{r})', PCT)
        _cell(ws, r, 7, f"=B{r}*{nunit:.10g}", NUM)
        r += 1
    r += 1
    _head(ws, r, ["참고 지표", "금액"])
    ref = [("부채요소(TF)", res["부채요소(TF)"], NUMX), ("자본요소(TF)", res["자본요소(TF)"], NUMX),
           ("리픽싱 효과(복합금융상품가치에 포함)", res["리픽싱 효과"], NUMX),
           ("주채무가치(트리 계산, 검증용)", res["주채무가치(트리)"], NUMX),
           ("패리티(현재 주가 기준 전환가치)", res["패리티(현재 전환가치)"], NUMX),
           ("전환가능주식수", res["전환가능주식수"], NUM2),
           ("만기상환금액", res["만기상환금액"], NUMX)]
    k = "전환권가치(전환사채가치-주채무가치)"
    if k in res:
        ref.append(("전환권가치(평가기관 방식: 풋, 콜 반영 전환사채가치 - 주채무가치)", res[k], NUMX))
    ref += [(f"{k}, 금리 트리", res[k], NUMX) for k in ("주계약(BDT)", "조기상환권(BDT)", "수의상환권(BDT)") if k in res]
    for k, v, f in ref:
        r += 1
        _cell(ws, r, 1, k)
        _cell(ws, r, 2, round(v, 2), f)
    r += 2
    notes = [
        "평가모형: Tsiveriotis-Fernandes 이항모형(부채요소는 위험할인율, 자본요소는 무위험이자율로 할인)",
        "상환가치 = (사채+조기상환청구권) - 주채무가치, 전환가치 = (사채+풋+전환권) - (사채+풋)",
        "매도청구권가치 = 전체가치 - 매도청구권 제외 가치(보유자 입장에서 차감 항목), 행사비율로 가중" if c.call_type != "별도" else
        "별도 매도청구권 = 매도청구권 제외 복합상품가치를 기초로 한 미국형 옵션 x 행사비율("
        + {"발행자접근": "발행자 접근법: 지분분 무위험, 부채분(부채요소 - 행사가격) 위험할인",
           "제3자접근": "제3자 접근법: 행사가격을 전환확률로 지분분, 부채분에 배분"}.get(c.call_sep_method, "할인율은 노드별 자본/부채 가치비중 가중")
        + (", 복합금융상품가치에서 차감)" if c.call_deduct else ")"),
        "리픽싱은 전환가격을 상태변수로 두어 경로별 하향조정(하한 적용)을 반영",
    ]
    for t in notes:
        ws.cell(r, 1, t).font = _font(8)
        r += 1
    _finish(ws, [36, 16, 12, 16, 14, 10, 20])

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
        ("노드 수", tp.n, None, "#,##0", f"노드 간격 {c.step_days}일" if c.step_days else f"연 {c.steps_per_year}회"),
        ("할인기간 일수계산", c.day_count, None, None, "금리 조회는 경과일/365" if c.day_count == "30/360" else ""),
        ("첫 테너 이전 구간", c.curve_extrap, None, None, ""),
        ("리픽싱 방향", "확정 전환가격 일정" if c.cp_schedule else c.refix_type, None, None, ""),
        ("매도청구권 평가 방식", c.call_type if c.calls else "해당 없음", None, None, ""),
        ("별도 매도청구권 평가", f"{c.call_sep_method}, 차감 {'Y' if c.call_deduct else 'N'}" if c.calls and c.call_type == "별도" else "해당 없음",
         None, None, "지분분 무위험, 부채분 위험할인" if c.call_sep_method == "발행자접근" else
         "행사가격을 전환확률로 지분분, 부채분에 배분" if c.call_sep_method == "제3자접근" else "전환사채 자본, 부채 비중 가중 할인율"),
        ("매도청구 행사 판단 기준", c.call_rule if c.calls else "해당 없음", None, None,
         "노드 전환가치 > 콜가격이면 행사" if c.call_rule == "전환가치" else "계속보유가치 > 콜가격이면 행사"),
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
        _cell(ws, r, 3, rnd(row["금액"]), NUMX)
        _cell(ws, r, 4, round(row["기간(년)"], 8), "0.0000")
        _cell(ws, r, 5, round(row["현물이자율"], 10), "0.0000%")
        _cell(ws, r, 6, f"=EXP(-E{r}*D{r})", RAT)
        _cell(ws, r, 7, f"=C{r}*F{r}", NUMX)
        r += 1
    _cell(ws, r, 1, "합계", bold=True, fill=SUM_FILL, size=9)
    for col in range(2, 7):
        _cell(ws, r, col, f"=SUM(C5:C{r-1})" if col == 3 else None, NUMX, True, SUM_FILL)
    _cell(ws, r, 7, f"=SUM(G5:G{r-1})", NUMX, True, SUM_FILL)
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
            pts = [(o.when, o.when)] if not o.end else [(max(o.when, c.valuation_date), "시작"), (o.end, "종료")]
            for d, tag in pts:
                if d <= c.valuation_date and not o.end:
                    continue
                amt = option_price(c, o, d)
                _cell(ws, r, 1, kind + ("" if not o.end else f"(매일, {tag})"))
                _cell(ws, r, 2, d, DATE, align="center")
                _cell(ws, r, 3, step_of(c, tp, d), "#,##0")
                _cell(ws, r, 4, amt / c.face, RAT)
                _cell(ws, r, 5, rnd(amt), NUMX)
                r += 1
    for d, v in c.cp_schedule:
        _cell(ws, r, 1, "전환가격(확정 일정)")
        _cell(ws, r, 2, d, DATE, align="center")
        _cell(ws, r, 3, step_of(c, tp, d), "#,##0")
        _cell(ws, r, 4, None)
        _cell(ws, r, 5, v, NUM2)
        r += 1
    for d in ([] if c.cp_schedule else refix_dates(c)):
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
    _cell(ws, r, 5, rnd(res["만기상환금액"]), NUMX)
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
            _cell(ws, 5 + i, 2 + j, rnd(v), NUMX, base, SUM_FILL if base else None)
    _finish(ws, [16] + [16] * len(sen["vol"]), landscape=True)

    write_bond_schedule(wb, c)
    if c.rate_vol or c.rate_vol_nodes:
        write_bdt(wb, c)
    if other is not None:
        write_input_compare(wb, c, other, total_face)
    from .inquiry import write_inquiry
    out["질의서"] = write_inquiry(wb, c, res, tp, log, K=out["K"]) is not None
    if ext:
        write_compare(wb, c, ext)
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
    ("트리_주가", "주가", "S", NUM2, "노드별 기초자산 주가"),
    ("트리_전환가격", "전환가격", "cp", NUM2, "노드별 적용 전환가격(리픽싱 반영)"),
    ("트리_전환가치", "전환가치", "conv", NUM2, "전환주식수 x 주가"),
    ("트리_보유가치", "보유가치", "hold", NUM2, "다음 시점 두 노드 가치의 할인액(부채요소는 위험할인, 자본요소는 무위험)"),
    ("트리_전체가치", "전체가치(복합금융상품)", "V", NUM2, "max(보유가치, 전환가치, 상환가치), 매도청구 반영"),
    ("트리_지분가치", "지분가치(자본요소)", "E", NUM2, "주식으로 회수되는 부분"),
    ("트리_부채가치", "부채가치(부채요소)", "B", NUM2, "현금으로 회수되는 부분"),
    ("트리_행사판단", "행사판단", "code", None, "노드별 보유자 의사결정"),
    ("트리_별도매도청구권", "별도 매도청구권", "sc", NUM2, "max(복합상품가치 - 매도청구가격, 보유가치) x 행사비율"),
]


def write_trees(wb, c: CBInput):
    """KAP 배치: 열 = 시점(0 ~ 만기, 모든 노드), 행 = 하락 횟수(맨 위가 전부 상승). 만기부터 역산한 값."""
    from .engine import CODE_NAME, build_trees
    tr = build_trees(c)
    nodes, n = tr["nodes"], tr["tp"].n
    ev = {}
    for i in tr["steps"]["put"]:
        ev[i] = ev.get(i, "") + "조기상환 "
    for i in tr["steps"]["call"]:
        ev[i] = ev.get(i, "") + "매도청구 "
    for i in tr["steps"]["refix"]:
        ev[i] = ev.get(i, "") + "리픽싱 "
    for i in tr["steps"]["coupon"]:
        ev[i] = ev.get(i, "") + "이자 "
    s0, s1 = tr["steps"]["conv"]
    if s0 > 0:
        ev[s0] = ev.get(s0, "") + "전환시작 "
    ev[s1] = ev.get(s1, "") + "전환종료 "
    ev[n] = ev.get(n, "") + "만기"
    f8 = _font(8)
    cols = _tree_cols(c.tree_range, n)
    rng = "전체 시점" if len(cols) == n + 1 else "출력 시점 " + c.tree_range
    for sheet, label, key, fmt, desc in TREES:
        if (key == "cp" and c.refix_months <= 0 and not c.cp_schedule) or nodes[0].get(key) is None:
            continue
        ws = wb.create_sheet(sheet)
        _title(ws, f"{label} 트리(1좌 {c.face:,.0f}원 기준)", f"{desc}. 만기 노드에서 평가기준일까지 역산, 노드 {n:,}단계({rng}), 열은 시점, 행은 하락 횟수")
        _head(ws, 4, ["시점"] + cols)
        _cell(ws, 5, 1, "일자", bold=True, align="center")
        _cell(ws, 6, 1, "이벤트", bold=True, align="center")
        for x, i in enumerate(cols):
            _cell(ws, 5, 2 + x, tr["dates"][i], DATE, align="center")
            _cell(ws, 6, 2 + x, ev.get(i, "").strip(), align="center")
        for k in range(max(cols) + 1):
            _cell(ws, 7 + k, 1, f"d{k}", align="center")
        for x, i in enumerate(cols):
            arr = nodes[i][key]
            if arr is None:
                continue
            col = 2 + x
            for k in range(i + 1):
                v = arr[i - k]              # 엔진은 상승 횟수 기준 → 하락 횟수 k = i - j
                cell = ws.cell(7 + k, col)
                if key == "code":
                    cell.value = CODE_NAME[int(v)]
                else:
                    cell.value = round(float(v), 2)     # 표시 자릿수로 저장(파일 용량 축소)
                    cell.number_format = fmt
                cell.font = f8
                cell.border = BORDER
        ws["B7"].fill = SUM_FILL
        ws.freeze_panes = "B7"
        _finish(ws, [9] + [11] * len(cols), landscape=True)


def _tree_cols(spec, n):
    """트리 출력 시점. 비우면 0 ~ n 전체, '0-300, 1100-1292' 형식이면 해당 구간(구간 안은 모든 시점)."""
    out = set()
    for part in str(spec or "").replace(" ", "").split(","):
        if not part:
            continue
        a, _, b = part.partition("-")
        try:
            a, b = int(a), int(b) if b else int(a)
        except ValueError:
            continue                          # 잘못 입력한 구간은 무시
        out.update(range(max(0, a), min(n, b) + 1))
    return sorted(out) if out else list(range(n + 1))


def write_bond_schedule(wb, c: CBInput):
    """시점별 주계약(일반사채) 가치, 조기상환청구권 보유/행사가치, 할인계수, 포워드이자율, 위험중립확률."""
    from .engine import bond_schedule, node_date, tree_param
    bs = bond_schedule(c)
    tp = tree_param(c)
    n = tp.n
    ws = wb.create_sheet("주계약")
    _title(ws, "주계약(일반사채) 및 조기상환청구권 시점별 가치",
           "위험할인 포워드이자율로 만기부터 역산. 조기상환 행사가치 = 상환금액(+당일 이자) - 일반사채가치")
    rows = [("채권가치", bs["bond"], NUM2), ("풋옵션가치", bs["put"], NUM2), ("풋옵션보유가치", bs["hold"], NUM2),
            ("풋옵션행사가치", bs["ex"], NUM2), ("할인계수(위험)", bs["df"], "0.00000000"),
            ("선도할인계수(위험)", bs["fdf"], "0.00000000"), ("위험할인 포워드", bs["rk_fwd"], "0.0000%"),
            ("자본요소 할인 포워드", bs["rf_fwd"], "0.0000%"), ("위험중립확률(p)", bs["p"], RAT)]
    _head(ws, 4, ["구분"] + list(range(n + 1)))
    dates = [node_date(c, tp, i) for i in range(n + 1)]
    _cell(ws, 5, 1, "일자", bold=True, align="center")
    for i in range(n + 1):
        _cell(ws, 5, 2 + i, dates[i], DATE, align="center")
    for r, (label, arr, fmt) in enumerate(rows):
        _cell(ws, 6 + r, 1, label, bold=r < 2, fill=SUM_FILL if r < 2 else None)
        for i in range(n + 1):
            v = arr[i]
            _cell(ws, 6 + r, 2 + i, None if v != v else float(v), fmt)
    ws.freeze_panes = "B6"
    _finish(ws, [18] + [11] * (n + 1), landscape=True)


def write_input_compare(wb, c: CBInput, o: CBInput, total_face):
    """두 평가(예: 외부 평가 프로그램과 평가보고서)의 입력 조건 대조. 1좌 기준."""
    from .engine import maturity_redemption, straight_bond, valuate
    o1, _ = per_unit(o)
    ws = wb.create_sheet("입력대조", 1)
    _title(ws, "입력 조건 대조", f"재계산(이 파일) vs 대조 입력({o.name}). 1좌 기준 금액. 다른 항목은 차이 표시")
    _head(ws, 4, ["항목", "이 파일", "대조 입력", "차이", "판정"])

    def puts(x):
        return ", ".join(f"{p.when:%Y-%m-%d}" for p in x.puts if p.when > x.valuation_date) or "없음"
    rows = [("평가기준일", c.valuation_date, o.valuation_date, DATE), ("발행일", c.issue_date, o.issue_date, DATE),
            ("만기일", c.maturity_date, o.maturity_date, DATE), ("발행금액(액면총액)", total_face, o.face, NUM),
            ("표면이자율", c.coupon_rate, o.coupon_rate, PCT), ("만기보장수익률", c.guaranteed_yield, o.guaranteed_yield, PCT),
            ("만기상환율", maturity_redemption(c) / c.face, maturity_redemption(o1) / o1.face, "0.0000%"),
            ("주가", c.stock_price, o.stock_price, NUM), ("변동성", c.volatility, o.volatility, PCT),
            ("현재 전환가격", c.current_cp, o.current_cp, NUM), ("전환청구 시작일", c.conv_start, o.conv_start, DATE),
            ("전환청구 종료일", c.conv_end, o.conv_end, DATE), ("조기상환청구일", puts(c), puts(o), None),
            ("매도청구일 수", len(c.calls), len(o.calls), "0"), ("리픽싱 주기(개월)", c.refix_months, o.refix_months, "0"),
            ("노드", f"{c.step_days}일" if c.step_days else f"연 {c.steps_per_year}회",
             f"{o.step_days}일" if o.step_days else f"연 {o.steps_per_year}회", None),
            ("할인기간 일수계산", c.day_count, o.day_count, None), ("커브 금리 형태", c.curve_type, o.curve_type, None),
            ("위험할인 커브 첫 테너 금리", (c.risky_curve or [(0, c.risky_rate)])[0][1], (o.risky_curve or [(0, o.risky_rate)])[0][1], PCT),
            ("위험할인 커브 만기 수", len(c.risky_curve), len(o.risky_curve), "0"),
            ("주채무가치(1좌)", straight_bond(c)[0], straight_bond(o1)[0], NUM2)]
    r = 5
    for k, a, b, f in rows:
        same = a == b if not isinstance(a, float) else abs(a - b) < 1e-9 * max(1, abs(a))
        _cell(ws, r, 1, k)
        _cell(ws, r, 2, a, f, align="right" if f else "left")
        _cell(ws, r, 3, b, f, align="right" if f else "left")
        _cell(ws, r, 4, f"=B{r}-C{r}" if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None, f)
        _cell(ws, r, 5, "일치" if same else "차이", align="center")
        r += 1
    rv = valuate(o1)["res"]
    r += 1
    ws.cell(r, 1, f"대조 입력 재계산 복합금융상품가치(1좌) {rv['복합금융상품가치']:,.2f}원, 주채무가치 {rv['주채무가치']:,.2f}원").font = _font(8)
    _finish(ws, [26, 26, 26, 16, 8])


def write_bdt(wb, c: CBInput):
    """BDT 금리 트리: 노드 일자별 구간 금리(행은 상승 횟수 높은 순), 변동성, 할인계수 보정 결과."""
    from .bdt import value
    bd = value(c)
    t = bd["tree"]
    n = len(t["rates"])
    ws = wb.create_sheet("BDT금리트리")
    _title(ws, "BDT 금리 트리(위험할인, 연속복리 단기금리)",
           f"주계약 {bd['주계약(BDT)']:,.2f}, 조기상환권 {bd['조기상환권(BDT)']:,.2f}, 수의상환권 {bd['수의상환권(BDT)']:,.2f}(1좌 기준). "
           "노드 금리 = 최하단 x EXP(2 x 변동성 x √구간 x j), 확률 1/2, 노드 일자 할인계수에 맞춰 보정")
    _head(ws, 4, ["구분"] + [f"구간 {k + 1}" for k in range(n)])
    for r, (label, vals, fmt) in enumerate([("시작일", t["dates"][:-1], DATE), ("종료일", t["dates"][1:], DATE),
                                            ("구간(년, 30/360)", t["dt"], "0.000000"), ("금리 변동성", t["vol"], PCT)]):
        _cell(ws, 5 + r, 1, label, bold=True)
        for k in range(n):
            v = vals[k]
            _cell(ws, 5 + r, 2 + k, v if fmt == DATE else float(v), fmt, align="center" if fmt == DATE else None)
    for j in range(n):
        _cell(ws, 9 + j, 1, f"u{n - 1 - j}", align="center")
    for k, rates in enumerate(t["rates"]):
        for j, v in enumerate(rates[::-1]):
            _cell(ws, 9 + (n - len(rates)) + j, 2 + k, float(v), "0.0000%")
    _finish(ws, [16] + [11] * n, landscape=True)


# ---------------------------------------------------------------- 할인율 커브
def write_curves(wb, c: CBInput, tp):
    from dateutil.relativedelta import relativedelta
    rf, rk = tp.curves
    ws = wb.create_sheet("할인율커브")
    neg = [f"{nm} {int((f < 0).sum())}개 노드" for nm, f in (("무위험", tp.f_rf), ("위험할인", tp.f_rk)) if (f < 0).any()]
    _title(ws, "할인율 커브: 붓스트래핑, 현물이자율, 포워드이자율(연속복리)",
           "현물이자율 z = -LN(할인계수)/t, 포워드이자율 f(t1,t2) = (z2 x t2 - z1 x t1)/(t2 - t1)"
           + (". 주의: 음(-)의 포워드이자율(할인계수 증가) " + ", ".join(neg) if neg else ""))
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
        i1 = min(tp.n - 1, round((d1 - c.valuation_date).days * tp.n / tp.days))
        i2 = max(min(tp.n, round((d2 - c.valuation_date).days * tp.n / tp.days)), i1 + 1)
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


# ---------------------------------------------------------------- 외부 트리 검증
def write_compare(wb, c: CBInput, ext_path, tol=1.0):
    from .tree_check import LABEL, compare, compare_discount, consistency, load_discount, load_external
    ext = load_external(ext_path)
    disc = load_discount(ext_path)
    cmp = compare(c, ext, tol)
    con = consistency(c, ext, tol)
    ws = wb.create_sheet("외부트리검증", 1)
    _title(ws, "외부 평가기관 트리 검증", f"대조 허용오차 {tol:,.0f}원. 노드는 하락 횟수 기준(d0 = 맨 위). 외부 파일: {ext_path}")
    r = 4
    ws.cell(r, 1, "1. 평가기준일 노드 비교").font = _font(9, True)
    r += 1
    _head(ws, r, ["구분", "외부 트리", "재계산", "차이", "외부 시트"])
    r += 1
    nd0 = cmp["trees"]["nodes"][0]
    for key in ("V", "E", "B", "S", "conv"):
        if key not in ext or 0 not in ext[key]["tree"] or nd0.get(key) is None:
            continue
        _cell(ws, r, 1, LABEL[key])
        _cell(ws, r, 2, float(ext[key]["tree"][0][0]), NUM2)
        _cell(ws, r, 3, float(nd0[key][0]), NUM2)
        _cell(ws, r, 4, f"=C{r}-B{r}", NUM2)
        _cell(ws, r, 5, ext[key]["sheet"])
        r += 1
    r += 1
    ws.cell(r, 1, "2. 외부 트리 자체 역산 정합성(외부 트리의 다음 시점 노드로 보유가치를 다시 계산해 노드값과 비교)").font = _font(9, True)
    r += 1
    _head(ws, r, ["시점", "노드 수", "불일치 노드", "최소 차이", "최대 차이", "전체가치<전환가치", "부채가치<0"])
    r += 1
    r0 = r
    for row in con["rows"]:
        if row[2] or row[5] or row[6]:
            for j, v in enumerate(row):
                _cell(ws, r, 1 + j, v, NUM2 if j in (3, 4) else "#,##0", align="right")
            r += 1
    if r == r0:
        _cell(ws, r, 1, "불일치 노드 없음")
        r += 1
    ok = sum(1 for x in con["rows"] if not (x[2] or x[5] or x[6]))
    ws.cell(r, 1, f"점검 시점 {len(con['rows'])}개 중 정합 {ok}개, 불일치 {len(con['rows']) - ok}개").font = _font(8)
    r += 2
    ws.cell(r, 1, "3. 시점별 노드 대조(재계산 - 외부)").font = _font(9, True)
    r += 1
    keys = [k for k in ("V", "E", "B", "S") if k in cmp["by_key"]]
    _head(ws, r, ["시점"] + sum([[f"{LABEL[k]} 최대차이", f"{LABEL[k]} 초과노드"] for k in keys], []))
    r += 1
    by = {k: {x[0]: x for x in cmp["by_key"][k]["rows"]} for k in keys}
    for i in sorted(set().union(*[set(v) for v in by.values()])):
        _cell(ws, r, 1, i, "0", align="center")
        for j, k in enumerate(keys):
            x = by[k].get(i)
            _cell(ws, r, 2 + 2 * j, x[2] if x else None, NUM2)
            _cell(ws, r, 3 + 2 * j, x[3] if x else None, "#,##0")
        r += 1
    _finish(ws, [16, 16, 16, 16, 16, 16, 16, 16, 16], landscape=True)

    if disc:
        d = compare_discount(c, disc)
        ws = wb.create_sheet("외부할인계수대조", 2)
        _title(ws, "외부 일별 할인계수(위험할인) 대조",
               f"외부 시트 {d['sheet']}. 최대 상대오차 {d['max_rel']:.2e}, 음(-)의 포워드 구간 외부 {d['neg_ext']}일, 재계산 {d['neg_mine']}일")
        _head(ws, 4, ["일수", "외부 할인계수", "재계산 할인계수", "차이", "외부 포워드", "재계산 포워드", "음(-)의 포워드"])
        for k in range(len(d["day"])):
            r = 5 + k
            _cell(ws, r, 1, int(d["day"][k]), "#,##0", align="center")
            _cell(ws, r, 2, float(d["ext"][k]), "0.000000")
            _cell(ws, r, 3, float(d["mine"][k]), "0.000000")
            _cell(ws, r, 4, f"=C{r}-B{r}", "0.000000;[Red](0.000000);-")
            if k < len(d["f_ext"]):
                _cell(ws, r, 5, float(d["f_ext"][k]), PCT)
                _cell(ws, r, 6, float(d["f_mine"][k]), PCT)
                _cell(ws, r, 7, "Y" if d["f_ext"][k] < 0 else None, align="center")
        _finish(ws, [10, 16, 16, 14, 14, 14, 14])

    ws = wb.create_sheet("외부트리_예외노드", 2)
    _title(ws, "외부 트리 예외 노드(자체 역산 불일치, 전체가치<전환가치, 부채가치<0)", f"최대 {len(con['exceptions'])}건 표시")
    _head(ws, 4, ["시점", "노드(d)", "외부 전체가치", "역산 기대값", "차이", "외부 지분가치", "외부 부채가치", "전환가치"])
    for k, e in enumerate(con["exceptions"]):
        for j, v in enumerate(e):
            _cell(ws, 5 + k, 1 + j, v, "0" if j < 2 else NUM2, align="right")
    _finish(ws, [8, 8, 14, 14, 12, 14, 14, 14], landscape=True)
    return cmp, con
