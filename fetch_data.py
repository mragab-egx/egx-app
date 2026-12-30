# Daily candles: TradingView socket feed first (the same feed refresh-tv uses), Yahoo Finance as fallback.
# Writes data/s/<ID>.json and data/index.json
import shalboka
import json,os,time,urllib.request,urllib.parse,datetime as d,asyncio,random,re,string
import websockets
os.makedirs('data/s',exist_ok=True)
SH=json.load(open('sharia.json'));SHAL={}
S=json.load(open('symbols.json'));idx=[];missing=[];err={}
TZ=d.timezone(d.timedelta(hours=2))
def ymd(t):return d.datetime.fromtimestamp(t,TZ).strftime('%Y-%m-%d')
def expected_session():
    now=d.datetime.now(TZ);x=now.date()
    if now.hour<15:x-=d.timedelta(days=1)
    while x.weekday() in (4,5):x-=d.timedelta(days=1)
    return x.isoformat()
EXPECTED=expected_session()
PAR=4;RECV=30;ATTEMPTS=3
def m(s):return f"~m~{len(s)}~m~{s}"
def msg(f,p):return m(json.dumps({"m":f,"p":p},separators=(',',':')))
async def tv_fetch(sid,n=2000):
    cs="cs_"+''.join(random.choices(string.ascii_lowercase,k=12))
    async with websockets.connect("wss://data.tradingview.com/socket.io/websocket",origin="https://www.tradingview.com",open_timeout=20,max_size=None) as ws:
        await ws.send(msg("set_auth_token",["unauthorized_user_token"]))
        await ws.send(msg("chart_create_session",[cs,""]))
        await ws.send(msg("resolve_symbol",[cs,"sds_sym_1",'={"symbol":"EGX:%s","adjustment":"splits"}'%sid]))
        await ws.send(msg("create_series",[cs,"sds_1","s1","sds_sym_1","1D",n]))
        bars=None
        while True:
            r=await asyncio.wait_for(ws.recv(),RECV)
            for part in re.split(r"~m~\d+~m~",r):
                if part.startswith("~h~"):
                    await ws.send(m(part));continue
                if not part.startswith("{"):continue
                j=json.loads(part);mm=j.get("m")
                if mm=="timescale_update":
                    s=j["p"][1].get("sds_1",{}).get("s",[])
                    if s:bars=s
                elif mm=="series_completed":
                    s=j["p"][2].get("s",[]) if isinstance(j["p"][2],dict) else []
                    if s:bars=s
                    return bars or []
                elif mm in ("symbol_error","critical_error","protocol_error"):
                    raise RuntimeError(mm)
async def tv_one(sid,sem):
    async with sem:
        last=None
        for a in range(ATTEMPTS):
            try:
                raw=await tv_fetch(sid)
                rows=[]
                for b in raw:
                    v=b.get("v") or []
                    if len(v)<5 or v[4] is None:continue
                    c=float(v[4]);o=v[1] if v[1] is not None else c;h=v[2] if v[2] is not None else c;l=v[3] if v[3] is not None else c
                    if min(o,h,l,c)<=0 or h<l:continue
                    rows.append((ymd(v[0]),round(o,2),round(h,2),round(l,2),round(c,2),int(v[5] or 0)))
                rows.sort()
                rows=[r for r in rows if r[0]>='2020-01-01']
                if len(rows)>=2:return sid,rows,None
                last='no bars'
            except Exception as e:
                last=str(e)[:60]
            await asyncio.sleep(2)
        return sid,None,last
async def tv_batch(ids):
    sem=asyncio.Semaphore(PAR)
    return await asyncio.gather(*[tv_one(i,sem) for i in ids])
try:
    _A=json.load(open('aliases.json'))
    ALIAS={k:v['alias_of'] for k,v in (_A.get('aliases') or {}).items() if isinstance(v,dict) and v.get('alias_of')}
    EXCL=set(_A.get('exclude') or [])
except Exception:
    ALIAS={};EXCL=set()
STOCKS=[s for s in S if s['kind']=='stock' and s['id'] not in ALIAS and s['id'] not in EXCL]
TV={};TVERR={}
for sid,rows,e in asyncio.run(tv_batch([s['id'] for s in STOCKS])):
    if rows:TV[sid]=rows
    else:TVERR[sid]=e or 'fail'
