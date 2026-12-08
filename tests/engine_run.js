// node tests/engine_run.js approve|reject : 브라우저 엔진으로 시나리오를 돌려 JSON으로 출력
const fs = require('fs'), path = require('path');
global.window = {};
eval(fs.readFileSync(path.join(__dirname, '../app/static/engine.js'), 'utf8'));
const D = p => JSON.parse(fs.readFileSync(path.join(__dirname, '../app/data', p), 'utf8'));
const E = window.ENGINE; E.init({ catalog: D('catalog.json'), events: D('events.json'), profile: D('profile.json') });
const mode = process.argv[2] || 'approve', out = [], T = r => [r.trace.action, r.trace.reason, r.trace.route || []];
const step = r => out.push(T(r));
const PREFS = { 'pref:share': { share: false }, 'pref:breakfast': { breakfast: false }, 'pref:min': { min_alert_g: 3000 } };
if (PREFS[mode]) { E.call('/api/profile', PREFS[mode]); for (const e of ['e1', 'e2', 'e8', 'e3']) step(E.call('/api/run/' + e));
  const st0 = E.call('/api/state'); console.log(JSON.stringify({ steps: out, pending: st0.pending && { meals: st0.pending.meals, share: st0.pending.share, left_g: st0.pending.left_g, waste_g: st0.pending.waste_g }, notices: st0.notices.map(n => n.text) })); process.exit(0); }
if (mode === 'lab') { const res = [];
  for (const e of ['e1', 'e2']) E.call('/api/run/' + e);
  const st = E.call('/api/state'), f = st.fridge.filter(i => i.left > 0 && i.status === 'fresh');
  for (const ov of [{}, { [f[0].id]: '2026-12-08' }, Object.fromEntries(f.map(i => [i.id, '2026-12-09']))]) { const r = E.call('/api/lab', { expiry: ov });
    res.push([r.edf.grams, r.opt.grams, r.edf.waste.map(w => w.name), r.opt.waste.map(w => w.name), r.opt.assign.map(a => [a.at, a.ids]), r.slots.length]); }
  console.log(JSON.stringify(res)); process.exit(0); }
if (mode === 'receipts') { const rs = JSON.parse(fs.readFileSync(path.join(__dirname, '../eval/receipts.json'), 'utf8'));
  const res = rs.map((r, i) => { const t = E.call('/api/events', { type: 'mail', at: '2026-12-07T' + String(8 + i).padStart(2, '0') + ':00', sender: 'bench@example.org', subject: '[마켓] 주문 영수증', body: r.body }).trace;
    return [r.id, t.action, (t.route || []).map(x => [x.tier, x.result])]; });
  console.log(JSON.stringify({ res, fridge: E.call('/api/state').fridge.map(i => [i.name, i.grams, i.portions, i.expiry]) })); process.exit(0); }
if (mode === 'extras') { const res = [];
  for (const e of ['e1', 'e2', 'e8', 'e3']) step(E.call('/api/run/' + e));
  const pid = E.call('/api/state').pending.id; const d = E.call('/api/decide/' + pid, { approve: true, parts: ['freeze', 'meals'] });
  res.push([d.trace.title, d.trace.reason, d.state.saved, d.state.outbox.length]);
  const u = E.call('/api/undo'); res.push([u.trace.action, u.state.pending && u.state.pending.id === pid, u.state.saved]);
  E.call('/api/decide/' + pid, { approve: true, parts: ['freeze', 'meals'] });
  const body = '영수증\n- 두부 1모\n- 콩나물 300g\n결제 완료';
  for (const k of [1, 2]) res.push([E.call('/api/events', { type: 'mail', at: '2026-12-07T22:0' + k, sender: 'x', subject: '마트 영수증', body }).trace.reason]);
  E.call('/api/profile', { auto_eat: false }); for (const e of ['e4', 'e5', 'e6']) step(E.call('/api/run/' + e));
  const p2 = E.call('/api/state').pending; const r = E.call('/api/decide/' + p2.id, { approve: false, reason: 'no_share' }); res.push([r.trace.reason, r.state.profile.share]);
  for (const e of ['e7', 'e9']) step(E.call('/api/run/' + e));
  const st = E.call('/api/state'); res.push(st.notices.map(n => n.text).filter(t => t.includes('드셨는지')));
  console.log(JSON.stringify({ steps: out, res, fridge: st.fridge.map(i => [i.name, i.left, i.status]) })); process.exit(0); }
