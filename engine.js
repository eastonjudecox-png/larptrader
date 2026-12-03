/* LarpTrader standalone engine: everything the Python server/account/data code did, running in the browser.
   Paper trading only. State lives in localStorage; prices come from keyless public CORS APIs. */
(function () {
'use strict';
const CFG = window.LT_CONFIG, SPEC = CFG.symbols, SYMS = Object.keys(SPEC);
const KEY = 'larptrader.v1', ARCH = 'larptrader.archive.v1';
// Index proxies: Binance QQQ / SPY perps x a fixed ratio calibrated to NDX / DJIA / ES futures (Dec 2 2026)
const NAS_RATIO = 41.11, US30_RATIO = 69.14, US500_RATIO = 10.017;
const CB_IDS = {}; SYMS.forEach(s => { if (SPEC[s].kind === 'crypto') CB_IDS[s] = SPEC[s].base + '-USD'; });
const nowS = () => Date.now() / 1000;
const iso = ts => new Date((ts == null ? Date.now() : ts * 1000)).toISOString();
const rnd = (x, d) => Number(Number(x).toFixed(d));

// ---------------- contract maths (port of symbols.py) ----------------
const point = sp => Math.pow(10, -sp.digits);
const spreadOf = sp => sp.spread_points * point(sp);
function bidAsk(sp, mid) { const h = spreadOf(sp) / 2; return [rnd(mid - h, sp.digits), rnd(mid + h, sp.digits)]; }
// Quote-ccy amount -> USD (MT5: divide by USDxxx when the quote isn't USD)
const toUsd = (sp, amt, px) => sp.quote === 'USD' ? amt : amt / px;
let lastUsdCad = 0;
try { lastUsdCad = +localStorage.getItem('larptrader.usdcad') || 0; } catch (e) {}
function usdCad() {
  const q = Q.USDCAD;
  if (q && q.mid > 0) {
    lastUsdCad = q.mid;
    try { localStorage.setItem('larptrader.usdcad', String(lastUsdCad)); } catch (e) {}
    return lastUsdCad;
  }
  return lastUsdCad > 0 ? lastUsdCad : 1.426;
}
function acctCcy() { return (ST && ST.currency) || CFG.account.currency || 'CAD'; }
// Quote-ccy amount -> account currency (CAD): USD * USDCAD, already-CAD left alone, other quotes via USD
function toAccount(sp, amt, px) {
  if (sp.quote === acctCcy()) return amt;
  const usd = toUsd(sp, amt, px);
  return acctCcy() === 'USD' ? usd : usd * usdCad();
}
function profitAcct(sp, side, lots, o, c) { const d = side === 'buy' ? c - o : o - c; return toAccount(sp, d * sp.contract * lots, c); }
function notionalAcct(sp, lots, px) {
  const u = sp.contract * lots, usd = sp.base === 'USD' ? u : u * px;
  return acctCcy() === 'USD' ? usd : usd * usdCad();
}
const marginAcct = (sp, lots, px, lev) => notionalAcct(sp, lots, px) / lev;
function clampLev(L, fallback) {
  const n = Math.round(+L);
  if (isFinite(n) && n >= 1 && n <= 100) return n;
  return fallback != null ? fallback : ((ST && ST.leverage) || (CFG.account && CFG.account.leverage) || 100);
}
function posLeverage(p) {
  if (p && p.leverage != null && p.leverage !== '') return clampLev(p.leverage, (ST && ST.leverage) || 100);
  return (ST && ST.leverage) || (CFG.account && CFG.account.leverage) || 100;
}
function liqPrice(sp, side, lots, open, lev, midForNotional) {
  if (!sp || !(lots > 0) || !(open > 0) || !(lev > 0)) return null;
  const px = (midForNotional > 0) ? midForNotional : open;
  const N = notionalAcct(sp, lots, px), M = N / lev, maxLoss = Math.max(0, M - 0.005 * N);
  if (!(maxLoss > 0)) return null;
  const k = sp.contract * lots;
  let c;
  const usdQuoted = sp.quote === 'USD' || sp.quote === acctCcy();
  if (usdQuoted) {
    const coeff = (sp.quote === acctCcy()) ? 1 : (acctCcy() === 'USD' ? 1 : usdCad());
    const den = coeff * k;
    if (!(den > 0)) return null;
    c = side === 'buy' ? open - maxLoss / den : open + maxLoss / den;
  } else {
    const coeff = acctCcy() === 'USD' ? k : k * usdCad();
    if (!(coeff > 0)) return null;
    if (side === 'buy') c = open / (1 + maxLoss / coeff);
    else {
      const den = 1 - maxLoss / coeff;
      if (!(den > 0)) return null;
      c = open / den;
    }
  }
  if (!(c > 0) || !isFinite(c)) return null;
  return rnd(c, sp.digits);
}
function liqPriceFor(p) {
  const sp = SPEC[p.symbol]; if (!sp) return null;
  const mid = (p.last_mid != null) ? p.last_mid : p.open_price;
  return liqPrice(sp, p.side, p.lots, p.open_price, posLeverage(p), mid);
}
function amountToLots(sym, amount, lev, mid) {
  const sp = SPEC[sym]; if (!sp) return CFG.risk.min_lots;
  const step = CFG.risk.lot_step, min = CFG.risk.min_lots, max = CFG.risk.max_lots;
  const px = mid || (Q[sym] && Q[sym].mid);
  if (!(amount > 0) || !(lev > 0) || !(px > 0)) return min;
  const n1 = notionalAcct(sp, 1, px);
  if (!(n1 > 0)) return min;
  let lots = Math.round((amount * lev / n1) / step) * step;
  if (lots < min) lots = min;
  if (lots > max) lots = max;
  return rnd(lots, 2);
}
function hydratePositions() {
  (ST.positions || []).forEach(p => {
    if (p.leverage == null || p.leverage === '') p.leverage = ST.leverage;
    p.liq_price = liqPriceFor(p);
  });
}


// ---------------- state ----------------
function newState() {
  const a = CFG.account;
  return { login: a.login, server: a.server, currency: a.currency, leverage: a.leverage,
    balance: a.starting_balance, deposit: a.starting_balance, positions: [], history: [], next_ticket: 10000001,
    last_check: null, created: iso(), ver: 2 };
}
let ST, migratedFrom = null;
function archiveState(st, why) {
  try {
    const a = JSON.parse(localStorage.getItem(ARCH) || '[]');
    a.push({ archived: iso(), reason: why || 'archive', state: st });
    localStorage.setItem(ARCH, JSON.stringify(a.slice(-5)));
  } catch (e) {}
}
function needsCadMigrate(st) { return !st || st.currency !== 'CAD' || (st.ver || 0) < 2; }
function load() {
  try {
    const j = localStorage.getItem(KEY);
    if (j) {
      const s = JSON.parse(j);
      if (s && Array.isArray(s.positions)) {
        if (needsCadMigrate(s)) {
          archiveState(s, 'migrated ' + (s.currency || 'USD') + ' demo to a fresh 10,000 CAD account');
          migratedFrom = s.currency || 'USD';
          return newState();
        }
        return s;
      }
    }
  } catch (e) {}
  return newState();
}
let saveFail = false;
function save() { try { localStorage.setItem(KEY, JSON.stringify(ST)); saveFail = false; } catch (e) { saveFail = true; } }
ST = load(); save();
try { if (navigator.storage && navigator.storage.persist) navigator.storage.persist(); } catch (e) {}

// ---------------- quotes ----------------
const Q = {}; SYMS.forEach(s => { Q[s] = { status: 'loading…', digits: SPEC[s].digits, kind: SPEC[s].kind }; });
hydratePositions();
let qTime = null, lastAnyTick = 0;
function marketOpen(kind) {
  if (kind === 'crypto') return true;
  const d = new Date(), day = d.getUTCDay(), h = d.getUTCHours() + d.getUTCMinutes() / 60;
  if (day === 6) return false;
  if (day === 5 && h >= 22) return false;
  if (day === 0 && h < 22) return false;
  return true;
}
function put(sym, mid, src, label, hl) {
  if (!(mid > 0) || !isFinite(mid)) return;
  const sp = SPEC[sym], q = Q[sym], t = nowS();
  const prev = q.mid;
  const [bid, ask] = bidAsk(sp, mid);
  if (prev != null) q.dir = mid > prev ? 1 : (mid < prev ? -1 : (q.dir || 0)); else q.dir = 0;
  if (q.bid != null && bid !== q.bid) q.bidDir = bid > q.bid ? 1 : -1;
  else if (q.bidDir == null) q.bidDir = q.dir || 0;
  if (q.ask != null && ask !== q.ask) q.askDir = ask > q.ask ? 1 : -1;
  else if (q.askDir == null) q.askDir = q.dir || 0;
  q.mid = mid; q.bid = bid; q.ask = ask; q.spread = sp.spread_points; q.digits = sp.digits; q.kind = sp.kind;
  FEED_STAT.ticks[sym] = (FEED_STAT.ticks[sym] || 0) + 1;
  q.ts = t; q.time = iso(t); q.src = src; q.label = label;
  q.status = marketOpen(sp.kind) ? 'live' : 'closed';
  if (hl && q._seeded !== true) { q.low = hl[0]; q.high = hl[1]; q._seeded = true; }
  if (q.low == null || mid < q.low) q.low = mid;
  if (q.high == null || mid > q.high) q.high = mid;
  qTime = iso(t); lastAnyTick = Date.now();
  scheduleStops();
  if (tickHook) { try { tickHook(sym, q); } catch (e) {} }
}
function setOpen(sym, open) { if (open > 0 && isFinite(open)) Q[sym].open = open; }
let tickHook = null;
function touch(sym) { const q = Q[sym]; if (q && q.mid != null) { q.ts = nowS(); q.time = iso(q.ts); q.status = marketOpen(q.kind) ? 'live' : 'closed'; lastAnyTick = Date.now(); } }
const mids = () => { const m = {}; SYMS.forEach(s => { if (Q[s].mid != null) m[s] = Q[s].mid; }); return m; };

// ---------------- network ----------------
const FEED_STAT = { ok: 0, err: {}, ticks: {} };
async function getJSON(url, ms) {
  const c = new AbortController(), to = setTimeout(() => c.abort(), ms || 7000);
  try {
    const r = await fetch(url, { signal: c.signal, cache: 'no-store' });
    if (!r.ok) { FEED_STAT.err[r.status] = (FEED_STAT.err[r.status] || 0) + 1; throw new Error('http ' + r.status); }
    FEED_STAT.ok++;
    return await r.json();
  } finally { clearTimeout(to); }
}
const fresh = (sym, sec) => Q[sym].ts != null && nowS() - Q[sym].ts < sec;

// Kraken: EUR/GBP/AUD/CAD/CHF + PAXG (gold fallback) + XBT JPY/USD (USDJPY fallback)
const KMAP = { EURUSD: 'ZEURZUSD', GBPUSD: 'ZGBPZUSD', AUDUSD: 'AUDUSD', USDCAD: 'ZUSDZCAD', USDCHF: 'USDCHF' };
const kr = { paxg: null, jpy: null, jpyUsd: null };
async function pollKraken() {
  const j = await getJSON('https://api.kraken.com/0/public/Ticker?pair=EURUSD,GBPUSD,AUDUSD,USDCAD,USDCHF,PAXGUSD,XBTJPY,XBTUSD');
  const r = j.result || {};
  const mid = v => { const b = +v.b[0], a = +v.a[0], l = +v.c[0], m = (a + b) / 2; return (a - b) / m < 0.0008 ? m : l; };
  for (const s in KMAP) { const v = r[KMAP[s]]; if (v) { put(s, mid(v), 'kraken', 'Kraken ~1s', [+v.l[1], +v.h[1]]); if (+v.o) setOpen(s, +v.o); } }
  if (r.PAXGUSD) kr.paxg = mid(r.PAXGUSD);
  if (r.XXBTZJPY && r.XXBTZUSD) kr.jpy = mid(r.XXBTZJPY) / mid(r.XXBTZUSD);
}
// Binance spot BTCJPY / BTCUSDT -> USDJPY
async function pollJPY() {
  const j = await getJSON('https://api.binance.com/api/v3/ticker/bookTicker?symbols=' + encodeURIComponent('["BTCJPY","BTCUSDT"]'));
  const m = {}; j.forEach(x => { m[x.symbol] = (+x.bidPrice + +x.askPrice) / 2; });
  if (m.BTCJPY && m.BTCUSDT) put('USDJPY', m.BTCJPY / m.BTCUSDT, 'binance', 'BTCJPY÷BTCUSDT ~1s');
}
// Binance USD-M futures: gold, QQQ/SPY index proxies, and stock perps (1 share = 1 lot)
const FUT_TICK = { XAUUSD: 'XAUUSDT', NAS100: 'QQQUSDT', US30: 'SPYUSDT', US500: 'SPYUSDT',
  NVDA: 'NVDAUSDT', AMD: 'AMDUSDT', AAPL: 'AAPLUSDT', AMZN: 'AMZNUSDT',
  MSFT: 'MSFTUSDT', TSLA: 'TSLAUSDT', GOOGL: 'GOOGLUSDT', META: 'METAUSDT' };
const FUT_MULT = { NAS100: NAS_RATIO, US30: US30_RATIO, US500: US500_RATIO };
function futMult(sym) { return FUT_MULT[sym] || 1; }
function futSrc(sym) { return (sym === 'NAS100' || sym === 'US30' || sym === 'US500') ? 'proxy' : 'binance'; }
function futLabel(sym) {
  if (sym === 'XAUUSD') return 'Binance gold perp ~1s';
  if (sym === 'NAS100') return 'QQQ proxy ~1s';
  if (sym === 'US30' || sym === 'US500') return 'SPY proxy ~1s';
  return 'Binance ' + sym + ' perp ~1s';
}
function futCandleSrc(sym) {
  if (sym === 'XAUUSD') return 'Binance gold perp';
  if (sym === 'NAS100') return 'Binance QQQ proxy';
  if (sym === 'US30' || sym === 'US500') return 'Binance SPY proxy';
  return 'Binance ' + sym + ' perp';
}
async function pollFut() {
  const j = await getJSON('https://fapi.binance.com/fapi/v1/ticker/bookTicker');
  const m = {};
  (Array.isArray(j) ? j : [j]).forEach(x => { m[x.symbol] = (+x.bidPrice + +x.askPrice) / 2; });
  for (const [sym, tk] of Object.entries(FUT_TICK)) {
    if (m[tk] > 0) put(sym, m[tk] * futMult(sym), futSrc(sym), futLabel(sym));
  }
}
function applyFallbacks() {
  if (!fresh('XAUUSD', 15) && kr.paxg) put('XAUUSD', kr.paxg, 'kraken', 'PAXG (Kraken) ~1s');
  if (!fresh('USDJPY', 15) && kr.jpy) put('USDJPY', kr.jpy, 'kraken', 'XBT cross (Kraken) ~1s');
}
async function seedHL() {
  for (const [sym, tk] of Object.entries(FUT_TICK)) {
    getJSON('https://fapi.binance.com/fapi/v1/ticker/24hr?symbol=' + tk).then(j => {
      const k = futMult(sym), q = Q[sym];
      q.low = +j.lowPrice * k; q.high = +j.highPrice * k; q._seeded = true; if (+j.openPrice > 0) setOpen(sym, +j.openPrice * k);
    }).catch(() => {});
  }
  // USDJPY has no 24h stats endpoint: derive the day range from the last 24 hourly bars of the BTCJPY/BTCUSDT cross
  jpyCandles('H1').then(b => { const l = b.slice(-24); if (l.length) { const q = Q.USDJPY; q.low = Math.min(...l.map(x => x.low)); q.high = Math.max(...l.map(x => x.high)); q._seeded = true; if (l[0].open > 0) setOpen('USDJPY', l[0].open); } }).catch(() => {});
}
// Coinbase Exchange WebSocket (live ticks) with REST fallback
let ws = null, wsAlive = 0; const bootT = Date.now();
function openWS() {
  if (ws && ws.readyState <= 1) return;
  try { ws = new WebSocket('wss://ws-feed.exchange.coinbase.com'); } catch (e) { return; }
  const rev = {}; Object.keys(CB_IDS).forEach(s => rev[CB_IDS[s]] = s);
  ws.onopen = () => ws.send(JSON.stringify({ type: 'subscribe', product_ids: Object.values(CB_IDS), channels: ['ticker', 'heartbeat'] }));
  ws.onmessage = ev => {
    let m; try { m = JSON.parse(ev.data); } catch (e) { return; }
    const s = rev[m.product_id]; if (!s) return;
    wsAlive = Date.now();
    if (m.type === 'ticker') { const b = +m.best_bid, a = +m.best_ask; if (+m.low_24h > 0) { Q[s].low = +m.low_24h; Q[s].high = +m.high_24h; } if (+m.open_24h > 0) setOpen(s, +m.open_24h); put(s, b > 0 && a > 0 ? (a + b) / 2 : +m.price, 'coinbase-ws', 'live ticks'); }
    else if (m.type === 'heartbeat') touch(s);
  };
  ws.onclose = ws.onerror = () => { ws = null; };
}
async function pollCoinbaseRest() {
  if (Date.now() - wsAlive < 12000 || Date.now() - bootT < 10000) return;
  for (const s of Object.keys(CB_IDS)) {   // sequential + spaced: Coinbase rate-limits bursts
    try { const j = await getJSON('https://api.exchange.coinbase.com/products/' + CB_IDS[s] + '/ticker'); const b = +j.bid, a = +j.ask; put(s, b > 0 && a > 0 ? (a + b) / 2 : +j.price, 'coinbase-rest', 'Coinbase ~6s'); } catch (e) {}
    await new Promise(r => setTimeout(r, 150));
  }
}
let timers = [];
function tickLoop(fn, ms) { let busy = false; const id = setInterval(async () => { if (document.hidden || busy) return; busy = true; try { await fn(); } catch (e) {} busy = false; }, ms); timers.push(id); (async () => { busy = true; try { await fn(); } catch (e) {} busy = false; })(); }
function startFeeds() {
  openWS(); seedHL();
  tickLoop(pollKraken, 1000); tickLoop(pollJPY, 1000); tickLoop(pollFut, 1000);
  tickLoop(async () => { applyFallbacks(); openWS(); }, 3000);
  tickLoop(pollCoinbaseRest, 5000);
}

// ---------------- account (port of account.py) ----------------
function posProfit(p, m) {
  const mid = m[p.symbol] != null ? m[p.symbol] : (p.last_mid != null ? p.last_mid : p.open_price);
  p.last_mid = mid; const sp = SPEC[p.symbol], [bid, ask] = bidAsk(sp, mid);
  p.current = p.side === 'buy' ? bid : ask;
  p.profit = rnd(profitAcct(sp, p.side, p.lots, p.open_price, p.current), 2); return p.profit;
}
function metrics(m) {
  let floating = 0, margin = 0;
  ST.positions.forEach(p => { floating += posProfit(p, m); const mm = m[p.symbol] != null ? m[p.symbol] : (p.last_mid != null ? p.last_mid : p.open_price); margin += marginAcct(SPEC[p.symbol], p.lots, mm, posLeverage(p)); p.liq_price = liqPriceFor(p); });
  const eq = ST.balance + floating;
  return { balance: rnd(ST.balance, 2), equity: rnd(eq, 2), margin: rnd(margin, 2), free_margin: rnd(eq - margin, 2), floating: rnd(floating, 2),
    margin_level: margin > 0 ? rnd(100 * eq / margin, 2) : null };
}
function openPos(sym, side, lots, sl, tp, mid, t, mode, lev) {
  const sp = SPEC[sym], [bid, ask] = bidAsk(sp, mid), price = side === 'buy' ? ask : bid, d = sp.digits;
  const leverage = (lev != null) ? lev : ST.leverage;
  const p = { ticket: ST.next_ticket, symbol: sym, side, lots, open_time: t, open_price: price, sl: rnd(sl, d), tp: rnd(tp, d), mode, last_mid: mid, leverage };
  p.liq_price = liqPriceFor(p);
  ST.next_ticket++; ST.positions.push(p); save(); return p;
}
function closePos(p, price, t, why) {
  const sp = SPEC[p.symbol], pnl = rnd(profitAcct(sp, p.side, p.lots, p.open_price, price), 2);
  ST.balance = rnd(ST.balance + pnl, 2);
  ST.positions.splice(ST.positions.indexOf(p), 1);
  const deal = {}; ['ticket', 'symbol', 'side', 'lots', 'open_time', 'open_price', 'sl', 'tp', 'mode', 'leverage'].forEach(k => deal[k] = p[k]);
  Object.assign(deal, { close_time: t, close_price: price, profit: pnl, exit: why });
  ST.history.push(deal); save(); return deal;
}
// tick-level SL/TP on live prices
let stopsQueued = false;
function scheduleStops() { if (stopsQueued) return; stopsQueued = true; setTimeout(() => { stopsQueued = false; tickStops(); }, 50); }
function tickStops() {
  if (!ST.positions.length) return;
  let changed = false;
  ST.positions.slice().forEach(p => {
    const q = Q[p.symbol]; if (!q || q.status !== 'live' || q.bid == null || !fresh(p.symbol, 120)) return;
    const d = SPEC[p.symbol].digits, liq = liqPriceFor(p);
    p.liq_price = liq;
    if (p.side === 'buy') {
      const hitLiq = liq != null && q.mid <= liq, hitSL = q.bid <= p.sl;
      if (hitSL && (liq == null || p.sl >= liq)) { closePos(p, q.bid, iso(), 'SL (tick)'); changed = true; }
      else if (hitLiq) { closePos(p, q.bid, iso(), 'Liquidated'); changed = true; }
      else if (q.bid >= p.tp) { closePos(p, p.tp, iso(), 'TP (tick)'); changed = true; }
    } else {
      const hitLiq = liq != null && q.mid >= liq, hitSL = q.ask >= p.sl;
      if (hitSL && (liq == null || p.sl <= liq)) { closePos(p, q.ask, iso(), 'SL (tick)'); changed = true; }
      else if (hitLiq) { closePos(p, q.ask, iso(), 'Liquidated'); changed = true; }
      else if (q.ask <= p.tp) { closePos(p, p.tp, iso(), 'TP (tick)'); changed = true; }
    }
  });
  if (changed) emit();
}

// ---------------- candles ----------------
const TFSEC = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800, MN: 2592000 };
function agg(bars, size) {
  const out = []; let cur = null;
  bars.forEach(b => {
    const t = b.time - (b.time % size);
    if (cur && cur.time === t) { cur.high = Math.max(cur.high, b.high); cur.low = Math.min(cur.low, b.low); cur.close = b.close; }
    else { cur = { time: t, open: b.open, high: b.high, low: b.low, close: b.close }; out.push(cur); }
  });
  return out;
}
function mondayUTC(t){ const d=new Date(t*1000); const day=(d.getUTCDay()+6)%7; return Math.floor(Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),d.getUTCDate()-day)/1000); }
function monthUTC(t){ const d=new Date(t*1000); return Math.floor(Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),1)/1000); }
function aggBy(bars, keyfn){
  const out=[]; let cur=null, k=null;
  bars.forEach(b => {
    const nk = keyfn(b.time);
    if (cur && k === nk) { cur.high=Math.max(cur.high,b.high); cur.low=Math.min(cur.low,b.low); cur.close=b.close; }
    else { k=nk; cur={time:nk, open:b.open, high:b.high, low:b.low, close:b.close}; out.push(cur); }
  });
  return out;
}
const aggWeek = bars => aggBy(bars, mondayUTC);
const aggMonth = bars => aggBy(bars, monthUTC);
async function cbCandles(id, tf) {
  const g = { M1: 60, M5: 300, M15: 900, M30: 900, H1: 3600, H4: 3600, D1: 86400, W1: 86400, MN: 86400 }[tf];
  const j = await getJSON('https://api.exchange.coinbase.com/products/' + id + '/candles?granularity=' + g, 10000);
  let bars = j.map(a => ({ time: a[0], low: a[1], high: a[2], open: a[3], close: a[4] })).sort((a, b) => a.time - b.time);
  if (tf === 'M30') bars = agg(bars, 1800); if (tf === 'H4') bars = agg(bars, 14400);
  if (tf === 'W1') bars = aggWeek(bars); if (tf === 'MN') bars = aggMonth(bars);
  return bars;
}
async function krCandles(pair, tf) {
  const iv = { M1: 1, M5: 5, M15: 15, M30: 30, H1: 60, H4: 240, D1: 1440, W1: 10080, MN: 21600 }[tf];
  const j = await getJSON('https://api.kraken.com/0/public/OHLC?pair=' + pair + '&interval=' + iv, 10000);
  const k = Object.keys(j.result).find(x => x !== 'last');
  return j.result[k].map(a => ({ time: +a[0], open: +a[1], high: +a[2], low: +a[3], close: +a[4] }));
}
const BIV = { M1: '1m', M5: '5m', M15: '15m', M30: '30m', H1: '1h', H4: '4h', D1: '1d', W1: '1w', MN: '1M' };
async function bnCandles(base, sym, tf, mult) {
  const j = await getJSON(base + '?symbol=' + sym + '&interval=' + BIV[tf] + '&limit=500', 10000);
  return j.map(a => ({ time: Math.floor(a[0] / 1000), open: +a[1] * mult, high: +a[2] * mult, low: +a[3] * mult, close: +a[4] * mult }));
}
async function jpyCandles(tf) {
  const S = 'https://api.binance.com/api/v3/klines';
  const [a, b] = await Promise.all([bnCandles(S, 'BTCJPY', tf, 1), bnCandles(S, 'BTCUSDT', tf, 1)]);
  const mb = {}; b.forEach(x => mb[x.time] = x);
  return a.filter(x => mb[x.time]).map(x => { const u = mb[x.time], o = x.open / u.open, c = x.close / u.close; return { time: x.time, open: o, close: c, high: Math.max(o, c), low: Math.min(o, c) }; });
}
const FUT = 'https://fapi.binance.com/fapi/v1/klines';
async function fetchBars(sym, tf) {
  const sp = SPEC[sym]; let bars, src;
  if (sp.kind === 'crypto') { bars = await cbCandles(CB_IDS[sym], tf); src = 'Coinbase'; }
  else if (KMAP[sym]) { bars = await krCandles(sym, tf); src = 'Kraken'; }
  else if (sym === 'USDJPY') { bars = await jpyCandles(tf); src = 'Binance BTCJPY÷BTCUSDT'; }
  else if (sym === 'XAUUSD') { try { bars = await bnCandles(FUT, 'XAUUSDT', tf, 1); src = 'Binance gold perp'; } catch (e) { bars = await krCandles('PAXGUSD', tf); src = 'Kraken PAXG'; } }
  else if (FUT_TICK[sym]) { bars = await bnCandles(FUT, FUT_TICK[sym], tf, futMult(sym)); src = futCandleSrc(sym); }
  const d = sp.digits;
  return { src, bars: bars.map(b => ({ time: b.time, open: rnd(b.open, d), high: rnd(b.high, d), low: rnd(b.low, d), close: rnd(b.close, d) })) };
}
const CC = {};
const CDL_PREFIX = 'larptrader.cdl.v1.', CDL_MAX = 400, CDL_BUDGET = 2800000;
const cdlKey = (sym, tf) => CDL_PREFIX + sym + '.' + tf;
function cacheGet(sym, tf) {
  try {
    const j = localStorage.getItem(cdlKey(sym, tf));
    if (!j) return null;
    const v = JSON.parse(j);
    if (v && Array.isArray(v.candles) && v.candles.length) { v.cached = true; return v; }
  } catch (e) {}
  return null;
}
function cacheUsage() {
  let n = 0;
  try { for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k && k.startsWith(CDL_PREFIX)) n += (localStorage.getItem(k) || '').length; } } catch (e) {}
  return n;
}
function evictCdl(need) {
  const rows = [];
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (!k || !k.startsWith(CDL_PREFIX)) continue;
      const raw = localStorage.getItem(k) || '';
      let t = 0; try { t = JSON.parse(raw).t || 0; } catch (e) {}
      rows.push({ k, t, n: raw.length });
    }
  } catch (e) {}
  rows.sort((a, b) => a.t - b.t);
  let used = cacheUsage(), target = Math.max(0, CDL_BUDGET - need);
  for (const r of rows) {
    if (used <= target) break;
    try { localStorage.removeItem(r.k); used -= r.n; } catch (e) {}
  }
}
function cacheSet(sym, tf, v) {
  try {
    const slim = { sym, tf, src: v.src, t: Date.now(), candles: (v.candles || []).slice(-CDL_MAX) };
    const raw = JSON.stringify(slim);
    if (cacheUsage() + raw.length > CDL_BUDGET) evictCdl(raw.length);
    localStorage.setItem(cdlKey(sym, tf), raw);
  } catch (e) {
    try { evictCdl(500000); localStorage.setItem(cdlKey(sym, tf), JSON.stringify({ sym, tf, src: v.src, t: Date.now(), candles: (v.candles || []).slice(-200) })); } catch (e2) {}
  }
}
async function fetchCandlesNet(sym, tf) {
  const r = await fetchBars(sym, tf);
  const v = { sym, tf, src: r.src, candles: r.bars.slice(-CDL_MAX), cached: false };
  CC[sym + tf] = { t: Date.now(), v };
  cacheSet(sym, tf, v);
  return v;
}
async function candles(sym, tf) {
  const key = sym + tf, hit = CC[key], ttl = (tf === 'M1' || tf === 'M5') ? 10000 : 20000;
  if (hit && Date.now() - hit.t < ttl) return hit.v;
  const cached = cacheGet(sym, tf);
  const net = fetchCandlesNet(sym, tf).then(v => { if (candlesHook) try { candlesHook(v); } catch (e) {} return v; });
  if (cached) { net.catch(() => {}); return cached; }
  try { return await net; }
  catch (e) { return cached || { error: 'no data from feed right now', candles: [], sym, tf }; }
}
let candlesHook = null;


