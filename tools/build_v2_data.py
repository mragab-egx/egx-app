# Builds the AlfaChart v2 data contract from the existing daily pipeline output.
# Writes: data/meta.json, data/egx/symbols.json, data/egx/quotes.json, data/egx/indices.json, data/global/quotes.json
# Charts stay at data/s/<TICKER>.json (same columnar shape the pipeline already writes) to avoid duplicating 15 MB.
import json, os, datetime as dt

TZ = dt.timezone(dt.timedelta(hours=2))
S = json.load(open('symbols.json'))
IDX = json.load(open('data/index.json'))
items = {i['id']: i for i in IDX.get('items', [])}

def cairo_now():
    return dt.datetime.now(TZ)

def newest_bar_day():
    """The newest daily bar we hold, read from a handful of liquid names (no full scan)."""
    best = None
    for tk in ('COMI', 'HRHO', 'ETEL', 'SWDY', 'TMGH', 'EAST', 'ABUK', 'MFPC'):
        try:
            d = json.load(open('data/s/%s.json' % tk))
        except Exception:
            continue
        t = d.get('t') or []
        if t:
            day = str(t[-1])[:10]
            if best is None or day > best:
                best = day
    try:
        return dt.date.fromisoformat(best) if best else None
    except Exception:
        return None


def expected_session(now):
    """The session our data belongs to — the field the page shows as «آخر جلسة».

    The EGX closes at 14:30, so the day flips at 14:30, not at 15:00: the post-close run lands at
    14:3x, which is exactly when this field is read, and a 15:00 cutover stamped it with the
    previous session every single evening. When the day has flipped but the newest bar we hold is
    still the previous session (the exchange publishes late), the field names the session we
    actually have instead of claiming one we do not.
    """
    x = now.date()
    if (now.hour, now.minute) < (14, 30):
        x -= dt.timedelta(days=1)
    while x.weekday() in (4, 5):
        x -= dt.timedelta(days=1)
    newest = newest_bar_day()
    if newest and newest < x:
        x = newest
    return x

now = cairo_now()
sess = expected_session(now)
STOCKS = [s for s in S if s['kind'] == 'stock']
ALIAS = {}
try:
    _a = json.load(open('aliases.json'))
    ALIAS = _a.get('aliases') or {}
    EXCL = set(_a.get('exclude') or [])
except Exception:
    EXCL = set()

def spark_of(sid, n=20):
    try:
        d = json.load(open('data/s/%s.json' % sid))
        c = d.get('c') or []
        if len(c) < 2:
            return None
        tail = c[-n:]
        return [round(x, 4) for x in tail]
    except Exception:
        return None

def last_bar_vol(sid):
    """volume of the newest daily bar, so the quote carries turnover even without the live feed"""
    try:
        d = json.load(open('data/s/%s.json' % sid))
        v = d.get('v') or []
        return v[-1] if v else None
    except Exception:
        return None

def last_bar(sid):
    p = 'data/s/%s.json' % sid
    try:
        d = json.load(open(p))
        if d.get('t'):
            return d['t'][-1]
    except Exception:
        pass
    return None

# EGX halts a name that moves more than ±20% in a session, so a change beyond that is not a price
# move: it is an unadjusted corporate action or a bad bar. Printing it would tell the reader that a
# stock that rose 17% crashed 33%. Beyond the limit we publish no change and log the ticker.
EGX_DAILY_LIMIT = 20.0
GATED = []


def sane_change(tk, last, prev):
    if last is None or not prev:
        return None
    try:
        chg = round((float(last) - float(prev)) / float(prev) * 100, 2)
    except Exception:
        return None
    if abs(chg) > EGX_DAILY_LIMIT:
        GATED.append((tk, chg, prev, last))
        return None
    return chg

# Two things the raw feed cannot know: a reference price that has to be restated after a
# corporate action (a rights issue moves the price without anyone losing money), and a name that
# trades off the main board. Both are recorded by hand, with the reason, in one file.
try:
    OVR = json.load(open(os.path.join(ROOT, 'data', 'egx', 'ref_override.json')))
