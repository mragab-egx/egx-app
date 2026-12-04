"""Shalboka V5.2-A daily port (rules read from the Pine source). Inputs: bars list of dicts t(ts),o,h,l,c,v, oldest first."""
import datetime as dt, math

def ema(x, n):  # Pine ta.ema: na until n bars, seeded with SMA of the first n
    a = 2.0/(n+1); o = [None]*len(x); s = None
    for i, v in enumerate(x):
        if v is None: continue
        if s is None:
            w = x[max(0, i-n+1):i+1]
            if i >= n-1 and None not in w:
                s = sum(w)/n; o[i] = s
        else:
            s = a*v + (1-a)*s; o[i] = s
    return o

def gt(a, b):
    return a is not None and b is not None and a > b

def rma(x, n):  # Pine ta.rma: seeded with SMA of first n, na before
    o = [None]*len(x); s = None
    for i, v in enumerate(x):
        if v is None: continue
        if s is None:
            if i >= n-1 and all(q is not None for q in x[i-n+1:i+1]):
                s = sum(x[i-n+1:i+1])/n; o[i] = s
        else:
            s = (v + (n-1)*s)/n; o[i] = s
    return o

def sma(x, n):
    o = [None]*len(x); s = 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n: s -= x[i-n]
        if i >= n-1: o[i] = s/n
    return o

def rsi(c, n=14):
    ch = [None]+[c[i]-c[i-1] for i in range(1, len(c))]
    up = [None if v is None else max(v, 0) for v in ch]
    dn = [None if v is None else max(-v, 0) for v in ch]
    # first element None: rma sees None and skips; seed after n real values
    ru, rd = rma(up, n), rma(dn, n)
    o = []
    for a, b in zip(ru, rd):
        if a is None or b is None: o.append(None)
        elif b == 0: o.append(100.0)
        elif a == 0: o.append(0.0)
        else: o.append(100 - 100/(1+a/b))
    return o

def hi_lo(h, l, n):
    H = [None]*len(h); L = [None]*len(h)
    for i in range(n-1, len(h)):
        H[i] = max(h[i-n+1:i+1]); L[i] = min(l[i-n+1:i+1])
    return H, L

def atr(h, l, c, n):
    tr = [h[0]-l[0]]+[max(h[i]-l[i], abs(h[i]-c[i-1]), abs(l[i]-c[i-1])) for i in range(1, len(c))]
    return rma(tr, n)

def agg(bars, key):
    """Group daily bars into calendar bars. Last group is the forming bar."""
    out = []; cur = None; ck = None
    for b in bars:
        d = dt.date.fromtimestamp(b['t']) if isinstance(b['t'], (int, float)) else b['t']
        k = key(d)
        if k != ck:
            if cur: out.append(cur)
            cur = dict(o=b['o'], h=b['h'], l=b['l'], c=b['c'], v=b['v']); ck = k
        else:
            cur['h'] = max(cur['h'], b['h']); cur['l'] = min(cur['l'], b['l']); cur['c'] = b['c']; cur['v'] += b['v']
    if cur: out.append(cur)
    return out

def week_key(d):  # Sunday-start weeks (EGX trades Sun-Thu)
    s = d - dt.timedelta(days=(d.weekday()+1) % 7)
    return s
