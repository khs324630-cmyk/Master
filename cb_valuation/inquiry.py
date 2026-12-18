"""보고서 금액과 재계산 결과가 다를 때 평가기관에 보낼 질의서 시트.

1. 항목별 차이
2. 가정 변경 시나리오: 평가기관마다 다른 계산 관행을 하나씩 바꿔 재계산하여 차이를 얼마나 설명하는지 표시
3. 질의 사항: 차이 항목별 질의 문안, 재계산 근거 수치, 회신란
"""
from __future__ import annotations

from dataclasses import replace

from .engine import _blend_call, maturity_redemption, straight_bond, tree_param
from .xlio import NUM2, PCT, REPORT_ITEMS, SUM_FILL, _cell, _finish, _font, _head, _title

ITEMS = REPORT_ITEMS


def _scenarios(c):
    """(이름, 변경 내용, 변경된 입력). 현재 입력에 해당하는 것만."""
    out = []
    if c.u_report and c.d_report:
        if c.use_report_tree:
            out.append(("CRR u,d 적용", "보고서 u,d 대신 변동성과 노드 간격으로 계산", replace(c, use_report_tree=False)))
        else:
            out.append(("보고서 u,d,p 적용", "보고서에 기재된 주가상승/하락계수, 위험중립확률 사용", replace(c, use_report_tree=True)))
    if c.equity_rate == "단일 rf":
        out.append(("자본요소 커브 포워드", "자본요소 할인과 p에 무위험 커브 구간별 포워드 적용", replace(c, equity_rate="커브 포워드")))
    else:
        out.append(("자본요소 단일 rf", "자본요소 할인과 p에 단일 무위험이자율 적용", replace(c, equity_rate="단일 rf")))
    if c.step_days:
        out.append(("일간 노드", "노드 간격 1일(연 365회)", replace(c, step_days=0, steps_per_year=365)))
    else:
        out.append(("주간 노드", "노드 간격 7일", replace(c, step_days=7)))
        out.append(("월간 노드", "연 12회 노드", replace(c, steps_per_year=12)))
    other = "ACT/365" if c.day_count == "30/360" else "30/360"
    out.append((f"할인기간 {other}", f"할인기간 일수계산을 {other}로 변경", replace(c, day_count=other)))
    if c.use_curve:
        e = "수평" if c.curve_extrap == "선형" else "선형"
        out.append((f"단기구간 {e} 연장", f"첫 테너 이전 금리를 {e}으로 연장", replace(c, curve_extrap=e)))
        if c.curve_type != "현물이자율":
            b = "수익률선형" if c.bootstrap_method == "logDF선형" else "logDF선형"
            out.append((f"붓스트래핑 {b}", f"테너 사이 보간을 {b}으로 변경", replace(c, bootstrap_method=b)))
    if c.refix_months > 0 or c.cp_schedule:
        out.append(("리픽싱 미반영", "전환가격 조정 없음", replace(c, refix_months=0, cp_schedule=[])))
        if c.refix_months > 0 and not c.cp_schedule:
            r = "노드주가" if c.refix_method == "경로의존" else "경로의존"
            out.append((f"리픽싱 {r}", f"리픽싱 반영 방식을 {r}로 변경", replace(c, refix_method=r)))
            t = "상하향" if c.refix_type == "하향" else "하향"
            out.append((f"리픽싱 {t}", f"리픽싱 방향을 {t}으로 변경", replace(c, refix_type=t)))
    if c.puts:
        out.append(("조기상환청구권 제외", "조기상환청구권 미반영", replace(c, puts=[])))
    if c.calls:
        out.append(("매도청구권 제외", "매도청구권 미반영", replace(c, calls=[])))
        if c.call_type == "별도":
            out.append(("매도청구권 내재 평가", "복합상품 안에서 발행자가 행사하는 것으로 평가", replace(c, call_type="내재")))
            for m, why in (("발행자접근", "지분분 무위험, 부채분 위험할인"), ("제3자접근", "행사가격을 전환확률로 배분"),
                           ("가중할인", "전환사채 자본, 부채 비중 가중 할인율")):
                if m != c.call_sep_method:
                    out.append((f"별도 매도청구권 {m}", why, replace(c, call_sep_method=m)))
        else:
            out.append(("매도청구권 별도 평가", "제3자 지정 매도청구권을 별도 파생상품으로 평가", replace(c, call_type="별도")))
            r_ = "보유가치" if c.call_rule == "전환가치" else "전환가치"
            out.append((f"매도청구 판단 {r_} 기준", f"노드 {'계속보유가치' if r_ == '보유가치' else '전환가치'}가 콜가격보다 크면 행사",
                        replace(c, call_rule=r_)))
            if c.call_ratio < 1:
                out.append(("매도청구 행사비율 100%", "액면 전부 매도청구 가능", replace(c, call_ratio=1.0)))
    return out


