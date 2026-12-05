import asyncio, json, random, string, re, sys, websockets, datetime
def m(s): return f"~m~{len(s)}~m~{s}"
def msg(f,p): return m(json.dumps({"m":f,"p":p},separators=(',',':')))
async def get(sym,tf,n=10000):
    cs="cs_"+''.join(random.choices(string.ascii_lowercase,k=12))
    async with websockets.connect("wss://data.tradingview.com/socket.io/websocket",origin="https://www.tradingview.com",open_timeout=20) as ws:
        await ws.send(msg("set_auth_token",["unauthorized_user_token"]))
        await ws.send(msg("chart_create_session",[cs,""]))
        await ws.send(msg("resolve_symbol",[cs,"sds_sym_1",'={"symbol":"%s","adjustment":"splits"}'%sym]))
        await ws.send(msg("create_series",[cs,"sds_1","s1","sds_sym_1",tf,n]))
        buf="";bars=[]
        while True:
            r=await asyncio.wait_for(ws.recv(),30)
            for part in re.split(r"~m~\d+~m~",r):
                if part.startswith("~h~"): await ws.send(m(part)); continue
                if not part.startswith("{"): continue
                j=json.loads(part)
                if "m" not in j: continue
                if j["m"]=="timescale_update":
                    bars=j["p"][1]["sds_1"]["s"]
                if j["m"] in("series_completed",): return bars
                if j["m"] in("symbol_error","critical_error"): return j
for sym in sys.argv[2:]:
    b=asyncio.run(get(sym,sys.argv[1]))
    if isinstance(b,dict): print(sym,b);continue
    f=lambda x:datetime.datetime.utcfromtimestamp(x).isoformat()
    print(sym,sys.argv[1],len(b),f(b[0]["v"][0]),f(b[-1]["v"][0]),b[-1]["v"])
