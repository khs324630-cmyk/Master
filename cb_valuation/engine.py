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
    end: date | None = None          # 기간 행사(언제든지): 행사 시작일 when ~ 종료일 end 사이 모든 노드


@dataclass
class CBInput:
    name: str
    valuation_date: date
    issue_date: date
    maturity_date: date
    face: float                      # 보유 액면총액(평가 시 1좌 권면으로 바꿔 계산)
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
    bootstrap_method: str = "logDF선형"  # logDF선형(테너 사이 포워드 일정, KAP 방식) / 수익률선형
    risky_shift: float = 0.0         # 민감도용 위험할인율 평행이동
    equity_rate: str = "커브 포워드"   # 자본요소 할인과 위험중립확률: 커브 포워드 / 단일 rf
    coupon_anchor: date | None = None  # 이자지급일 기준일(비우면 발행일부터 주기마다)
    put_coupon: bool = True            # 조기상환일과 이자지급일이 겹칠 때 상환 시 당일 이자 수령 여부
    refix_method: str = "경로의존"     # 경로의존(전환가 상태변수) / 노드주가(노드 주가로 단순 조정)
    u_report: float | None = None
    d_report: float | None = None
    p_report: float | None = None
    use_report_tree: bool = False
    puts: list[OptionDate] = field(default_factory=list)
    calls: list[OptionDate] = field(default_factory=list)
    call_ratio: float = 1.0          # 매도청구권 행사가능 비율(액면 대비)
    tree_output: bool = True
    unit: float = 10000.0            # 평가 단위(1좌 권면). 결과, 트리는 1좌 기준
    tree_range: str = ""             # 트리 출력 시점 범위(비우면 전체)
    report: dict = field(default_factory=dict)   # 보고서 결과값(비교용)


def yf(a: date, b: date) -> float:
    return (b - a).days / 365.0


# ---------------------------------------------------------------- 현금흐름
def coupon_dates(c: CBInput) -> list[date]:
    if c.coupon_freq <= 0 or c.coupon_rate == 0:
        return []
    m = 12 // c.coupon_freq
    anchor = c.coupon_anchor or c.issue_date
    k = 0 if c.coupon_anchor else 1
    while anchor + relativedelta(months=m * (k - 1)) > c.issue_date and k > -200:
        k -= 1                       # 기준일 이전 이자지급일까지 거슬러 시작
    out = []
    while True:
        d = anchor + relativedelta(months=m * k)
        if d > c.maturity_date:
            break
        if d > c.issue_date:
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


def option_price(c: CBInput, o: OptionDate, when: date | None = None) -> float:
    if o.price_pct:
        return c.face * o.price_pct
    return redemption_amount(c, when or o.when, o.yld or 0.0)


def option_steps(c: CBInput, tp, lst) -> dict:
    """행사 노드별 행사가격. 기간 행사는 시작일~종료일 모든 노드, 행사가격은 노드 일자 기준 수익률 복리로 계산."""
    out = {}
    for o in lst:
        if o.end:
            s0 = max(1, step_of(c, tp, max(o.when, c.valuation_date)))
            s1 = min(tp.n, step_of(c, tp, o.end))
            for s in range(s0, s1 + 1):
                out[s] = option_price(c, o, c.valuation_date + relativedelta(days=round(s * tp.dt * 365)))
        elif o.when > c.valuation_date:
            out[max(1, step_of(c, tp, o.when))] = option_price(c, o)
    return out