def _value(c):
    tp = tree_param(c)
    if c.call_type == "별도" and c.call_deduct and c.calls:
        from .engine import price_tree
        r = price_tree(c, calls=False, tp=tp, sep_call=True)
        return straight_bond(c)[0], r["V"] - c.call_ratio * r["C"]
    return straight_bond(c)[0], _blend_call(c, tp=tp)["V"]


def needs_inquiry(c, res, tol=1.0) -> list:
    return [k for k in ITEMS if k in c.report and k in res and abs(res[k] - c.report[k]) > tol]


def write_inquiry(wb, c, res, tp, log=None, tol=1.0, K=1, max_cost=5e8):
    """c: 1좌 기준 입력, res: valuate 결과. 보고서 금액과 tol(원) 넘게 다른 항목이 있을 때만 작성."""
    diff = needs_inquiry(c, res, tol)
    checks = _checks(c, res)
    if not diff and not checks:
        return None
    ws = wb.create_sheet("질의서", 1)
    _title(ws, f"{c.name} 평가기관 질의서",
           f"평가기준일 {c.valuation_date:%Y-%m-%d}, 1좌({c.face:,.0f}원) 기준. 재계산 결과와 보고서 금액의 차이(허용오차 {tol:,.0f}원)에 대한 질의 및 원인 분석")
    r = 4
    ws.cell(r, 1, "1. 결과 차이").font = _font(9, True)
    r += 1
    _head(ws, r, ["항목", "보고서", "재계산", "차이(재계산-보고서)", "차이율", "판정"])
    r += 1
    for k in ITEMS:
        if k not in c.report or k not in res:
            continue
        tot = k == "복합금융상품가치"
        fill = SUM_FILL if tot else None
        _cell(ws, r, 1, k, bold=tot, fill=fill, size=9 if tot else 8)
        _cell(ws, r, 2, round(c.report[k], 2), NUM2, tot, fill)
        _cell(ws, r, 3, round(res[k], 2), NUM2, tot, fill)
        _cell(ws, r, 4, f"=C{r}-B{r}", NUM2, tot, fill)
        _cell(ws, r, 5, f'=IF(B{r}=0,"",D{r}/B{r})', PCT, tot, fill)
        _cell(ws, r, 6, "차이" if k in diff else "일치", None, tot, fill, align="center")
        r += 1

    # 2. 시나리오
    r += 1
    ws.cell(r, 1, "2. 가정 변경 시나리오(한 가지씩 바꿔 재계산, 차이 원인 추정)").font = _font(9, True)
    r += 1
    _head(ws, r, ["시나리오", "변경 내용", "주채무가치", "복합금융상품가치", "보고서 대비 차이", "기준 대비 변동"])
    r += 1
    rep_v = c.report.get("복합금융상품가치")
    base_b, base_v = res["주채무가치"], res["복합금융상품가치"]
    heavy = tp.n * tp.n * K > max_cost   # 노드와 리픽싱 상태가 많으면 트리 시나리오 생략(주채무 시나리오만)
    rows = [("기준(현재 입력)", "재계산 결과", base_b, base_v)]
    for name, desc, cc in _scenarios(c):
        try:
            if heavy:
                b, v = straight_bond(cc)[0], None
            else:
                b, v = _value(cc)
        except Exception as e:     # 시나리오 하나가 실패해도 질의서는 작성
            rows.append((name, f"계산 불가: {e}", None, None))
            continue
        rows.append((name, desc, b, v))
    r0 = r
    for name, desc, b, v in rows:
        base = name.startswith("기준")
        fill = SUM_FILL if base else None
        _cell(ws, r, 1, name, bold=base, fill=fill)
        _cell(ws, r, 2, desc, fill=fill)
        _cell(ws, r, 3, None if b is None else round(b, 2), NUM2, base, fill)
        _cell(ws, r, 4, None if v is None else round(v, 2), NUM2, base, fill)
        _cell(ws, r, 5, f'=IF(D{r}="","",D{r}-{rep_v})' if rep_v is not None else None, NUM2, base, fill)
        _cell(ws, r, 6, f'=IF(D{r}="","",D{r}-D{r0})', NUM2, base, fill)
        r += 1
    if heavy:
        ws.cell(r, 1, f"노드 {tp.n:,}단계로 트리 시나리오는 생략(주채무가치만 재계산)").font = _font(8)
        r += 1
    best = None
    if rep_v is not None:
        cand = [x for x in rows[1:] if x[3] is not None]
        if cand:
            best = min(cand, key=lambda x: abs(x[3] - rep_v))
            if abs(best[3] - rep_v) >= 0.9 * abs(base_v - rep_v):   # 차이를 10% 이상 줄이는 경우만 제시
                best = None
    bond_best = None
    if "주채무가치" in c.report:
        cand = [x for x in rows[1:] if x[2] is not None]
        if cand:
            bond_best = min(cand, key=lambda x: abs(x[2] - c.report["주채무가치"]))
            if abs(bond_best[2] - c.report["주채무가치"]) >= abs(base_b - c.report["주채무가치"]) - 0.005:
                bond_best = None

    # 3. 질의 사항
    r += 1
    ws.cell(r, 1, "3. 질의 사항").font = _font(9, True)
    r += 1
    _head(ws, r, ["No", "항목", "차이(1좌)", "질의 내용", "재계산 근거", "평가기관 회신"])
    r += 1
    qs = _questions(c, res, tp, diff, best, bond_best, rep_v, log) + checks + _call_checks(c, res, rows)
    for i, (item, d, q, basis) in enumerate(qs, 1):
        _cell(ws, r, 1, i, "0", align="center")
        _cell(ws, r, 2, item)
        _cell(ws, r, 3, None if d is None else round(d, 2), NUM2)
        _cell(ws, r, 4, q).alignment = _wrap()
        _cell(ws, r, 5, basis).alignment = _wrap()
        _cell(ws, r, 6, None).alignment = _wrap()
        ws.row_dimensions[r].height = max(30, 12 * (1 + max(len(q), len(basis)) // 55))
        r += 1
    _finish(ws, [26, 34, 16, 60, 48, 30], landscape=True)
    return ws


def _checks(c, res):
    """보고서 금액 차이와 무관하게 확인이 필요한 입력 조건."""
    from .engine import redemption_amount
    out = []
    ratio = c.stock_price / c.current_cp if c.current_cp else 0
    if ratio > 5 or 0 < ratio < 0.2:
        out.append(("전환가격", None,
                    f"평가기준일 주가 {c.stock_price:,.0f}원과 전환가격 {c.current_cp:,.0f}원의 차이가 {ratio:,.1f}배입니다. "
                    "액면분할, 액면병합, 무상증자 등에 따른 전환가격(및 전환가능 주식수) 조정이 반영되었는지 확인해 주시기 바랍니다.",
                    f"패리티(1좌 기준) {res.get('패리티(현재 전환가치)', 0):,.2f}원, 전환가능주식수(1좌) {res.get('전환가능주식수', 0):,.4f}주"))
    if c.redemption_pct and c.guaranteed_yield:
        calc = redemption_amount(c, c.maturity_date, c.guaranteed_yield) / c.face
        if abs(calc - c.redemption_pct) > 1e-4:
            out.append(("만기상환율", None,
                        f"적용한 만기상환율 {c.redemption_pct:.4%}가 만기보장수익률 {c.guaranteed_yield:.2%}(연 {c.compounding}회 복리, "
                        f"기지급 표면이자 차감)로 계산한 {calc:.4%}와 다릅니다. 계약서상 만기상환율과 산정 근거를 확인해 주시기 바랍니다.",
                        f"만기상환금액 차이(1좌) {(c.redemption_pct - calc) * c.face:,.2f}원"))
    if c.equity_rate == "단일 rf" and not c.rf and not c.rf_curve:
        out.append(("무위험이자율", None,
                    "평가 자료에 무위험이자율이 없어 전환가치를 0% 무위험이자율로 계산했습니다. 적용한 무위험이자율(국고채 등)을 제시해 주시기 바랍니다.",
                    "입력 시트 무위험이자율(rf) 칸 또는 금리커브 시트 무위험 열 입력 후 재계산"))
    return out


def _period(lst, word):
    """옵션 일정 요약: 기간 행사(언제든지)는 시작일~종료일, 지정일은 횟수와 첫날~마지막날."""
    if not lst:
        return f"{word}일 없음"
    if any(o.end for o in lst):
        return ", ".join(f"{o.when:%Y-%m-%d} ~ {o.end:%Y-%m-%d} 언제든지" if o.end else f"{o.when:%Y-%m-%d}" for o in lst)
    ds = sorted(o.when for o in lst)
    return f"{word}일 {len(ds)}회({ds[0]:%Y-%m-%d} ~ {ds[-1]:%Y-%m-%d})"


def _call_checks(c, res, rows):
    """매도청구 관련 확인 사항. rows: 시나리오 결과 [(이름, 설명, 주채무, 복합)]."""
    out = []
    if c.calls and c.call_type != "별도":
        first = min(o.when for o in c.calls)
        if first < c.conv_start:
            out.append(("매도청구 행사기간", None,
                        f"매도청구(콜) 행사 시작일 {first:%Y-%m-%d}이 전환청구 시작일 {c.conv_start:%Y-%m-%d}보다 빠릅니다. "
                        "전환청구 전에 콜을 행사하면 보유자는 전환하지 못하고 콜가격만 받게 되어 전환권 가치가 대부분 사라집니다. "
                        "콜 행사 통지 후 전환청구 허용 여부, 매도청구 대상(발행회사 또는 지정인)과 행사가능 비율, "
                        "트리에서 콜 행사 판단 기준(계속보유가치 또는 전환가치 비교)을 확인해 주시기 바랍니다.",
                        f"행사 판단 {c.call_rule} 기준 재계산 {res['복합금융상품가치']:,.2f}원, "
                        f"매도청구권 제외 시 {res['복합금융상품가치'] - res['매도청구권가치']:,.2f}원"))
    rep = c.report
    keys = ("주채무가치", "전환가치(전환권)", "복합금융상품가치")
    if c.calls and all(k in rep for k in keys):
        x = rep["주채무가치"] + rep["전환가치(전환권)"]
        tol = max(1.0, 5e-4 * abs(x))
        hit = [(n, v) for n, _, _, v in rows if v is not None and abs(v - x) <= tol]
        opt = rep["복합금융상품가치"] - x
        if hit and abs(opt) > tol:
            n, v = min(hit, key=lambda h: abs(h[1] - x))
            out.append(("보고서 가치 구성", opt,
                        f"보고서 채권가치와 전환권가치의 합 {x:,.2f}원이 풋, 콜을 반영한 전환사채 재계산가치({n}) {v:,.2f}원과 같습니다. "
                        f"보고서는 이 금액에 풋옵션가치와 콜옵션가치({opt:,.2f}원)를 다시 가감하여 공정가치 {rep['복합금융상품가치']:,.2f}원을 산출한 것으로 보입니다. "
                        "전환권가치 산정에 사용한 전환사채 트리가 풋, 콜을 이미 반영하였는지(이중 반영 여부), 풋, 콜옵션가치의 산정 모형(채권 이자율 트리)과 "
                        "콜옵션가치 산정식을 확인해 주시기 바랍니다.",
                        f"재계산 전환사채가치(트리) {v:,.2f}원 - 보고서 채권가치 {rep['주채무가치']:,.2f}원 = {v - rep['주채무가치']:,.2f}원"
                        f"(보고서 전환권가치 {rep['전환가치(전환권)']:,.2f}원)"))
    return out


def _wrap():
    from openpyxl.styles import Alignment
    return Alignment(wrap_text=True, vertical="top")


def _questions(c, res, tp, diff, best, bond_best, rep_v, log):
    qs = []
    d = lambda k: res[k] - c.report[k]
    pk, ck = "상환가치(조기상환청구권)", "전환가치(전환권)"
    split = ""
    if pk in c.report and ck in c.report and (pk in diff or ck in diff):
        both = d(pk) + d(ck)
        if abs(both) < 0.1 * max(abs(d(pk)), abs(d(ck))):
            split = (f" 상환가치와 전환가치 합계 차이는 {both:,.2f}원으로 작아, 두 항목의 구분(배분) 방식 차이로 보입니다"
                     + (" (보고서 상환가치 0원: 조기상환청구권을 전환권과 함께 표시했을 가능성)" if c.report[pk] == 0 else ""))
    if "주채무가치" in diff:
        sb, cf = straight_bond(c)
        last = cf[-1]
        basis = (f"만기상환금액 {maturity_redemption(c):,.2f}원(액면 대비 {maturity_redemption(c) / c.face:.4%}), "
                 f"만기 위험할인 현물이자율 {last['현물이자율']:.4%}(연속복리), 할인기간 {last['기간(년)']:.4f}년({c.day_count}), "
                 f"할인계수 {last['할인계수']:.6f}")
        if bond_best:
            basis += f". '{bond_best[0]}' 적용 시 {bond_best[2]:,.2f}원으로 보고서와 가장 가까움"
        qs.append(("주채무가치", d("주채무가치"),
                   "주계약(옵션 제외 일반사채) 가치 산정에 적용한 할인율 커브(신용등급, 커브 기준일, 만기수익률 원자료), "
                   "붓스트래핑 방식(이표주기, 보간 방법, 단기구간 처리), 할인기간 일수계산 및 만기상환금액 산정 근거를 제시해 주시기 바랍니다.",
                   basis))
    if "상환가치(조기상환청구권)" in diff:
        basis = (_period(c.puts, "조기상환")
                 + f", 상환가치 = (사채+조기상환청구권) - 주채무가치, 조기상환일 이자 {'포함' if c.put_coupon else '미포함'}." + split)
        qs.append(("상환가치(조기상환청구권)", d("상환가치(조기상환청구권)"),
                   "조기상환청구권 행사일, 행사일별 조기상환율(조기상환수익률 복리방식, 1년 미만 기간 처리), 행사일의 노드 반영 방식 및 "
                   "조기상환청구권 가치 산정식(사채와 결합한 가치에서 주채무가치 차감 여부)을 확인해 주시기 바랍니다.", basis))
    if "전환가치(전환권)" in diff:
        basis = (f"변동성 {c.volatility:.2%}, 노드 {tp.n:,}개(간격 {tp.dt:.6f}년), u {tp.u:.6f}, d {tp.d:.6f}, "
                 f"p(첫 구간) {tp.p:.6f}, 자본요소 할인 {c.equity_rate}, 전환가격 {c.current_cp:,.0f}원")
        if c.refix_months > 0 or c.cp_schedule:
            basis += f", 리픽싱 {'확정 일정' if c.cp_schedule else c.refix_method + ' ' + c.refix_type}(하한 {c.refix_floor_pct:.0%})"
        basis += "." + split if split else ""
        qs.append(("전환가치(전환권)", d("전환가치(전환권)"),
                   "변동성 산정 근거(대상 기간, 연환산 일수, 동종기업 여부), 이항트리 노드 수와 주가상승/하락계수, 위험중립확률, "
                   "자본요소 할인에 적용한 무위험이자율(커브 포워드 또는 단일 이자율), 리픽싱 반영 방식(경로별, 노드주가, 예상 전환가격 등)과 "
                   "전환청구기간의 노드 반영을 확인해 주시기 바랍니다.", basis))
    for k in ("매도청구권가치", "별도 매도청구권가치"):
        if k in diff:
            basis = (f"행사비율 {c.call_ratio:.0%}, 평가 방식 {c.call_type}, 행사 판단 {c.call_rule} 기준, " + _period(c.calls, "매도청구")
                     + (", 별도 평가는 매도청구권 제외 복합상품가치를 기초로 한 미국형 옵션(가치비중 할인)" if c.call_type == "별도" else ""))
            qs.append((k, d(k),
                       "매도청구권(콜옵션)의 행사 주체(발행회사 또는 제3자 지정), 행사가능 비율, 평가 방식(복합상품 안에서 행사 또는 별도 파생상품), "
                       "매도청구가격 산정 및 행사 판단 기준, 보고서 금액의 부호(보유자 차감 또는 발행자 자산)를 확인해 주시기 바랍니다.", basis))
    if "복합금융상품가치" in diff:
        basis = f"재계산 {res['복합금융상품가치']:,.2f}원, 보고서 {rep_v:,.2f}원"
        if best:
            basis += f". 시나리오 중 '{best[0]}' 적용 시 {best[3]:,.2f}원으로 보고서와 가장 가까움(차이 {best[3] - rep_v:,.2f}원)"
        q = "복합금융상품 전체 가치 차이에 대하여 위 항목별 질의 외에 평가에 반영한 추가 조건(이자 지급, 상환할증, 행사 제한 등)이 있는지 확인해 주시기 바랍니다."
        if best:
            q = f"보고서 금액은 '{best[0]}'({best[1]}) 가정에서 재계산값과 가장 가깝습니다. 해당 가정의 적용 여부와 근거를 제시해 주시기 바랍니다. " + q
        qs.append(("복합금융상품가치", d("복합금융상품가치"), q, basis))
    from .xlio import FIELDS
    key = {f[1]: f[0] for f in FIELDS if f[1]}
    for e in log or []:
        if e.get("status") in ("미인식", "확인필요"):
            v = getattr(c, key[e["label"]], e.get("value")) if e["label"] in key else e.get("value")
            v = f"{v:%Y-%m-%d}" if hasattr(v, "year") else (f"{v:,.6g}" if isinstance(v, (int, float)) else v)
            what = (f"보고서에 '{e['label']}' 항목이 기재되어 있지 않습니다" if e["status"] == "미인식"
                    else f"보고서의 '{e['label']}' 항목은 해석이 필요합니다")
            qs.append((e["label"], None, f"{what}. 평가에 적용한 값과 근거를 제시해 주시기 바랍니다.",
                       f"재계산 적용값: {v}" + (f" (보고서 원문: {e['text']})" if e.get("text") else "")))
    return qs
