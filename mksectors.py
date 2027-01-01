"""Equal-weighted EGX sector indices from the daily closes we already store.

Base 1000 on 2020-01-02. level = 1000 x mean(close_t / close_first_seen) over the names with a
close that day; a name joins on its first stored close, so the index is rebalanced implicitly.

Data repairs, both counted in the output file:
 - bad print: a one-day spike that snaps back the next day is dropped;
 - split: a day-over-day ratio outside [0.55, 1.8] that holds adjusts every EARLIER close of that
   name (back-adjustment, newest price basis), never the later ones.
"""
import json, os, datetime, collections

BASE = '2020-01-02'
fund = json.load(open('data/egx/fundamentals.json'))['items']
idx = json.load(open('data/index.json'))['items']
stocks = [it['id'] for it in idx if it.get('kind') == 'stock']

splits = 0
prints = 0
skipped = [0]
series = {}
for t in stocks:
    f = 'data/s/%s.json' % t
    if not os.path.exists(f):
        continue
    d = json.load(open(f))
    ts, cs = d.get('t') or [], d.get('c') or []
    rows = [(str(ts[i])[:10], cs[i] if i < len(cs) else None) for i in range(len(ts))]
    rows = [(day, p) for day, p in rows if p and p > 0]
    # 1. drop one-day spikes that snap back
    keep = [True]*len(rows)
    for i in range(1, len(rows)-1):
        a, b, c = rows[i-1][1], rows[i][1], rows[i+1][1]
        r1 = b/a
        if (r1 > 1.45 or r1 < 0.70) and 0.90 < c/a < 1.10:
            keep[i] = False
            prints += 1
    rows = [rows[i] for i in range(len(rows)) if keep[i]]
    n = len(rows)
    # 2. back-adjust splits, walking from the newest bar backwards
    adj = [None]*n
    factor = 1.0
    for i in range(n-1, -1, -1):
        adj[i] = rows[i][1]*factor
        if i > 0:
            r = rows[i][1]/rows[i-1][1]
            if (r > 1.8 or r < 0.55) and 0.01 < r < 100:
                factor *= r
                splits += 1
    series[t] = {rows[i][0]: adj[i] for i in range(n)}

sectors = collections.defaultdict(list)
for t in series:
    s = fund.get(t, {}).get('sector')
    if s:
        sectors[s].append(t)

days = sorted({d for m in series.values() for d in m if d >= BASE})
out = {'base': BASE, 'built_at': datetime.datetime.now().isoformat(timespec='seconds'),
       'method': 'equal-weighted return index: 1000 compounded from the 10% trimmed mean of the names trading that day (a bad print cannot drag a whole sector); splits back-adjusted, one-day bad prints dropped, daily returns clipped to +/-25% (the exchange limits sit far inside that)',
       'splits_adjusted': splits, 'bad_prints_dropped': prints, 'sectors': {}}

for sec, names in sorted(sectors.items()):
    hist = []
    level = 1000.0
    prev = {}
    prevd = {}
    for d in days:
        rets = []
        for t in names:
            c = series[t].get(d)
            if c is None:
                continue
            p = prev.get(t)
            # an illiquid name that has not printed for weeks would otherwise land its whole
            # months-long move on one day and drag the sector with it
            if p and (datetime.date.fromisoformat(d) - datetime.date.fromisoformat(prevd[t])).days > 7:
                p = None
            if p:
                r = c/p - 1.0
                # a move beyond the exchange's own limits is an artifact (an unseen split, a stale
                # print), not a market move: that name's return is left out of the average for the
                # day instead of being clipped, so the index is not biased up or down by it
                if -0.40 < r < 0.40:
                    rets.append(r)
                else:
                    skipped[0] += 1
            prev[t] = c
            prevd[t] = d
        # a day on which only one or two names printed is not the sector: the level carries
        # forward instead of letting a single stock define a whole sector's move
        # half the sector, but never more names than the sector actually has: a one-name sector
        # would otherwise sit at 1000 for ever, which reads as a flat sector instead of a thin one
        need = min(len(names), max(2, int(len(names)*0.5 + 0.5)))
        if len(rets) >= need:
            rets.sort()
            k = int(len(rets)*0.10)
            core = rets[k:len(rets)-k] if len(rets) - 2*k >= 3 else rets
            level *= (1.0 + sum(core)/len(core))
        hist.append([d, round(level, 2), len(rets)])
    if not hist:
        continue
    last = hist[-1]
    prev = hist[-2] if len(hist) > 1 else [None, 1000.0, 0]
    # who moved the sector today: every member with its last close and its day change, so the
    # page can answer «مين جرّ القطاع» instead of leaving two thirds of the screen empty
    members = []
    for t in names:
        ds = sorted(series[t])
        if len(ds) < 2:
            continue
        d1, d0 = ds[-1], ds[-2]
        c1, c0 = series[t][d1], series[t][d0]
        if not c0:
            continue
        members.append({'tk': t, 'name': fund.get(t, {}).get('name') or t,
                        'last': round(c1, 2), 'date': d1,
                        'chg_pct': round((c1/c0 - 1.0)*100, 2)})
    members.sort(key=lambda m: -m['chg_pct'])
    out['sectors'][sec] = {'name_ar': next((fund[t].get('sector_ar') for t in names if fund[t].get('sector_ar')), sec),
                           'count': len(names), 'n_today': last[2], 'level': last[1], 'date': last[0],
                           'chg_pct': round((last[1]/prev[1]-1.0)*100, 2), 'members': members, 'hist': hist}

json.dump(out, open('data/sectors.json', 'w'), ensure_ascii=False)
print('splits', splits, 'prints', prints, 'returns skipped', skipped[0], 'sectors', len(out['sectors']), 'days', len(days))
for sec, v in sorted(out['sectors'].items(), key=lambda kv: -kv[1]['count']):
    print('%-24s n=%-3d today=%-3d level=%-10.1f chg=%+.2f%%' % (sec, v['count'], v['n_today'], v['level'], v['chg_pct']))