def curves(c: CBInput):
    """(무위험 커브, 위험할인 커브). 커브 미사용 시 단일 수익률을 연속복리로 환산한 수평 커브."""
    def make(pts, cpn, flat, name):
        if c.use_curve and len(pts) >= 1:
            t, r = zip(*sorted(pts))
            if c.curve_type == "현물이자율":
                return Curve.from_spot(t, r, c.rate_mode, name)
            if c.bootstrap_method == "logDF선형":
                return Curve.bootstrap_logdf(t, r, cpn, name)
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
    if c.equity_rate == "단일 rf":   # 자본요소 할인과 p에 단일 무위험이자율(연속복리 환산) 적용
        f_rf = np.full(n, c.rf if c.rate_mode == "연속복리" else math.log(1 + c.rf))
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
    put_at = option_steps(c, tp, c.puts) if puts else {}
    call_at = option_steps(c, tp, c.calls) if calls else {}
    rfx = {step_of(c, tp, x) for x in refix_dates(c)} if refix else set()
    s_conv0 = max(0, step_of(c, tp, c.conv_start)) if c.conv_start > c.valuation_date else 0
    s_conv1 = min(n, step_of(c, tp, c.conv_end))

    # 전환가격 상태 집합
    floor = c.initial_cp * c.refix_floor_pct
    node_refix = bool(rfx) and c.refix_method == "노드주가"
    first_rfx = min(rfx) if rfx else None
    rfx_state = set() if node_refix else rfx      # 경로의존 방식에서만 상태 전이
    cps = {c.current_cp}
    for s in rfx_state:
        j = np.arange(s + 1)
        S = c.stock_price * u ** j * d ** (s - j)
        cps.update(np.clip(S, floor, c.current_cp).round(6).tolist())
    cps = np.array(sorted(cps))
    K = len(cps)
    k0 = int(np.searchsorted(cps, round(c.current_cp, 6)))

    def snap(vals):
        idx = np.searchsorted(cps, np.round(vals, 6))
        return np.clip(idx, 0, K - 1)

    def cp_at(i, S):
        """노드별 적용 전환가격 (m, K). 노드주가 방식은 첫 리픽싱일 이후 max(하한, min(현재 전환가, 노드 주가))."""
        if node_refix and i >= first_rfx:
            return np.clip(S, floor, c.current_cp)[:, None]
        return np.broadcast_to(cps, (len(S), K))

    W = _forward_weights(n, pa, k0, K, c.stock_price, u, d, rfx_state, cps, floor, snap) \
        if record and K > 1 else None
    nodes = {} if record else None

    # 만기
    j = np.arange(n + 1)
    S = c.stock_price * u ** j * d ** (n - j)
    red = maturity_redemption(c) + cpn.get(n, 0.0)
    cpn_ = cp_at(n, S)
    conv_full = c.face * S[:, None] / cpn_ * np.ones((1, K))
    conv = conv_full if (conversion and s_conv1 >= n) else np.zeros((n + 1, K))
    V = np.maximum(conv, red)
    B = np.where(conv > red, 0.0, red)
    idx = _idx(S, n in rfx_state, cps, floor, snap)
    if record:
        nodes[n] = _node(S, cpn_ * np.ones((1, K)), conv_full, None, V, B,
                         np.where(conv > red, CONV, MATURITY), idx, W[n] if W else None)
    V, B = _remap(V, B, idx)

    for i in range(n - 1, -1, -1):
        j = np.arange(i + 1)
        S = c.stock_price * u ** j * d ** (i - j)
        E1 = V - B
        p, df_r, df_b = pa[i], dfr_a[i], dfb_a[i]
        # 역산: 다음 시점(상승, 하락) 노드 가치를 할인. 부채요소는 위험할인, 자본요소는 무위험
        Bc = df_b * (p * B[1:] + (1 - p) * B[:-1]) + cpn.get(i, 0.0) * (i > 0)
        Ec = df_r * (p * E1[1:] + (1 - p) * E1[:-1])
        H = Bc + Ec
        Vn, Bn = H.copy(), Bc.copy()
        code = np.full(H.shape, HOLD)
        cpi = cp_at(i, S)
        conv = c.face * S[:, None] / cpi * np.ones((1, K))
        can_conv = conversion and s_conv0 <= i <= s_conv1
        if i in call_at:   # 발행자는 계속보유가치가 콜가격보다 크면 행사, 보유자는 max(콜가격, 전환가치)
            cp_ = call_at[i] + cpn.get(i, 0.0)
            hit = Vn > cp_
            take = np.maximum(cp_, conv) if can_conv else np.full_like(Vn, cp_)
            Bn = np.where(hit, np.where(take > cp_, 0.0, cp_), Bn)
            Vn = np.where(hit, take, Vn)
            code = np.where(hit, np.where(take > cp_, CONV, CALL), code)
        if i in put_at:
            pp = put_at[i] + cpn.get(i, 0.0) * c.put_coupon
            hit = pp > Vn
            Vn = np.where(hit, pp, Vn)
            Bn = np.where(hit, pp, Bn)
            code = np.where(hit, PUT, code)
        if can_conv:
            hit = conv > Vn
            Vn = np.where(hit, conv, Vn)
            Bn = np.where(hit, 0.0, Bn)
            code = np.where(hit, CONV, code)
        idx = _idx(S, i in rfx_state and i > 0, cps, floor, snap)
        if record:
            nodes[i] = _node(S, cpi * np.ones((1, K)), conv, H, Vn, Bn, code, idx, W[i] if W else None)
        V, B = _remap(Vn, Bn, idx)

    return {"V": float(V[0, k0]), "B": float(B[0, k0]), "tp": tp, "K": K, "nodes": nodes,
            "steps": {"put": put_at, "call": call_at, "refix": sorted(rfx),
                      "conv": (s_conv0, s_conv1), "coupon": cpn}}


def _remap(V, B, idx):
    """V[j,k]: 노드 진입 시 전환가격 상태 k. 리픽싱일이면 조정 후 상태값으로 치환."""
    if idx is None:
        return V, B
    return np.take_along_axis(V, idx, 1), np.take_along_axis(B, idx, 1)


# ---------------------------------------------------------------- 노드 기록
HOLD, CONV, PUT, CALL, MATURITY = 0, 1, 2, 3, 4
CODE_NAME = {HOLD: "보유", CONV: "전환", PUT: "상환청구", CALL: "매도청구", MATURITY: "만기상환"}


