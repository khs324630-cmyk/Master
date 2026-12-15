"""전환사채(CB) 공정가치 평가 엔진 - 보유자 관점.

Tsiveriotis-Fernandes(TF) 이항모형.
- 부채요소(현금으로 받는 부분)는 위험할인율(YTM), 주식요소는 무위험이자율(rf)로 할인
- 리픽싱(하향, 하한 있음)은 전환가격을 상태변수로 두는 경로의존 트리로 정확히 반영
- 조기상환청구권(풋), 매도청구권/콜(발행자 또는 지정인, 행사비율), 전환청구기간 반영
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np
from dateutil.relativedelta import relativedelta

from .curve import Curve


# ---------------------------------------------------------------- 입력
@dataclass
class OptionDate:
    when: date
    price_pct: float | None = None   # 액면 대비 상환율(예: 1.0612). 비우면 수익률로 계산
    yld: float | None = None         # 조기상환수익률(YTP) / 매도청구수익률(YTC)


@dataclass
class CBInput:
    name: str
    valuation_date: date
    issue_date: date
    maturity_date: date
    face: float                      # 보유 액면총액
    issue_price_pct: float           # 발행가(액면 대비, 참고)
    coupon_rate: float               # 표면이자율
    coupon_freq: int                 # 연 이자지급횟수(0=무이표)
    guaranteed_yield: float          # 만기보장수익률
    redemption_pct: float | None     # 만기상환율(비우면 만기보장수익률로 계산)
    compounding: int                 # 보장수익률 복리횟수(연)
    stock_price: float
    volatility: float
    dividend_yield: float
    rf: float                        # 무위험이자율
    risky_rate: float                # 위험할인율(YTM, 신용위험 반영)
    initial_cp: float                # 최초 전환가격
    current_cp: float                # 평가일 현재 전환가격
    conv_start: date
    conv_end: date
    refix_floor_pct: float           # 리픽싱 하한(최초 전환가 대비)
    refix_months: int                # 리픽싱 주기(개월, 0=없음)
    refix_start: date | None
    steps_per_year: int
    rate_mode: str = "연속복리"       # 단일 수익률 입력 시 해석: 연복리 / 연속복리
    use_curve: bool = False          # 금리커브 사용
    curve_type: str = "만기수익률"    # 만기수익률(붓스트래핑) / 현물이자율
    rf_curve: list = field(default_factory=list)      # [(만기(년), 수익률)]
    risky_curve: list = field(default_factory=list)
    rf_cpn_months: int = 6           # 국고채 이표주기
    risky_cpn_months: int = 3        # 회사채 이표주기
    risky_shift: float = 0.0         # 민감도용 위험할인율 평행이동
    u_report: float | None = None
    d_report: float | None = None
    p_report: float | None = None
    use_report_tree: bool = False
    puts: list[OptionDate] = field(default_factory=list)
    calls: list[OptionDate] = field(default_factory=list)
    call_ratio: float = 1.0          # 매도청구권 행사가능 비율(액면 대비)
    tree_months: int = 1             # 트리 출력 간격(개월), 0=모든 노드
    tree_output: bool = True
    report: dict = field(default_factory=dict)   # 보고서 결과값(비교용)


def yf(a: date, b: date) -> float:
    return (b - a).days / 365.0


# ---------------------------------------------------------------- 현금흐름
def coupon_dates(c: CBInput) -> list[date]:
    if c.coupon_freq <= 0 or c.coupon_rate == 0:
        return []
    m = 12 // c.coupon_freq
    out, k = [], 1
    while True:
        d = c.issue_date + relativedelta(months=m * k)
        if d > c.maturity_date:
            break
        out.append(d)
        k += 1
    return out


def coupon_amt(c: CBInput) -> float:
    return c.face * c.coupon_rate / c.coupon_freq if c.coupon_freq else 0.0


def redemption_amount(c: CBInput, when: date, yld: float) -> float:
    """보장수익률(복리 m회) 기준 상환금액 = 액면 복리원리금 - 기지급 이자의 복리원리금."""
    m = c.compounding
    t = yf(c.issue_date, when)
    amt = c.face * (1 + yld / m) ** (m * t)
    for d in coupon_dates(c):
        if d <= when:
            amt -= coupon_amt(c) * (1 + yld / m) ** (m * yf(d, when))
    return amt


def maturity_redemption(c: CBInput) -> float:
    if c.redemption_pct:
        return c.face * c.redemption_pct
    return redemption_amount(c, c.maturity_date, c.guaranteed_yield)


def option_price(c: CBInput, o: OptionDate) -> float:
    if o.price_pct:
        return c.face * o.price_pct
    return redemption_amount(c, o.when, o.yld or 0.0)


def curves(c: CBInput):
    """(무위험 커브, 위험할인 커브). 커브 미사용 시 단일 수익률을 연속복리로 환산한 수평 커브."""
    def make(pts, cpn, flat, name):
        if c.use_curve and len(pts) >= 1:
            t, r = zip(*sorted(pts))
            if c.curve_type == "현물이자율":
                return Curve.from_spot(t, r, c.rate_mode, name)
            return Curve.bootstrap(t, r, cpn, name)
        return Curve.flat(flat, c.rate_mode, name)
    rf = make(c.rf_curve, c.rf_cpn_months, c.rf, "무위험")
    rk = make(c.risky_curve, c.risky_cpn_months, c.risky_rate, "위험할인")
    return rf, rk.shift(c.risky_shift) if c.risky_shift else rk


def straight_bond(c: CBInput) -> tuple[float, list[dict]]:
    """주채무가치: 옵션 없는 일반사채 현금흐름을 위험할인율로 할인."""
    rows = []
    for d in coupon_dates(c):
        if d > c.valuation_date:
            rows.append({"일자": d, "구분": "이자", "금액": coupon_amt(c)})
    rows.append({"일자": c.maturity_date, "구분": "만기상환", "금액": maturity_redemption(c)})
    pv = 0.0
    rk = curves(c)[1]
    for r in rows:
        r["기간(년)"] = yf(c.valuation_date, r["일자"])
        r["현물이자율"] = float(rk.zero(r["기간(년)"]))
        r["할인계수"] = float(rk.df(r["기간(년)"]))
        r["현재가치"] = r["금액"] * r["할인계수"]
        pv += r["현재가치"]
    return pv, rows


# ---------------------------------------------------------------- 트리 파라미터
@dataclass
class TreeParam:
    n: int
    dt: float
    u: float
    d: float
    p: float
    u_calc: float
    d_calc: float
    p_calc: float
    f_rf: np.ndarray = None      # 구간별 무위험 포워드이자율(연속복리)
    f_rk: np.ndarray = None      # 구간별 위험할인 포워드이자율(연속복리)
    p_arr: np.ndarray = None     # 구간별 위험중립확률
    curves: tuple = None


def tree_param(c: CBInput) -> TreeParam:
    """CRR 트리. 위험중립확률은 구간별 무위험 포워드이자율로 p_i = (e^((f_i - q)dt) - d)/(u - d)."""
    T = yf(c.valuation_date, c.maturity_date)
    n = max(1, round(T * c.steps_per_year))
    dt = T / n
    rf, rk = curves(c)
    f_rf, f_rk = rf.step_fwd(n, dt), rk.step_fwd(n, dt)
    uc = math.exp(c.volatility * math.sqrt(dt))
    dc = 1 / uc
    g = np.exp((f_rf - c.dividend_yield) * dt)
    pc_arr = (g - dc) / (uc - dc)
    if c.use_report_tree and c.u_report and c.d_report:
        u, d = c.u_report, c.d_report
        p_arr = np.full(n, c.p_report) if c.p_report else (g - d) / (u - d)
    else:
        u, d, p_arr = uc, dc, pc_arr
    return TreeParam(n, dt, u, d, float(p_arr[0]), uc, dc, float(pc_arr[0]),
                     f_rf, f_rk, p_arr, (rf, rk))


def step_of(c: CBInput, tp: TreeParam, when: date) -> int:
    return int(round(yf(c.valuation_date, when) / tp.dt))


def refix_dates(c: CBInput) -> list[date]:
    if c.refix_months <= 0:
        return []
    start = c.refix_start or c.issue_date + relativedelta(months=c.refix_months)
    out, k = [], 0
    while True:
        d = start + relativedelta(months=c.refix_months * k)
        if d >= c.maturity_date or d > c.conv_end:
            break
        if d > c.valuation_date:
            out.append(d)
        k += 1
    return out


# ---------------------------------------------------------------- 이항트리 (TF + 리픽싱 상태변수)
def price_tree(c: CBInput, *, conversion=True, puts=True, calls=True, refix=True,
               tp: TreeParam | None = None, record=None) -> dict:
    """record: 노드값을 기록할 스텝 집합. 기록값은 리픽싱 경로(전환가격 상태)의 조건부 기대값."""
    tp = tp or tree_param(c)
    n, u, d = tp.n, tp.u, tp.d
    pa = tp.p_arr
    dfr_a = np.exp(-tp.f_rf * tp.dt)     # 구간별 할인계수(연속복리 포워드)
    dfb_a = np.exp(-tp.f_rk * tp.dt)

    # 이벤트 → 스텝
    cpn = {}
    for dt_ in coupon_dates(c):
        if dt_ > c.valuation_date:
            s = max(1, step_of(c, tp, dt_))
            cpn[s] = cpn.get(s, 0.0) + coupon_amt(c)
    put_at = {max(1, step_of(c, tp, o.when)): option_price(c, o)
              for o in c.puts if o.when > c.valuation_date} if puts else {}
    call_at = {max(1, step_of(c, tp, o.when)): option_price(c, o)
               for o in c.calls if o.when > c.valuation_date} if calls else {}
    rfx = {step_of(c, tp, x) for x in refix_dates(c)} if refix else set()
    s_conv0 = max(0, step_of(c, tp, c.conv_start)) if c.conv_start > c.valuation_date else 0
    s_conv1 = min(n, step_of(c, tp, c.conv_end))

    # 전환가격 상태 집합
    floor = c.initial_cp * c.refix_floor_pct
    cps = {c.current_cp}
    for s in rfx:
        j = np.arange(s + 1)
        S = c.stock_price * u ** j * d ** (s - j)
        cps.update(np.clip(S, floor, c.current_cp).round(6).tolist())
    cps = np.array(sorted(cps))
    K = len(cps)
    k0 = int(np.searchsorted(cps, round(c.current_cp, 6)))

    def snap(vals):
        idx = np.searchsorted(cps, np.round(vals, 6))
        return np.clip(idx, 0, K - 1)

    shares_per_face = c.face / cps  # 상태별 전환주식수

    # 만기
    j = np.arange(n + 1)
    S = c.stock_price * u ** j * d ** (n - j)
    red = maturity_redemption(c) + cpn.get(n, 0.0)
    conv = np.outer(S, shares_per_face) if (conversion and s_conv1 >= n) else np.zeros((n + 1, K))
    V = np.maximum(conv, red)
    B = np.where(conv > red, 0.0, red)
    rec = {}
    if record and n in record:
        rec[n] = _rec(S, cps, np.outer(S, shares_per_face), None, V, B, np.where(conv > red, CONV, MATURITY),
                      _idx(S, n in rfx, cps, floor, snap))
    V, B = _apply_refix(V, B, S, n in rfx, cps, floor, snap)

    for i in range(n - 1, -1, -1):
        j = np.arange(i + 1)
        S = c.stock_price * u ** j * d ** (i - j)
        E1 = V - B
        p, df_r, df_b = pa[i], dfr_a[i], dfb_a[i]
        Bc = df_b * (p * B[1:] + (1 - p) * B[:-1]) + cpn.get(i, 0.0) * (i > 0)
        Ec = df_r * (p * E1[1:] + (1 - p) * E1[:-1])
        H = Bc + Ec
        Vn, Bn = H.copy(), Bc.copy()
        code = np.full(H.shape, HOLD)
        conv = np.outer(S, shares_per_face)
        can_conv = conversion and s_conv0 <= i <= s_conv1
        if i in call_at:   # 발행자는 계속보유가치가 콜가격보다 크면 행사, 보유자는 max(콜가격, 전환가치)
            cp_ = call_at[i] + cpn.get(i, 0.0)
            hit = Vn > cp_
            take = np.maximum(cp_, conv) if can_conv else np.full_like(Vn, cp_)
            Bn = np.where(hit, np.where(take > cp_, 0.0, cp_), Bn)
            Vn = np.where(hit, take, Vn)
            code = np.where(hit, np.where(take > cp_, CONV, CALL), code)
        if i in put_at:
            pp = put_at[i] + cpn.get(i, 0.0)
            hit = pp > Vn
            Vn = np.where(hit, pp, Vn)
            Bn = np.where(hit, pp, Bn)
            code = np.where(hit, PUT, code)
        if can_conv:
            hit = conv > Vn
            Vn = np.where(hit, conv, Vn)
            Bn = np.where(hit, 0.0, Bn)
            code = np.where(hit, CONV, code)
        is_rfx = i in rfx and i > 0
        if record and i in record:
            rec[i] = _rec(S, cps, conv, H, Vn, Bn, code,
                          _idx(S, is_rfx, cps, floor, snap))
        V, B = _apply_refix(Vn, Bn, S, is_rfx, cps, floor, snap)

    nodes = _expect(rec, n, pa, k0, K, S0=c.stock_price, u=u, d=d, rfx=rfx, cps=cps,
                    floor=floor, snap=snap) if record else None
    return {"V": float(V[0, k0]), "B": float(B[0, k0]), "tp": tp, "K": K, "nodes": nodes,
            "steps": {"put": put_at, "call": call_at, "refix": sorted(rfx),
                      "conv": (s_conv0, s_conv1), "coupon": cpn}}


# ---------------------------------------------------------------- 노드 기록
HOLD, CONV, PUT, CALL, MATURITY = 0, 1, 2, 3, 4
CODE_NAME = {HOLD: "보유", CONV: "전환", PUT: "상환청구", CALL: "매도청구", MATURITY: "만기상환"}


def _idx(S, is_refix, cps, floor, snap):
    if not is_refix:
        return None
    return snap(np.minimum(cps[None, :], np.maximum(S[:, None], floor)))


def _rec(S, cps, conv, H, V, B, code, idx):
    """유효 전환가 상태 기준 배열을 노드 진입 상태 기준으로 바꿔 저장."""
    m = len(S)
    q = {"cp": np.broadcast_to(cps, (m, len(cps))).astype(float),
         "conv": conv if conv is not None else np.full((m, len(cps)), np.nan),
         "hold": H if H is not None else np.full((m, len(cps)), np.nan),
         "V": V, "B": B, "code": code}
    if idx is not None:
        q = {k: np.take_along_axis(np.asarray(v), idx, 1) for k, v in q.items()}
    return q


def _expect(rec, n, p, k0, K, S0, u, d, rfx, cps, floor, snap):
    """전방 확률(위험중립)로 상태분포를 구해 노드별 조건부 기대값 계산."""
    P = np.zeros((1, K))
    P[0, k0] = 1.0
    out = {}
    for i in range(n + 1):
        j = np.arange(i + 1)
        S = S0 * u ** j * d ** (i - j)
        if i in rec:
            q = rec[i]
            prob = P.sum(1)
            w = np.divide(P, prob[:, None], out=np.zeros_like(P), where=prob[:, None] > 0)
            node = {"S": S, "prob": prob}
            for k in ("cp", "conv", "hold", "V", "B"):
                node[k] = (w * np.nan_to_num(q[k])).sum(1) if not np.isnan(q[k]).all() else None
            cw = np.stack([(w * (q["code"] == cc)).sum(1) for cc in CODE_NAME], 1)
            node["code"] = cw.argmax(1)
            node["code_w"] = cw.max(1)
            out[i] = node
        if i == n:
            break
        if i in rfx and i > 0:   # 리픽싱 후 상태로 확률 이동
            idx = snap(np.minimum(cps[None, :], np.maximum(S[:, None], floor)))
            Pe = np.zeros_like(P)
            np.add.at(Pe, (np.repeat(j, K), idx.ravel()), P.ravel())
            P = Pe
        Pn = np.zeros((i + 2, K))
        Pn[1:] += p[i] * P
        Pn[:-1] += (1 - p[i]) * P
        P = Pn
    return out


def _apply_refix(V, B, S, is_refix, cps, floor, snap):
    """V[j,k]: 노드 진입 시 전환가격 상태 k → 리픽싱일이면 새 전환가 상태값으로 치환."""
    if not is_refix:
        return V, B
    new_cp = np.minimum(cps[None, :], np.maximum(S[:, None], floor))
    idx = snap(new_cp)
    return np.take_along_axis(V, idx, 1), np.take_along_axis(B, idx, 1)


# ---------------------------------------------------------------- 평가 종합
def _blend_call(c: CBInput, **kw) -> dict:
    """매도청구권이 액면의 일부에만 행사 가능한 경우 가중평균."""
    with_call = price_tree(c, calls=True, **kw)
    if not c.calls or c.call_ratio >= 1:
        return with_call
    no_call = price_tree(c, calls=False, **kw)
    r = c.call_ratio
    return {**with_call, "V": r * with_call["V"] + (1 - r) * no_call["V"],
            "B": r * with_call["B"] + (1 - r) * no_call["B"]}


def valuate(c: CBInput) -> dict:
    tp = tree_param(c)
    sb, cf = straight_bond(c)
    bond_tree = price_tree(c, conversion=False, puts=False, calls=False, refix=False, tp=tp)
    bond_put = price_tree(c, conversion=False, puts=True, calls=False, refix=False, tp=tp)
    no_call = price_tree(c, calls=False, tp=tp)
    total = _blend_call(c, tp=tp)
    no_refix = _blend_call(c, refix=False, tp=tp)

    put_val = bond_put["V"] - sb   # 트리 이산화 차이는 상환가치에 흡수(합계 일치)
    conv_val = no_call["V"] - bond_put["V"]
    call_val = total["V"] - no_call["V"]
    res = {
        "주채무가치": sb,
        "주채무가치(트리)": bond_tree["V"],
        "상환가치(조기상환청구권)": put_val,
        "전환가치(전환권)": conv_val,
        "매도청구권가치": call_val,
        "복합금융상품가치": total["V"],
        "리픽싱 효과": total["V"] - no_refix["V"],
        "부채요소(TF)": total["B"],
        "자본요소(TF)": total["V"] - total["B"],
        "패리티(현재 전환가치)": c.face / c.current_cp * c.stock_price,
        "전환가능주식수": c.face / c.current_cp,
        "만기상환금액": maturity_redemption(c),
    }
    return {"res": res, "tp": tp, "cf": cf, "steps": total["steps"], "K": total["K"]}


def sensitivity(c: CBInput, vol_shocks=(-0.10, -0.05, 0, 0.05, 0.10),
                rate_shocks=(-0.01, -0.005, 0, 0.005, 0.01)) -> dict:
    from dataclasses import replace
    grid = []
    for dr in rate_shocks:
        row = []
        for dv in vol_shocks:
            cc = replace(c, volatility=max(0.01, c.volatility + dv),
                         risky_shift=dr, use_report_tree=False)
            row.append(_blend_call(cc)["V"])
        grid.append(row)
    return {"vol": vol_shocks, "rate": rate_shocks, "grid": grid}


# ---------------------------------------------------------------- 트리 출력용
def tree_steps(c: CBInput, tp: TreeParam) -> list[int]:
    """출력할 스텝: 매 N개월 + 리픽싱, 조기상환, 매도청구일 + 평가일, 만기."""
    if c.tree_months <= 0 and tp.n <= 200:
        return list(range(tp.n + 1))
    m = c.tree_months if c.tree_months > 0 else 1
    st, k = {0, tp.n}, 1
    while True:
        dd = c.valuation_date + relativedelta(months=m * k)
        if dd >= c.maturity_date:
            break
        st.add(step_of(c, tp, dd))
        k += 1
    for o in c.puts + c.calls:
        if c.valuation_date < o.when <= c.maturity_date:
            st.add(step_of(c, tp, o.when))
    st.update(step_of(c, tp, x) for x in refix_dates(c))
    return sorted(x for x in st if 0 <= x <= tp.n)


def build_trees(c: CBInput) -> dict:
    """노드별 주가, 전환가격, 전환가치, 상환가치, 주채무가치, 보유가치, 복합금융상품가치, 부채/자본요소, 행사판단."""
    tp = tree_param(c)
    rec = set(tree_steps(c, tp))
    wc = price_tree(c, calls=True, tp=tp, record=rec)
    nodes = wc["nodes"]
    r = c.call_ratio if c.calls else 1.0
    if c.calls and r < 1:
        nc = price_tree(c, calls=False, tp=tp, record=rec)["nodes"]
        for i, nd in nodes.items():
            for k in ("V", "B", "hold"):
                if nd[k] is not None:
                    nd[k] = r * nd[k] + (1 - r) * nc[i][k]
    sb = price_tree(c, conversion=False, puts=False, calls=False, refix=False, tp=tp, record=rec)["nodes"]
    st = wc["steps"]
    red = maturity_redemption(c)
    for i, nd in nodes.items():
        nd["bond"] = sb[i]["V"]
        amt = red if i == tp.n else st["put"].get(i)
        nd["put"] = None if amt is None else np.full(i + 1, amt + st["coupon"].get(i, 0.0))
        nd["E"] = nd["V"] - nd["B"]
        nd["date"] = c.valuation_date + relativedelta(days=round(i * tp.dt * 365))
    return {"tp": tp, "nodes": nodes, "call_ratio": r, "steps": st}
