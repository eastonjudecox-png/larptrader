import sys, json, time
from playwright.sync_api import sync_playwright
URL = sys.argv[1]; OUT = sys.argv[2]; SYMS = sys.argv[3].split(',') if len(sys.argv)>3 else ['BTCUSD','US500','NAS100','EURUSD']
def js_state(pg):
    return pg.evaluate("()=>({sym:curSym,tf:curTf,range:curRange,n:overlayCandles.length,first:overlayCandles[0]&&overlayCandles[0].time,last:overlayCandles[lastBar?overlayCandles.length-1:0]&&overlayCandles[overlayCandles.length-1].time,vis:chart.timeScale().getVisibleLogicalRange(),note:$('cnote').textContent,ls:localStorage.getItem('larptrader.range.v1'),bad:overlayCandles.filter(b=>!(b.high>=b.low&&b.high>=Math.max(b.open,b.close)-1e-9&&b.low<=Math.min(b.open,b.close)+1e-9&&b.close>0)).length})")
with sync_playwright() as p:
    b = p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox'])
    ctx = b.new_context(viewport={'width':390,'height':844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    pg = ctx.new_page(); logs = []
    pg.on('console', lambda m: logs.append(m.type+': '+m.text) if m.type in ('error','warning') else None); pg.on('response', lambda r: logs.append('HTTP%d %s' % (r.status, r.url[:110])) if r.status>=400 else None); pg.on('pageerror', lambda e: logs.append('PAGEERROR '+str(e)))
    pg.goto(URL); pg.wait_for_timeout(6000)
    pg.click("nav button[data-t=charts]"); pg.wait_for_timeout(1500)
    rows = []
    for sym in SYMS:
        pg.evaluate("s=>pickSym(s)", sym); pg.wait_for_timeout(1500)
        for r in ['1D','1W','1M','3M','ALL']:
            pg.evaluate("r=>setRange(r)", r)
            pg.wait_for_timeout(2500)
            st0 = js_state(pg)
            pg.wait_for_timeout(9000 if r in ('ALL','3M') else 3000)
            st = js_state(pg)
            span = (st['last']-st['first'])/86400 if st['n'] else 0
            print(f"{sym:7} {r:3} tf={st['tf']:3} n_early={st0['n']:5} n={st['n']:5} back={span:8.1f}d bad={st['bad']} vis=({st['vis']['from']:.0f},{st['vis']['to']:.0f}) | {st['note']}")
            rows.append((sym,r,st))
            pg.screenshot(path=f"{OUT}/{sym}-{r}.png")
        # rapid switching
        for r in ['ALL','1D','3M','1W','ALL','1M','1D','3M','ALL','1W']:
            pg.evaluate("r=>setRange(r)", r); pg.wait_for_timeout(120)
        pg.wait_for_timeout(8000)
        st = js_state(pg); print(f"{sym:7} RAPID final range={st['range']} tf={st['tf']} n={st['n']} bad={st['bad']} ls={st['ls']} note={st['note']}")
        assert st['range']=='1W' and st['tf']=='H1' and st['bad']==0 and st['n']>50, st
        pg.screenshot(path=f"{OUT}/{sym}-rapid.png")
    # persistence
    pg.evaluate("r=>setRange(r)", '1M'); pg.wait_for_timeout(500)
    pg.reload(); pg.wait_for_timeout(5000); pg.click("nav button[data-t=charts]"); pg.wait_for_timeout(4000)
    st = js_state(pg); print('PERSIST after reload', st['range'], st['tf'], st['n'], st['ls']); assert st['range']=='1M' and st['tf']=='H4'
    st0 = pg.evaluate("()=>LT.api('/api/state')"); print('positions', [(x['ticket'],x['symbol']) for x in st0['positions']])
    print('LOGS', len(logs), sorted(set(l[:60] for l in logs))[:15])