except Exception:
    OVR = {}

symbols, quotes = [], []
for s in STOCKS:
    sid = s['id']
    it = items.get(sid) or {}
    lb = last_bar(sid)
    stale = bool(lb and lb < sess.isoformat())
    _ov = OVR.get(sid) or {}
    symbols.append({
        'ticker': sid,
        'name_ar': s.get('name_ar') or s.get('name') or sid,   # Arabic from symbols.json, English fallback
        'name_en': s.get('name') or sid,
        'sector': None,
        'disclosures_count': 0,
        'status': _ov.get('status') or ('suspended' if (it.get('n') or 0) < 2 else 'active'),
        'note_ar': _ov.get('note_ar'),
        'note_en': _ov.get('note_en'),
        'last_trade': lb,
    })
    _vol = last_bar_vol(sid)
    quotes.append({
        'ticker': sid,
        'last': it.get('last'),
        'prev_close': (_ov.get('ref') if _ov.get('ref') else it.get('prev')),
        'ref_restated': bool(_ov.get('ref')),
        'change_pct': sane_change(sid, it.get('last'), (_ov.get('ref') if _ov.get('ref') else it.get('prev'))),
        'volume': _vol,
        'value': (round(_vol * it['last'], 2) if (_vol is not None and it.get('last') is not None) else None),
        'bars': it.get('n') or 0,
        'last_trade': lb,
        'stale': stale,
        'spark': spark_of(sid),
    })

indices = []
for k in ('EGX30', 'EGX70', 'EGX100', 'SHARIA'):
    it = items.get(k)
    if it:
        chg = sane_change(k, it.get('last'), it.get('prev'))
        indices.append({'code': k, 'value': it.get('last'), 'change_pct': chg})

glob = []
GLOBAL_MAP = {
    '^GSPC': ('S&P 500', 'index'), '^NDX': ('Nasdaq 100', 'index'),
    '^N225': ('Nikkei', 'index'), '^HSI': ('Hang Seng', 'index'),
    'GC=F': ('الذهب', 'commodity'), 'SI=F': ('الفضة', 'commodity'),
    'BZ=F': ('برنت', 'commodity'), 'CL=F': ('WTI', 'commodity'),
    'USDEGP': ('دولار/جنيه', 'fx'), 'BTC-USD': ('بيتكوين', 'crypto'),
    'ETH-USD': ('إيثريوم', 'crypto'), 'SOL-USD': ('سولانا', 'crypto'),
    'GOLD': ('ذهب أونصة', 'commodity'),
}
for i in IDX.get('items', []):
    if i.get('kind') == 'stock':
        continue
    g = GLOBAL_MAP.get(i['id']) or GLOBAL_MAP.get(i.get('y') or '')
    if not g:
        continue
    chg = None
    if i.get('last') is not None and i.get('prev'):
        chg = round((i['last'] - i['prev']) / i['prev'] * 100, 2)
    glob.append({'symbol': i['id'], 'name_ar': g[0], 'group': g[1],
                 'last': i.get('last'), 'change_pct': chg, 'date': i.get('date')})

mkt_vol = 0
mkt_val = 0.0
mkt_up = 0
mkt_dn = 0
mkt_flat = 0
mkt_active = 0
mkt_date = None
# 7-bucket distribution matching EGX Market Overview:
# [>15%, (5%,15%], (0%,5%], 0%, [-5%,0%), [-15%,-5%), <-15%]
mkt_buckets = [0, 0, 0, 0, 0, 0, 0]
stock_ids = [s['id'] for s in STOCKS if s['id'] not in ALIAS and s['id'] not in EXCL]
for sid in stock_ids:
    lb = last_bar(sid)
    if lb and (mkt_date is None or lb > mkt_date):
        mkt_date = lb
