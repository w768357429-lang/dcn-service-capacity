"""knee 定义的稳健性：两种口径是否给出同一个结论。

口径 A（论文现用，与 stage3_scale.knee_from_grid 等价）：
    ontime[deadline=0.5s] 从 >=0.95 掉到 0.95 的那个 rho。
口径 B（替代）：
    p95 响应时间穿过 500 ms 的那个 rho。

动机：β≈0.55 的几个种子出现"均值还低、p95 已 1.2 s"的双峰尾。
若 r_obl / gap 在两个口径下结论不同，单点 knee 在过渡带只能报成区间。
"""
import json, os, sys

FILES = ['stage3_npod2.jsonl', 'stage3_npod4.jsonl', 'stage3_npod8.jsonl',
         'stage3_degrade_npod4.jsonl', 'stage3_npod8_deg.jsonl',
         'stage3_npod8_b5055.jsonl',
         'stage3_trim_npod2_b052.jsonl', 'stage3_trim_npod2_b054.jsonl',
         'stage3_trim_npod2_b056.jsonl',
         'stage3_trim_npod4_b052.jsonl', 'stage3_trim_npod4_b054.jsonl',
         'stage3_trim_npod4_b056.jsonl',
         'stage3_d06redo.jsonl', 'stage3_npod8_b06_extra.jsonl',
         'stage3_npod8_beta052_extra.jsonl', 'stage3_npod8_beta054_extra.jsonl',
         'stage3_npod8_beta056_extra.jsonl']
SUPERSEDED = {('stage3_degrade_npod4.jsonl', 0.6)}
ROOT = os.path.abspath(os.environ.get("REPRO_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")))
THRESH = 0.95     # 准时率阈值（与 stage3_scale.py 一致）
DL_IDX = 2        # DEADLINES = [0.1, 0.25, 0.5, 1.0, 2.0]
DL = 0.5          # 秒


def cross(rows, get, thresh, rising):
    """按 rho 排序后线性插值求首次跨阈值的 rho；rising=True 表示量随 rho 上升。"""
    pts = sorted(((r['rho'], get(r)) for r in rows if r is not None), key=lambda z: z[0])
    if not pts:
        return None
    if rising:
        if pts[0][1] > thresh: return pts[0][0]
        if pts[-1][1] <= thresh: return pts[-1][0]
        for (r0, v0), (r1, v1) in zip(pts, pts[1:]):
            if v0 <= thresh < v1:
                return r0 + (thresh - v0) / (v1 - v0) * (r1 - r0)
    else:
        if pts[0][1] < thresh: return pts[0][0]
        if pts[-1][1] >= thresh: return pts[-1][0]
        for (r0, v0), (r1, v1) in zip(pts, pts[1:]):
            if v0 >= thresh > v1:
                return r0 + (thresh - v0) / (v1 - v0) * (r1 - r0)
    return None


def kneeA(rows):   # 论文口径：95% 的请求在 500 ms 内完成
    return cross(rows, lambda r: r['ontime'][DL_IDX], THRESH, rising=False)


def kneeB(rows):   # 替代口径：p95 穿过 500 ms
    return cross(rows, lambda r: r['rctP95'], DL, rising=True)


def load():
    out = []
    for f in FILES:
        p = os.path.join(ROOT, f)
        if not os.path.exists(p):
            continue
        for line in open(p):
            if line.strip():
                r = json.loads(line)
                r.setdefault('scale', {})
                r['scale'].setdefault('degrade', 0.8)
                if (f, round(r['scale']['degrade'], 3)) in SUPERSEDED:
                    continue
                out.append(r)
    return out


recs = load()
want = [float(x) for x in (sys.argv[1:] or ['0.6'])]
print(f'{"beta":>5} {"srv":>4} {"seed":>4} '
      f'{"h_A":>7} {"h_B":>7} {"obl_A":>7} {"obl_B":>7} {"ada_A":>7} {"ada_B":>7} '
      f'{"gapA":>6} {"gapB":>6}')
for r in sorted(recs, key=lambda z: (round(z['beta'], 3), z['scale']['nPod'], z['seed'])):
    b = round(r['beta'], 3)
    if not any(abs(b - w) < 1e-9 for w in want):
        continue
    if not r['healthy'].get('rows'):
        continue
    hA, hB = kneeA(r['healthy']['rows']), kneeB(r['healthy']['rows'])
    o = r['degraded'].get('oblivious') or {}
    a = r['degraded'].get('adaptive') or {}
    oA = kneeA(o['rows']) if o.get('rows') else None
    oB = kneeB(o['rows']) if o.get('rows') else None
    aA = kneeA(a['rows']) if a.get('rows') else None
    aB = kneeB(a['rows']) if a.get('rows') else None

    def gap(x, y):
        return None if None in (x, y) or not x else (y - x) / x * 100

    gA, gB = gap(oA, aA), gap(oB, aB)
    f = lambda v: '   —  ' if v is None else f'{v:7.3f}'
    fg = lambda v: '  —  ' if v is None else f'{v:6.1f}'
    print(f'{b:>5} {4*r["scale"]["nPod"]:>4} {r["seed"]:>4} '
          f'{f(hA)} {f(hB)} {f(oA)} {f(oB)} {f(aA)} {f(aB)} {fg(gA)} {fg(gB)}')