# -*- coding: utf-8 -*-
"""只读：按规模列出健康网格点与各点 seed 统计，供 §5.5 重写取数。"""
import json, os, statistics as st

D = os.path.abspath(os.environ.get("REPRO_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")))
SETS = {2: ['stage3_npod2.jsonl'], 4: ['stage3_npod4.jsonl'],
        8: ['stage3_npod8.jsonl', 'stage3_npod8_b06_extra.jsonl']}

for npod, files in SETS.items():
    per = {}
    for f in files:
        p = os.path.join(D, f)
        if not os.path.exists(p):
            continue
        for line in open(p, encoding='utf-8'):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if r['scale']['nPod'] != npod or abs(r['beta'] - 0.6) > 1e-9:
                continue
            if abs(r['scale'].get('degrade', 0.8) - 0.8) > 1e-9:
                continue
            for row in (r['healthy'] or {}).get('rows', []):
                per.setdefault(row['seed'], {})[round(row['rho'], 4)] = row

    rhos = sorted(set(k for d in per.values() for k in d))
    print('=' * 70)
    print('nPod=%d (%d servers)  seeds=%s  grid=%s' % (npod, npod * 4, sorted(per), rhos))
    for rho in rhos:
        ms, ps = [], []
        for s in sorted(per):
            row = per[s].get(rho)
            if row is None:
                continue
            ms.append(row['rctMean'] * 1000)
            ps.append(row['rctP95'] * 1000)
        if not ms:
            continue
        print('  rho=%.4f n=%d  mean(mean)=%.0f [%.0f-%.0f]  mean(p95)=%.0f  median(p95)=%.0f  p95-range=%.0f-%.0f'
              % (rho, len(ms), st.mean(ms), min(ms), max(ms),
                 st.mean(ps), st.median(ps), min(ps), max(ps)))