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
    for s in ['BTCUSD','XAUUSD','USDJPY','NAS100','US30','USDCAD','DOGEUSD','NVDA','AAPL']:
        for tf in ['M1','H4']:
            r = pg.evaluate("([s,t])=>LT.api('/api/candles?sym='+s+'&tf='+t)", [s,tf])
            print('CANDLES', s, tf, len(r['candles']), r.get('src'), r['candles'][-1] if r['candles'] else r.get('error'))
            assert r.get('candles') and len(r['candles']) > 10, (s, tf, r.get('error'))
    st = pg.evaluate("()=>LT.api('/api/state')")
    for s in ['NVDA','AMD','AAPL','AMZN','MSFT','TSLA','GOOGL','META']:
        spec = st['specs'][s]
        q = st['quotes'][s]
        print('STOCK', s, 'kind', spec.get('kind'), 'contract', spec.get('contract'), 'bid', q.get('bid'), 'ask', q.get('ask'), q.get('status'), q.get('src'), q.get('label'))
        assert spec['kind']=='stock' and spec['contract']==1
        assert q.get('bid') and q.get('ask') and q['bid'] > 0, s

    # --- per-trade leverage ---
    q = st['quotes']['EURUSD']
    mid, bid, ask, dig = q['mid'], q['bid'], q['ask'], q['digits']
    n1 = pg.evaluate("m=>LT.notionalAcct(LT.config.symbols.EURUSD, 0.01, m)", mid)
    m3 = pg.evaluate("m=>LT.marginAcct(LT.config.symbols.EURUSD, 0.01, m, 3)", mid)
    m100 = pg.evaluate("m=>LT.marginAcct(LT.config.symbols.EURUSD, 0.01, m, 100)", mid)
    print('MARGIN notional0.01', n1, '3x', m3, 'acct100', m100)
    assert abs(m3 - n1/3) < 0.02 and abs(m100 - n1/100) < 0.02

    liq_l = pg.evaluate("o=>LT.liqPrice(LT.config.symbols.EURUSD,'buy',0.01,o,10,o)", ask)
    liq_s = pg.evaluate("o=>LT.liqPrice(LT.config.symbols.EURUSD,'sell',0.01,o,10,o)", bid)
    print('LIQ 10x long', liq_l, 'short', liq_s, 'entry', ask, bid)
    assert liq_l < ask and liq_l > 0
    assert liq_s > bid
    assert abs((ask-liq_l)/ask - 0.095) < 0.02
    assert abs((liq_s-bid)/bid - 0.095) < 0.02

    nlot = pg.evaluate("m=>LT.notionalAcct(LT.config.symbols.EURUSD, 1, m)", mid)
    got = pg.evaluate("m=>LT.amountToLots('EURUSD', 2000, 3, m)", mid)
    raw = 2000 * 3 / nlot
    exp = max(0.01, min(50, round(raw/0.01)*0.01))
    print('AMOUNT 2000 CAD @3x lots', got, 'expected', exp)
    assert abs(got - exp) < 0.011

    # default (no leverage in the request) uses account 1:100
    r0 = pg.evaluate("([a,d])=>LT.api('/api/order',{symbol:'EURUSD',side:'buy',lots:0.01,sl:(a*0.99).toFixed(d),tp:(a*1.02).toFixed(d)})", [ask, dig])
    print('DEFAULT LEV order', r0.get('ok'), r0.get('error'), (r0.get('position') or {}).get('leverage'))
    assert r0.get('ok'), r0
    assert r0['position']['leverage'] == 100
    assert r0['position']['liq_price'] is not None
    pg.evaluate("t=>LT.api('/api/close',{ticket:t})", r0['position']['ticket'])

    # old backup without leverage field still loads
    st2 = pg.evaluate("()=>LT.api('/api/state')")
    bak = json.loads(pg.evaluate("()=>LT.exportState()"))
    pos = dict(ticket=10000999, symbol='EURUSD', side='buy', lots=0.01, open_time=st2['created'],
               open_price=ask, sl=ask*0.99, tp=ask*1.02, mode='manual', last_mid=mid)
    bak['state']['positions'] = [pos]
    bak['state']['history'] = []
    bak['state']['currency'] = 'CAD'
    bak['state']['ver'] = 2
    pg.evaluate("s=>LT.importState(s)", json.dumps(bak))
    st3 = pg.evaluate("()=>LT.api('/api/state')")
    p3 = st3['positions'][0]
    # posLeverage is applied on import; account default is 1:100
    print('BACKUP pos', p3.get('leverage'), 'liq', p3.get('liq_price'))
    assert p3.get('leverage') == st3['account']['leverage']
    assert p3.get('liq_price')
    pg.evaluate("t=>LT.api('/api/close',{ticket:t})", p3['ticket'])

    # auto-liquidation on a 10x long when mid crosses liq
    r1 = pg.evaluate("([a,d])=>LT.api('/api/order',{symbol:'EURUSD',side:'buy',lots:0.01,sl:(a*0.80).toFixed(d),tp:(a*1.20).toFixed(d),leverage:10})", [ask, dig])
    print('OPEN 10x', r1.get('ok'), r1.get('error'), 'liq', (r1.get('position') or {}).get('liq_price'))
    assert r1.get('ok'), r1
    liq = r1['position']['liq_price']
    below = round(liq * 0.99, dig)
    live = pg.evaluate("p=>LT.testPut('EURUSD', p)", below)
    left = [x for x in live['positions'] if x['ticket']==r1['position']['ticket']]
    st4 = pg.evaluate("()=>LT.api('/api/state')")
    hist = [h for h in st4['history'] if h.get('ticket')==r1['position']['ticket']]
    print('AUTO-LIQ left', left, 'hist', [(h.get('exit'), h.get('leverage'), h.get('close_price')) for h in hist])
    assert not left, 'position should be liquidated'
    assert hist and hist[0]['exit']=='Liquidated'

    pg.click("nav button[data-t=settings]"); pg.wait_for_timeout(400); pg.screenshot(path=OUT+'/06-settings.png')
    ctx.set_offline(True); pg.reload(); pg.wait_for_timeout(2500)
    print('OFFLINE SHELL loads:', pg.title(), pg.evaluate("()=>!!window.LT"))
    pg.screenshot(path=OUT+'/07-offline-shell.png')
    print('LOGS:', *[l for l in logs if 'ERR' in l.upper() or 'error' in l][:15], sep='\n  ')
    b.close()
