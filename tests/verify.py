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
    for s in ['BTCUSD','XAUUSD','USDJPY','NAS100','US30','US500','USDCAD','DOGEUSD','NVDA','AAPL']:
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

    # US500 (S&P 500) via the same SPY perp proxy as US30
    q5 = st['quotes']['US500']
    spec5 = st['specs']['US500']
    print('US500', 'kind', spec5.get('kind'), 'contract', spec5.get('contract'), 'bid', q5.get('bid'), 'ask', q5.get('ask'), 'mid', q5.get('mid'), q5.get('status'), q5.get('src'), q5.get('label'))
    assert spec5['kind']=='index' and spec5['contract']==1
    assert q5.get('src')=='proxy' and q5.get('bid') and q5['bid'] > 0
    assert 7000 <= q5['mid'] <= 8000, ('US500 mid not on S&P scale', q5)
    assert abs(q5['ask'] - q5['bid'] - 5.0) < 0.15, ('US500 spread should be ~5 points', q5)

    # display-only CAD/USD price toggle
    rate = pg.evaluate("()=>LT.usdCad()")
    print('USDCAD rate', rate, 'default priceCcy', pg.evaluate("()=>priceCcy"))
    assert 1.3 < rate < 1.6
    assert pg.evaluate("()=>priceCcy") == 'CAD'
    mid5 = q5['mid']
    view5 = pg.evaluate("m=>pxView('US500', m)", mid5)
    print('US500 USD', mid5, 'CAD', view5, 'expect', mid5*rate)
    assert abs(view5 - mid5*rate) < 0.05
    eu = st['quotes']['EURUSD']['mid']
    assert abs(pg.evaluate("m=>pxView('EURUSD', m)", eu) - eu) < 1e-12, 'forex must stay native'
    pg.evaluate("()=>setPriceCcy('USD')")
    assert pg.evaluate("()=>priceCcy") == 'USD'
    assert abs(pg.evaluate("m=>pxView('US500', m)", mid5) - mid5) < 1e-9
    pg.evaluate("()=>setPriceCcy('CAD')")
    assert pg.evaluate("()=>priceCcy") == 'CAD'
    # SL/TP typed in CAD must round-trip to native USD in the engine
    pg.evaluate("()=>{ setPriceCcy('CAD'); openOrder('US500','buy'); }")
    pg.wait_for_timeout(400)
    ticket = pg.evaluate("""()=>{
      const s='US500', sl=parseFloat(document.getElementById('osl').value), tp=parseFloat(document.getElementById('otp').value);
      return {sl, tp, slUsd:+pxNative(s,sl), tpUsd:+pxNative(s,tp), ask:S.quotes.US500.ask, k:pxRate(), digits:S.quotes.US500.digits, tag:(document.getElementById('odesc')||{}).textContent};
    }""")
    print('CAD TICKET', ticket)
    assert 'CAD' in (ticket.get('tag') or '')
    assert abs(ticket['sl'] - ticket['slUsd']*ticket['k']) < 0.2
    r_cad = pg.evaluate("()=>sendOrder('buy')")
    # sendOrder is async; evaluate waits. Then read state.
    stc = pg.evaluate("()=>LT.api('/api/state')")
    posc = [x for x in stc['positions'] if x['symbol']=='US500']
    print('CAD ORDER positions', [(x['ticket'], x['open_price'], x['sl'], x['tp']) for x in posc])
    assert posc, ('expected a US500 position', r_cad, stc.get('positions'))
    pc = posc[-1]
    dig = ticket['digits']
    tol = max(0.2, 2 * 10**(-dig) * ticket['k'])
    # engine stores USD; compare to the converted ticket values
    assert abs(pc['sl'] - ticket['slUsd']) <= 10**(-dig) + 1e-6, (pc['sl'], ticket['slUsd'])
    assert abs(pc['tp'] - ticket['tpUsd']) <= 10**(-dig) + 1e-6, (pc['tp'], ticket['tpUsd'])
    # modify: type a new CAD SL/TP and ensure USD is stored
    sl2c = ticket['slUsd'] * 0.998 * ticket['k']
    tp2c = ticket['tpUsd'] * 1.002 * ticket['k']
    pg.evaluate("([t,sl,tp])=>{ setPriceCcy('CAD'); openModify(t); document.getElementById('modsl').value=sl; document.getElementById('modtp').value=tp; return saveModify(); }", [pc['ticket'], f"{sl2c:.{dig}f}", f"{tp2c:.{dig}f}"])
    pg.wait_for_timeout(400)
    stm = pg.evaluate("()=>LT.api('/api/state')")
    pm = next(x for x in stm['positions'] if x['ticket']==pc['ticket'])
    exp_sl = pg.evaluate("([s,v])=>+pxNative(s,+v)", ['US500', float(f"{sl2c:.{dig}f}")])
    exp_tp = pg.evaluate("([s,v])=>+pxNative(s,+v)", ['US500', float(f"{tp2c:.{dig}f}")])
    print('CAD MODIFY stored', pm['sl'], pm['tp'], 'expect', exp_sl, exp_tp)
    assert abs(pm['sl'] - exp_sl) <= 10**(-dig) + 1e-6
    assert abs(pm['tp'] - exp_tp) <= 10**(-dig) + 1e-6
    pg.evaluate("t=>LT.api('/api/close',{ticket:t})", pc['ticket'])
    pg.evaluate("typeof closeSheet==='function'&&closeSheet()")

    # existing CAD backup with an open NAS100 short still imports
    prev = pg.evaluate("()=>LT.exportState()")
    easton = open('/workspace/larptrader-backups/backup-2026-12-02-2335.json').read()
    pg.evaluate("s=>LT.importState(s)", easton)
    st_e = pg.evaluate("()=>LT.api('/api/state')")
    pos_e = st_e['positions']
    print('BACKUP IMPORT positions', [(x['ticket'], x['symbol'], x['side'], x['lots']) for x in pos_e], 'balance', st_e['metrics']['balance'], 'hist', len(st_e['history']), 'ccy', st_e['account']['currency'])
    assert st_e['account']['currency']=='CAD'
    assert abs(st_e['metrics']['balance'] - 13360.39) < 0.02
    assert any(x['ticket']==10000006 and x['symbol']=='NAS100' and x['side']=='sell' and abs(x['lots']-10.01)<1e-9 and abs(x['open_price']-27583)<0.05 and abs(x['sl']-27723.4)<0.05 for x in pos_e), pos_e
    assert len(st_e['history'])==5
    pg.evaluate("s=>LT.importState(s)", prev)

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
    # restore EURUSD after the liquidation test mid
    pg.evaluate("p=>LT.testPut('EURUSD', p)", mid)
    q = pg.evaluate("()=>LT.api('/api/live')")['quotes']['EURUSD']
    mid, bid, ask, dig = q['mid'], q['bid'], q['ask'], q['digits']

    # any whole number 1-100 is accepted; 0 and 101 are not
    bad0 = pg.evaluate("([a,d])=>LT.api('/api/order',{symbol:'EURUSD',side:'buy',lots:0.01,sl:(a*0.99).toFixed(d),tp:(a*1.02).toFixed(d),leverage:0})", [ask, dig])
    bad101 = pg.evaluate("([a,d])=>LT.api('/api/order',{symbol:'EURUSD',side:'buy',lots:0.01,sl:(a*0.99).toFixed(d),tp:(a*1.02).toFixed(d),leverage:101})", [ask, dig])
    r7 = pg.evaluate("([a,d])=>LT.api('/api/order',{symbol:'EURUSD',side:'buy',lots:0.01,sl:(a*0.99).toFixed(d),tp:(a*1.02).toFixed(d),leverage:7})", [ask, dig])
    print('LEV RANGE', bad0.get('ok'), bad0.get('error'), bad101.get('ok'), bad101.get('error'), r7.get('ok'), (r7.get('position') or {}).get('leverage'))
    assert not bad0.get('ok') and not bad101.get('ok')
    assert r7.get('ok') and r7['position']['leverage']==7
    pg.evaluate("t=>LT.api('/api/close',{ticket:t})", r7['position']['ticket'])

    # leverage slider 1-100, default 100x, live readout at 3x
    pg.evaluate("typeof closeSheet==='function'&&closeSheet()")
    pg.evaluate("openOrder('EURUSD','buy')"); pg.wait_for_timeout(400)
    slinfo = pg.evaluate("""()=>{
      const el=document.getElementById('olev'), rd=document.getElementById('olevread');
      return el && {min:el.min,max:el.max,step:el.step,value:el.value,read:rd&&rd.textContent,tag:el.tagName};
    }""")
    print('SLIDER', slinfo)
    assert slinfo and slinfo['tag']=='INPUT' and slinfo['min']=='1' and slinfo['max']=='100' and slinfo['value']=='100'
    assert slinfo['read']=='100x'
    pg.evaluate("""()=>{const el=document.getElementById('olev'); el.value=3; el.dispatchEvent(new Event('input',{bubbles:true}));}""")
    pg.wait_for_timeout(200)
    sl3 = pg.evaluate("""()=>({v:document.getElementById('olev').value, read:document.getElementById('olevread').textContent, lev:selectedLev(), liq:document.getElementById('oliq').textContent})""")
    print('SLIDER 3x', sl3)
    assert sl3['v']=='3' and sl3['read']=='3x' and sl3['lev']==3
    assert sl3['liq'] and sl3['liq']!='—'
    pg.evaluate("typeof closeSheet==='function'&&closeSheet()")

    # dotted SL (red) and TP (green) overlay lines for the current symbol
    stc = pg.evaluate("()=>LT.api('/api/state')")
    for p0 in list(stc.get('positions') or []):
        pg.evaluate("t=>LT.api('/api/close',{ticket:t})", p0['ticket'])
    stc = pg.evaluate("()=>LT.api('/api/state')")
    q = stc['quotes']['EURUSD']
    ask, dig = q['ask'], q['digits']
    slv = round(ask * 0.997, dig)
    tpv = round(ask * 1.006, dig)
    ro = pg.evaluate("o=>LT.api('/api/order',o)", {'symbol':'EURUSD','side':'buy','lots':0.01,'sl':slv,'tp':tpv,'leverage':3})
    print('SLTP OPEN', ro.get('ok'), ro.get('error'), (ro.get('position') or {}).get('sl'), (ro.get('position') or {}).get('tp'))
    assert ro.get('ok'), ro
    ticket = ro['position']['ticket']
    pg.evaluate("async()=>{await refresh();}")
    pg.click("nav button[data-t=charts]"); pg.wait_for_timeout(2500)
    pg.evaluate("()=>{ if (typeof fitLevelPrices==='function') fitLevelPrices(overlayCandles); if (typeof scheduleOverlay==='function') scheduleOverlay(); }")
    pg.wait_for_timeout(400)
    lines = pg.evaluate("()=>window._ovLines||[]")
    print('OV LINES', lines)
    titles = {(L.get('title') or '') for L in lines}
    assert any((L.get('title') or '').startswith('BUY') or (L.get('title') or '').startswith('SELL') for L in lines), lines
    sl_line = next((L for L in lines if L.get('title')=='SL'), None)
    tp_line = next((L for L in lines if L.get('title')=='TP'), None)
    assert sl_line, ('missing SL', lines)
    assert tp_line, ('missing TP', lines)
    assert abs(sl_line['price']-slv) < 1e-6
    assert abs(tp_line['price']-tpv) < 1e-6
    assert sl_line['color'].lower() in ('#d04834','#ff3b30','#c0392b')
    assert tp_line['color'].lower() in ('#34c759','#26a69a','#2ecc71')

    # update after Modify
    sl2 = round(ask * 0.995, dig)
    tp2 = round(ask * 1.008, dig)
    rm = pg.evaluate("o=>LT.api('/api/modify',o)", {'ticket':ticket,'sl':sl2,'tp':tp2})
    print('SLTP MODIFY', rm.get('ok'), rm.get('error'))
    assert rm.get('ok'), rm
    pg.evaluate("async()=>{await refresh(); if (typeof fitLevelPrices==='function') fitLevelPrices(overlayCandles); if (typeof scheduleOverlay==='function') scheduleOverlay();}")
    pg.wait_for_timeout(400)
    lines2 = pg.evaluate("()=>window._ovLines||[]")
    print('OV LINES AFTER MODIFY', lines2)
    sl_line2 = next((L for L in lines2 if L.get('title')=='SL'), None)
    tp_line2 = next((L for L in lines2 if L.get('title')=='TP'), None)
    assert sl_line2 and abs(sl_line2['price']-sl2) < 1e-6, lines2
    assert tp_line2 and abs(tp_line2['price']-tp2) < 1e-6, lines2

    # clear when the trade is closed
    pg.evaluate("t=>LT.api('/api/close',{ticket:t})", ticket)
    pg.evaluate("async()=>{await refresh(); if (typeof scheduleOverlay==='function') scheduleOverlay();}")
    pg.wait_for_timeout(400)
    lines3 = pg.evaluate("()=>window._ovLines||[]")
    print('OV LINES AFTER CLOSE', lines3)
    assert not any(L.get('title') in ('SL','TP') or (L.get('title') or '').startswith('BUY') or (L.get('title') or '').startswith('SELL') for L in lines3), lines3

    pg.click("nav button[data-t=settings]"); pg.wait_for_timeout(400); pg.screenshot(path=OUT+'/06-settings.png')
    ctx.set_offline(True); pg.reload(); pg.wait_for_timeout(2500)
    print('OFFLINE SHELL loads:', pg.title(), pg.evaluate("()=>!!window.LT"))
    pg.screenshot(path=OUT+'/07-offline-shell.png')
    print('LOGS:', *[l for l in logs if 'ERR' in l.upper() or 'error' in l][:15], sep='\n  ')
    b.close()
