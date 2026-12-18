"""평가보고서 PDF에서 계약조건과 평가 파라미터를 추출한다.

키워드 사전 방식: 키워드가 있는 줄(없으면 다음 줄)에서 형식에 맞는 값을 찾는다.
모든 추출값은 페이지와 원문을 함께 남겨 감사인이 대조할 수 있게 한다.
"""
from __future__ import annotations

import re
from datetime import date

from dateutil.relativedelta import relativedelta

# ---------------------------------------------------------------- 값 파서
DATE_RE = re.compile(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?")
PCT_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*%")
AMT_RE = re.compile(r"(-?\d{1,3}(?:,\d{3})+|-?\d+)(\.\d+)?\s*(억\s*원|억|백만\s*원|천\s*원|원)?")
DEC_RE = re.compile(r"(?<![\d,])(\d+\.\d{2,})(?![\d,%])")
MONTH_RE = re.compile(r"(\d+)\s*개월")
UNIT_RE = re.compile(r"단위\s*[:：]?\s*(백만\s*원|천\s*원|억\s*원|원)")
MULT = {"억원": 1e8, "억": 1e8, "백만원": 1e6, "천원": 1e3, "원": 1.0}


def _dates(s):
    out = []
    for y, m, d in DATE_RE.findall(s):
        try:
            out.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass
    return out


def _strip(s):
    return PCT_RE.sub(" ", DATE_RE.sub(" ", s))


def _pct(s):
    m = PCT_RE.search(s)
    return float(m.group(1)) / 100 if m else None


def _amount(s, page_unit=1.0, need_unit=False):
    """금액: 콤마가 있거나 단위가 붙은 숫자만 인정. 괄호는 음수."""
    neg = re.match(r"[^\d]*?\(\s*(\d{1,3}(?:,\d{3})+)\s*\)", s)
    if neg:
        return -float(neg.group(1).replace(",", "")) * page_unit
    for m in AMT_RE.finditer(_strip(MONTH_RE.sub(" ", s))):
        num, dec, unit = m.group(1), m.group(2) or "", m.group(3)
        if "," not in num and not unit:
            continue
        if need_unit and not unit and page_unit == 1.0 and "," not in num:
            continue
        v = float(num.replace(",", "") + dec)
        mult = MULT[unit.replace(" ", "")] if unit else page_unit
        return v * mult
    return None


def _ratio(s):
    """u, d, p 등 소수 계수. 백분율이면 비율로 환산."""
    m = DEC_RE.search(_strip(s))
    if m:
        return float(m.group(1))
    return _pct(s)


def _months(s):
    m = (re.search(r"매\s*(\d+)\s*개월", s) or re.search(r"(\d+)\s*개월\s*(?:마다|단위|주기|간격)", s)
         or MONTH_RE.search(s))
    if m:
        return int(m.group(1))
    if "분기" in s:
        return 3
    if "반기" in s:
        return 6
    return None


def _date(s):
    d = _dates(s)
    return d[0] if d else None


def _date2(s):
    d = _dates(s)
    return d[1] if len(d) > 1 else None


def _date_last(s):
    d = _dates(s)
    return d[-1] if d else None


PARSERS = {"d": _date, "d2": _date2, "de": _date_last, "p": _pct, "n": _amount, "r": _ratio, "m": _months}


# ---------------------------------------------------------------- 필드 사전
# (키, 항목명, 파서, 키워드(우선순위 순), 조건)
SPEC = [
    ("valuation_date", "평가기준일", "d", ["평가기준일", "평가 기준일", "기준일자", "평가일"]),
    ("issue_date", "발행일", "d", ["사채발행일", "발행일", "납입일"]),
    ("maturity_date", "만기일", "d", ["사채만기일", "만기일", "상환기일", "만기"]),
    ("face", "보유 액면총액", "n", ["보유 액면", "평가대상 금액", "권면총액", "권면 총액", "액면총액", "사채의 권면", "발행금액", "발행총액"]),
    ("issue_price_pct", "발행가(액면 대비)", "p", ["발행가액", "발행가"]),
    ("coupon_rate", "표면이자율", "p", ["표면이자율", "표면금리", "표면이율", "쿠폰"]),
    ("coupon_months", "이자지급 주기(개월)", "m", ["이자지급방법", "이자지급 방법", "이자지급기일", "이자지급"]),
    ("guaranteed_yield", "만기보장수익률", "p", ["만기보장수익률", "만기 보장 수익률", "보장수익률", "보장이율", "만기이자율", "만기수익률"]),
    ("redemption_pct", "만기상환율(액면 대비)", "p", ["만기상환율", "만기 상환율", "만기상환금액", "원금의"]),
    ("stock_price", "기초자산 주가", "n", ["평가기준일 주가", "평가기준일 종가", "기준주가", "기초자산 가격", "기초자산가격", "현재 주가", "현재주가", "보통주 종가", "종가", "주가"]),
    ("volatility", "변동성", "p", ["주가변동성", "주가 변동성", "역사적 변동성", "변동성"]),
    ("dividend_yield", "배당수익률", "p", ["배당수익률", "배당률"]),
    ("rf", "무위험이자율(rf)", "p", ["무위험이자율", "무위험 이자율", "무위험수익률", "무위험 수익률", "무위험할인율"]),
    ("risky_rate", "위험할인율(YTM)", "p", ["위험조정할인율", "위험 조정 할인율", "위험할인율", "신용위험 반영 할인율", "신용위험조정", "YTM", "회사채 수익률", "할인율"]),
    ("initial_cp", "최초 전환가격", "n", ["최초 전환가액", "최초 전환가격", "최초전환가액", "발행 당시 전환가액", "발행시 전환가액", "행사가격", "전환가액", "전환가격"]),
    ("current_cp", "현재 전환가격", "n", ["조정 후 전환가액", "조정후 전환가액", "현재 전환가액", "현재 전환가격", "조정된 전환가액", "변경 후 전환가액", "평가기준일 현재 전환가"]),
    ("conv_start", "전환청구 시작일", "d", ["전환청구기간", "전환청구 기간", "전환 청구기간", "전환청구가능기간", "행사시작일"]),
    ("conv_end", "전환청구 종료일", "de", ["전환청구기간", "전환청구 기간", "전환 청구기간", "전환청구가능기간", "행사종료일"]),
    ("refix_floor_pct", "리픽싱 하한(최초 전환가 대비)", "p", ["최저조정가액", "최저 조정가액", "조정 하한", "리픽싱 하한", "최저한도", "최저 한도"]),
    ("refix_months", "리픽싱 주기(개월)", "m", ["리픽싱 주기", "전환가액 조정주기", "전환가액 조정 주기", "시가하락에 따른 전환가액 조정", "전환가액의 조정", "전환가액 조정", "전환가격의 조정", "전환가격 조정", "리픽싱"]),
    ("u_report", "주가상승계수(u, 보고서)", "r", ["주가상승계수", "상승계수", "상승배수", "상승비율", "주가상승률", "상승폭"]),
    ("d_report", "주가하락계수(d, 보고서)", "r", ["주가하락계수", "하락계수", "하락배수", "하락비율", "주가하락률", "하락폭"]),
    ("p_report", "위험중립확률(p, 보고서)", "r", ["위험중립확률", "주가상승확률", "상승확률"]),
    ("put_start", "조기상환 시작일", "d", ["조기상환청구기간", "조기상환 청구기간", "조기상환청구권 행사기간", "조기상환기일", "조기상환일", "조기상환청구권"]),
    ("put_months", "조기상환 주기(개월)", "m", ["조기상환청구기간", "조기상환 청구기간", "조기상환청구권 행사기간", "조기상환청구권", "조기상환"]),
    ("put_yield", "조기상환수익률(YTP)", "p", ["조기상환수익률", "조기상환 수익률", "YTP"]),
    ("call_start", "매도청구 시작일", "d", ["매도청구권 행사기간", "매도청구기간", "매도청구 기간", "콜옵션 행사기간", "매도청구권"]),
    ("call_end", "매도청구 종료일", "d2", ["매도청구권 행사기간", "매도청구기간", "매도청구 기간", "콜옵션 행사기간", "매도청구권"]),
    ("call_months", "매도청구 주기(개월)", "m", ["매도청구권 행사기간", "매도청구기간", "매도청구 기간", "콜옵션 행사기간", "매도청구권"]),
    ("call_yield", "매도청구수익률(YTC)", "p", ["매도청구수익률", "매도청구 수익률", "콜옵션 수익률", "YTC"]),
    ("call_ratio", "매도청구권 행사비율(액면 대비)", "p", ["매도청구권 행사비율", "매도청구 비율", "매도청구권 행사한도", "매도청구 한도", "콜옵션 행사비율"]),
]

REPORT_SPEC = [
    ("주채무가치", ["주채무가치", "주채무 가치", "일반사채가치", "일반사채 가치", "주계약가치", "주계약 가치"]),
    ("상환가치(조기상환청구권)", ["조기상환청구권 가치", "조기상환청구권가치", "상환청구권 가치", "풋옵션 가치", "상환가치"]),
    ("전환가치(전환권)", ["전환권 가치", "전환권가치", "전환가치"]),
    ("매도청구권가치", ["매도청구권 가치", "매도청구권가치", "콜옵션 가치"]),
    ("복합금융상품가치", ["복합금융상품 가치", "복합금융상품가치", "전환사채 공정가치", "공정가치", "평가금액"]),
]


REPORT_HEAD = [("주채무가치", ["채권가치", "주채무가치", "일반사채가치", "주계약가치"]),
               ("상환가치(조기상환청구권)", ["풋옵션가치", "조기상환청구권가치", "상환가치"]),
               ("전환가치(전환권)", ["전환권가치", "전환가치"]),
               ("매도청구권가치", ["콜옵션가치", "매도청구권가치"]),
               ("복합금융상품가치", ["공정가치", "평가가격", "복합금융상품가치"])]


def _report_table(lines):
    """평가결과 요약 표: '평가가격 (10,000원 기준)' 다음 줄 항목명, 그 아래 'N원' 값 줄. 반환 ({항목: 값}, 기준금액, 페이지, 원문)."""
    for i, (pno, ln, _, _) in enumerate(lines):
        m = re.search(r"\(\s*([\d,]+)\s*원\s*기준\s*\)", ln)
        if not m:
            continue
        base = float(m.group(1).replace(",", ""))
        for j in range(i + 1, min(i + 4, len(lines))):
            head = lines[j][1].replace(" ", "")
            if "공정가치" not in head and "평가가격" not in head:
                continue
            cols = []
            for item, kws in REPORT_HEAD:
                pos = min((head.find(k) for k in kws if k in head), default=-1)
                if pos >= 0:
                    cols.append((pos, item))
            cols = [it for _, it in sorted(cols)]
            for k in range(j + 1, min(j + 5, len(lines))):
                nums = re.findall(r"(\(?-?[\d,]+(?:\.\d+)?\)?)\s*원", lines[k][1])
                if len(nums) >= len(cols) >= 2:
                    vals = [float(x.strip("()").replace(",", "")) * (-1 if x.startswith("(") else 1)
                            for x in nums[-len(cols):]]
                    return dict(zip(cols, vals)), base, pno, f"{ln} / {lines[j][1]} / {lines[k][1]}"
    return None


_NUMTOK = re.compile(r"\(?-?[\d,]+(?:\.\d+)?\s*(?:%|원|억\s*원|천\s*원|백만\s*원)?\)?")


def _kw_re(k):
    return re.compile(r"\s*".join(re.escape(ch) for ch in k.replace(" ", "")), re.I)


# ---------------------------------------------------------------- 텍스트
def read_pdf(path):
    """페이지별 (본문 텍스트, 표 행 리스트)."""
    pages = []
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            for p in pdf.pages:
                rows = []
                for t in p.extract_tables():
                    for row in t:
                        cells = [re.sub(r"\s+", " ", c or "").strip() for c in row]
                        if any(cells):
                            rows.append(" | ".join(c for c in cells if c))
                pages.append((p.extract_text() or "", rows))
    except ImportError:
        from pypdf import PdfReader
        pages = [(p.extract_text() or "", []) for p in PdfReader(path).pages]
    if sum(len(t.strip()) for t, _ in pages) < 50:
        raise ValueError("PDF에서 텍스트를 읽을 수 없습니다(스캔 이미지 PDF). 텍스트 PDF로 받거나 OCR 후 사용하세요.")
    return pages


def _lines(pages):
    """표 행을 먼저(구조가 정확), 본문 줄을 뒤에 둔다. (페이지, 문장, 단위, 표여부)"""
    tbl, txt = [], []
    for pno, (text, rows) in enumerate(pages, 1):
        unit, page_unit = 1.0, 1.0
        m = UNIT_RE.search(text)
        if m:
            page_unit = MULT[m.group(1).replace(" ", "")]
        for r in rows:
            tbl.append((pno, r, page_unit, True))
        for ln in text.splitlines():
            m = UNIT_RE.search(ln)
            if m:
                unit = MULT[m.group(1).replace(" ", "")]
            if ln.strip():
                txt.append((pno, ln.strip(), unit, False))
    return tbl + txt


# 보고서에 없을 수 있는 항목(없으면 기본값 또는 해당 없음)
OPTIONAL = {"issue_price_pct", "redemption_pct", "dividend_yield", "u_report", "d_report", "p_report",
            "coupon_months", "call_start", "call_end", "call_months", "call_yield", "call_ratio",
            "put_start", "put_months", "put_yield"}

EXCLUDE = {
    "risky_rate": "무위험",
    "initial_cp": "조정\\s*후|조정된|현재|변경\\s*후",
    "stock_price": "전환|상승|하락|행사",
    "face": "주식|주가",
    "issue_date": "로부터|이후",
    "maturity_date": "로부터|보장|수익률",
}


def _find(lines, keywords, parser, unit_ok=False, check=None, exclude=None):
    """키워드 우선순위대로 후보 수집. 같은 줄(표 행 포함) 값이 있으면 그것만, 없으면 앞뒤 줄 값.
    반환: (값, 페이지, 원문) 리스트."""
    f = PARSERS[parser]
    ex = re.compile(exclude) if exclude else None
    strong, weak = [], []

    def parse(src, unit):
        if parser == "n":
            return _amount(src, unit if unit_ok else 1.0)
        return f(src)

    for k in keywords:
        rx = _kw_re(k)
        for i, (pno, ln, unit, is_tbl) in enumerate(lines):
            m = rx.search(ln)
            if not m and not is_tbl and len(k) >= 6:
                # 항목명이 셀 안에서 줄바꿈된 경우: 숫자를 뺀 앞뒤 줄을 이어 붙여 키워드 확인
                win = [x for x in lines[i:i + 3] if not x[3] and x[0] == pno]
                label = " ".join(_NUMTOK.sub(" ", x[1]) for x in win)
                if rx.match(label.strip()) and not (ex and ex.search(label)):
                    for x in win[1:]:
                        v = parse(x[1], x[2])
                        if v is not None and (check is None or check(v)):
                            weak.append((v, pno, " / ".join(x[1] for x in win)))
                            break
                continue
            if not m or (ex and ex.search(ln)):
                continue
            v = parse(ln[m.end():], unit)
            if v is not None and (check is None or check(v)):
                strong.append((v, pno, ln))
                continue
            if is_tbl:
                continue
            for j in (i - 1, i + 1, i + 2):   # 셀 줄바꿈으로 값이 위아래 줄에 있는 경우
                if 0 <= j < len(lines) and not lines[j][3] and lines[j][0] == pno:
                    v = parse(lines[j][1], lines[j][2])
                    if v is not None and (check is None or check(v)):
                        weak.append((v, pno, f"{ln} / {lines[j][1]}"))
                        break
    return strong or weak


# ---------------------------------------------------------------- 옵션 일정 표
def _schedule_rows(lines):
    """조기상환/매도청구 표: 같은 줄에 날짜와 100% 이상 상환율이 있는 행."""
    rows, ctx = [], None
    for pno, ln, _, _ in lines:
        if re.search(r"조\s*기\s*상\s*환|풋\s*옵션|Put", ln, re.I):
            ctx = "조기상환청구권"
        elif re.search(r"매\s*도\s*청\s*구|콜\s*옵션|Call", ln, re.I):
            ctx = "매도청구권"
        elif re.search(r"리\s*픽\s*싱|전\s*환\s*가\s*액\s*조\s*정|평\s*가\s*결\s*과", ln):
            ctx = None
        if not ctx:
            continue
        ds = _dates(ln)
        ps = [float(x) / 100 for x in PCT_RE.findall(ln)]
        ps = [p for p in ps if 1.0 <= p < 1.5]
        if len(ds) == 1 and ps:
            rows.append((ctx, ds[0], ps[-1], pno, ln))
    return rows


def _gen(kind, start, end, months, yld):
    out, k = [], 0
    while start and months:
        d = start + relativedelta(months=months * k)
        if d > end:
            break
        out.append((kind, d, None, yld))
        k += 1
    return out


# ---------------------------------------------------------------- 메인
def extract(path) -> dict:
    lines = _lines(read_pdf(path))
    found, log = {}, []

    def take(key, label, cands, kind):
        vals = []
        for v, *_ in cands:
            if v not in vals:
                vals.append(v)
        if cands:
            v, pno, txt = cands[0]
            v = round(v, 10) if isinstance(v, float) else v
            found[key] = v
            alt = ", ".join(_fmt(x, kind) for x in vals[1:4])
            log.append({"key": key, "label": label, "value": v, "kind": kind, "page": pno, "text": txt,
                        "alt": alt, "status": "확인필요" if len(vals) > 1 else "인식"})
        else:
            log.append({"key": key, "label": label, "value": None, "kind": kind,
                        "status": "미기재" if key in OPTIONAL or key.startswith("report:") else "미인식"})

    checks = {
        "stock_price": lambda v: 10 <= v < 1e8, "initial_cp": lambda v: 10 <= v < 1e8,
        "current_cp": lambda v: 10 <= v < 1e8, "face": lambda v: v >= 1e6,
        "volatility": lambda v: 0.01 < v < 3, "rf": lambda v: 0 <= v < 0.3,
        "risky_rate": lambda v: 0 < v < 1, "refix_floor_pct": lambda v: 0.3 <= v <= 1,
        "redemption_pct": lambda v: 1 <= v < 2, "issue_price_pct": lambda v: 0.5 <= v <= 1.5,
        "u_report": lambda v: 1 < v < 2, "d_report": lambda v: 0 < v < 1,
        "p_report": lambda v: 0 < v < 1, "call_ratio": lambda v: 0 < v <= 1,
        "refix_months": lambda v: 0 < v <= 12, "put_months": lambda v: 0 < v <= 12,
        "call_months": lambda v: 0 < v <= 12,
    }
    for key, label, parser, kws in SPEC:
        kind = {"d2": "d", "de": "d", "m": "i"}.get(parser, parser)
        take(key, label, _find(lines, kws, parser, check=checks.get(key), exclude=EXCLUDE.get(key)), kind)

    # 매도청구 한도 문구: "권면총액의 30%를 한도로"
    if found.get("call_ratio") is None:
        for pno, ln, _, _ in lines:
            m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*를?\s*한\s*도", ln)
            if m and re.search(r"매\s*도\s*청\s*구|콜", ln):
                found["call_ratio"] = float(m.group(1)) / 100
                for e in log:
                    if e.get("key") == "call_ratio":
                        e.update(value=found["call_ratio"], page=pno, text=ln, status="인식")
                break

    # 이름
    for pno, ln, _, _ in lines:
        m = re.search(r"제\s*\d+\s*회.{0,40}?전환사채", ln)
        if m:
            found["name"] = re.sub(r"\s+", " ", m.group(0))
            break
    found.setdefault("name", "전환사채")

    # 보고서 결과: 평가결과 요약 표(1좌 기준 금액)를 우선 사용
    report = {}
    face = found.get("face") or 0
    tbl = _report_table(lines)
    if tbl:
        vals, base, pno, txt = tbl
        for item, _ in REPORT_SPEC:
            v = vals.get(item)
            if v is None and item in ("상환가치(조기상환청구권)", "매도청구권가치"):
                v = 0.0                       # 표에 열이 없으면 해당 옵션 없음
            v = round(v * 10000 / base, 2) if v is not None else None
            log.append({"key": "report:" + item, "label": "보고서 " + item, "value": v, "kind": "n", "page": pno,
                        "text": txt, "alt": f"{base:,.0f}원 기준 표, 1좌(10,000원) 기준으로 환산" if base != 10000 else "",
                        "status": "인식" if v is not None else "미기재"})
            if v is not None:
                report[item] = v
    for item, kws in (REPORT_SPEC if not tbl else []):
        cands = _find(lines, kws, "n", unit_ok=True, check=lambda v: abs(v) >= 1000)
        cands = [c for c in cands if not face or abs(c[0]) <= face * 3]
        take("report:" + item, "보고서 " + item, cands, "n")
        if cands:   # 총액으로 기재된 경우 1좌(10,000원) 기준으로 환산
            v = cands[0][0]
            report[item] = round(v * 10000 / face, 2) if face and abs(v) > 1e6 else v
            log[-1]["status"] = "확인필요"
            log[-1]["alt"] = "요약 표 미인식, 본문 금액을 1좌(10,000원) 기준으로 환산" 

    curve = _curves(lines, log)
    found["_continuous"] = any(re.search(r"연\s*속\s*복\s*리", ln) for _, ln, _, _ in lines)
    found["_curve"] = bool(curve)
    found["_spot"] = bool(curve) and any(re.search(r"SPOT\s*(RATE\s*)?CURVE|Spot\s*Curve|현물이자율\s*곡선", ln, re.I) for _, ln, _, _ in lines)
    found["_refix_text"] = any(re.search(r"리\s*픽\s*싱|전환가[액격]\s*의?\s*조정|시가\s*하락", ln) for _, ln, _, _ in lines)
    cl = _clauses(lines)
    if "매도청구권" in cl and not found.get("call_start"):
        found["call_start"] = cl["매도청구권"][0]
    vals, notes = _assemble(found, log)
    if "매도청구권" in cl:   # 평가기관 발행정보 표의 콜조항: 전환가치 기준 행사(콜 시작일이 전환청구 시작일보다 빠르면 결과 차이 큼)
        vals["call_rule"] = "전환가치"
        notes["call_rule"] = "콜조항 표 형식 보고서: 노드 전환가치가 콜가격을 넘으면 행사하는 것으로 가정, 질의서 확인"
        vals["call_type"], vals["call_sep_method"], vals["call_deduct"] = "별도", "발행자접근", "Y"
        notes["call_type"] = "콜옵션은 전환사채가치를 기초로 한 별도 파생상품으로 평가(내재로 바꾸면 트리 안에서 행사)"
        notes["call_sep_method"] = "발행자 접근법: 지분분 무위험, 부채분 위험할인"
        notes["call_deduct"] = "보유자 가치에서 차감"
    opts = _options(found, lines, log)
    return {"values": vals, "notes": notes, "opts": opts, "report": report, "log": log, "curve": curve}


def _fmt(v, kind):
    if isinstance(v, date):
        return f"{v:%Y-%m-%d}"
    if kind == "p":
        return f"{v:.4%}"
    if isinstance(v, float) and abs(v) < 10:
        return f"{v:.6f}"
    return f"{v:,.0f}"


def _assemble(f, log):
    """추출값 + 기본값으로 입력 시트 값 구성. 기본값 사용 시 비고에 표시."""
    v, notes = {}, {}

    def put(key, val, default=None, why="미인식, 기본값"):
        if val is None:
            val = default
            notes[key] = why if default is not None else "미인식, 입력 필요"
        else:
            notes[key] = "PDF 추출"
        v[key] = val

    for k in ("name", "valuation_date", "issue_date", "maturity_date", "face", "stock_price",
              "volatility", "rf", "risky_rate", "initial_cp", "u_report", "d_report", "p_report"):
        put(k, f.get(k))
    for k in ("u_report", "d_report", "p_report"):
        if f.get(k) is None:
            notes[k] = "보고서 미기재(선택)"
    put("issue_price_pct", f.get("issue_price_pct"), 1.0)
    put("coupon_rate", f.get("coupon_rate"), 0.0)
    if f.get("coupon_rate"):
        put("coupon_freq", 12 // f["coupon_months"] if f.get("coupon_months") else None, 4, "분기 지급 가정")
    else:
        put("coupon_freq", None, 0, "표면이자 없음")
    put("guaranteed_yield", f.get("guaranteed_yield"), 0.0)
    put("redemption_pct", f.get("redemption_pct"))
    if f.get("redemption_pct") is None:
        notes["redemption_pct"] = "만기보장수익률로 계산"
    put("compounding", None, 4, "분기복리 가정")
    put("dividend_yield", f.get("dividend_yield"), 0.0)
    v["rate_mode"] = "연속복리"
    notes["rate_mode"] = "보고서에 연속복리 명시" if f.get("_continuous") else "연속복리 가정, 보고서 할인방식 확인"
    v["use_curve"] = "Y" if f.get("_curve") else "N"
    notes["use_curve"] = "PDF 금리표 인식" if f.get("_curve") else "금리표 미인식, 단일 수익률 적용(금리커브 시트 입력 시 Y)"
    if f.get("_spot"):
        v["curve_type"], notes["curve_type"] = "현물이자율", "보고서에 SPOT(현물이자율) 커브로 기재"
    else:
        v["curve_type"], notes["curve_type"] = "만기수익률", "만기수익률로 보고 붓스트래핑, 현물이자율 표이면 변경"
    v["rf_cpn_months"], notes["rf_cpn_months"] = 6, "국고채 6개월 가정"
    v["risky_cpn_months"], notes["risky_cpn_months"] = 3, "회사채 3개월 가정"
    v["bootstrap_method"], notes["bootstrap_method"] = "logDF선형", "테너 사이 포워드 일정 가정"
    put("current_cp", f.get("current_cp"), f.get("initial_cp"), "최초 전환가격 적용")
    iss, mat = f.get("issue_date"), f.get("maturity_date")
    put("conv_start", f.get("conv_start"), iss + relativedelta(years=1) if iss else None, "발행일+1년 가정")
    put("conv_end", f.get("conv_end"), mat - relativedelta(months=1) if mat else None, "만기 1개월 전 가정")
    if f.get("_refix_text"):
        put("refix_floor_pct", f.get("refix_floor_pct"), 0.7, "70% 가정")
        put("refix_months", f.get("refix_months"), 3, "3개월 가정")
    else:
        put("refix_floor_pct", f.get("refix_floor_pct"), 0.0, "리픽싱 조항 없음")
        put("refix_months", f.get("refix_months"), 0, "보고서에 리픽싱(전환가액 조정) 문구 없음, 리픽싱 없음으로 적용")
    v["refix_start"] = None
    notes["refix_start"] = "발행일+주기"
    put("steps_per_year", None, 365, "일별 노드")
    has_tree = f.get("u_report") and f.get("d_report")
    v["use_report_tree"] = "Y" if has_tree else "N"
    notes["use_report_tree"] = "보고서 u,d 인식" if has_tree else "u,d 미인식, 변동성으로 계산"
    v["tree_output"], v["equity_rate"], v["refix_method"], v["put_coupon"] = "Y", "커브 포워드", "경로의존", "Y"
    put("call_ratio", f.get("call_ratio"), 1.0 if f.get("call_start") else 0.0,
        "보고서에 행사비율 미기재, 100% 가정. 계약서 확인 필요" if f.get("call_start") else "미인식, 기본값")
    return v, notes


def _clauses(lines):
    """평가기관 발행정보 표의 '풋조항/콜조항 | 행사기간 | A부터 B까지 매 N개월마다(또는 언제든지)' + 다음 행 '행사가격 | 연 x%'."""
    out = {}
    for i, (pno, ln, _, _) in enumerate(lines):
        m = re.search(r"(풋|콜)\s*조항", ln)
        if not m or "행사기간" not in ln:
            continue
        kind = "조기상환청구권" if m.group(1) == "풋" else "매도청구권"
        d = _dates(ln)
        if len(d) < 2 or kind in out:
            continue
        yld = None
        for _, nx, _, _ in lines[i + 1:i + 3]:
            if "행사가격" in nx and "%" in nx:
                yld = _pct(nx.split("행사가격", 1)[1])
                break
        anytime = "언제든" in ln
        mo = _months(ln) if not anytime else None
        out[kind] = (d[0], d[1], mo, yld, anytime, pno, ln)
    return out


def _options(f, lines, log):
    rows = _schedule_rows(lines)
    cl = _clauses(lines)
    opts = []
    for kind in ("조기상환청구권", "매도청구권"):
        if kind in cl:
            start, end, mo, yld, anytime, pno, ln = cl[kind]
            gen = [(kind, start, None, yld, end)] if anytime else _gen(kind, start, end, mo or 3, yld)
            opts += gen
            log.append({"label": f"{kind} 일정(발행조건 표)", "value": len(gen), "kind": "i", "page": pno, "text": ln,
                        "alt": "언제든지: 행사종료일 입력" if anytime else f"매 {mo or 3}개월",
                        "status": "인식" if yld is not None else "확인필요"})
            continue
        tbl = [r for r in rows if r[0] == kind]
        if len(tbl) >= 2:
            seen = set()
            for k, d, p, pno, ln in tbl:
                if d not in seen:
                    seen.add(d)
                    opts.append((k, d, p, None))
            log.append({"label": f"{kind} 일정(표)", "value": len(seen), "kind": "i", "page": tbl[0][3],
                        "text": tbl[0][4], "alt": "", "status": "인식"})
            continue
        pre = "put" if kind.startswith("조기") else "call"
        start, months, yld = f.get(pre + "_start"), f.get(pre + "_months"), f.get(pre + "_yield")
        mat = f.get("maturity_date")
        end = f.get(pre + "_end") if pre == "call" else None
        end = end or (mat - relativedelta(days=1) if mat else None)
        gen = _gen(kind, start, end, months or 3, yld) if start and end and yld is not None else []
        opts += gen
        log.append({"label": f"{kind} 일정(생성)", "value": len(gen), "kind": "i",
                    "status": "확인필요" if gen else "미기재",
                    "text": "시작일, 주기, 수익률로 일정 생성" if gen else "일정 미인식, 옵션일정 시트 직접 입력"})
    return opts


# ---------------------------------------------------------------- 금리 표
TENOR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(Months?|Years?|M|Y|개월|년)(?![a-zA-Z가-힣])", re.I)
NUM_RE = re.compile(r"(?<![\d.])(\d{1,3}\.\d{2,4})\s*%?")
RF_LBL = re.compile(r"국\s*고|무\s*위\s*험|국\s*채")
RK_LBL = re.compile(r"회\s*사\s*채|할\s*인|신\s*용|위\s*험\s*조\s*정|B{1,3}[+-]?|A{1,3}[+-0]?|C{1,3}[+-]?|\bD\b")


def _tenor(num, unit):
    x = float(num)
    return x / 12 if unit.upper() in ("M", "개월") or unit.lower().startswith("month") else x


def _curves(lines, log):
    """만기별 금리 표 인식. 가로형(헤더에 만기, 행에 국고채/회사채)과 세로형(행마다 만기, 국고채, 회사채)."""
    rf, rk, src = {}, {}, None
    for i, (pno, ln, _, _) in enumerate(lines):
        ten = TENOR_RE.findall(ln)
        if len(ten) >= 3:                      # 가로형 헤더
            tenors = [_tenor(a, b) for a, b in ten]
            for pno2, ln2, _, _ in lines[i + 1:i + 12]:
                if pno2 != pno:
                    break
                vals = [float(x) for x in NUM_RE.findall(TENOR_RE.sub(" ", ln2))]
                if len(vals) < len(tenors):
                    continue
                vals = [round(v / 100, 8) for v in vals[-len(tenors):]]
                tgt = rf if RF_LBL.search(ln2) else rk if RK_LBL.search(ln2) else None
                if tgt is not None and not set(tenors) & set(tgt):   # 만기 구간이 여러 표로 나뉜 경우 이어 붙임
                    tgt.update(zip(tenors, vals))
                    src = src or (pno, ln + " / " + ln2)
    if not (rf and rk):                         # 세로형
        rows = []
        for i, (pno, ln, _, _) in enumerate(lines):
            m = TENOR_RE.match(ln.strip())
            vals = [round(float(x) / 100, 8) for x in NUM_RE.findall(TENOR_RE.sub(" ", ln, count=1))]
            if m and len(vals) >= 2:
                rows.append((i, pno, _tenor(*m.groups()), vals[:2], ln))
        if len(rows) >= 3:
            hdr = " ".join(x[1] for x in lines[max(0, rows[0][0] - 3):rows[0][0]])
            a, b = RF_LBL.search(hdr), RK_LBL.search(hdr)
            rf_first = not (a and b) or a.start() < b.start()
            rf = {t: v[0 if rf_first else 1] for _, _, t, v, _ in rows}
            rk = {t: v[1 if rf_first else 0] for _, _, t, v, _ in rows}
            src = (rows[0][1], rows[0][4])
    if not (rf and rk):
        log.append({"label": "금리커브", "value": None, "kind": "i", "status": "미기재",
                    "text": "만기별 금리 표 미인식, 금리커브 시트 직접 입력"})
        return None
    ts = sorted(set(rf) | set(rk))
    log.append({"label": "금리커브(만기 수)", "value": len(ts), "kind": "i", "page": src[0], "text": src[1],
                "status": "확인필요", "alt": "만기수익률/현물이자율 구분과 이표주기 확인"})
    return [(t, rf.get(t), rk.get(t)) for t in ts]
