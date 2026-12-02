import sys, json, time
from playwright.sync_api import sync_playwright
URL = sys.argv[1]; OUT = sys.argv[2] if len(sys.argv) > 2 else '/workspace/larptrader-pwa-shots'
with sync_playwright() as p:
    b = p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox'])
    ctx = b.new_context(viewport={'width':390,'height':844}, device_scale_factor=3, is_mobile=True, has_touch=True,
        user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1')
    pg = ctx.new_page(); logs = []
    pg.on('console', lambda m: logs.append(m.type+': '+m.text)); pg.on('pageerror', lambda e: logs.append('PAGEERROR '+str(e)))
    pg.goto(URL); pg.wait_for_timeout(9000)
    q = pg.evaluate("()=>LT.api('/api/live')")
    qs = q['quotes']
    print('QUOTES:'); 
    for s,v in qs.items(): print(' ', s, v.get('bid'), v.get('ask'), v.get('status'), v.get('src'), 'lo/hi', v.get('low'), v.get('high'))
    pg.screenshot(path=OUT+'/01-quotes.png')
    sw = pg.evaluate("async()=>{const r=await navigator.serviceWorker.ready; return {scope:r.scope, active:!!r.active}}")
    print('SW', sw)
    man = pg.evaluate("async()=>{const l=document.querySelector('link[rel=manifest]').href; const r=await fetch(l); return {url:l, ok:r.ok, j:await r.json()}}"); print('MANIFEST', man['ok'], man['url'], man['j']['start_url'])
    print('apple-touch-icon', pg.evaluate("()=>document.querySelector('link[rel=apple-touch-icon]').href"))
    pg.evaluate("openOrder('EURUSD','buy')"); pg.wait_for_timeout(500); pg.screenshot(path=OUT+'/02-order.png')
    pg.on('dialog', lambda d: d.accept())
    pg.click("#btn-buy"); pg.wait_for_timeout(800)
    pg.evaluate("typeof closeSheet==='function'&&closeSheet()"); pg.wait_for_timeout(200)
    pg.click("nav button[data-t=trade]"); pg.wait_for_timeout(500)
    st = pg.evaluate("()=>LT.api('/api/state')")
    print('POSITIONS', [(x['ticket'],x['symbol'],x['side'],x['lots'],x['open_price']) for x in st['positions']])
    assert len(st['positions'])==1, 'order not opened'
    pg.screenshot(path=OUT+'/03-trade-open.png')
    pg.reload(); pg.wait_for_timeout(5000)
    st = pg.evaluate("()=>LT.api('/api/state')"); print('AFTER RELOAD positions', len(st['positions']), 'balance', st['metrics']['balance'])
    assert len(st['positions'])==1, 'did not persist'
    pg.click("nav button[data-t=trade]"); pg.wait_for_timeout(500)
    pg.click(".pos"); pg.wait_for_timeout(300); pg.click("text=Close position at market"); pg.wait_for_timeout(1000)
    st = pg.evaluate("()=>LT.api('/api/state')"); print('AFTER CLOSE positions', len(st['positions']), 'history', [(h['symbol'],h['profit'],h['exit']) for h in st['history']], 'balance', st['metrics']['balance'])
    assert len(st['positions'])==0 and len(st['history'])==1
    pg.click("nav button[data-t=history]"); pg.wait_for_timeout(400); pg.screenshot(path=OUT+'/04-history.png')
    pg.reload(); pg.wait_for_timeout(4000)
    st = pg.evaluate("()=>LT.api('/api/state')"); print('AFTER RELOAD 2 history', len(st['history']), 'balance', st['metrics']['balance'])
    assert len(st['history'])==1
    pg.click("nav button[data-t=charts]"); pg.wait_for_timeout(5000); pg.screenshot(path=OUT+'/05-chart.png')
    print('CHART NOTE:', pg.inner_text('#cnote'))
    # chart per symbol sanity
    for s in ['BTCUSD','XAUUSD','USDJPY','NAS100','US30','USDCAD','DOGEUSD']:
        for tf in ['M1','H4']:
            r = pg.evaluate("([s,t])=>LT.api('/api/candles?sym='+s+'&tf='+t)", [s,tf])
            print('CANDLES', s, tf, len(r['candles']), r.get('src'), r['candles'][-1] if r['candles'] else r.get('error'))
    pg.click("nav button[data-t=settings]"); pg.wait_for_timeout(400); pg.screenshot(path=OUT+'/06-settings.png')
    ctx.set_offline(True); pg.reload(); pg.wait_for_timeout(2500)
    print('OFFLINE SHELL loads:', pg.title(), pg.evaluate("()=>!!window.LT"))
    pg.screenshot(path=OUT+'/07-offline-shell.png')
    print('LOGS:', *[l for l in logs if 'ERR' in l.upper() or 'error' in l][:15], sep='\n  ')
    b.close()