// ---------------- catch-up: SL/TP that happened while the app was closed ----------------
async function catchUp() {
  if (!ST.positions.length) return;
  const last = ST.last_check || Math.min(...ST.positions.map(p => Date.parse(p.open_time) / 1000));
  const age = nowS() - last; if (age < 60) return;
  const tf = age <= 3.5 * 3600 ? 'M1' : age <= 20 * 3600 ? 'M5' : age <= 60 * 3600 ? 'M15' : age <= 9 * 86400 ? 'H1' : age <= 30 * 86400 ? 'H4' : 'D1';
  const closed = [];
  for (const sym of [...new Set(ST.positions.map(p => p.symbol))]) {
    let r; try { r = await fetchBars(sym, tf); } catch (e) { continue; }
    const half = spreadOf(SPEC[sym]) / 2, d = SPEC[sym].digits;
    for (const b of r.bars) {
      for (const p of ST.positions.filter(x => x.symbol === sym)) {
        const from = Math.max(last, Date.parse(p.open_time) / 1000);
        if (b.time < from + 1 || b.time + TFSEC[tf] > nowS() + TFSEC[tf]) continue;
        const t = iso(b.time);
        const liq = liqPriceFor(p);
        if (p.side === 'buy') {
          const hitLiq = liq != null && b.low <= liq, hitSL = b.low - half <= p.sl;
          if (hitSL && (liq == null || p.sl >= liq)) closed.push(closePos(p, rnd(Math.min(b.open - half, p.sl), d), t, 'SL (while away)'));
          else if (hitLiq) closed.push(closePos(p, rnd(Math.min(b.open, liq), d), t, 'Liquidated'));
          else if (b.high - half >= p.tp) closed.push(closePos(p, p.tp, t, 'TP (while away)'));
        } else {
          const hitLiq = liq != null && b.high >= liq, hitSL = b.high + half >= p.sl;
          if (hitSL && (liq == null || p.sl <= liq)) closed.push(closePos(p, rnd(Math.max(b.open + half, p.sl), d), t, 'SL (while away)'));
          else if (hitLiq) closed.push(closePos(p, rnd(Math.max(b.open, liq), d), t, 'Liquidated'));
          else if (b.low + half <= p.tp) closed.push(closePos(p, p.tp, t, 'TP (while away)'));
        }
      }
    }
  }
  ST.last_check = nowS(); save();
  if (closed.length && LT.onNotice) LT.onNotice(closed.length + ' position(s) hit SL/TP or were liquidated while you were away. See History.');
  emit();
}
function stamp() { if (ST.positions.length) { ST.last_check = nowS(); save(); } }
setInterval(() => { if (!document.hidden) stamp(); }, 5000);
document.addEventListener('visibilitychange', () => { if (document.hidden) stamp(); else { openWS(); catchUp(); } });
window.addEventListener('pagehide', stamp);

