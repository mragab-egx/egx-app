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

def expected_session(now):
    x = now.date()
    if now.hour < 15:
        x -= dt.timedelta(days=1)
    while x.weekday() in (4, 5):
        x -= dt.timedelta(days=1)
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

def last_bar(sid):
    p = 'data/s/%s.json' % sid
    try:
        d = json.load(open(p))
        if d.get('t'):
            return d['t'][-1]
    except Exception:
        pass
    return None

symbols, quotes = [], []
for s in STOCKS:
    sid = s['id']
    it = items.get(sid) or {}
    lb = last_bar(sid)
    stale = bool(lb and lb < sess.isoformat())
    symbols.append({
        'ticker': sid,
        'name_ar': s.get('name_ar') or s.get('name') or sid,   # Arabic from symbols.json, English fallback
        'name_en': s.get('name') or sid,
        'sector': None,
        'disclosures_count': 0,
        'status': 'suspended' if (it.get('n') or 0) < 2 else 'active',
        'last_trade': lb,
    })
    quotes.append({
        'ticker': sid,
        'last': it.get('last'),
        'prev_close': it.get('prev'),
        'change_pct': (round((it['last'] - it['prev']) / it['prev'] * 100, 2)
                       if it.get('last') is not None and it.get('prev') else None),
        'volume': None,
        'value': None,
        'bars': it.get('n') or 0,
        'last_trade': lb,
        'stale': stale,
        'spark': spark_of(sid),
    })

indices = []
for k in ('EGX30', 'EGX70', 'EGX100', 'SHARIA'):
    it = items.get(k)
    if it:
        chg = None
        if it.get('last') is not None and it.get('prev'):
            chg = round((it['last'] - it['prev']) / it['prev'] * 100, 2)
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

os.makedirs('data/egx', exist_ok=True)
os.makedirs('data/global', exist_ok=True)
json.dump({'session_date': sess.isoformat(),
           'session_state': 'closed' if now.hour >= 15 or now.weekday() in (4, 5) else 'open',
           'last_update': now.isoformat(timespec='seconds'),
           'source': 'TradingView + Yahoo Finance',
           'session_close': '14:30'},
          open('data/meta.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(symbols, open('data/egx/symbols.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(quotes, open('data/egx/quotes.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(indices, open('data/egx/indices.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(glob, open('data/global/quotes.json', 'w'), ensure_ascii=False, separators=(',', ':'))
print('symbols', len(symbols), 'active', sum(1 for x in symbols if x['status'] == 'active'),
      'quotes', len(quotes), 'indices', len(indices), 'global', len(glob), 'session', sess)