for sid in stock_ids:
    try:
        d = json.load(open('data/s/%s.json' % sid))
        t = d.get('t') or []
        c = d.get('c') or []
        v = d.get('v') or []
        if not t or not c or str(t[-1]) != str(mkt_date):
            continue
        mkt_active += 1
        lv = (v[-1] if v else 0) or 0
        lc = c[-1] or 0
        mkt_vol += int(lv)
        mkt_val += float(lv) * float(lc)
        if len(c) >= 2 and c[-2]:
            p = (lc - c[-2]) / c[-2] * 100.0
            if p > 15.0:
                mkt_buckets[0] += 1; mkt_up += 1
            elif p > 5.0:
                mkt_buckets[1] += 1; mkt_up += 1
            elif p > 0.0:
                mkt_buckets[2] += 1; mkt_up += 1
            elif p == 0.0:
                mkt_buckets[3] += 1; mkt_flat += 1
            elif p >= -5.0:
                mkt_buckets[4] += 1; mkt_dn += 1
            elif p >= -15.0:
                mkt_buckets[5] += 1; mkt_dn += 1
            else:
                mkt_buckets[6] += 1; mkt_dn += 1
        else:
            mkt_buckets[3] += 1; mkt_flat += 1
    except Exception:
        pass

os.makedirs('data/egx', exist_ok=True)
os.makedirs('data/global', exist_ok=True)

# Preserve official EGX fields (trades, investors) if already fetched for the same session
prev_ov = {}
ov_path = 'data/egx/overview.json'
if os.path.exists(ov_path):
    try:
        prev_ov = json.load(open(ov_path))
    except Exception:
        prev_ov = {}
ov_date = mkt_date or sess.isoformat()
same_ov = (prev_ov.get('date') == ov_date)
trades_val = prev_ov.get('trades') if same_ov else None
investors_val = prev_ov.get('investors') if same_ov else None
# A sanity check before the block reaches the page: on 31/12 the source handed back -448bn for
# Egyptians' net on a 5.2bn session, which is a units slip, not a number. A group cannot net more
# than three quarters of the whole session's turnover; anything past that is dropped, and the page
# then shows the last published report with its own date instead of an absurd figure.
def _inv_sane(inv, turnover):
    try:
        if not inv or not turnover:
            return False
        nets = []
        for g in ('total', 'individuals', 'institutions'):
            for v in (inv.get(g) or {}).values():
                if isinstance(v, dict) and v.get('net') is not None:
                    nets.append(abs(float(v.get('net'))))
        return bool(nets) and max(nets) <= float(turnover) * 0.75
    except Exception:
        return False
if investors_val and not _inv_sane(investors_val, mkt_val):
    print('investors dropped: the source figures are out of scale against turnover', mkt_val)
    investors_val = None
# the last published breakdown, kept with its own session date: the exchange publishes it after
# the close, so for most of the day the newest one is yesterday's and the page must say so
INV_LAST = 'data/egx/investors_last.json'
investors_last = None
try:
    investors_last = json.load(open(INV_LAST))
except Exception:
    investors_last = None
if investors_val:
    investors_last = {'date': ov_date, 'investors': investors_val}
    try:
        json.dump(investors_last, open(INV_LAST, 'w'), ensure_ascii=False, separators=(',', ':'))
    except Exception as _e:
        print('investors_last write skipped:', _e)

overview = {
    'date': ov_date,
    'turnover_egp': round(mkt_val, 2),
    'volume': mkt_vol,
    'trades': trades_val,
    'active': mkt_active,
    'gainers': mkt_up,
    'unchanged': mkt_flat,
    'losers': mkt_dn,
    'buckets': mkt_buckets,
    'bucket_labels': ['> 15.0%', '10.0%', '5.0%', '0', '-5.0%', '-10.0%', '< -15.0%'],
    'investors': investors_val,
    'investors_last': investors_last,
    'source': prev_ov.get('source') if (same_ov and prev_ov.get('investors')) else 'EGX daily bars',
}

