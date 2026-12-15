"""금리커브: 만기수익률 붓스트래핑, 연속복리 현물이자율, 기간별 포워드이자율."""
from __future__ import annotations

import math

import numpy as np


class Curve:
    """연속복리 현물이자율(zero rate) 커브. 사이 구간은 현물이자율 선형보간, 바깥은 수평 연장."""

    def __init__(self, t, z, name="", src=None):
        o = np.argsort(t)
        self.t = np.asarray(t, float)[o]
        self.z = np.asarray(z, float)[o]
        self.name = name
        self.src = src or []        # 붓스트래핑 내역(표시용)

    # ---------------------------------------------------------- 생성
    @classmethod
    def flat(cls, rate, mode="연속복리", name=""):
        z = rate if mode == "연속복리" else math.log(1 + rate)
        return cls([1.0], [z], name)

    @classmethod
    def from_spot(cls, tenors, rates, mode="연속복리", name=""):
        z = [r if mode == "연속복리" else math.log(1 + r) for r in rates]
        return cls(tenors, z, name)

    @classmethod
    def bootstrap(cls, tenors, par, cpn_months=3, name=""):
        """만기수익률(이표채 수익률, 연 12/cpn_months회 이표)을 붓스트래핑.
        이표주기 이하 만기는 할인채로 보고 DF = 1/(1 + y·t).
        이표일마다 1 = Σ(y·h·DF_i) + (1 + y·h)·DF_n 으로 순차 계산."""
        tenors = np.asarray(tenors, float)
        par = np.asarray(par, float)
        h = cpn_months / 12
        rows = []
        ts, zs = [], []
        for t, y in zip(tenors, par):
            if t < h - 1e-9:
                df = 1 / (1 + y * t)
                ts.append(t)
                zs.append(-math.log(df) / t)
                rows.append((t, y, df, zs[-1], "할인채"))
        grid = np.arange(1, int(round(tenors.max() / h)) + 1) * h
        dfs = []
        for t in grid:
            y = float(np.interp(t, tenors, par))
            df = (1 - y * h * sum(dfs)) / (1 + y * h)
            dfs.append(df)
            ts.append(t)
            zs.append(-math.log(df) / t)
            tag = "입력" if np.isclose(tenors, t).any() else "보간"
            rows.append((t, y, df, zs[-1], tag))
        return cls(ts, zs, name, sorted(rows))

    # ---------------------------------------------------------- 조회
    def zero(self, t):
        return np.interp(t, self.t, self.z)

    def df(self, t):
        t = np.asarray(t, float)
        return np.exp(-self.zero(t) * t)

    def fwd(self, t1, t2):
        """t1~t2 구간 연속복리 포워드이자율 = (z2·t2 - z1·t1) / (t2 - t1)."""
        return (self.zero(t2) * t2 - self.zero(t1) * t1) / (t2 - t1)

    def step_fwd(self, n, dt):
        """트리 각 구간 [i·dt, (i+1)·dt]의 포워드이자율 배열(길이 n)."""
        t = np.arange(n + 1) * dt
        lt = self.zero(t) * t
        return np.diff(lt) / dt

    def shift(self, dr):
        c = Curve(self.t, self.z + dr, self.name, self.src)
        return c
