import gzip, http.client, json, os, sys, threading, time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

COINS = ("BTC", "ETH", "XAUT")
FEEDS = {"Delta": ("api.india.delta.exchange", "/v2/tickers?contract_types=call_options,put_options")}
for c in COINS:
    FEEDS[c] = ("api.bybit.com", "/v5/market/tickers?category=option&baseCoin=" + c)
DATA, last_seen = {}, 0   # DATA[feed] = (request start time, {key: quote})
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()

def num(v):
    try: return float(v)
    except (TypeError, ValueError): return 0.0

def parse(feed, j):
    out = {}
    if feed == "Delta":
        for x in j["result"]:
            p = x["symbol"].split("-")
            if len(p) != 4: continue
            t, a, k, d = p
            q = x.get("quotes") or {}
            cv = num(x.get("contract_value")) or {"BTC": .001, "ETH": .01}.get(a, 0)
            out[(a, "20%s-%s-%s" % (d[4:], d[2:4], d[:2]), float(k), t)] = (
                num(q.get("best_bid")), num(q.get("best_ask")), num(q.get("bid_size")) * cv, num(q.get("ask_size")) * cv, num(x.get("spot_price")))
    else:
        for x in j["result"]["list"]:
            p = x["symbol"].split("-")
            a, d, k, t = p[:4]
            key = (a, "20%s-%02d-%02d" % (d[-2:], MONTHS.index(d[-5:-2]) + 1, int(d[:-5])), float(k), t)
            if key in out and p[-1] != "USDT": continue
            out[key] = (num(x.get("bid1Price")), num(x.get("ask1Price")), num(x.get("bid1Size")), num(x.get("ask1Size")), num(x.get("underlyingPrice")))
    return out

def worker(feed, delay):
    host, path = FEEDS[feed]
    time.sleep(delay)
    conn = None
    while True:
        start = time.time()
        if start - last_seen < 30:
            try:
                conn = conn or http.client.HTTPSConnection(host, timeout=15)  # reused: no new handshake each time
                conn.request("GET", path, headers={"User-Agent": "scanner", "Accept-Encoding": "gzip"})
                r = conn.getresponse()
                body = r.read()
                if r.getheader("Content-Encoding") == "gzip": body = gzip.decompress(body)
                if r.status != 200: raise OSError("HTTP %s" % r.status)
                rows = parse(feed, json.loads(body))
                if start > DATA.get(feed, (0,))[0]: DATA[feed] = (start, rows)
            except Exception as e:
                print("Feed error:", feed, e)
                if conn: conn.close()
                conn = None
                time.sleep(2)
        time.sleep(max(0.05, 5 - (time.time() - start)))  # fresh prices every 5 seconds

def snapshot():
    now = time.time()
    fresh = {f: v for f, v in list(DATA.items()) }  # last prices are always kept; the page dims old ones
    delta = fresh.get("Delta", (0, {}))[1]
    bybit = {}
    for c in COINS:
        bybit.update(fresh.get(c, (0, {}))[1])
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")
    rows = []
    for key in set(delta) & set(bybit):  # only contracts listed on BOTH exchanges
        if key[1] < today: continue
        d, b = delta.get(key), bybit.get(key)
        rows.append([*key, *(d[:4] if d else (0, 0, 0, 0)), *(b[:4] if b else (0, 0, 0, 0)), (b or d)[4]])
    feeds = {f: [len(fresh[f][1]), round(now - fresh[f][0], 1)] if f in fresh else None for f in FEEDS}
    return {"rows": rows, "feeds": feeds}

