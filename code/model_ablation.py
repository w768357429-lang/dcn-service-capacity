# -*- coding: utf-8 -*-
"""Model-component ablation on held-out (16/32-server) cells.

Reads the same matched records and applies the same dedup rules as
holdout_calib.py / verify_preds_n6.py. Reports cell-mean absolute error in
retention percentage points for the full effective model and four reductions.
"""
import json, math, os

D = os.path.abspath(os.environ.get("REPRO_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")))
FILES = ['stage3_npod2.jsonl', 'stage3_npod4.jsonl', 'stage3_npod8.jsonl',
         'stage3_degrade_npod4.jsonl', 'stage3_npod8_deg.jsonl',
         'stage3_npod8_b5055.jsonl',
         'stage3_trim_npod2_b052.jsonl', 'stage3_trim_npod2_b054.jsonl',
         'stage3_trim_npod2_b056.jsonl',
         'stage3_trim_npod4_b052.jsonl', 'stage3_trim_npod4_b054.jsonl',
         'stage3_trim_npod4_b056.jsonl',
         'stage3_d06redo.jsonl', 'stage3_npod8_b06_extra.jsonl',
         'stage3_npod8_beta050_extra.jsonl', 'stage3_npod8_beta055_extra.jsonl',
         'stage3_npod8_beta052_extra.jsonl', 'stage3_npod8_beta052_fix.jsonl',
         'stage3_npod8_beta054_extra.jsonl', 'stage3_npod8_beta054_low.jsonl',
         'stage3_npod8_beta056_extra.jsonl', 'stage3_npod8_beta056_low.jsonl']
SUPERSEDED = {('stage3_degrade_npod4.jsonl', 0.6)}
P, K = 8, 1


def knee(d):
    k = (d or {}).get('knee', {}).get('0.5', {})
    return k['rho'] if k.get('tag') == 'ok' else None


def load():
    recs = []
    for f in FILES:
        p = os.path.join(D, f)
        if not os.path.exists(p):
            continue
        for line in open(p, encoding='utf-8'):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            r.setdefault('scale', {})
            r['scale'].setdefault('degrade', 0.8)
            if (f, round(r['scale']['degrade'], 3)) in SUPERSEDED:
                continue
            r['_file'] = f
            recs.append(r)
    lowkeys = {(r['scale']['nPod'], round(r['beta'], 3), r['seed'])
               for r in recs if '_low' in r['_file']}
    for r in recs:
        if '_extra' in r['_file'] and (r['scale']['nPod'], round(r['beta'], 3), r['seed']) in lowkeys:
            r['degraded'] = {}
    H = {}
    for r in recs:
        k = knee(r['healthy'])
        if k is not None:
            H[(r['scale']['nPod'], round(r['beta'], 3), r['seed'])] = k
    cells = {}
    for r in recs:
        s = r['scale']
        npod, beta, deg = s['nPod'], round(r['beta'], 3), round(s.get('degrade', 0.8), 3)
        h = knee(r['healthy']) or H.get((npod, beta, r['seed']))
        o = knee((r.get('degraded') or {}).get('oblivious'))
        a = knee((r.get('degraded') or {}).get('adaptive'))
        if None in (h, o, a):
            continue
        for pol, val in (('oblivious', o), ('adaptive', a)):
            cells.setdefault((npod, beta, deg, pol), []).append(val / h)
    # constants exactly as in verify_preds_n6.py
    uL_vals = [h * (1 - b) / b for (p, b, s), h in H.items()
               if p == 2 and (abs(b - 0.5) < 1e-9 or abs(b - 0.55) < 1e-9)]
    uL = sum(uL_vals) / len(uL_vals)
    uC = {}
    for npod in (2, 4, 8):
        v = [h for (p, b, s), h in H.items() if p == npod and abs(b - 0.6) < 1e-9]
        uC[npod] = sum(v) / len(v)
    f8 = {}
    for pol in ('oblivious', 'adaptive'):
        v = cells[(2, 0.6, 0.8, pol)]
        f8[pol] = sum(v) / len(v)
    return cells, uL, uC, f8