print('tv daily ok',len(TV),'fail',len(TVERR),'expected session',EXPECTED,flush=True)
print('tv daily fails sample',list(TVERR.items())[:5],flush=True)
def get(y):
    u='https://query1.finance.yahoo.com/v8/finance/chart/%s?period1=0&period2=%d&interval=1d'%(urllib.parse.quote(y),int(time.time())+86400)
    for a in range(2):
        try:return json.load(urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}),timeout=20))['chart']['result'][0]
        except Exception as e:
            last=str(e)[:80];time.sleep(1)
    raise Exception(last)
from concurrent.futures import ThreadPoolExecutor
def one(s):
    try:
        rows=TV.get(s['id']) if s['kind']=='stock' else None
        if rows:
            T=[r[0] for r in rows];O=[r[1] for r in rows];H=[r[2] for r in rows];L=[r[3] for r in rows];C=[r[4] for r in rows];V=[r[5] for r in rows]
            src='tv'
        else:
            r=get(s['y']);q=r['indicators']['quote'][0];T=[];O=[];H=[];L=[];C=[];V=[]
            for i,t in enumerate(r['timestamp']):
                if q['close'][i] is None:continue
                for k in ('open','high','low'):
                    if q[k][i] is None:q[k][i]=q['close'][i]
                T.append(ymd(t));O.append(round(q['open'][i],2));H.append(round(q['high'][i],2));L.append(round(q['low'][i],2));C.append(round(q['close'][i],2));V.append(q['volume'][i] or 0)
            _k=[i for i,x in enumerate(T) if x>='2020-01-01']
            if len(_k)>=2:
                T=[T[i] for i in _k];O=[O[i] for i in _k];H=[H[i] for i in _k];L=[L[i] for i in _k];C=[C[i] for i in _k];V=[V[i] for i in _k]
            src='yahoo'
        if len(C)<2:raise Exception('no bars')
        if max(C)-min(C)==0:raise Exception('frozen series')
        if s['kind']=='stock' and len(C)>=60:
            try:
                bars=[dict(t=d.date.fromisoformat(T[i]),o=O[i],h=H[i],l=L[i],c=C[i],v=V[i]) for i in range(len(T))]
                res=shalboka.run(bars,SH.get(s['id']));res['date']=T[-1];res['n']=len(bars);SHAL[s['id']]=res
            except Exception as e:err['shal_'+s['id']]=str(e)[:50]
        json.dump(dict(t=T,o=O,h=H,l=L,c=C,v=V),open('data/s/%s.json'%s['id'],'w'),separators=(',',':'))
        return dict(id=s['id'],name=s['name'],kind=s['kind'],last=C[-1],prev=C[-2],date=T[-1],n=len(C))
    except Exception as e:
        err[s['id']]=str(e)[:60];return None
with ThreadPoolExecutor(8) as ex:res=list(ex.map(one,S))
idx=[r for r in res if r];missing=[s['id'] for s,r in zip(S,res) if not r]
def tv():
    body=json.dumps({"filter":[{"left":"type","operation":"in_range","right":["stock"]}],"columns":["name","description","close","change","volume"],"range":[0,600]}).encode()
    out={}
    for pay in (body,json.dumps({"symbols":{"tickers":["EGX:EGX30","EGX:EGX70EWI","EGX:EGX100EWI","EGX:SHARIAH"]},"columns":["name","description","close","change","volume"]}).encode()):
        try:
            r=json.load(urllib.request.urlopen(urllib.request.Request('https://scanner.tradingview.com/egypt/scan',pay,{'Content-Type':'application/json'}),timeout=30))
            for x in r['data']:out[x['s'].split(':')[1]]=x['d']
        except Exception as e:err['_tv']=str(e)[:60]
    return out
T=tv();have={i['id'] for i in idx}
for k,sid in (('EGX30','EGX30'),('EGX70','EGX70EWI'),('EGX100','EGX100EWI'),('SHARIA','SHARIAH')):
    x=T.get(sid)
    if x and k not in have:
        idx=[i for i in idx if i['id']!=k];chg=x[3] or 0
        idx.append(dict(id=k,name=[q['name'] for q in S if q['id']==k][0],kind='index',last=x[2],prev=round(x[2]/(1+chg/100),2),date=d.date.today().isoformat(),n=0,src='tv'))