def _idx(S, is_refix, cps, floor, snap):
    if not is_refix:
        return None
    return snap(np.minimum(cps[None, :], np.maximum(S[:, None], floor)))


def _node(S, cp, conv, H, V, B, code, idx, w):
    """노드값(1차원). 경로의존 리픽싱이면 진입 상태 분포 w로 가중평균."""
    q = {"cp": cp, "conv": conv, "hold": H, "V": V, "B": B, "code": code}
    out = {"S": S}
    for k, v in q.items():
        if v is None:
            out[k] = None
            continue
        v = np.asarray(v)
        if idx is not None:
            v = np.take_along_axis(v, idx, 1)
        if w is None:
            out[k] = v[:, 0].copy()
        elif k == "code":
            cw = np.stack([(w * (v == cc)).sum(1) for cc in CODE_NAME], 1)
            out[k] = cw.argmax(1)
        else:
            out[k] = (w * v).sum(1)
    out["E"] = out["V"] - out["B"]
    return out


def _forward_weights(n, p, k0, K, S0, u, d, rfx, cps, floor, snap):
    """위험중립 전방확률로 노드별 전환가격 상태 분포(조건부 가중치)."""
    P = np.zeros((1, K))
    P[0, k0] = 1.0
    W = {}
    for i in range(n + 1):
        j = np.arange(i + 1)
        prob = P.sum(1, keepdims=True)
        W[i] = np.divide(P, prob, out=np.zeros_like(P), where=prob > 0).astype(np.float32)
        if i == n:
            break
        if i in rfx and i > 0:
            S = S0 * u ** j * d ** (i - j)
            idx = snap(np.minimum(cps[None, :], np.maximum(S[:, None], floor)))
            Pe = np.zeros_like(P)
            np.add.at(Pe, (np.repeat(j, K), idx.ravel()), P.ravel())
            P = Pe
        Pn = np.zeros((i + 2, K))
        Pn[1:] += p[i] * P
        Pn[:-1] += (1 - p[i]) * P
        P = Pn
    return W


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
def build_trees(c: CBInput) -> dict:
    """모든 노드(0 ~ 만기)의 주가, 전환가격, 전환가치, 보유가치, 전체가치, 자본요소, 부채요소, 행사판단.
    만기 노드부터 거꾸로 역산한 값을 그대로 기록한다."""
    tp = tree_param(c)
    wc = price_tree(c, calls=True, tp=tp, record=True)
    nodes = wc["nodes"]
    r = c.call_ratio if c.calls else 1.0
    if c.calls and r < 1:
        nc = price_tree(c, calls=False, tp=tp, record=True)["nodes"]
        for i, nd in nodes.items():
            for k in ("V", "B", "hold"):
                if nd[k] is not None:
                    nd[k] = r * nd[k] + (1 - r) * nc[i][k]
            nd["E"] = nd["V"] - nd["B"]
    return {"tp": tp, "nodes": nodes, "call_ratio": r, "steps": wc["steps"], "K": wc["K"],
            "dates": [c.valuation_date + relativedelta(days=round(i * tp.dt * 365)) for i in range(tp.n + 1)]}


def bond_schedule(c: CBInput) -> dict:
    """주계약(옵션 없는 사채)과 조기상환청구권의 시점별 가치. 금리가 확정적이므로 노드 구분 없이 시점별 1개 값."""
    tp = tree_param(c)
    n = tp.n
    st = price_tree(c, conversion=False, puts=False, calls=False, refix=False, tp=tp)["steps"]
    put_at = option_steps(c, tp, c.puts)
    fdf = np.exp(-tp.f_rk * tp.dt)
    bond = np.zeros(n + 1)
    bond[n] = maturity_redemption(c) + st["coupon"].get(n, 0.0)
    for i in range(n - 1, -1, -1):
        bond[i] = fdf[i] * bond[i + 1] + st["coupon"].get(i, 0.0) * (i > 0)
    hold, ex, put = np.zeros(n + 1), np.zeros(n + 1), np.zeros(n + 1)
    for i in range(n, -1, -1):
        hold[i] = fdf[i] * put[i + 1] if i < n else 0.0
        if i in put_at:
            ex[i] = max(put_at[i] + st["coupon"].get(i, 0.0) * c.put_coupon - bond[i], 0.0)
        put[i] = max(hold[i], ex[i])
    df = np.concatenate([[1.0], np.cumprod(fdf)])
    return {"bond": bond, "put": put, "hold": hold, "ex": ex, "df": df, "fdf": np.append(fdf, np.nan),
            "rf_fwd": np.append(tp.f_rf, np.nan), "rk_fwd": np.append(tp.f_rk, np.nan),
            "p": np.append(tp.p_arr, np.nan), "coupon": st["coupon"], "put_at": put_at}
