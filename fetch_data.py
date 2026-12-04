# Daily candles from Yahoo Finance chart endpoint (unofficial, personal use). Writes data/s/<ID>.json and data/index.json
import json,os,time,urllib.request,urllib.parse,datetime as d
os.makedirs('data/s',exist_ok=True)
S=json.load(open('symbols.json'));idx=[];missing=[];err={}
def get(y):
    u='https://query1.finance.yahoo.com/v8/finance/chart/%s?range=1y&interval=1d'%urllib.parse.quote(y)
    for a in range(2):
        try:return json.load(urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}),timeout=20))['chart']['result'][0]
        except Exception as e:
            last=str(e)[:80];time.sleep(1)
    raise Exception(last)
from concurrent.futures import ThreadPoolExecutor
def one(s):
    try:
        r=get(s['y']);q=r['indicators']['quote'][0];T=[];O=[];H=[];L=[];C=[];V=[]
        for i,t in enumerate(r['timestamp']):
            if q['close'][i] is None:continue
            for k in ('open','high','low'):
                if q[k][i] is None:q[k][i]=q['close'][i]
            T.append(d.datetime.fromtimestamp(t,d.timezone(d.timedelta(hours=2))).strftime('%Y-%m-%d'))
            O.append(round(q['open'][i],2));H.append(round(q['high'][i],2));L.append(round(q['low'][i],2));C.append(round(q['close'][i],2));V.append(q['volume'][i] or 0)
        if len(C)<2:raise Exception('no bars')
        json.dump(dict(t=T,o=O,h=H,l=L,c=C,v=V),open('data/s/%s.json'%s['id'],'w'),separators=(',',':'))
        return dict(id=s['id'],name=s['name'],kind=s['kind'],last=C[-1],prev=C[-2],date=T[-1],n=len(C))
    except Exception as e:
        err[s['id']]=str(e)[:60];return None
with ThreadPoolExecutor(8) as ex:res=list(ex.map(one,S))
idx=[r for r in res if r];missing=[s['id'] for s,r in zip(S,res) if not r]
json.dump(dict(fetched_at=d.datetime.now(d.timezone.utc).isoformat(timespec='seconds'),source='Yahoo Finance',ok=len(idx),missing=missing,items=idx),open('data/index.json','w'),ensure_ascii=False,separators=(',',':'))
print('ok',len(idx),'missing',len(missing),missing[:40]);print(list(err.items())[:3])