def pred(beta, deg, pol, npod, uL, uC, delta, mode):
    fn = deg if pol == 'oblivious' else (P - K + K * deg) / P
    if mode == 'nominal_fluid':
        uL, u_scale, fv = 1.0, 1.0, fn
    elif mode == 'no_offsets':
        u_scale, fv = uC[npod], fn
    elif mode == 'fixed_boundary':
        u_scale, fv = uC[2], fn + delta[pol]
    else:
        u_scale, fv = uC[npod], fn + delta[pol]
    beff = u_scale / (u_scale + uL)
    onset = fv * u_scale / (fv * u_scale + uL)
    if mode == 'no_shoulder':
        return 1.0 if beta < beff else fv
    if beta < onset:
        return 1.0
    if beta >= beff:
        return fv
    return fv * (u_scale / uL) * (1 - beta) / beta


def summarize(models, cells, uL, uC, delta, label, filt):
    print('\n==', label)
    rows = []
    for key, vals in sorted(cells.items()):
        npod, beta, deg, pol = key
        if not filt(npod, beta, deg, pol):
            continue
        meas = sum(vals) / len(vals)
        row = {'key': key, 'n': len(vals), 'meas': meas}
        for mode in models:
            row[mode] = pred(beta, deg, pol, npod, uL, uC, delta, mode)
        rows.append(row)
    print('cells', len(rows))
    print('%-16s %8s %8s %8s %8s %8s' % ('model', 'MAE', 'max', 'med', 'n>5', 'n>10'))
    out = {}
    for mode in models:
        errs = [abs(r[mode] - r['meas']) * 100 for r in rows]
        errs_sorted = sorted(errs)
        med = errs_sorted[len(errs_sorted) // 2] if len(errs_sorted) % 2 else 0.5 * (errs_sorted[len(errs_sorted) // 2 - 1] + errs_sorted[len(errs_sorted) // 2])
        out[mode] = {'mae_points': sum(errs) / len(errs), 'max_points': max(errs),
                     'median_points': med, 'n_gt5': sum(e > 5 for e in errs),
                     'n_gt10': sum(e > 10 for e in errs), 'n_cells': len(rows)}
        print('%-16s %8.2f %8.2f %8.2f %8d %8d' %
              (mode, out[mode]['mae_points'], max(errs), med, out[mode]['n_gt5'], out[mode]['n_gt10']))
    return rows, out


def main():
    cells, uL, uC, f8 = load()
    delta = {'oblivious': f8['oblivious'] - 0.8,
             'adaptive': f8['adaptive'] - (P - K + K * 0.8) / P}
    print('uL=%.5f uC=%s f8=%s delta=%s' % (uL, {k: round(v, 5) for k, v in uC.items()},
                                             {k: round(v, 5) for k, v in f8.items()},
                                             {k: round(v, 5) for k, v in delta.items()}))
    models = ['full', 'nominal_fluid', 'fixed_boundary', 'no_offsets', 'no_shoulder']
    sections = {}
    specs = [
        ('heldout_d08', 'held-out all d=0.8 (16/32)', lambda p, b, d, pol: p in (4, 8) and abs(d - 0.8) < 1e-9),
        ('transition_d08', 'held-out transition beta<=0.56 (16/32, d=0.8)', lambda p, b, d, pol: p in (4, 8) and abs(d - 0.8) < 1e-9 and b <= 0.561),
        ('plateau_all_depths', 'held-out plateau beta=0.60 all depths', lambda p, b, d, pol: p in (4, 8) and abs(b - 0.60) < 1e-9),
        ('all_heldout', 'all held-out incl. depths', lambda p, b, d, pol: p in (4, 8)),
    ]
    for key, label, filt in specs:
        rows, out = summarize(models, cells, uL, uC, delta, label, filt)
        sections[key] = {'label': label, 'cells': len(rows), 'models': out,
                         'cell_errors': [{'nPod': r['key'][0], 'beta': r['key'][1],
                                          'degrade': r['key'][2], 'policy': r['key'][3],
                                          'n': r['n'], **{m: (r[m] - r['meas']) * 100 for m in models}}
                                         for r in rows]}
    out_path = os.path.join(D, 'model_ablation.json')
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump({'constants': {'uL': uL, 'uC': {str(k): v for k, v in uC.items()}, 'f8': f8},
                   'sections': sections}, f, indent=2)
    print('\nwrote', out_path)


if __name__ == '__main__':
    main()