KEYS = {'W': week_key, 'M': lambda d: (d.year, d.month), '3M': lambda d: (d.year, (d.month-1)//3),
        '6M': lambda d: (d.year, (d.month-1)//6), '12M': lambda d: d.year}

def inv_score(bars):
    c = [b['c'] for b in bars]; v = [b['v'] for b in bars]
    if not c: return 0
    e200, e20, e50 = ema(c, 200)[-1], ema(c, 20)[-1], ema(c, 50)[-1]
    vm = sma(v, 20)[-1]; r = rsi(c, 14)[-1]
    return (2 if gt(c[-1], e200) else 0) + (2 if gt(e20, e50) else 0) + (1 if gt(c[-1], e20) else 0) + \
        (1 if (vm is not None and v[-1] > vm) else 0) + (2 if (r is not None and 40 <= r <= 70) else 0)

def run(bars, sharia=None, P=None):
    P = P or dict(sens=1.7, atr_len=10, rsi_lo=50.0, rsi_hi=75.0, vol_mult=1.2, min_score=60, good=75,
                  sl_mult=1.0, tp1=1.5, tp2=3.0, tp3=4.5, sl_buf=0.75, move_be=True)
    n = len(bars)
    o = [b['o'] for b in bars]; h = [b['h'] for b in bars]; l = [b['l'] for b in bars]
    c = [b['c'] for b in bars]; v = [b['v'] for b in bars]
    e20, e50, e200 = ema(c, 20), ema(c, 50), ema(c, 200)
    H9, L9 = hi_lo(h, l, 9); H26, L26 = hi_lo(h, l, 26); H52, L52 = hi_lo(h, l, 52)
    conv = [None if H9[i] is None else (H9[i]+L9[i])/2 for i in range(n)]
    base = [None if H26[i] is None else (H26[i]+L26[i])/2 for i in range(n)]
    lead1 = [None if conv[i] is None or base[i] is None else (conv[i]+base[i])/2 for i in range(n)]
    lead2 = [None if H52[i] is None else (H52[i]+L52[i])/2 for i in range(n)]
    def cloud(i):
        j = i-26
        if j < 0 or lead1[j] is None or lead2[j] is None: return None, None
        return max(lead1[j], lead2[j]), min(lead1[j], lead2[j])
    a10 = atr(h, l, c, P['atr_len'])
    R = rsi(c, 14)
    e12, e26 = ema(c, 12), ema(c, 26)
    macd = [None if a is None or b is None else a-b for a, b in zip(e12, e26)]; sig = ema(macd, 9)
    vma = sma(v, 20)
    trend = 1; up = None; dn = None; prev_trend = 1
    sx_in = False; entry_bar = 0; entry = sl = risk = t1p = t2p = t3p = None; t1 = t2 = t3 = False
    trades = wins = 0; sumr = 0.0
    last = {}
    for i in range(n):
        hl2 = (h[i]+l[i])/2
        a = a10[i]
        upper = None if a is None else hl2 - P['sens']*a
        lower = None if a is None else hl2 + P['sens']*a
        # up_line02/dn_line02: nz(prev, current)
        pu = up if up is not None else upper
        pd = dn if dn is not None else lower
        if upper is not None:
            up = max(upper, pu) if c[i] > pu else upper
            dn = min(lower, pd) if c[i] < pd else lower
        prev_trend = trend
        if upper is not None:
            if trend == -1 and c[i] > dn: trend = 1
            elif trend == 1 and c[i] < up: trend = -1
        buy_sig = trend == 1 and prev_trend == -1
        sell_sig = trend == -1 and prev_trend == 1
        uc, lc = cloud(i)
        sc = [trend == 1, gt(c[i], e20[i]), gt(e20[i], e50[i]), uc is not None and c[i] > uc,
              conv[i] is not None and base[i] is not None and conv[i] > base[i], gt(c[i], e200[i]),
              vma[i] is not None and v[i] > vma[i]*P['vol_mult'],
              R[i] is not None and P['rsi_lo'] <= R[i] <= P['rsi_hi'], gt(macd[i], sig[i])]
        cnt = sum(sc)
        w = [2, 1, 1, 1, 1, 1, 2, 1, 1]
        pct = sum(wi for wi, s in zip(w, sc) if s)/11.0*100.0
        satr = a if a is not None else c[i]*0.01
        n_sl = (c[i]-satr*P['sl_mult'])*(1-P['sl_buf']/100.0)
        n_tp = [c[i]+satr*P['tp1'], c[i]+satr*P['tp2'], c[i]+satr*P['tp3']]
        if sx_in and i > entry_bar:
            closed = False; r_out = 0.0
            if l[i] <= sl:
                closed = True; r_out = (sl-entry)/risk
            else:
                if not t1 and h[i] >= t1p:
                    t1 = True
                    if P['move_be']: sl = max(sl, entry)
                if not t2 and h[i] >= t2p: t2 = True
                if not t3 and h[i] >= t3p:
                    t3 = True; closed = True; r_out = (t3p-entry)/risk
                if not closed and sell_sig:
                    closed = True; r_out = (c[i]-entry)/risk
            if closed:
                trades += 1; sumr += r_out
                if r_out > 0: wins += 1
                sx_in = False
        if buy_sig and pct >= P['min_score'] and not sx_in:
            sx_in = True; entry_bar = i; entry = c[i]; sl = n_sl
            t1p, t2p, t3p = n_tp; risk = max(entry-sl, 0.01*0+1e-9)
            t1 = t2 = t3 = False
        if i == n-1:
            last = dict(cnt=cnt, pct=round(pct, 1), conds=[int(x) for x in sc], trend=trend,
                        rsi=None if R[i] is None else round(R[i], 2), atr=None if a is None else round(a, 4),
                        in_trade=sx_in, close=c[i],
                        new_sl=n_sl, new_tp=n_tp, upper_cloud=uc, lower_cloud=lc)
            if sx_in:
                last.update(entry=entry, sl=sl, tp=[t1p, t2p, t3p], hit=[t1, t2, t3])
            else:
                last.update(entry=c[i], sl=n_sl, tp=n_tp, hit=[False]*3)
    pct = last['pct']
    last['verdict'] = 'ممتاز' if pct >= P['good'] else ('متحفظ' if pct >= P['min_score'] else 'تجنب')
    last['trades'] = trades; last['wins'] = wins
    inv = {'D': inv_score(bars)}
    for k, f in KEYS.items(): inv[k] = inv_score(agg(bars, f))
    tot = sum(inv.values())
    last['inv'] = inv; last['inv_tot'] = tot
    last['inv_verdict'] = 'ممتاز' if tot >= 30 else ('تجميع حذر' if tot >= 22 else 'تجنب')
    last['sharia'] = sharia
    for k in ('sl', 'entry', 'close', 'upper_cloud', 'lower_cloud', 'new_sl'):
        if last.get(k) is not None: last[k] = round(last[k], 3)
    last['tp'] = [round(x, 3) for x in last['tp']]; last['new_tp'] = [round(x, 3) for x in last['new_tp']]
    return last
