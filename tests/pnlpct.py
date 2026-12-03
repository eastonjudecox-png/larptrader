import json, time, sys
from playwright.sync_api import sync_playwright
URL = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else '/workspace/larptrader-pwa-shots/pnlpct'
backup = open('/workspace/larptrader-backups/backup-2026-12-02-2335.json').read()
backup_obj = json.loads(backup)

def pct_text(el):
    return el.evaluate("e => (e.querySelector('.pct')||{}).textContent || ''")

with sync_playwright() as p:
    b = p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox'])
    ctx = b.new_context(viewport={'width':390,'height':844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    pg = ctx.new_page(); errs=[]
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto(URL); pg.wait_for_timeout(5000)
    sw = pg.evaluate("()=> (navigator.serviceWorker && caches) ? 'ok' : 'no'")
    print('SW cache name probe later')

    r = pg.evaluate("t=>LT.importState(t)", backup); print('import', r)
    pg.reload(); pg.wait_for_timeout(6000)

    # confirm backup not mutated on disk and open ticket intact
    on_disk = json.load(open('/workspace/larptrader-backups/backup-2026-12-02-2335.json'))
    assert on_disk == backup_obj, 'backup file was written to — abort'
    st = pg.evaluate("()=>LT.api('/api/state')")
    pos = [x for x in st['positions'] if x['ticket']==10000006][0]
    print('OPEN', pos['symbol'], pos['side'], pos['lots'], pos['open_price'], pos['sl'], pos['tp'], 'profit', pos['profit'], 'lev', pos.get('leverage'), 'margin_field', pos.get('margin'))
    assert (pos['open_price'], pos['sl'], pos['tp'], pos['lots']) == (27583, 27723.4, 27309.6, 10.01)

    rate = pg.evaluate("()=>LT.usdCad()")
    print('USDCAD', rate)
    # expected margin for open NAS100: lots * contract * open / lev * usdCad (base is not USD)
    m_open = pg.evaluate("p=>LT.marginUsed(p)", pos)
    pct_open = pg.evaluate("p=>LT.pnlPct(p, p.profit)", pos)
    print('OPEN marginUsed', m_open, 'pnlPct', pct_open)
    expect_m = 10.01 * 1 * 27583 / 100 * rate
    print('OPEN expected margin', expect_m, 'diff', abs(m_open-expect_m))
    assert abs(m_open - expect_m) < 0.05

    # History Positions tab: closed trades
    pg.click("nav button[data-t=history]"); pg.wait_for_timeout(800)
    # default histTab is positions, period may be today — switch to all
    pg.evaluate("()=>{histPeriod='all';histTab='positions';renderFull();}")
    pg.wait_for_timeout(400)
    rows = pg.evaluate("""()=>{
      return [...document.querySelectorAll('#deals .pos')].map(el => ({
        text: el.innerText, pl: (el.querySelector('.pl')||{}).innerText, pct: (el.querySelector('.pct')||{}).textContent || '', cls: (el.querySelector('.pl')||{}).className
      }))
    }""")
    print('HIST POSITIONS rows', len(rows))
    for r in rows: print(' ', r)
    assert len(rows) == 5, rows

    # Check each closed trade's % against engine, and dollar text still present
    hist = st['history']  # already newest first, slice 200
    # renderFull uses histList which filters S.history (also newest first from API)
    # But render uses S from subscribe, same data
    calc = pg.evaluate("""()=>{
      const list = (S.history||[]);
      return list.map(x => ({ticket:x.ticket, symbol:x.symbol, profit:x.profit, leverage:x.leverage, margin:x.margin,
        marginUsed: LT.marginUsed(x), pct: LT.pnlPct(x), hasLev: x.leverage!=null}));
    }""")
    print('CALC closed')
    for c in calc:
        print(' ', c)
        assert c['pct'] is not None
        # older 10000001-4 have no stored margin or leverage
        if c['ticket'] in (10000001,10000002,10000003,10000004):
            assert not c['hasLev'] or c.get('margin') in (None,)
        signed = ('+' if c['pct']>0 else '') + f"{c['pct']:.1f}%"
        # find row
        hit = [r for r in rows if f"#{c['ticket']}" in r['text'] or True]
    # match by order: history is newest first in UI? S.history from state API is reversed. In renderFull, histList uses S.history as stored (chronological, oldest first) or reversed?
    # api returns history reversed, but S.history in memory is chronological (oldest first). renderFull uses S.history via histList.
    # So UI is oldest first unless they reverse... histList returns filter of S.history, no reverse. Oldest first.

    # Verify each row has a % and the dollar amount
    for r in rows:
        assert r['pct'].endswith('%') and (r['pct'][0] in '+-' or r['pct'].startswith('0')), r
        assert 'CAD' in r['pl'], r
        assert ('up' in r['cls'] and r['pct'].startswith('+')) or ('dn' in r['cls'] and r['pct'].startswith('-')) or (r['pct'].startswith('0')), r

    # Map tickets to expected formatted pct and confirm presence
    for c in calc:
        signed = ('+' if c['pct']>0 else '') + f"{c['pct']:.1f}%"
        hits = [r for r in rows if signed in r['pct'] and ('CAD' in r['pl'])]
        assert hits, (c, signed, rows)

    pg.screenshot(path=f'{OUT}/history-positions-cad.png')

    # Deals tab
    pg.evaluate("()=>{setHist('deals');}")
    pg.wait_for_timeout(400)
    deals = pg.evaluate("""()=>[...document.querySelectorAll('#deals .pos')].map(el=>({text:el.innerText, pct:(el.querySelector('.pct')||{}).textContent||'', pl:(el.querySelector('.pl')||{}).innerText}))""")
    outs = [d for d in deals if d['pct']]
    ins = [d for d in deals if 'in ' in d['text'] or d['text'].lower().startswith('in')]
    print('DEALS total', len(deals), 'with pct', len(outs))
    assert len(outs) == 5
    # in-rows should not have a percent (they show 0.00)
    pg.screenshot(path=f'{OUT}/history-deals-cad.png')

    # Trade tab open position
    pg.click("nav button[data-t=trade]"); pg.wait_for_timeout(800)
    trade = pg.evaluate("""()=>{
      const el = document.querySelector('#positions .pos');
      return {text: el && el.innerText, pl: el && (el.querySelector('.pl')||{}).innerText, pct: el && (el.querySelector('.pct')||{}).textContent, cls: el && (el.querySelector('.pl')||{}).className};
    }""")
    print('TRADE', trade)
    assert trade['pct'] and trade['pct'].endswith('%')
    # dollar unchanged format: fmt() without currency on Trade tab
    assert 'CAD' not in (trade['pl'] or '').replace(trade['pct'],'')
    open_signed = ('+' if pct_open>0 else '') + f"{pct_open:.1f}%"
    # live profit may have ticked; re-read
    live = pg.evaluate("()=>{const p=S.positions.find(x=>x.ticket===10000006); return {profit:p.profit, pct:LT.pnlPct(p), margin:LT.marginUsed(p)};}")
    print('LIVE open', live)
    live_signed = ('+' if live['pct']>0 else '') + f"{live['pct']:.1f}%"
    assert trade['pct'] == live_signed, (trade['pct'], live_signed)
    pg.screenshot(path=f'{OUT}/trade-open-cad.png')

    # Toggle USD: prices change, percentages must stay the same
    cad_hist = pg.evaluate("()=>{histPeriod='all';histTab='positions';setTab?null:null;}")
    pg.evaluate("()=>setPriceCcy('USD')")
    pg.wait_for_timeout(400)
    pg.click("nav button[data-t=history]"); pg.wait_for_timeout(300)
    pg.evaluate("()=>{histPeriod='all';histTab='positions';renderFull();}")
    pg.wait_for_timeout(300)
    rows_usd = pg.evaluate("""()=>[...document.querySelectorAll('#deals .pos')].map(el=>({pct:(el.querySelector('.pct')||{}).textContent, pl:(el.querySelector('.pl')||{}).innerText, text:el.innerText}))""")
    pcts_cad = [r['pct'] for r in rows]
    pcts_usd = [r['pct'] for r in rows_usd]
    print('PCT CAD', pcts_cad)
    print('PCT USD', pcts_usd)
    assert pcts_cad == pcts_usd, (pcts_cad, pcts_usd)
    # dollar amounts (account ccy) stay CAD
    for r in rows_usd:
        assert 'CAD' in r['pl']
    # entry/exit prices should no longer have CAD tag on index rows
    pg.screenshot(path=f'{OUT}/history-positions-usd.png')

    pg.click("nav button[data-t=trade]"); pg.wait_for_timeout(400)
    trade_usd = pg.evaluate("""()=>{
      const el=document.querySelector('#positions .pos');
      return {pct:(el.querySelector('.pct')||{}).textContent, text:el.innerText};
    }""")
    live2 = pg.evaluate("()=>{const p=S.positions.find(x=>x.ticket===10000006); return LT.pnlPct(p);}")
    print('TRADE USD pct', trade_usd['pct'], 'live', live2)
    # allow one tick of drift in the last decimal by recomputing from the displayed? compare against live
    live_signed2 = ('+' if live2>0 else '') + f"{live2:.1f}%"
    assert trade_usd['pct'] == live_signed2
    pg.screenshot(path=f'{OUT}/trade-open-usd.png')
    pg.evaluate("()=>setPriceCcy('CAD')")

    # Scratch closed trade: tiny EURUSD, then close. Does not write the on-disk backup.
    # Need valid SL/TP for a buy or sell. Use API if possible.
    # Check order API
    before_tickets = pg.evaluate("()=>({pos:S.positions.map(p=>p.ticket), hist:S.history.map(h=>h.ticket)})")
    placed = pg.evaluate("""()=>{
      const q = S.quotes.EURUSD;
      const sp = S.specs ? null : null;
      const mid = q.mid, d = q.digits, bid=q.bid, ask=q.ask;
      // sell: sl above ask, tp below bid
      const sl = +(bid + 0.01000).toFixed(5);
      const tp = +(bid - 0.01000).toFixed(5);
      return LT.api('/api/order', {symbol:'EURUSD', side:'sell', lots:0.10, sl, tp, mode:'manual'});
    }""")
    print('SCRATCH ORDER', placed)
    assert placed.get('ok') or placed.get('ticket') or (placed.get('positions') or placed.get('position') or 'error' not in str(placed).lower()), placed
    # inspect return shape
    st2 = pg.evaluate("()=>LT.api('/api/state')")
    scratch = [x for x in st2['positions'] if x['ticket'] not in before_tickets['pos'] and x['symbol']=='EURUSD']
    print('scratch pos', scratch)
    assert len(scratch)==1
    tix = scratch[0]['ticket']
    pg.click("nav button[data-t=trade]"); pg.wait_for_timeout(500)
    pg.screenshot(path=f'{OUT}/trade-scratch-open.png')
    closed = pg.evaluate("t=>LT.api('/api/close', {ticket:t})", tix)
    print('SCRATCH CLOSE', closed)
    st3 = pg.evaluate("()=>LT.api('/api/state')")
    deal = [h for h in st3['history'] if h['ticket']==tix][0]
    print('SCRATCH DEAL', {k:deal[k] for k in deal if k in ('ticket','symbol','lots','open_price','close_price','profit','margin','leverage','exit')})
    assert deal.get('margin') and deal['margin']>0
    pct_s = pg.evaluate("d=>LT.pnlPct(d)", deal)
    print('SCRATCH pct', pct_s, 'profit', deal['profit'], 'margin', deal['margin'], 'profit/margin*100', 100*deal['profit']/deal['margin'])
    assert abs(pct_s - 100*deal['profit']/deal['margin']) < 1e-9

    pg.evaluate("()=>{if (typeof refresh==='function') refresh();}")
    pg.wait_for_timeout(800)
    pg.click("nav button[data-t=history]"); pg.wait_for_timeout(400)
    pg.evaluate("()=>{histPeriod='all';histTab='positions';renderFull();}")
    pg.wait_for_timeout(400)
    rows3 = pg.evaluate("""()=>[...document.querySelectorAll('#deals .pos')].map(el=>({text:el.innerText,pct:(el.querySelector('.pct')||{}).textContent,pl:(el.querySelector('.pl')||{}).innerText}))""")
    print('ALL HIST ROWS', [(r['text'][:40], r['pct']) for r in rows3])
    scratch_row = [r for r in rows3 if 'EURUSD' in r['text']]
    print('SCRATCH ROW', scratch_row)
    assert scratch_row and scratch_row[0]['pct'].endswith('%')
    pg.screenshot(path=f'{OUT}/history-positions-scratch.png')

    # original tickets unchanged
    st4 = pg.evaluate("()=>LT.api('/api/state')")
    pos4 = [x for x in st4['positions'] if x['ticket']==10000006][0]
    assert (pos4['open_price'], pos4['sl'], pos4['tp'], pos4['lots'])==(27583,27723.4,27309.6,10.01)
    hist_orig = {h['ticket']: h['profit'] for h in st4['history'] if h['ticket']<=10000005}
    orig_profits = {h['ticket']: h['profit'] for h in backup_obj['state']['history']}
    assert hist_orig == orig_profits, (hist_orig, orig_profits)

    on_disk2 = json.load(open('/workspace/larptrader-backups/backup-2026-12-02-2335.json'))
    assert on_disk2 == backup_obj, 'backup file mutated'

    print('ERRORS', errs)
    assert not errs
    print('OK')
