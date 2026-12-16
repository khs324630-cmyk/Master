import math

import numpy as np

from cb_valuation.curve import Curve

T = [0.25, 0.5, 0.75, 1, 1.5, 2, 2.5, 3, 5]
Y = [0.072, 0.076, 0.079, 0.082, 0.085, 0.088, 0.090, 0.092, 0.096]


def test_bootstrap_reprices_par_bonds():
    cv = Curve.bootstrap(T, Y, cpn_months=3)
    h = 0.25
    for t, y in zip(T, Y):
        grid = np.arange(1, round(t / h) + 1) * h
        price = sum(y * h * cv.df(x) for x in grid) + cv.df(grid[-1])
        assert abs(price - 1) < 1e-10


def test_semiannual_short_tenor_is_discount_bond():
    cv = Curve.bootstrap([0.25, 0.5, 1, 3], [0.0255, 0.0258, 0.0262, 0.0276], cpn_months=6)
    assert abs(cv.df(0.25) - 1 / (1 + 0.0255 * 0.25)) < 1e-12


def test_step_forwards_chain_to_spot_discount():
    cv = Curve.bootstrap(T, Y, cpn_months=3)
    n, dt = 438, 1.2 / 438
    f = cv.step_fwd(n, dt)
    assert abs(math.exp(-(f * dt).sum()) - cv.df(n * dt)) < 1e-12


def test_flat_annual_converts_to_continuous():
    cv = Curve.flat(0.05, "연복리")
    assert abs(cv.df(2) - 1.05 ** -2) < 1e-12


def test_logdf_bootstrap_reprices_par_and_is_flat_forward_between_tenors():
    cv = Curve.bootstrap_logdf(T, Y, cpn_months=3)
    h = 0.25
    for t, y in zip(T, Y):
        grid = np.arange(1, round(t / h) + 1) * h
        price = sum(y * h * cv.df(x) for x in grid) + cv.df(grid[-1])
        assert abs(price - 1) < 1e-9
    # 1Y~1.5Y 사이 월별 포워드는 일정
    f = [cv.fwd(a / 12, (a + 1) / 12) for a in range(12, 18)]
    assert max(f) - min(f) < 1e-9
