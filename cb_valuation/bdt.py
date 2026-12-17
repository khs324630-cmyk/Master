"""BDT(Black-Derman-Toy) 금리 트리로 주계약, 조기상환권, 수의상환권 평가.

- 노드: 만기일부터 1개월씩 거슬러 올라간 일자(평가기준일 이후)와 평가기준일. 구간 길이는 30/360
- 각 구간의 단기금리(연속복리)는 최하단 r_k와 r_k·exp(2σ_k√dt_k·j), 상승/하락 확률 1/2
- r_k는 노드 일자의 위험할인 할인계수(현물이자율은 경과일/365로 조회, 할인기간 30/360)에 맞도록 구간마다 보정
- 금리 변동성 σ_k: 노드 시점(첫 노드 기준 경과기간)에 해당하는 테너의 변동성(계단형)
"""
from __future__ import annotations

import math
from datetime import date

import numpy as np
from dateutil.relativedelta import relativedelta

from .engine import CBInput, coupon_amt, coupon_dates, curves, maturity_redemption, option_price, yf, yf360


def grid(c: CBInput) -> list[date]:
    out, k = [], 0
    while True:
        d = c.maturity_date - relativedelta(months=k)
        if d <= c.valuation_date:
            break
        out.append(d)
        k += 1
    return [c.valuation_date] + out[::-1]


def node_vols(c: CBInput, ts) -> np.ndarray:
    """구간별 금리 변동성. c.rate_vol_nodes가 있으면 그대로, 아니면 테너별 변동성 표에서 계단형 조회."""
    if c.rate_vol_nodes:
        return np.asarray(c.rate_vol_nodes[: len(ts) - 1], float)
    ten, vol = zip(*sorted(c.rate_vol))
    ten, vol = np.asarray(ten), np.asarray(vol)
    out = []
    for t in ts[1:]:
        x = t - ts[1]                                  # 첫 노드 이후 경과기간
        i = int(np.searchsorted(ten, x - 1e-9))
        out.append(vol[min(i, len(vol) - 1)])
    return np.asarray(out)


def calibrate(c: CBInput):
    """(노드 일자, 누적기간, 구간 길이, 구간별 노드 금리 목록)."""
    ds = grid(c)
    ts = np.array([yf360(c.valuation_date, d) for d in ds])
    dts = np.diff(ts)
    rk = curves(c)[1]
    P = [math.exp(-float(rk.zero(yf(c.valuation_date, d))) * t) for d, t in zip(ds[1:], ts[1:])]
    sig = node_vols(c, ts)
    Q, rates = np.array([1.0]), []
    for dt, s, p in zip(dts, sig, P):
        j = np.arange(len(Q))
        g = np.exp(2 * s * math.sqrt(dt) * j)
        f = lambda rl: (Q * np.exp(-rl * g * dt)).sum() - p
        lo, hi = -1.0, 3.0
        for _ in range(200):                           # 이분법(가격은 r에 단조 감소)
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if f(mid) > 0 else (lo, mid)
        r = (lo + hi) / 2 * g
        rates.append(r)
        d = Q * np.exp(-r * dt) / 2
        Q = np.concatenate([d, [0.0]]) + np.concatenate([[0.0], d])
    return ds, ts, dts, rates, sig


def _near(ds, when):
    return int(np.argmin([abs((d - when).days) for d in ds]))


def value(c: CBInput) -> dict:
    """주계약, 사채+풋, 사채+콜 가치와 조기상환권, 수의상환권(행사비율 적용)."""
    ds, ts, dts, rates, sig = calibrate(c)
    n = len(ds) - 1
    cpn = np.zeros(n + 1)
    for d in coupon_dates(c):
        if d > c.valuation_date:
            cpn[_near(ds, d)] += coupon_amt(c)
    put, call = {}, {}
    for lst, out in ((c.puts, put), (c.calls, call)):
        for o in lst:
            if o.when > c.valuation_date and not o.end:
                out[_near(ds, o.when)] = option_price(c, o)
    red = maturity_redemption(c) + cpn[n]

    def roll(kind):
        V = np.full(n + 1, red)
        for k in range(n - 1, -1, -1):
            r = rates[k]                               # 구간 k(노드 k → k+1)의 노드 금리, 노드 수 k+1
            V = (V[:-1] + V[1:]) / 2 * np.exp(-r * dts[k]) + cpn[k] * (k > 0)
            if k > 0 and kind == "put" and k in put:
                V = np.maximum(V, put[k] + cpn[k] * c.put_coupon)
            if k > 0 and kind == "call" and k in call:
                V = np.minimum(V, call[k] + cpn[k])
        return float(V[0])

    bond = roll(None)
    out = {"주계약(BDT)": bond, "사채+풋(BDT)": roll("put"), "사채+콜(BDT)": roll("call")}
    out["조기상환권(BDT)"] = max(out["사채+풋(BDT)"] - bond, 0.0)
    out["수의상환권(BDT)"] = max(bond - out["사채+콜(BDT)"], 0.0) * (c.call_ratio if c.calls else 1.0)
    out["tree"] = {"dates": ds, "t": ts, "dt": dts, "rates": rates, "vol": sig}
    return out