PAGE = r'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=1100"><title>Arbitrage Tool</title><style>
body{margin:0;padding:14px;background:#0b0f19;color:#e8eef8;font:14px system-ui,sans-serif}h1{margin:0;font-size:22px}p{color:#8b9bb4;margin:6px 0}[hidden]{display:none!important}
.home{display:flex;gap:20px;justify-content:center;align-items:center;min-height:85vh}.home a{width:320px;padding:50px 20px;text-align:center;font-size:22px;font-weight:700;color:#fff;text-decoration:none;background:#151b2b;border:1px solid #5b8cff;border-radius:14px}
.back{color:#5b8cff;text-decoration:none}.f{display:flex;gap:10px;margin:12px 0;align-items:flex-end}label{display:grid;gap:4px;color:#8b9bb4;font-size:12px}
select,input,button{font:inherit;color:#e8eef8;background:#151b2b;border:1px solid #273149;border-radius:8px;padding:8px}input{width:100px}button{background:#5b8cff;border:0;padding:9px 18px}
.c{display:grid;grid-template-columns:repeat(5,1fr);gap:10px}.c div{background:#151b2b;border:1px solid #273149;border-radius:10px;padding:10px;color:#8b9bb4;font-size:12px}.c b{display:block;font-size:20px;color:#e8eef8}
.w{overflow:auto;max-height:68vh;border:1px solid #273149;border-radius:10px}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}
th,td{padding:9px 10px;text-align:right;border-bottom:1px solid #1f3a33}th{position:sticky;top:0;background:#1a2133;color:#8b9bb4}td:nth-child(-n+4),th:nth-child(-n+4){text-align:left}
#rows tr{background:#10261f}#rows tr.old{opacity:.45}.g{color:#2ee59d;font-weight:700}.r{color:#ff6b5e}.yl input{background:#f5e663;color:#111}
</style></head><body>
<div id="home" class="home"><a href="#arb">⚡ Options Arbitrage</a><a href="#calc">🧮 Calculator</a></div>

<div id="arb" hidden><a class="back" href="#">← Home</a><h1>Options Cross Scanner</h1>
<p>Delta Exchange India vs Bybit · BTC, ETH &amp; XAUT · only profitable options: cheaper on Delta, dearer on Bybit · public data, no API keys</p>
<div class="f"><label>Asset<select id="asset"><option value="">BTC + ETH + XAUT</option><option>BTC</option><option>ETH</option><option>XAUT</option></select></label>
<label>Expiry<select id="exp"><option value="">All expiries</option></select></label>
<label>Type<select id="cp"><option value="">Calls + Puts</option><option value="C">Calls</option><option value="P">Puts</option></select></label>
<label>Sort<select id="sort"><option value="diff">Biggest diff $</option><option value="pct">Biggest diff %</option><option value="net">Best net</option></select></label>
<label>Min diff ($)<input id="min" type="number" value="0"></label><label>Min diff (%)<input id="minp" type="number" value="0"></label><label>Min price ($)<input id="minpr" type="number" value="0"></label><button id="pause">Pause</button></div>
<div class="c"><div>Matched contracts<b id="m">0</b></div><div>Bybit dearer than Delta<b id="dear">0</b></div><div>Profit rows shown<b id="shown">0</b></div><div>Best net edge (USD)<b id="best">-</b></div><div>Next refresh<b id="next">Loading…</b></div></div>
<p id="feeds"></p><div class="w"><table><thead><tr><th>Asset</th><th>Expiry</th><th>Strike</th><th>C/P</th><th>Delta bid</th><th>Delta ask</th><th>Bybit bid</th><th>Bybit ask</th><th>Buy on</th><th>Diff $</th><th>Diff %</th><th>Net</th></tr></thead><tbody id="rows"></tbody></table></div>
<p>Net = per 1 coin after estimated fees. Profit pakka nahi: Bybit 1:30 PM aur Delta 5:30 PM IST par expire hota hai. Sell side me risk hai, extra margin rakho.</p></div>

<div id="calc" hidden><a class="back" href="#">← Home</a><h1>Delta vs <span class="ex">CoinSwitch</span>: rupee-neutral hedge sizing</h1><p>Sirf peele boxes bharo, baaki formula se niklega.</p>
<div class="f yl"><label>Exchange<select id="exn"><option>CoinSwitch</option><option>Shark</option></select></label><label>Coin<select id="coin"><option>ETH</option><option>BTC</option><option>XAUT</option></select></label>
<label>Delta rate (₹ per $)<input id="rd" type="number" value="85"></label><label><span class="ex">CoinSwitch</span> rate (₹ per $)<input id="ru" type="number" value="104"></label><label>Delta lot size (coin)<input id="lot" type="number" value="0.01"></label></div>
<div class="w yl"><table><thead><tr><th>Sell on <span class="ex">CoinSwitch</span> (coin)</th><th>Buy on Delta (exact)</th><th>Buy on Delta (rounded)</th><th>Delta lots</th><th><span class="ex">CoinSwitch</span> exposure ₹ per $1</th><th>Delta exposure ₹ per $1</th><th>Unhedged ₹ per $1</th></tr></thead><tbody id="hrows"></tbody></table></div>
<p>Unhedged minus ho to <span class="ex">CoinSwitch</span> leg bada hai, plus ho to Delta leg. Fees, margin aur expiry ka fark shamil nahi.</p></div>
<script>
const $=i=>document.getElementById(i),all=c=>document.querySelectorAll(c),C=['BTC','ETH','XAUT'];
let data=[],ages={},paused=false,offline=false,expKey='',left=5,busy=false;
$('hrows').innerHTML=[1,2.5,0.8,11.2].map(v=>`<tr><td><input class="sq" type="number" value="${v}"></td>${'<td></td>'.repeat(6)}</tr>`).join('');
function hedge(){
 const v=i=>+$(i).value||0,lot=v('lot'),rd=v('rd'),ru=v('ru');
 all('.ex').forEach(e=>e.textContent=$('exn').value);
 all('.sq').forEach(i=>{const q=+i.value||0,td=i.closest('tr').children,ok=q&&lot&&rd&&ru,exact=ok?q*ru/rd:0,n=ok?Math.round(exact/lot):0,buy=n*lot;
  [exact.toFixed(4),buy.toFixed(4),n,(q*ru).toFixed(2),(buy*rd).toFixed(2),(buy*rd-q*ru).toFixed(2)].forEach((x,j)=>td[j+1].textContent=ok?x:'-')})}
function draw(){
 const v=i=>+$(i).value||0,s=$('sort').value;
 const list=data.map(([a,e,k,t,db,da,dbs,das,bb,ba,bbs,bas,sp])=>{const r={a,e,k,t,db,da,bb,ba,old:offline||Math.max(ages.Delta??99,ages[a]??99)>15};
  if(da&&bb){r.diff=bb-da;r.pct=r.diff/da*100;r.net=r.diff-Math.min(sp*.0001,da*.035)*1.18-Math.min(sp*.0003,bb*.07)}return r});
 const plus=list.filter(x=>x.net>0);
 const r=plus.filter(x=>(!$('asset').value||x.a===$('asset').value)&&(!$('exp').value||x.e===$('exp').value)&&(!$('cp').value||x.t===$('cp').value)&&x.diff>=v('min')&&x.pct>=v('minp')&&x.da>=v('minpr')).sort((a,b)=>b[s]-a[s]);
 $('m').textContent=list.length;$('dear').textContent=list.filter(x=>x.diff>0).length;$('shown').textContent=r.length;
 $('best').textContent=plus.length?Math.max(...plus.map(x=>x.net)).toFixed(2):'-';
 const f=n=>n?n.toFixed(2):'-';
 $('rows').innerHTML=r.map(x=>`<tr class="${x.old?'old':''}"><td>${x.a}</td><td>${x.e}</td><td>${x.k.toLocaleString('en-US')}</td><td class="${x.t==='C'?'g':'r'}">${x.t==='C'?'Call':'Put'}</td><td>${f(x.db)}</td><td>${f(x.da)}</td><td>${f(x.bb)}</td><td>${f(x.ba)}</td><td>Delta</td><td class="g">${x.diff.toFixed(2)}</td><td class="g">${x.pct.toFixed(2)}%</td><td class="g">${x.net.toFixed(2)}</td></tr>`).join('')||'<tr><td colspan="12">Abhi koi profit wala mauka nahi.</td></tr>'}
async function load(){
 if(busy)return;busy=true;$('next').textContent='Loading…';
 try{const j=await (await fetch('/api/rows',{signal:AbortSignal.timeout(10000)})).json();
  data=j.rows;offline=false;ages={};for(const [n,v] of Object.entries(j.feeds))if(v)ages[n]=v[1];
  const ex=[...new Set(data.map(x=>x[1]))].sort();
  if(ex.length&&ex.join()!==expKey){expKey=ex.join();const cur=$('exp').value;$('exp').innerHTML='<option value="">All expiries</option>'+ex.map(e=>'<option>'+e+'</option>').join('');$('exp').value=ex.includes(cur)?cur:''}
  const dot=(k,n)=>{const v=j.feeds[k];return v?`${v[1]>15?'🟡':'🟢'} ${n}: ${v[0]} contracts`:`🔴 ${n}`};
  $('feeds').textContent=[dot('Delta','Delta'),...C.map(c=>dot(c,'Bybit '+c))].join('   ')+'   Updated '+new Date().toLocaleTimeString();
 }catch(e){offline=true;$('feeds').textContent='⚠️ Data ruk gaya. Dhundhli rows purani hain, trade mat karo.'}
 busy=false;left=5;draw()}
function route(){const h=location.hash.slice(1)||'home';['home','arb','calc'].forEach(i=>$(i).hidden=i!==h);if(h==='arb')load()}
['asset','exp','cp','sort','min','minp','minpr'].forEach(i=>$(i).onchange=draw);
['exn','rd','ru','lot'].forEach(i=>$(i).oninput=hedge);all('.sq').forEach(i=>i.oninput=hedge);
$('coin').onchange=()=>{$('lot').value={BTC:.001,ETH:.01}[$('coin').value]||'';hedge()};
$('pause').onclick=()=>{paused=!paused;$('pause').textContent=paused?'Resume':'Pause'};
setInterval(()=>{if(location.hash!=='#arb'||busy)return;if(paused){$('next').textContent='Paused';return}if(--left<=0)load();else $('next').textContent=left+'s'},1000);
window.onhashchange=route;hedge();route();
</script></body></html>
'''

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        global last_seen
        if self.path == "/":
            body, kind = PAGE.encode(), "text/html; charset=utf-8"
        elif self.path == "/api/rows":
            last_seen = time.time()
            body, kind = json.dumps(snapshot()).encode(), "application/json"
        else:
            return self.send_error(404)
        try:
            zipped = "gzip" in self.headers.get("Accept-Encoding", "")
            if zipped: body = gzip.compress(body, 1)
            self.send_response(200)
            if zipped: self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            pass

    def log_message(self, *a): pass

class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)

def main():
    for feed in FEEDS:
        threading.Thread(target=worker, args=(feed, 0), daemon=True).start()
    port = int(os.environ.get("PORT", 8000))
    print("Arbitrage Tool chalu, port", port)
    Server(("0.0.0.0" if "PORT" in os.environ else "127.0.0.1", port), H).serve_forever()

if __name__ == "__main__":
    main()