if (mode === 'learn') { const res = [], A = q => { const t = E.call('/api/ask', { q }).trace; res.push([q, t.action, t.reason, t.answer && t.answer.text]); };
  const M = (at, body) => { const t = E.call('/api/events', { type: 'mail', at, sender: 'x', subject: '마트 영수증', body }).trace; res.push([t.action, t.reason]); };
  E.call('/api/profile', { auto_eat: false }); E.call('/api/run/e1'); A('딸기 버렸어'); M('2026-12-07T19:30', '영수증\n- 딸기 500g\n결제 완료'); A('딸기 상했어');
  M('2026-12-07T19:40', '영수증 번호 R-2\n- 딸기 500g (소비기한 2026.12.11)\n결제 완료'); A('시금치 얼렸어'); A('우유 반 남았어'); A('두부 얼마나 남았어?');
  E.call('/api/run/e3'); const p = E.call('/api/state').pending; if (p) E.call('/api/decide/' + p.id, { approve: true }); E.call('/api/run/e4'); E.call('/api/run/e5'); A('어제 거 다 먹었어');
  const st = E.call('/api/state'); console.log(JSON.stringify({ res, notices: st.notices.map(n => n.text), history: st.history, fridge: st.fridge.map(i => [i.name, i.left, i.status, i.expiry_from, i.freeze_until || null]) })); process.exit(0); }
const approve = mode !== 'reject';
for (const e of ['e1', 'e2', 'e8']) step(E.call('/api/run/' + e));
const wi = E.call('/api/whatif', { start: '2026-12-08T17:00', nights: 3 });
step(E.call('/api/run/e3'));
const pv = E.call('/api/state').preview;
step(E.call('/api/decide/' + E.call('/api/state').pending.id, { approve }));
for (const e of ['e4', 'e5', 'e6', 'e7', 'e9']) step(E.call('/api/run/' + e));
const asks = ['우유 언제까지야?', '뭐 먼저 먹어야 해?', '버려질 거 있어?', '두부 얼마나 남았어?', '냉동한 거 뭐야', '탄소 얼마야', '오늘 날씨 어때?', '소고기 언제까지야?', '닭가슴살 어떻게 보관해?', '오늘 저녁 뭐 해 먹지?', '외박 가기 전에 뭐부터 먹을까?'].map(q => { const t = E.call('/api/ask', { q }).trace; return [t.action, t.answer.text, t.answer.cites.map(c => c.id)]; });
const upd = ['콩나물 다 먹었어', '딸기 버렸어', '닭가슴살 냉동했어', '애호박 반 먹었어', '김치 먹었어'].map(q => { const t = E.call('/api/ask', { q }).trace; return [t.action, t.reason, t.answer && t.answer.text]; });
step(E.call('/api/events', { type: 'consume', at: '2026-12-09T09:00', item: '두부', amount: 'all' }));
step(E.call('/api/events', { type: 'calendar', at: '2026-12-09T09:20', op: 'remove', event: { id: 'c-trip', title: '학과 MT', kind: 'away', start: '2026-12-08T17:00', end: '2026-12-11T18:00' } }));
const st = E.call('/api/state');
console.log(JSON.stringify({ whatif: wi, preview: pv, steps: out, asks, upd, discarded: st.discarded || [], notices: st.notices.map(n => [n.level, n.text, !!n.delivered]), saved: st.saved, risk: st.risk.grams,
  fridge: st.fridge.map(i => [i.name, i.left, i.status, i.expiry, i.kind]) }));
