# Daily candles from Yahoo Finance chart endpoint (unofficial, personal use). Writes data/s/<ID>.json and data/index.json
import shalboka
import json,os,time,urllib.request,urllib.parse,datetime as d
os.makedirs('data/s',exist_ok=True)
SH=json.load(open('sharia.json'));SHAL={}
S=json.load(open('symbols.json'));idx=[];missing=[];err={}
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
        r=get(s['y']);q=r['indicators']['quote'][0];T=[];O=[];H=[];L=[];C=[];V=[]
        for i,t in enumerate(r['timestamp']):
            if q['close'][i] is None:continue
            for k in ('open','high','low'):
                if q[k][i] is None:q[k][i]=q['close'][i]
            T.append(d.datetime.fromtimestamp(t,d.timezone(d.timedelta(hours=2))).strftime('%Y-%m-%d'))
            O.append(round(q['open'][i],2));H.append(round(q['high'][i],2));L.append(round(q['low'][i],2));C.append(round(q['close'][i],2));V.append(q['volume'][i] or 0)
        if len(C)<2:raise Exception('no bars')
        if max(C)-min(C)==0:raise Exception('frozen series')
        if s['kind']=='stock' and len(C)>=60:
            try:
                bars=[dict(t=d.date.fromisoformat(T[i]),o=q['open'][j],h=q['high'][j],l=q['low'][j],c=q['close'][j],v=V[i]) for i,j in enumerate([j for j in range(len(r['timestamp'])) if q['close'][j] is not None])]
                res=shalboka.run(bars,SH.get(s['id']));res['date']=T[-1];res['n']=len(bars);SHAL[s['id']]=res
            except Exception as e:err['shal_'+s['id']]=str(e)[:50]
        T,O,H,L,C,V=T[-250:],O[-250:],H[-250:],L[-250:],C[-250:],V[-250:]
        json.dump(dict(t=T,o=O,h=H,l=L,c=C,v=V),open('data/s/%s.json'%s['id'],'w'),separators=(',',':'))
        return dict(id=s['id'],name=s['name'],kind=s['kind'],last=C[-1],prev=C[-2],date=T[-1],n=len(C))
    except Exception as e:
        err[s['id']]=str(e)[:60];return None
with ThreadPoolExecutor(8) as ex:res=list(ex.map(one,S))
idx=[r for r in res if r];missing=[s['id'] for s,r in zip(S,res) if not r]
def tv():
    body=json.dumps({"filter":[{"left":"type","operation":"in_range","right":["stock"]}],"columns":["name","description","close","change","volume"],"range":[0,600]}).encode()
    out={}
    for pay in (body,json.dumps({"symbols":{"tickers":["EGX:EGX30","EGX:EGX70EWI"]},"columns":["name","description","close","change","volume"]}).encode()):
        try:
            r=json.load(urllib.request.urlopen(urllib.request.Request('https://scanner.tradingview.com/egypt/scan',pay,{'Content-Type':'application/json'}),timeout=30))
            for x in r['data']:out[x['s'].split(':')[1]]=x['d']
        except Exception as e:err['_tv']=str(e)[:60]
    return out
T=tv();have={i['id'] for i in idx}
for k,sid in (('EGX30','EGX30'),('EGX70','EGX70EWI')):
    x=T.get(sid)
    if x and k not in have:
        idx=[i for i in idx if i['id']!=k];chg=x[3] or 0
        idx.append(dict(id=k,name=[q['name'] for q in S if q['id']==k][0],kind='index',last=x[2],prev=round(x[2]/(1+chg/100),2),date=d.date.today().isoformat(),n=0,src='tv'))
for sy in S:
    if sy['kind']=='stock' and sy['id'] not in have and sy['id'] in T and T[sy['id']][2] is not None:
        x=T[sy['id']];chg=x[3] or 0
        idx.append(dict(id=sy['id'],name=sy['name'],kind='stock',last=x[2],prev=round(x[2]/(1+chg/100),2),date=d.date.today().isoformat(),n=0,src='tv'))
missing=[s['id'] for s in S if s['id'] not in {i['id'] for i in idx}]
json.dump(dict(fetched_at=d.datetime.now(d.timezone.utc).isoformat(timespec='seconds'),source='Yahoo Finance',ok=len([i for i in idx if i.get('n',0)>=2]),tv_only=len([i for i in idx if i.get('src')=='tv']),total=len(S),missing=missing,items=idx),open('data/index.json','w'),ensure_ascii=False,separators=(',',':'))
print('ok',len([i for i in idx if i.get('n',0)>=2]),'tv',len([i for i in idx if i.get('src')=='tv']),'missing',len(missing),missing[:40]);print(list(err.items())[:3])
json.dump(SHAL,open('data/shal.json','w'),ensure_ascii=False,separators=(',',':'))
print('shal',len(SHAL))