for sy in S:
    if sy['kind']=='stock' and sy['id'] not in have and sy['id'] in T and T[sy['id']][2] is not None:
        x=T[sy['id']];chg=x[3] or 0
        idx.append(dict(id=sy['id'],name=sy['name'],kind='stock',last=x[2],prev=round(x[2]/(1+chg/100),2),date=d.date.today().isoformat(),n=0,src='tv'))
missing=[s['id'] for s in S if s['id'] not in {i['id'] for i in idx} and s['id'] not in ALIAS and s['id'] not in EXCL]
json.dump(dict(fetched_at=d.datetime.now(d.timezone.utc).isoformat(timespec='seconds'),source='TradingView + Yahoo Finance',ok=len([i for i in idx if i.get('n',0)>=2]),tv_only=len([i for i in idx if i.get('src')=='tv']),total=len(S),missing=missing,items=idx),open('data/index.json','w'),ensure_ascii=False,separators=(',',':'))
print('ok',len([i for i in idx if i.get('n',0)>=2]),'tv',len([i for i in idx if i.get('src')=='tv']),'missing',len(missing),missing[:40]);print(list(err.items())[:3])
json.dump(SHAL,open('data/shal.json','w'),ensure_ascii=False,separators=(',',':'))
print('shal',len(SHAL))

# Live session snapshot for the app: prices plus today's 15m candles, written to
# data/egx/live.json and data/egx/live_bars.json. This runs on the same 30-minute schedule as
# the rest of the refresh (tools/fetch_live.py), so the app shows the running session without
# needing a separate workflow.
try:
    import asyncio as _aio, os as _os, sys as _sys
    _sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'tools'))
    import fetch_live as _fl
    _aio.run(_fl.main())
except Exception as _e:
    print('live snapshot skipped:', _e)

# Hourly candle history: fold the 15-minute bars that just landed into 1h buckets and append
# them to data/egx/h1_history.json, so the app can read a stock on the 1h frame after a few
# sessions. It only ever adds or completes bars; nothing already recorded is dropped
# (tools/h1_history.py).
try:
    import h1_history as _h1
    _h1.main()
except Exception as _e:
    print('h1 history skipped:', _e)

# Today's technical opportunities for the whole market, one small file the app can read
# (tools/opps.py). Same rules the read card uses; nothing is invented on the phone.
try:
    import opps as _op
    _op.main()
except Exception as _e:
    print('opportunities skipped:', _e)

# The exchange's own daily change per stock (tools/fetch_official.py). EGX does not derive it
# from two closes, so this is copied verbatim; the app shows it and keeps the derived number
# beside it for the rows where the two disagree.
try:
    import fetch_official as _of
    _of.main()
except Exception as _e:
    print('official change skipped:', _e)

# Dividend-adjusted daily series (tools/fetch_adjusted.py): a 0.50 payout must not read as a
# breakdown, so every level and average in the read card comes from the adjusted history.
try:
    import asyncio as _aio2, os as _os2, sys as _sys2
    _sys2.path.insert(0, _os2.path.join(_os2.path.dirname(_os2.path.abspath(__file__)), 'tools'))
    import fetch_adjusted as _fa
    _aio2.run(_fa.main())
except Exception as _e:
    print('adjusted series skipped:', _e)

# The setups notification as a real Web Push, so it reaches the phone with the app closed
# (tools/push_setups.py). Silently does nothing until a subscription is stored and the
# VAPID secrets exist.
try:
    import os as _os3, sys as _sys3
    _sys3.path.insert(0, _os3.path.join(_os3.path.dirname(_os3.path.abspath(__file__)), 'tools'))
    import push_setups as _ps
    _ps.main()
except Exception as _e:
    print('push skipped:', _e)

# Annual net income with the fiscal year the source reports (tools/fetch_annuals.py): the profit
# block draws years, so a year taken from an array position would be a guess.
try:
    import fetch_annuals as _an
    _an.main()
except Exception as _e:
    print('annuals skipped:', _e)
