"""외부 평가기관 트리 검증.

1) 대조: 외부 트리(전체가치, 지분가치, 부채가치, 주가, 전환가치)를 재계산 트리와 노드별 비교
2) 정합성: 외부 트리의 각 노드가 외부 트리 자신의 다음 시점 두 노드로부터 역산한 값과 일치하는지
   (보유가치 = 부채요소 위험할인 + 자본요소 무위험할인, 전환/상환 판단 포함) 점검
외부 시트 배치: 첫 행 = 시점 번호(0, 1, 2, ...), 그 아래 행 = 하락 횟수 0, 1, 2 ... (KAP 형식)
"""
from __future__ import annotations

import numpy as np
from openpyxl import load_workbook

from .engine import CBInput, build_trees, maturity_redemption, option_price, step_of, tree_param

KEYS = {"V": ["전체가치", "복합"], "E": ["지분가치", "자본"], "B": ["부채가치", "부채"],
        "S": ["주가"], "conv": ["전환가치"]}
LABEL = {"V": "전체가치", "E": "지분가치(자본요소)", "B": "부채가치(부채요소)", "S": "주가", "conv": "전환가치"}


def load_external(path) -> dict:
    wb = load_workbook(path, data_only=True, read_only=True)
    out = {}
    for key, kws in KEYS.items():
        name = next((n for n in wb.sheetnames if any(k in n for k in kws) and not n.startswith("트리_")), None)
        if name is None:
            continue
        rows = list(wb[name].iter_rows(values_only=True))
        h = next(r for r, row in enumerate(rows) if sum(isinstance(x, int) for x in row) >= 3)
        hdr = rows[h]
        tree = {}
        for col, stp in enumerate(hdr):
            if not isinstance(stp, int) or isinstance(stp, bool):
                continue
            vals = [r[col] for r in rows[h + 1:] if col < len(r) and isinstance(r[col], (int, float))]
            if vals:
                tree[stp] = np.array(vals, float)
        out[key] = {"sheet": name, "tree": tree}
    return out


def compare(c: CBInput, ext: dict, tol=1.0) -> dict:
    tr = build_trees(c)
    nodes = tr["nodes"]
    res = {}
    for key, e in ext.items():
        rows = []
        for i, arr in sorted(e["tree"].items()):
            if i not in nodes or nodes[i].get(key) is None:
                continue
            mine = nodes[i][key][::-1][:len(arr)]           # 상승 횟수 기준 → 하락 횟수 기준
            m = min(len(mine), len(arr))
            dv = mine[:m] - arr[:m]
            k = int(np.abs(dv).argmax())
            rows.append((i, m, float(np.abs(dv).max()), int((np.abs(dv) > tol).sum()), k,
                         float(arr[k]), float(mine[k])))
        res[key] = {"sheet": e["sheet"], "rows": rows}
    return {"by_key": res, "trees": tr}


def consistency(c: CBInput, ext: dict, tol=1.0, limit=300) -> dict:
    """외부 트리 자체 역산 정합성. 노드값 = max(보유가치, 전환가치, 상환가치)인지와 V < 전환가치, 부채요소 < 0 점검."""
    if not all(k in ext for k in ("V", "E", "B")):
        return {"rows": [], "exceptions": [], "note": "전체가치, 지분가치, 부채가치 시트가 모두 있어야 점검 가능"}
    tp = tree_param(c)
    st = tr_steps(c, tp)
    V, E, B = (ext[k]["tree"] for k in ("V", "E", "B"))
    dfr, dfb = np.exp(-tp.f_rf * tp.dt), np.exp(-tp.f_rk * tp.dt)
    rows, exc = [], []
    for i in sorted(V):
        if i + 1 not in V or i >= tp.n or i not in E or i + 1 not in E:
            continue
        m = len(V[i])
        p = tp.p_arr[i]
        Eh = dfr[i] * (p * E[i + 1][:-1] + (1 - p) * E[i + 1][1:])[:m]
        Bh = (dfb[i] * (p * B[i + 1][:-1] + (1 - p) * B[i + 1][1:]) + st["coupon"].get(i, 0.0) * (i > 0))[:m]
        best = Eh + Bh
        k = np.arange(m)
        S = c.stock_price * tp.u ** (i - k) * tp.d ** k
        can = st["conv"][0] <= i <= st["conv"][1]
        conv = c.face * S / c.current_cp if can else np.zeros(m)
        if i in st["put"]:
            best = np.maximum(best, st["put"][i] + st["coupon"].get(i, 0.0) * c.put_coupon)
        best = np.maximum(best, conv)
        dev = V[i] - best
        bad = np.abs(dev) > tol
        under = (V[i] < conv - tol) if can else np.zeros(m, bool)
        neg = B[i] < -tol
        rows.append((i, m, int(bad.sum()), float(dev[bad].min()) if bad.any() else 0.0,
                     float(dev[bad].max()) if bad.any() else 0.0, int(under.sum()), int(neg.sum())))
        for kk in np.where(bad | under | neg)[0]:
            if len(exc) < limit:
                exc.append((i, int(kk), float(V[i][kk]), float(best[kk]), float(dev[kk]), float(E[i][kk]),
                            float(B[i][kk]), float(conv[kk])))
    return {"rows": rows, "exceptions": exc}


def tr_steps(c, tp):
    from .engine import price_tree
    return price_tree(c, conversion=False, puts=True, calls=False, refix=False, tp=tp)["steps"] | {
        "conv": (max(0, step_of(c, tp, c.conv_start)) if c.conv_start > c.valuation_date else 0,
                 min(tp.n, step_of(c, tp, c.conv_end)))}