json.dump({'session_date': sess.isoformat(),
           # the EGX session ends at 14:30, so the half hour after the close is still "closed".
           # this said 15:00, which is why the post-close run at 14:4x reported the market open.
           'session_state': 'closed' if (now.hour * 60 + now.minute) >= 14 * 60 + 30 or now.weekday() in (4, 5) else 'open',
           'last_update': now.isoformat(timespec='seconds'),
           'source': 'TradingView + Yahoo Finance',
           'session_close': '14:30',
           'market_liquidity': {
               'date': ov_date,
               'turnover_egp': round(mkt_val, 2),
               'volume': mkt_vol,
               'trades': trades_val,
               'active': mkt_active,
               'up': mkt_up,
               'down': mkt_dn,
               'flat': mkt_flat,
           }},
          open('data/meta.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(overview, open(ov_path, 'w'), ensure_ascii=False, separators=(',', ':'))
# A name the exchange publishes a close for but our market feed does not carry yet (FCMD trades
# under FCMI now). It belongs in the list with a real close and change, marked official-only so
# the app never draws a chart it cannot fill.
try:
    _oc = json.load(open('data/egx/official_close.json'))
    _rows = _oc.get('rows') or {}
    _src = _rows.get('FCMD') or _rows.get('FCMI')
    if _src and _src.get('close') is not None and not any(x['ticker'] == 'FCMI' for x in symbols):
        _close = float(_src['close']); _chg = float(_src.get('chg') or 0)
        _prev = round(_close - _chg, 4)
        symbols.append({'ticker': 'FCMI', 'name_ar': 'فيوتشر كير للصناعات الطبية',
                        'name_en': 'Future Care for Medical Industries',
                        'sector': 'الرعاية الصحية والأدوية', 'disclosures_count': 0,
                        'status': 'active', 'note_ar': 'من ملف الإغلاق الرسمي — مفيش شارت',
                        'note_en': 'Official close file only — no chart',
                        'last_trade': _oc.get('date')})
        quotes.append({'ticker': 'FCMI', 'last': _close, 'prev_close': _prev,
                       'change_pct': (round(_chg / _prev * 100, 2) if _prev else None),
                       'volume': _src.get('volume') or 0, 'value': _src.get('value') or 0,
                       # the row carries the day its close was taken from, which is not necessarily
                       # the record's session (a name carried from an older file)
                       'bars': 0, 'last_trade': (_src.get('as_of') or _oc.get('date')), 'stale': True,
                       'src': 'official', 'spark': []})
        print('official-only added: FCMI', _close, _chg)
except Exception as _e:
    print('official-only add skipped:', _e)

json.dump(symbols, open('data/egx/symbols.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(quotes, open('data/egx/quotes.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(indices, open('data/egx/indices.json', 'w'), ensure_ascii=False, separators=(',', ':'))

# Do not clobber data/global/quotes.json when fetch_global.py already populated the full global list
gq_path = 'data/global/quotes.json'
existing_glob = []
if os.path.exists(gq_path):
    try:
        existing_glob = json.load(open(gq_path))
    except Exception:
        existing_glob = []
if len(glob) >= len(existing_glob):
    json.dump(glob, open(gq_path, 'w'), ensure_ascii=False, separators=(',', ':'))
    glob_count = len(glob)
else:
    glob_count = len(existing_glob)

print('symbols', len(symbols), 'active', sum(1 for x in symbols if x['status'] == 'active'),
      'quotes', len(quotes), 'indices', len(indices), 'global', glob_count, 'session', sess,
      'liquidity', round(mkt_val / 1e9, 3), 'B EGP', round(mkt_vol / 1e9, 3), 'B sh', 'buckets', mkt_buckets)
if GATED:
    # a name over the exchange's daily limit is a corporate action or a bad bar, never a price move
    print('change gated beyond ±%g%%: %d -> %s' % (EGX_DAILY_LIMIT, len(GATED),
          ', '.join('%s %+.1f%%' % (g[0], g[1]) for g in GATED)))
else:
    print('change gated beyond ±%g%%: none' % EGX_DAILY_LIMIT)