// ---------------- the "API" the UI talks to ----------------
const quotesCopy = () => { const o = {}; SYMS.forEach(s => { const q = Q[s], c = {}; for (const k in q) if (k[0] !== '_') c[k] = q[k]; o[s] = c; }); return o; };
const closedPL = () => rnd(ST.history.reduce((a, x) => a + x.profit, 0), 2);
const posView = () => ST.positions.map(p => ({ ticket: p.ticket, symbol: p.symbol, side: p.side, lots: p.lots, open_price: p.open_price, current: p.current, sl: p.sl, tp: p.tp, profit: p.profit, mode: p.mode, open_time: p.open_time, leverage: posLeverage(p), liq_price: (p.liq_price != null ? p.liq_price : liqPriceFor(p)) }));
function livePayload() { const m = metrics(mids()); return { quotes: quotesCopy(), quotes_time: qTime, metrics: m, positions: posView(), feed_age: (Date.now() - lastAnyTick) / 1000, save_failed: saveFail }; }
function fail(msg) { return { ok: false, error: msg }; }
async function api(path, body) {
  const [route, qs] = path.split('?'), args = new URLSearchParams(qs || '');
  if (route === '/api/state') {
    const m = metrics(mids());
    return { account: { login: ST.login, server: ST.server, currency: ST.currency, leverage: ST.leverage, deposit: ST.deposit }, metrics: m, positions: ST.positions,
      history: ST.history.slice().reverse().slice(0, 200), closed_pl: closedPL(), kill_day: null, quotes: quotesCopy(), quotes_time: qTime,
      symbols: SYMS, specs: Object.fromEntries(SYMS.map(s => [s, { contract: SPEC[s].contract, kind: SPEC[s].kind, bot: SPEC[s].bot }])), created: ST.created, migrated_from: migratedFrom };
  }
  if (route === '/api/live') return livePayload();
  if (route === '/api/candles') return candles(args.get('sym'), args.get('tf'));
  if (route === '/api/order') return order(body);
  if (route === '/api/close') return closeOrder(body);
  if (route === '/api/modify') return modifyOrder(body);
  if (route === '/api/reset') return reset(body);
  throw 'net';
}
function order(j) {
  const sym = j.symbol, side = j.side;
  if (!SPEC[sym] || (side !== 'buy' && side !== 'sell')) return fail('pick a symbol and BUY or SELL');
  const sp = SPEC[sym], lots = rnd(parseFloat(j.lots), 2), sl = parseFloat(j.sl), tp = parseFloat(j.tp);
  if (!isFinite(lots) || !isFinite(sl) || !isFinite(tp)) return fail('lots, stop loss and take profit are all required numbers');
  if (lots < CFG.risk.min_lots || lots > CFG.risk.max_lots) return fail(`lots must be between ${CFG.risk.min_lots} and ${CFG.risk.max_lots}`);
  const q = Q[sym];
  if (q.mid == null || q.status !== 'live') return fail('market closed or no live quote for this symbol');
  if (nowS() - q.ts > (sp.kind === 'crypto' ? 60 : CFG.stale_minutes * 60)) return fail('quote is stale right now; try again in a moment');
  const [bid, ask] = bidAsk(sp, q.mid), px = side === 'buy' ? ask : bid;
  if (side === 'buy' && !(sl < bid && tp > px)) return fail(`for a BUY, stop loss must be below ${bid} and take profit above ${px}`);
  if (side === 'sell' && !(sl > ask && tp < px)) return fail(`for a SELL, stop loss must be above ${ask} and take profit below ${px}`);
  let lev = ST.leverage;
  if (j.leverage != null && j.leverage !== '' && String(j.leverage).toLowerCase() !== 'acct') {
    const L = Math.round(+j.leverage);
    if (!(L >= 1 && L <= 100)) return fail('leverage must be a whole number from 1 to 100');
    lev = L;
  }
  const m = metrics(mids()), need = marginAcct(sp, lots, q.mid, lev);
  if (need > m.free_margin) return fail(`not enough free margin: needs ${need.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}, free ${m.free_margin.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
  const p = openPos(sym, side, lots, sl, tp, q.mid, iso(), 'manual', lev);
  return { ok: true, position: p };
}
function modifyOrder(j) {
  const tk = parseInt(j.ticket, 10); if (!isFinite(tk)) return fail('ticket required');
  const p = ST.positions.find(x => x.ticket === tk); if (!p) return fail('position not found (maybe already closed by SL/TP)');
  const sp = SPEC[p.symbol], d = sp.digits, sl = parseFloat(j.sl), tp = parseFloat(j.tp);
  if (!isFinite(sl) || !isFinite(tp)) return fail('stop loss and take profit are required numbers');
  const q = Q[p.symbol], mid = (q && q.mid != null) ? q.mid : (p.last_mid != null ? p.last_mid : p.open_price);
  const [bid, ask] = bidAsk(sp, mid);
  if (p.side === 'buy' && !(sl < bid && tp > ask)) return fail('for a BUY, stop loss must be below ' + bid + ' and take profit above ' + ask);
  if (p.side === 'sell' && !(sl > ask && tp < bid)) return fail('for a SELL, stop loss must be above ' + ask + ' and take profit below ' + bid);
  p.sl = rnd(sl, d); p.tp = rnd(tp, d); save(); emit();
  return { ok: true, position: p };
}
function closeOrder(j) {
  const tk = parseInt(j.ticket, 10); if (!isFinite(tk)) return fail('ticket required');
  const p = ST.positions.find(x => x.ticket === tk); if (!p) return fail('position not found (maybe already closed by SL/TP)');
  const q = Q[p.symbol]; if (q.mid == null || q.status !== 'live') return fail("market closed or no live quote; can't close right now");
  const [bid, ask] = bidAsk(SPEC[p.symbol], q.mid);
  return { ok: true, deal: closePos(p, p.side === 'buy' ? bid : ask, iso(), 'manual') };
}
function reset(j) {
  if (!j || j.confirm !== 'RESET') return fail('confirmation missing');
  try { const a = JSON.parse(localStorage.getItem(ARCH) || '[]'); a.push({ archived: iso(), state: ST }); localStorage.setItem(ARCH, JSON.stringify(a.slice(-5))); } catch (e) {}
  ST = newState(); save(); emit(); return { ok: true, message: 'reset' };
}
function exportState() { return JSON.stringify({ app: 'larptrader-pwa', v: 1, state: ST }); }
function importState(txt) {
  const j = JSON.parse(txt), s = j.state || j;
  if (!s || !Array.isArray(s.positions) || !Array.isArray(s.history) || typeof s.balance !== 'number') throw new Error('not a LarpTrader backup');
  if (needsCadMigrate(s)) {
    archiveState(s, 'imported ' + (s.currency || 'USD') + ' backup archived; started a fresh CAD account');
    ST = newState(); migratedFrom = s.currency || 'USD'; save(); emit();
    throw new Error('That backup was in ' + (s.currency || 'USD') + '. It was archived, and a fresh 10,000.00 CAD account was started.');
  }
  ST = s; hydratePositions(); save(); emit();
}

// subscribers get a live push once a second (like the SSE stream)
const subs = [];
function emit() { const p = livePayload(); subs.forEach(f => { try { f(p); } catch (e) {} }); }
setInterval(() => { if (!document.hidden) emit(); }, 1000);

// Kraken WebSocket: live ticks for the forex symbol currently on the chart only.
// Quotes list keeps the 2s REST poll. Paused while the page is hidden.
const KWS_PAIR = { EURUSD: 'EUR/USD', GBPUSD: 'GBP/USD', AUDUSD: 'AUD/USD', USDCAD: 'USD/CAD', USDCHF: 'USD/CHF', USDJPY: 'USD/JPY' };
let kws = null, kwsPair = null, kwsFocus = null, kwsTimer = null, kwsBackoff = 1000;
function kwsStop() {
  kwsPair = null;
  if (kwsTimer) { clearTimeout(kwsTimer); kwsTimer = null; }
  if (kws) { try { kws.onclose = kws.onerror = kws.onmessage = null; kws.close(); } catch (e) {} kws = null; }
}
function kwsStart() {
  if (document.hidden || !kwsFocus || !KWS_PAIR[kwsFocus]) { kwsStop(); return; }
  const pair = KWS_PAIR[kwsFocus];
  if (kws && kws.readyState <= 1 && kwsPair === pair) return;
  kwsStop();
  kwsPair = pair;
  try { kws = new WebSocket('wss://ws.kraken.com'); } catch (e) { kwsRetry(); return; }
  const want = pair;
  kws.onopen = () => {
    kwsBackoff = 1000;
    try { kws.send(JSON.stringify({ event: 'subscribe', pair: [want], subscription: { name: 'trade' } })); } catch (e) {}
  };
  kws.onmessage = ev => {
    let m; try { m = JSON.parse(ev.data); } catch (e) { return; }
    if (!Array.isArray(m) || m[2] !== 'trade' || m[3] !== want) return;
    const rows = m[1]; if (!rows || !rows.length) return;
    const last = rows[rows.length - 1], px = +last[0];
    if (px > 0) put(kwsFocus, px, 'kraken-ws', 'Kraken live ticks');
  };
  kws.onclose = kws.onerror = () => { kws = null; if (kwsPair === want) kwsRetry(); };
}
function kwsRetry() {
  if (document.hidden || !kwsFocus || !KWS_PAIR[kwsFocus]) return;
  if (kwsTimer) clearTimeout(kwsTimer);
  kwsTimer = setTimeout(() => { kwsTimer = null; kwsStart(); }, kwsBackoff);
  kwsBackoff = Math.min(kwsBackoff * 2, 15000);
}
function setFocusSymbol(sym) {
  kwsFocus = sym;
  if (document.hidden) { kwsStop(); return; }
  if (!KWS_PAIR[sym]) { kwsStop(); return; }
  kwsStart();
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden) kwsStop();
  else kwsStart();
});

function testPut(sym, mid) {
  put(sym, mid, 'test', 'test');
  const q = Q[sym];
  if (q) { q.status = 'live'; q.ts = nowS(); }
  tickStops();
  emit();
  return livePayload();
}
const LT = { api, subscribe: f => subs.push(f), exportState, importState, config: CFG, onNotice: null, symbols: SYMS,
  onTick: f => { tickHook = f; }, onCandles: f => { candlesHook = f; }, setFocusSymbol,
  marginAcct, notionalAcct, profitAcct, liqPrice, liqPriceFor, amountToLots, posLeverage, testPut, feedStat: FEED_STAT, usdCad };
window.LT = LT;
startFeeds();
setTimeout(catchUp, 2500);
})();
