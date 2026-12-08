// 브라우저 데모 엔진. 서버 없이 열린 시연 페이지에서만 쓴다.
// app/core.py 와 app/pipeline.py 의 데모 모드를 그대로 옮겼고 품목 카탈로그는 같은 JSON을 쓴다.
// LLM 판단은 없다. 결과가 파이썬과 같은지는 tests/test_engine_parity.py 가 확인한다.
window.ENGINE = (() => {
  let CAT, FAC, BASE, PROF, S;
  const ITEM = /^[-•*]\s*(.+?)\s+(\d+(?:\.\d+)?\s*(?:kg|g|ml|L|l|모|개|단|봉|구|팩|송이|마리|통))\s*(?:\((?:소비기한|유통기한)\s*(20\d\d[.\-/]\s*\d{1,2}[.\-/]\s*\d{1,2})\))?\s*$/;
  const ORDER = /(?:주문|영수증)\s*번호\s*[:：]?\s*([A-Za-z0-9\-]+)/;
  const QTY = /\d+(?:\.\d+)?\s*(?:kg|g|ml|L|l|모|개|단|봉|구|팩|송이|마리|통)(?![가-힣])/;
  const LOOSE = /^(?:[-•*]\s*)?([가-힣A-Za-z][가-힣A-Za-z ]*?)\s*(\d+(?:\.\d+)?\s*(?:kg|g|ml|L|l|모|개|단|봉|구|팩|송이|마리|통))(.*)$/;
  const EXPR = /(?:소비기한|유통기한)\s*(20\d\d[.\-/]\s*\d{1,2}[.\-/]\s*\d{1,2})|~?\s*(\d{1,2}\/\d{1,2})\s*까지/;
  const NONFOOD = /합계|결제|금액|봉투/;
  const ACT = { silent: '침묵', hold: '보류', propose: '승인 요청', remind: '알림', withdraw: '계획 철회', answer: '답변' };
  const norm = t => String(t || '').replace(/\s+/g, ' ').trim();
  const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  // 파이썬 round()와 같게: 정수는 정확히 .5일 때 짝수 쪽, 소수 자리는 실제 이진값 기준 반올림
  const pyRound = (x, n = 0) => { if (n === 0) { const f = Math.floor(x); return x - f === 0.5 ? (f % 2 === 0 ? f : f + 1) : Math.round(x); }
    const neg = x < 0, t = Math.abs(x).toFixed(40), dot = t.indexOf('.'), head = t.slice(0, dot + 1 + n), next = t[dot + 1 + n], rest = t.slice(dot + 2 + n);
    if (next !== '5' || /[1-9]/.test(rest)) return (neg ? -1 : 1) * Number(Math.abs(x).toFixed(n));
    const last = +head[head.length - 1], base = Number(head);
    return (neg ? -1 : 1) * (last % 2 === 0 ? base : Number((base + 10 ** -n).toFixed(n))); };
  const ms = s => Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10), +(s.slice(11, 13) || 0), +(s.slice(14, 16) || 0));
  const fromMs = v => new Date(v).toISOString().slice(0, 16);
  const addDays = (day, n) => fromMs(ms(day) + n * 864e5).slice(0, 10);
  const uid = () => Math.random().toString(16).slice(2, 10);
  const clone = o => JSON.parse(JSON.stringify(o));

  const ymd = (y, mo, d) => `${y}-${String(mo).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
  function parseDate(s, now) { s = String(s || ''); let m = s.match(/(20\d\d)\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})/);
    if (m) { const mo = +m[2], d = +m[3]; if (mo < 1 || mo > 12 || d < 1 || d > 31) return null; return ymd(+m[1], mo, d); }
    m = s.match(/(\d{1,2})\s*\/\s*(\d{1,2})/); if (!m || !now) return null; const mo = +m[1], d = +m[2]; if (mo < 1 || mo > 12 || d < 1 || d > 31) return null;
    const y = +now.slice(0, 4), c = ymd(y, mo, d); return diffDays(c, now) >= -180 ? c : ymd(y + 1, mo, d); }
  const diffDays = (a, b) => Math.round((ms(a) - ms(b.slice(0, 10))) / 864e5);
  function match(name) { let best = null, size = 0; for (const e of CAT.items) for (const w of e.words) if (name.includes(w) && w.length > size) { best = e; size = w.length; } return best; }
  const ENTITIES = [['&nbsp;', ' '], ['&lt;', '<'], ['&gt;', '>'], ['&quot;', '"'], ['&#39;', "'"], ['&amp;', '&']];
  function cleanBody(body) { if (!/<(?:br|p|div|tr|td|th|li|table|span|b|strong|html|body|font)\b/i.test(body || '')) return body;
    let t = body.replace(/<(script|style)\b[\s\S]*?<\/\1>/gi, '').replace(/<br\s*\/?>|<\/(?:p|div|tr|li|h\d|table)>/gi, '\n').replace(/<\/t[dh]>/gi, ' ').replace(/<[^>]+>/g, '');
    for (const [k, x] of ENTITIES) t = t.split(k).join(x); t = t.replace(/&#(\d+);/g, (_, n) => String.fromCharCode(+n));
    return t.split('\n').map(norm).filter(Boolean).join('\n'); }
  const MULT = /^\s*(?:[x×X*]\s*(\d+)\s*(?:개|봉|팩|통|입|단)?|(\d+)\s*(?:개|봉|팩|통|입))(?![가-힣\d])/;
  function gramsOf(qty, e) { const mm = String(qty || '').match(/\s*[x×X*]\s*(\d+)\s*$/); if (mm) return gramsOf(qty.slice(0, mm.index), e) * +mm[1];
    const m = String(qty || '').match(/^(\d+(?:\.\d+)?)\s*(kg|g|ml|L|l)\b/);
    if (m) { const v = +m[1]; return ['kg', 'L', 'l'].includes(m[2]) ? Math.trunc(v * 1000) : Math.trunc(v); } return e ? e.grams : 300; }
  function makeItem(n, name, qty, expiry, bought, quote) {
    const e = match(name), g = gramsOf(qty, e), portions = Math.max(1, pyRound((e ? e.portions : 2) * g / (e ? e.grams : 300)));
    const shelf = e ? e.shelf_days : 5;
    return { id: 'i' + n, name: e ? e.key : norm(name), label: norm(name), qty, grams: g, portions, left: portions,
      expiry: expiry || addDays(bought, shelf), expiry_from: expiry ? (String(quote || '').includes('유통기한') ? '유통기한 표시 · 소비기한은 더 길 수 있음' : '소비기한 표시') : (e ? `추정 기본값 ${shelf}일` : '모르는 재료 · 기한 확인 필요'), unsure: !e && !expiry,
      freeze: !!(e && e.freeze), freeze_note: (e && e.freeze_note) || '', factor_name: e ? e.factor : null,
      factor: e ? (FAC[e.factor] ?? null) : null, factor_note: (e && e.factor_note) || '', known: !!e, kind: e ? e.kind : '기타', status: 'fresh', quote };
  }
  function candidates(body) { const out = []; for (const raw of body.split('\n')) { const l = raw.trim();
      if (QTY.test(l) && !NONFOOD.test(l) && match(l.split(QTY)[0])) out.push(l); } return out; }
  const bodySig = body => candidates(body).map(l => l.replace(/\s+/g, '')).sort(cmp).join('|');
  const isGrocery = (subj, body) => ['주문', '영수증', '배송', '구매', '결제'].some(w => (subj + '\n' + body).includes(w)) && candidates(body).length > 0;
  const orderNo = body => (body.match(ORDER) || [])[1] || null;
  function demoParseHigh(body) { const items = [];
    for (const raw of body.split('\n')) { const line = raw.trim(); if (NONFOOD.test(line)) continue;
      for (const seg of line.split(/,\s+(?=[가-힣])/)) { const clean = seg.split('|').join(' ').replace(/^\d+[.)]\s*/, '').replace(/[\[【<][^\]】>]*[\]】>]\s*/g, '').replace(/\((\d+(?:\.\d+)?\s*(?:kg|g|ml|L|l))\)/g, ' $1');
        const m = clean.trim().match(LOOSE); if (!m || !match(m[1])) continue; const rest = m[3] || '', e = rest.match(EXPR);
        let qty = norm(m[2]); const mx = rest.match(MULT), n = mx ? +(mx[1] || mx[2]) : 1; if (n > 1 && /(kg|g|ml|L|l)$/.test(qty)) qty = `${qty} x ${n}`;
        items.push({ name: norm(m[1]), qty, expiry: e ? (e[1] || e[2]) : null, quote: seg.trim() }); } }
    return { order_no: orderNo(body), items }; }
  function needsEscalation(kept, log, body) { const bad = log.filter(x => !x.verified).length; if (bad) return `근거 확인에서 ${bad}건이 원문과 맞지 않음`;
    const c = candidates(body).length, miss = c - kept.length; return miss > 0 ? `식품 줄 ${c}개 중 ${miss}개를 읽지 못함` : null; }
  function demoParse(body) { const items = [];
    for (const raw of body.split('\n')) { const m = raw.trim().match(ITEM); if (m) items.push({ name: m[1], qty: norm(m[2]), expiry: m[3] || null, quote: raw.trim() }); }
    return { order_no: orderNo(body), items }; }
  function verifyItems(c, body, now) { const src = norm(body), kept = [], log = [];
    for (const it of c.items || []) { const q = it.quote || '';
      let ok = !!q && src.includes(norm(q)) && norm(q).includes(norm(it.name).slice(0, 2));
      const ex = parseDate(it.expiry, now); if (ok && it.expiry && ex && !q.includes(String(+ex.slice(8, 10)))) ok = false;
      log.push({ field: '품목', quote: q, verified: ok }); if (ok) kept.push(it); }
    return [kept, log]; }

  function blocked(t, cal, tent) { for (const ev of cal) { if (ev.status === 'tentative' && !tent) continue;
      const a = ms(ev.start), b = ms(ev.end), x = ms(t);
      if (ev.kind === 'away' && a <= x && x <= b) return ev.title;
      if (ev.kind === 'meal_out' && a - 30 * 6e4 <= x && x <= b) return ev.title; } return null; }
  function slots(prof, cal, start, end, tent) { const out = []; let day = start.slice(0, 10);
    while (day <= end) { for (const s of prof.slots) { if (s.label === '아침' && prof.breakfast === false) continue; const t = `${day}T${s.time}`; if (t <= start.slice(0, 16)) continue;
        out.push({ at: t, date: day, label: s.label, blocked: blocked(t, cal, tent) }); } day = addDays(day, 1); }
    return out; }
  function edf(items, sl, per) { const left = {}, exp = {}, name = {};
    for (const i of items) { exp[i.id] = i.expiry; name[i.id] = i.name; if (i.status === 'fresh' && i.left > 0) left[i.id] = i.left; }
    const assign = [];
    for (const s of sl) { if (s.blocked) continue;
      const cand = Object.keys(left).filter(k => left[k] > 0 && exp[k] >= s.date).sort((a, b) => cmp(exp[a], exp[b]) || cmp(name[a], name[b]));
      const pick = cand.slice(0, per); for (const k of pick) left[k]--; if (pick.length) assign.push({ ...s, ids: pick }); }
    const rest = {}; for (const k in left) if (left[k] > 0) rest[k] = left[k]; return { assign, left: rest }; }
  function assignOptimal(items, sl0, per) {
    const live = items.filter(i => i.status === 'fresh' && i.left > 0).sort((a, b) => cmp(a.expiry, b.expiry) || cmp(a.name, b.name) || cmp(a.id, b.id));
    const sl = sl0.filter(x => !x.blocked), nI = live.length, nS = sl.length, Sx = 0, Tx = 1 + nI + nS, g = Array.from({ length: Tx + 1 }, () => []);
    const add = (u, v, cap, cost) => { g[u].push([v, cap, cost, g[v].length]); g[v].push([u, 0, -cost, g[u].length - 1]); };
    const src = [], link = new Map();
    live.forEach((it, a) => { src.push(g[Sx].length); add(Sx, 1 + a, it.left, -pyRound(it.grams * 1000 / it.portions) * 1000); });
    live.forEach((it, a) => sl.forEach((x, b) => { if (it.expiry >= x.date) { link.set(a + ':' + b, g[1 + a].length); add(1 + a, 1 + nI + b, 1, b); } }));
    for (let b = 0; b < nS; b++) add(1 + nI + b, Tx, per, 0);
    for (;;) { const dist = Array(Tx + 1).fill(null), prev = Array(Tx + 1).fill(null), inq = Array(Tx + 1).fill(false), q = [Sx]; dist[Sx] = 0; inq[Sx] = true;
      for (let h = 0; h < q.length; h++) { const u = q[h]; inq[u] = false;
        g[u].forEach((e, k) => { const [v, cap, cost] = e; if (cap > 0 && (dist[v] === null || dist[u] + cost < dist[v])) { dist[v] = dist[u] + cost; prev[v] = [u, k]; if (!inq[v]) { inq[v] = true; q.push(v); } } }); }
      if (dist[Tx] === null || dist[Tx] >= 0) break;
      let f = null, v = Tx; while (v !== Sx) { const [u, k] = prev[v]; f = f === null ? g[u][k][1] : Math.min(f, g[u][k][1]); v = u; }
      v = Tx; while (v !== Sx) { const [u, k] = prev[v]; g[u][k][1] -= f; g[v][g[u][k][3]][1] += f; v = u; } }
    const assign = [];
    sl.forEach((x, b) => { const ids = []; for (let a = 0; a < nI; a++) { const k = link.get(a + ':' + b); if (k !== undefined && g[1 + a][k][1] === 0) ids.push(live[a].id); } if (ids.length) assign.push({ ...x, ids }); });
    const left = {}; live.forEach((it, a) => { const r = g[Sx][src[a]][1]; if (r) left[it.id] = r; });
    return { assign, left }; }
  function wasteOf(items, left) { const out = [];
    for (const i of items) { const u = left[i.id] || 0; if (!u) continue; const g = pyRound(i.grams * u / i.portions);
      out.push({ id: i.id, name: i.name, units: u, grams: g, co2: i.factor ? pyRound(g / 1000 * i.factor, 3) : null, expiry: i.expiry, freeze: i.freeze, freeze_note: i.freeze_note }); }
    return out; }
  function risk(st, now, tent) { const dr = (st.history || {}).dropped || {};
    const items = st.fridge.filter(i => !i.unsure).map(i => (dr[i.name] || 0) >= 2 ? { ...i, expiry: addDays(i.expiry, -1) } : i), live = items.filter(i => i.status === 'fresh' && i.left > 0);
    if (!live.length) return { waste: [], grams: 0, co2: 0, assign: [], slots: [] };
    const end = live.map(i => i.expiry).sort().pop(), sl = slots(st.profile, st.calendar, now, end, tent), r = assignOptimal(items, sl, st.profile.per_meal), w = wasteOf(items, r.left);
    return { waste: w, grams: w.reduce((a, x) => a + x.grams, 0), co2: pyRound(w.reduce((a, x) => a + (x.co2 || 0), 0), 3), assign: r.assign, slots: sl }; }
  // 같은 장부를 그리디(EDF)와 최소비용 유량으로 각각 배정해 버려질 양을 비교한다. expiry는 {id: 새 기한}
  function compare(st, now, expiry) { expiry = expiry || {}; const dr = (st.history || {}).dropped || {};
    const items = st.fridge.filter(i => !i.unsure).map(i => { let e = expiry[i.id] || i.expiry; if ((dr[i.name] || 0) >= 2 && !(i.id in expiry)) e = addDays(e, -1); return { ...i, expiry: e }; });
    const live = items.filter(i => i.status === 'fresh' && i.left > 0), out = { slots: [], items: live.map(i => ({ id: i.id, name: i.name, expiry: i.expiry, left: i.left })) };
    if (!live.length) { for (const k of ['edf', 'opt']) out[k] = { assign: [], waste: [], grams: 0, co2: 0 }; return out; }
    const sl = slots(st.profile, st.calendar, now, live.map(i => i.expiry).sort().pop(), false); out.slots = sl;
    for (const [k, f] of [['edf', edf], ['opt', assignOptimal]]) { const r = f(items, sl, st.profile.per_meal), w = wasteOf(items, r.left);
      out[k] = { assign: r.assign, waste: w, grams: w.reduce((a, x) => a + x.grams, 0), co2: pyRound(w.reduce((a, x) => a + (x.co2 || 0), 0), 3) }; }
    return out; }
  function remedy(st, now) { const before = risk(st, now), fz = before.waste.filter(w => w.freeze).map(w => w.id);
    const sim = { ...st, fridge: st.fridge.map(i => fz.includes(i.id) ? { ...i, status: 'frozen' } : i) }, after = risk(sim, now);
    const shareOn = st.profile.share !== false, share = shareOn ? after.waste : [], leftG = share.length || !after.waste.length ? 0 : after.grams;
    const firstBlock = (after.slots.find(s => s.blocked) || {}).at || null, atRisk = new Set(before.waste.map(w => w.id));
    let meals = after.assign.filter(a => (firstBlock === null || a.at < firstBlock) && a.ids.some(k => atRisk.has(k)));
    if (!meals.length) meals = after.assign.filter(a => a.ids.some(k => atRisk.has(k))).slice(0, 3);
    const by = Object.fromEntries(st.fridge.map(i => [i.id, i]));
    return { before, freeze: fz.map(k => ({ id: k, name: by[k].name, note: by[k].freeze_note })), share,
      meals: meals.map(m => ({ at: m.at, label: m.label, uses: m.ids.map(k => by[k].name) })), saved_g: before.grams - leftG,
      saved_co2: pyRound(before.co2 - (share.length || !after.waste.length ? 0 : after.co2), 3), left_g: leftG }; }
  let MIXED, MAIN, SIDE, WAY; // catalog.json의 dishes 표를 파이썬과 같이 읽는다
  const kindOf = n => { const e = match(n); return e ? e.kind : '기타'; };
  const take = (rest, table) => { const out = []; for (const [need, dish] of table) if (need.every(x => rest.has(x))) { out.push(dish); need.forEach(x => rest.delete(x)); } return out; };
  function demoDish(uses) { const rest = new Set(uses), parts = take(rest, MIXED);
    const mains = new Set([...rest].filter(u => ['단백질', '채소', '기타'].includes(kindOf(u)))), sides = new Set([...rest].filter(u => !mains.has(u)));
    const main = take(mains, MAIN.filter(x => x[0].length > 1)), prot = [...mains].filter(u => u in WAY).sort(cmp);
    if (prot.length) { const veg = [...mains].filter(u => !prot.includes(u)).sort(cmp);
      main.push(`${veg.length ? veg.join(' ') + ' 넣은 ' : ''}${prot[0]} ${WAY[prot[0]]}`); for (const p of prot.slice(1)) main.push(`${p} ${WAY[p]}`); mains.clear(); }
    main.push(...take(mains, MAIN.filter(x => x[0].length === 1))); if (mains.size) main.push(`${[...mains].sort(cmp).join(' ')} 볶음`);
    const side = take(sides, SIDE).concat([...sides].sort(cmp)), head = parts.concat(main).join(' · ');
    return side.length ? (head ? head + ' · 곁들임 ' : '') + side.join(' · ') : head; }
  const demoMsg = (to, share, leave) => `${to}에게: ${leave}부터 집을 비워서 ${share.map(s => `${s.name} ${s.grams}g`).join(', ')}이 남을 것 같아. 오늘 중에 가져가서 먹어 줄 수 있어?`;
  const sigLe = (a, b) => { const pa = Object.fromEntries(a.split('|').filter(Boolean).map(x => x.split(':'))), pb = Object.fromEntries(b.split('|').filter(Boolean).map(x => x.split(':')));
    return Object.entries(pa).every(([k, v]) => k in pb && +v <= +pb[k]); };

  // ---------- 파이프라인 ----------
  function empty() { const fridge = (PROF.fridge || []).map((f, n) => makeItem(n + 1, f.name, f.qty, null, f.bought, '처음 냉장고에 있던 재료'));
    return { profile: clone(PROF), fridge, calendar: clone(PROF.calendar || []), orders: [], declined: [], pending: null, meals: [], outbox: [], notices: [],
      traces: [], processed: [], custom: [], asked: 0, seq: fridge.length, clock: PROF.start_clock || '2026-12-07T18:00', saved: { g: 0, co2: 0 }, bodies: [], undo: null, unconfirmed: [], to_confirm: [], history: { dropped: {} }, todo: [] }; }
  const events = () => BASE.concat(S.custom);
  const note = (level, text, eid) => S.notices.push({ level, text, event_id: eid, at: S.clock });
  const stage = (tr, n, r, d) => tr.stages.push({ stage: n, result: r, detail: d });
  function finish(tr, action, reason) { tr.action = action; tr.reason = reason; stage(tr, '알림', ACT[action] || action, reason);
    if (!S.processed.includes(tr.event_id)) S.processed.push(tr.event_id); S.traces.push(tr); return tr; }
  function eatPast(now) { const done = [], by = {}; for (const i of S.fridge) if (i.status === 'fresh') by[i.name] = i;
    for (const m of S.meals) if (!m.done && m.at <= now) { if (S.profile.auto_eat !== false) { for (const u of m.uses) if (by[u] && by[u].left > 0) by[u].left--; } else { S.unconfirmed.push(`${m.at.slice(5, 16).replace('T', ' ')} ${m.dish}`); S.to_confirm.push(m.uses); } m.done = true; done.push(`${m.at.slice(5, 16).replace('T', ' ')} ${m.dish}`); }
    return done; }
  const titleOf = ev => ev.type === 'mail' ? ev.subject : ev.type === 'calendar' ? `일정 ${ev.op === 'add' ? '추가' : '삭제'}: ${ev.event.title}` : ev.type === 'consume' ? (ev.text || `${ev.item} 먹음`) : (ev.label || '예약 시각');
  function run(eid) { let ev = events().find(e => e.id === eid); if (ev.type === 'mail') ev = { ...ev, body: cleanBody(ev.body) }; const now = ev.at.slice(0, 16); if (now > S.clock) S.clock = ev.at;
    const tr = { id: uid(), event_id: eid, type: ev.type, title: titleOf(ev), at: ev.at, mode: 'demo', stages: [], tool_calls: [], evidence: [], route: [], action: '', reason: '' };
    stage(tr, '수집', { mail: '메일', calendar: '캘린더', consume: '먹은 기록', clock: '예약 시각' }[ev.type], `${ev.at.replace('T', ' ')} · ${ev.sender || ev.note || ''}`);
    S.undo = null; const eaten = eatPast(now);
    return ({ mail: onMail, calendar: onCal, consume: onConsume, clock: onClock })[ev.type](ev, now, tr, eaten); }
  const judgeName = (task, tier) => ({ parse: '데모 {t} 판독기', plan: '데모 {t} 식단 이름', ask: '데모 {t} 답변' })[task].replace('{t}', tier === 'low' ? '저가' : '상위') + ' (LLM 없음)';
  function onMail(ev, now, tr) { const no = orderNo(ev.body), seen = no ? S.orders.includes(no) : false;
    stage(tr, '장부', seen ? '주문 기록 있음' : '새 주문', `주문번호 ${no || '없음'}`);
    if (!isGrocery(ev.subject, ev.body)) { stage(tr, '사전 차단', '차단', '장보기 품목 줄이 없는 메일'); return finish(tr, 'silent', '장보기 메일이 아니라 냉장고와 관계없음'); }
    if (seen) { stage(tr, '사전 차단', '차단', '이미 장부에 넣은 주문의 재발송'); return finish(tr, 'silent', '같은 주문번호의 재발송 메일'); }
    const bsig = bodySig(ev.body); if (!no && S.bodies.includes(bsig)) { stage(tr, '사전 차단', '차단', '주문번호는 없지만 품목 줄이 이미 받은 메일과 같음'); return finish(tr, 'silent', '주문번호 없는 같은 영수증의 중복 메일'); }
    stage(tr, '사전 차단', '통과', '품목 줄이 있는 새 장보기 메일');
    const nc = candidates(ev.body).length, tier = ev.body.length > 1500 || nc > 12 ? 'high' : 'low', day = now.slice(0, 10);
    const why = tier === 'high' ? `본문이 길거나 품목이 ${nc}개로 많아 처음부터 상위 모델` : `식품 줄 ${nc}개의 평범한 장보기 메일이라 저가 모델`;
    const read = t => t === 'low' ? demoParse(ev.body) : demoParseHigh(ev.body);
    let [kept, log] = verifyItems(read(tier), ev.body, day);
    tr.route.push({ task: '품목 판독', tier, why, result: `품목 ${kept.length}개 확인` });
    tr.evidence.push(...log.map(x => ({ ...x, field: `품목 · ${tier === 'low' ? '저가' : '상위'}` })));
    const esc = tier === 'low' ? needsEscalation(kept, log, ev.body) : null; let judge = judgeName('parse', tier);
    if (esc) { const [k2, l2] = verifyItems(read('high'), ev.body, day);
      tr.route.push({ task: '품목 판독', tier: 'high', why: '승격: ' + esc, result: `품목 ${k2.length}개 확인` });
      tr.evidence.push(...l2.map(x => ({ ...x, field: '품목 · 상위' })));
      const seenQ = new Set(k2.map(k => k.quote)); kept = k2.concat(kept.filter(k => !seenQ.has(k.quote))); log = log.concat(l2);
      judge = `${judgeName('parse', 'low')} → 승격 → ${judgeName('parse', 'high')}`; }
    stage(tr, 'LLM 판단', `품목 ${kept.length}개` + (esc ? ' · 승격' : ''), judge);
    for (const it of kept) { S.seq++; S.fridge.push(makeItem(S.seq, it.name, it.qty || '', parseDate(it.expiry, day), day, it.quote)); }
    if (no) S.orders.push(no); S.bodies.push(bsig); S.bodies = S.bodies.slice(-50);
    const unsure = kept.length ? S.fridge.slice(-kept.length).filter(i => i.unsure).map(i => i.label) : [];
    const again = kept.length ? [...new Set(S.fridge.slice(-kept.length).filter(i => (S.history.dropped[i.name] || 0) >= 2).map(i => i.name))].sort(cmp) : [];
    if (again.length) note('briefing', `${again.join(', ')}은 전에 두 번 넘게 버린 재료예요. 이번엔 먼저 먹도록 배정했고 다음엔 조금 적게 사는 걸 권해요.`, ev.id);
    if (unsure.length) note('briefing', `${unsure.join(', ')}은 처음 보는 재료라 소비기한을 몰라 계산에서 뺐어요. 언제까지인지 알려 주세요.`, ev.id);
    stage(tr, '근거 확인', `확인 ${kept.length} / 폐기 ${log.filter(x => !x.verified).length}`, '품목 줄과 소비기한 숫자를 원문 글자와 대조' + (esc ? ' · 승격 전 결과도 함께 대조' : ''));
    if (!kept.length) { note('briefing', `${ev.subject}: 품목을 원문에서 확인하지 못해 장부에 넣지 않음`, ev.id); return finish(tr, 'hold', '확인된 품목이 없어 장부에 넣지 않고 보류'); }
    return decideRisk(ev, now, tr, `장부에 ${kept.length}개 추가`); }
  function onCal(ev, now, tr) { const e = ev.event;
    S.calendar = S.calendar.filter(c => c.id !== e.id); if (ev.op === 'add') S.calendar.push(e);
    stage(tr, '장부', '일정 반영', `${e.title} ${e.start.slice(5, 16).replace('T', ' ')} ~ ${e.end.slice(5, 16).replace('T', ' ')}`);
    if (e.status === 'tentative' && ev.op === 'add') { const nr = risk(S, now), wi = risk(S, now, true), extra = wi.grams - nr.grams;
      if (extra > 0) { stage(tr, '사전 차단', '차단', `미정 일정이라 확정 전까지 LLM을 부르지 않음 (확정되면 ${extra}g 추가 위험)`);
        const base = Object.fromEntries(nr.waste.map(w => [w.name, w.grams]));
        note('briefing', `'${e.title}'이 확정되면 ${wi.waste.filter(w => w.grams > (base[w.name] || 0)).map(w => w.name).join(', ')} ${extra}g이 버려질 수 있어요. 확정되면 다시 계획할게요.`, ev.id);
        return finish(tr, 'hold', `미정 일정. 확정되면 ${extra}g 위험이라 계획을 미룸`); }
      stage(tr, '사전 차단', '차단', '미정 일정이 확정돼도 버려질 음식이 없음'); return finish(tr, 'silent', '미정 일정이 냉장고에 영향 없음'); }
    return decideRisk(ev, now, tr, '일정 변경 반영'); }
  function onConsume(ev, now, tr) { const it = S.fridge.find(i => i.name === ev.item && i.status === 'fresh' && i.left > 0);
    if (!it) { stage(tr, '장부', '품목 없음', ev.item); stage(tr, '사전 차단', '차단', '냉장고 장부에 없는 품목의 먹은 기록'); return finish(tr, 'hold', `장부에 남은 ${ev.item}이 없어 기록을 반영하지 않음`); }
    const amt = ev.amount === 'all' || ev.amount == null ? it.left : Math.min(it.left, +ev.amount); it.left -= amt;
    stage(tr, '장부', '먹은 양 반영', `${it.name} ${amt}끼 분량 · 남은 ${it.left}끼`); return decideRisk(ev, now, tr, '먹은 기록 반영'); }
  function onClock(ev, now, tr, eaten) { const today = S.meals.filter(m => m.at.slice(0, 10) === ev.at.slice(0, 10) && !m.done), frz = (S.todo || []).filter(f => !f.done),
      briefs = [];
    for (const i of S.fridge) if (i.status === 'frozen' && i.freeze_until && !i.reminded && diffDays(i.freeze_until, now) <= 7) { i.reminded = true;
      note('briefing', `냉동한 ${jo(i.name, '은', '는')} ${+i.freeze_until.slice(5, 7)}월 ${+i.freeze_until.slice(8, 10)}일까지 드시는 게 좋아요.`, ev.id); }
    if (S.unconfirmed.length) { note('briefing', `계획한 끼니 ${S.unconfirmed.length}번을 드셨는지 기록이 없어요: ${S.unconfirmed.join(', ')}. 먹었으면 '먹었어'라고 알려 주세요. 그 전까지는 남아 있는 것으로 계산해요.`, ev.id); S.unconfirmed = []; }
    briefs.push(...S.notices.filter(n => n.level === 'briefing' && !n.delivered));
    stage(tr, '장부', `오늘 계획 ${today.length}끼 · 묶을 브리핑 ${briefs.length}건`, eaten.join(', ') || '지난 계획 끼니 없음');
    if (today.length || frz.length || briefs.length) { stage(tr, '사전 차단', '통과', '승인된 계획이나 미뤄 둔 브리핑이 있음');
      stage(tr, 'LLM 판단', '건너뜀', '이미 검증된 계획과 브리핑을 그대로 묶으므로 LLM이 필요 없음'); stage(tr, '근거 확인', '계획 대조', '승인된 계획과 저장된 브리핑의 항목만 알림');
      const lines = today.map(m => `${m.at.slice(11, 16)} ${m.label} ${m.dish}`).concat(frz.map(f => `냉동: ${f.name} (${f.note})`), briefs.map(n => n.text));
      note('now', '아침 브리핑 · ' + lines.join(' / '), ev.id); frz.forEach(f => f.done = true); briefs.forEach(n => n.delivered = true);
      const parts = (today.length || frz.length ? [`오늘 계획 ${today.length + frz.length}건`] : []).concat(briefs.length ? [`미뤄 둔 브리핑 ${briefs.length}건`] : []);
      return finish(tr, 'remind', parts.join(' · ') + '을 아침에 한 번에 알림'); }
    return decideRisk(ev, now, tr, '예약 시각 점검'); }
  function decideRisk(ev, now, tr, what) { const r = risk(S, now), p = S.pending; tr.risk = { grams: r.grams, co2: r.co2, waste: r.waste };
    const has = () => tr.stages.some(s => s.stage === '사전 차단');
    const lim = +(S.profile.min_alert_g || 0);
    if (r.grams === 0 || r.grams < lim) { const small = r.grams > 0;
      if (!has()) stage(tr, '사전 차단', '차단', small ? `예상 폐기 ${r.grams}g이 알림 기준 ${lim}g보다 작아 LLM을 부르지 않음` : '예상 폐기 0g이라 LLM을 부르지 않음');
      if (p) { S.pending = null; note('briefing', small ? `남은 위험 ${r.grams}g이 알림 기준보다 작아 승인 대기 계획을 거뒀어요.` : '버려질 음식이 사라져 승인 대기 계획을 거뒀어요.', ev.id); return finish(tr, 'withdraw', `${what}. 예상 폐기 ${r.grams}g이 되어 승인 대기 계획을 철회`); }
      if (small) return finish(tr, 'silent', `${what}. 예상 폐기 ${r.grams}g이 사용자의 알림 기준 ${lim}g보다 작음`);
      return finish(tr, 'silent', `${what}. 집에서 먹을 끼니 안에 모두 먹을 수 있어 예상 폐기 0g`); }
    const sig = r.waste.map(w => `${w.name}:${w.units}`).sort(cmp).join('|');
    if (p && p.sig === sig) return finish(tr, 'silent', `${what}. 같은 위험이 이미 승인 대기 중`);
    if (S.declined.includes(sig) || S.declined.some(s => sigLe(sig, s))) return finish(tr, 'silent', `${what}. 사용자가 거절한 위험과 같거나 작음`);
    if (!has()) stage(tr, '사전 차단', '통과', `예상 폐기 ${r.grams}g · ${r.co2}kgCO2e`);
    return plan(ev, now, tr, sig); }
  function plan(ev, now, tr, sig) { const rm = remedy(S, now), P = S.profile, leave = (rm.before.slots.find(s => s.blocked) || {}).at;
    const lt = leave ? `${+leave.slice(5, 7)}월 ${+leave.slice(8, 10)}일` : '곧', share = rm.share.map(s => ({ name: s.name, grams: s.grams }));
    const tier = share.length || rm.saved_g >= 1000 ? 'high' : 'low', why = share.length ? '다른 사람에게 보낼 메시지가 있어 상위 모델' : tier === 'high' ? '예상 폐기 1kg 이상이라 상위 모델' : '작은 계획이라 저가 모델';
    tr.route.push({ task: '식단과 메시지', tier, why, result: `끼니 ${rm.meals.length}개` });
    stage(tr, 'LLM 판단', `끼니 ${rm.meals.length} · 냉동 ${rm.freeze.length} · 나눔 ${rm.share.length}`, judgeName('plan', tier));
    const meals = rm.meals.map(m => ({ at: m.at, label: m.label, dish: demoDish(m.uses), uses: m.uses })), msg = share.length ? demoMsg(P.share_to, share, lt) : '';
    const log = meals.map(m => ({ field: '끼니', quote: `${m.at.slice(5, 16).replace('T', ' ')} ${m.dish}`, verified: true }));
    if (msg) log.push({ field: '메시지', quote: msg.slice(0, 60), verified: true }); tr.evidence.push(...log);
    stage(tr, '근거 확인', `확인 ${log.length} / 고침 0`, '끼니 재료가 뼈대와 냉장고에 있는지 대조');
    S.pending = { id: uid(), sig, event_id: ev.id, made: ev.at, meals, freeze: rm.freeze, share: rm.share, share_to: P.share_to, message: msg, waste_g: rm.saved_g, co2: rm.saved_co2, waste: rm.before.waste, left_g: rm.left_g || 0 };
    const hours = leave ? (ms(leave) - ms(now)) / 36e5 : null, level = hours !== null && hours <= 72 ? 'now' : 'briefing';
    let rest = rm.left_g ? ` 나눔을 꺼 두셔서 ${rm.left_g}g은 남아요.` : ''; const byId = Object.fromEntries(S.fridge.map(i => [i.id, i]));
    if (rm.before.waste.some(w => byId[w.id] && byId[w.id].expiry_from.startsWith('추정'))) rest += ' 기한 일부는 영수증에 없어 추정했어요.';
    const bl = leave ? rm.before.slots.find(s => s.at === leave).blocked : null, kind = (S.calendar.find(e => e.title === bl) || { kind: 'away' }).kind;
    note(level, `${level === 'now' ? `${kind === 'away' ? '출발' : '약속'}까지 ${Math.trunc(hours)}시간. ` : ''}이대로면 ${rm.before.waste.map(w => `${w.name} ${w.grams}g`).join(', ')}이 버려져요 (${rm.before.co2}kgCO2e). 식단과 냉동${rm.share.length ? '과 나눔' : ''} 계획을 승인해 주세요.${rest}`, ev.id);
    return finish(tr, 'propose', `예상 폐기 ${rm.before.grams}g을 ${rm.left_g || 0}g으로 줄이는 계획 승인 요청`); }
  function datesView(names) { const rows = [], seen = new Set();
    for (const n of names) { const e = match(n); if (!e || seen.has(e.key)) continue; seen.add(e.key); const d = e.dates || {}, src = (CAT.date_sources || {})[d.src || ''] || null;
      const row = { name: e.key, kind: e.kind, type: d.type || '', use_by: d.use_by ?? null, consume: d.consume ?? null, use_by_range: d.use_by_range || null, consume_range: d.consume_range || null,
        fresh: d.fresh || null, note: d.note || '', estimate: e.shelf_days, source: src };
      if (row.use_by && row.consume) row.gain = pyRound(row.consume / row.use_by - 1, 2); rows.push(row); }
    const both = rows.filter(r => r.use_by && r.consume); let summary = null;
    if (both.length) { const u = both.reduce((s, r) => s + r.use_by, 0) / both.length, c = both.reduce((s, r) => s + r.consume, 0) / both.length;
      summary = { n: both.length, use_by: pyRound(u, 1), consume: pyRound(c, 1), gain_days: pyRound(c - u, 1) }; }
    return { rows, summary, unknown: names.filter(n => !match(n)) }; }
  const PARTS = ['meals', 'freeze', 'share'], REASONS = { no_share: '나눔은 싫음', will_eat: '이미 먹을 계획이 있음', not_needed: '필요 없음' }, LABEL = { meals: '식단', freeze: '냉동', share: '나눔' };
  function decide(pid, ok, parts, reason) { const p = S.pending; if (!p || p.id !== pid) throw new Error('없는 승인 요청');
    parts = (parts || PARTS).filter(x => PARTS.includes(x)); if (ok && !parts.length) ok = false; S.pending = null; const some = ok && parts.length < PARTS.length;
    const tr = { id: uid(), event_id: p.event_id, type: 'decision', at: S.clock, title: '계획 ' + (ok ? (some ? '일부 승인' : '승인') : '거절'), mode: 'human', stages: [], tool_calls: [], evidence: [], route: [], action: '', reason: '' };
    stage(tr, '사람의 승인', ok ? (some ? '일부 승인' : '승인') : '거절', `계획 ${p.id} · ` + (ok ? parts.map(x => LABEL[x]).join(' · ') : (REASONS[reason] || '이유 없음')));
    if (ok) { const q = { ...p, meals: parts.includes('meals') ? p.meals : [], freeze: parts.includes('freeze') ? p.freeze : [], share: parts.includes('share') ? p.share : [], message: parts.includes('share') ? p.message : '' };
      const snap = clone({ fridge: S.fridge, meals: S.meals, todo: S.todo, outbox: S.outbox, saved: S.saved }), before = risk(S, S.clock);
      applyPlan(S, q); const after = risk(S, S.clock), g = Math.max(0, before.grams - after.grams), co2 = pyRound(Math.max(0, before.co2 - after.co2), 3);
      if (q.message) S.outbox.push({ to: q.share_to, text: q.message, at: S.clock, status: '초안 · 사용자가 보냄' });
      S.saved.g += g; S.saved.co2 = pyRound(S.saved.co2 + co2, 3); S.undo = { plan: p, snap, g, co2 };
      tr.tool_calls = [{ tool: 'mark_frozen', arg: q.freeze.map(f => f.name).join(', '), chars: 0 }, { tool: 'add_meal_events', arg: `${q.meals.length}끼`, chars: 0 }];
      if (q.message) tr.tool_calls.push({ tool: 'draft_message', arg: q.share_to, chars: q.message.length });
      tr.action = 'execute'; tr.reason = `승인받아 냉동 할 일 ${q.freeze.length}건과 식단 ${q.meals.length}끼를 일정에 넣고 나눔 메시지 초안 ${q.message ? 1 : 0}건을 준비.${after.grams ? ` 남은 위험 ${after.grams}g.` : ''}`; }
    else { S.declined.push(p.sig); let extra = '';
      if (reason === 'no_share' && S.profile.share !== false) { S.profile.share = false; extra = ' 나눔을 끄고 다음부터 나눔 없는 계획만 냅니다.'; }
      tr.action = 'rejected'; tr.reason = `사용자가 거절해 아무것도 바꾸지 않음. 같은 위험은 다시 묻지 않음.${extra}`; }
    stage(tr, '알림', ok ? '실행' : '거절', tr.reason); S.traces.push(tr); return tr; }
  function undo() { const u = S.undo; if (!u) throw new Error('되돌릴 실행이 없거나 이미 다음 사건이 지났어요');
    Object.assign(S, clone(u.snap)); S.pending = u.plan; S.undo = null;
    const tr = { id: uid(), event_id: u.plan.event_id, type: 'decision', at: S.clock, title: '실행 취소', mode: 'human', stages: [], tool_calls: [], evidence: [], route: [], action: 'undo',
      reason: `승인을 취소해 장부와 식단 일정을 되돌리고 계획을 다시 승인 대기로 둠 · 줄인 양 ${u.g}g도 되돌림` };
    stage(tr, '사람의 승인', '취소', '다음 사건 전까지만 되돌릴 수 있음'); stage(tr, '알림', '되돌림', tr.reason); S.traces.push(tr); return tr; }
  function jo(w, a, b) { const ch = w ? w[w.length - 1] : ''; const has = ch >= '가' && ch <= '힣' && (ch.charCodeAt(0) - 0xAC00) % 28 !== 0; return w + (has ? a : b); }
  function answerRule(q) { const live = S.fridge.filter(i => i.left > 0), e = match(q), it = e ? live.find(i => i.name === e.key) : null;
    const gone = it || !e ? null : S.fridge.find(i => i.name === e.key) || null, r = risk(S, S.clock), nxt = {};
    for (const a of r.assign) for (const k of a.ids) if (!(k in nxt)) nxt[k] = a;
    const md = s => `${+s.slice(5, 7)}/${+s.slice(8, 10)}`, cite = i => ({ item: i.name, id: i.id, quote: i.quote });
    if (q.includes('버려') || q.includes('위험')) { if (!r.waste.length) return { intent: 'risk', text: '지금 일정대로면 버려질 음식이 없어요.', cites: [] };
      const by = Object.fromEntries(live.map(i => [i.id, i]));
      return { intent: 'risk', text: `지금 일정대로면 ${r.waste.map(w => `${w.name} ${w.grams}g (소비기한 ${md(w.expiry)})`).join(' · ')}. 합계 ${r.grams}g, ${r.co2}kgCO2e가 버려져요.`, cites: r.waste.filter(w => by[w.id]).map(w => cite(by[w.id])) }; }
    if (gone) return { intent: 'gone', text: `${jo(gone.name, '은', '는')} ${gone.status === 'fresh' ? '나눔으로 보냈거나 다 먹어서' : '장부에서 빠져서'} 냉장고에 남아 있지 않아요.`, cites: [cite(gone)] };
    if (e && !it) return { intent: 'absent', text: `${jo(e.key, '은', '는')} 장부에 없어요. 장 본 기록에 없거나 다른 이름으로 적혔을 수 있어요.`, cites: [] };
    if (it && q.includes('보관') && it.status === 'frozen') return { intent: 'store', text: `${jo(it.name, '은', '는')} 냉동 칸에 있어요. ${md(it.freeze_until)}까지 드시면 돼요.`, cites: [cite(it)] };
    if (it && q.includes('보관')) return { intent: 'store', text: `${jo(it.name, '은', '는')} 냉장으로 ${md(it.expiry)}까지예요. ${it.freeze ? `냉동하면 한 달쯤 더 둘 수 있어요. ${it.freeze_note}` : '냉동은 권하지 않아요.'}`, cites: [cite(it)] };
    if (it && ['언제', '기한', '까지'].some(w => q.includes(w))) return { intent: 'expiry', text: `${jo(it.name, '은', '는')} ${md(it.expiry)}까지예요. (${it.expiry_from})`, cites: [cite(it)] };
    if (it && ['남', '얼마'].some(w => q.includes(w))) return { intent: 'left', text: `${jo(it.name, '은', '는')} ${it.left}끼 분량, 약 ${pyRound(it.grams * it.left / it.portions)}g 남았어요.`, cites: [cite(it)] };
    if (['저녁', '점심', '아침', '해 먹', '메뉴'].some(w => q.includes(w))) { const by = Object.fromEntries(live.map(i => [i.id, i]));
      const nx = [...r.assign].sort((a, b) => cmp(a.at, b.at)).find(a => a.ids.some(k => by[k]));
      if (!nx) return { intent: 'meal', text: '아직 배정된 끼니가 없어요. 장 본 기록이 들어오면 계획을 세워요.', cites: [] };
      const used = [...new Set(nx.ids)].filter(k => by[k]).map(k => by[k]);
      return { intent: 'meal', text: `다음 끼니는 ${md(nx.at)} ${nx.label}이에요. ${used.map(i => i.name).join(', ')}부터 쓰면 기한 안에 다 먹을 수 있어요.`, cites: used.map(cite) }; }
    if (['먼저', '뭐 먹', '먹어야', '부터'].some(w => q.includes(w))) { const fresh = live.filter(i => i.status === 'fresh').sort((a, b) => cmp(a.expiry, b.expiry) || cmp(a.name, b.name)).slice(0, 3);
      if (!fresh.length) return { intent: 'first', text: '냉장고에 먹을 재료가 없어요.', cites: [] };
      return { intent: 'first', text: '소비기한이 가까운 순서로 ' + fresh.map(i => { const a = nxt[i.id]; return `${i.name} (${md(i.expiry)}까지` + (a ? `, ${md(a.at)} ${a.label}에 배정)` : ', 배정된 끼니 없음)'); }).join(' · ') + ' 순이에요.', cites: fresh.map(cite) }; }
    if (q.includes('냉동')) { const fz = live.filter(i => i.status === 'frozen'), can = r.waste.filter(w => w.freeze);
      let t = fz.length ? '냉동한 재료: ' + fz.map(i => i.name + (i.freeze_until ? ` (${md(i.freeze_until)}까지)` : '')).join(', ') + '.' : '아직 냉동한 재료는 없어요.';
      if (can.length) t += ' 지금 냉동하면 막을 수 있는 재료: ' + can.map(w => `${w.name} (${w.freeze_note})`).join(', ') + '.';
      return { intent: 'freeze', text: t, cites: fz.map(cite) }; }
    if (q.includes('탄소') || q.toLowerCase().includes('co2')) return { intent: 'co2', text: `지금 버려질 위험이 있는 생산 탄소는 ${r.co2}kgCO2e이고 승인으로 막은 양은 ${S.saved.co2}kgCO2e예요.`, cites: [] };
    if (it) return { intent: 'item', text: `${it.name}: ${it.left}끼 분량 남음, ${md(it.expiry)}까지, ${it.status === 'frozen' ? '냉동 중' : '냉장'}.`, cites: [cite(it)] };
    return { intent: 'none', text: "장부에서 근거를 찾지 못해 답하지 않을게요. 재료 이름이나 '뭐 먼저 먹어야 해'처럼 물어봐 주세요.", cites: [] }; }
  function verifyAnswer(ans) { const by = Object.fromEntries(S.fridge.map(i => [i.id, i])), names = new Set(S.fridge.filter(i => i.left > 0).map(i => i.name)), log = [];
    for (const c of ans.cites || []) { const i = by[c.id]; log.push({ field: '인용', quote: `${c.item} · ${c.quote || ''}`.slice(0, 80), verified: !!i && i.name === c.item && i.quote === c.quote }); }
    for (const n of (ans.text || '').match(/[가-힣]{1,6}/g) || []) { const e = match(n); if (e && e.key === n && !names.has(n)) log.push({ field: '언급', quote: n, verified: false }); }
    return log; }
  const has = (q, ws) => ws.some(w => q.includes(w));
  const UPD = { eat: ['먹었', '먹음'], drop: ['버렸', '버림'], freeze: ['냉동했', '얼렸'], left: ['남았', '남아'], gone: ['떨어졌', '다 썼'], spoil: ['상했', '곰팡이'] };
  function parseUpdate(q) { if (/\?|얼마|몇|언제|뭐|무엇|어때/.test(q)) return null; const e = match(q);
    if (!e) return has(q, UPD.eat) && S.to_confirm.length ? { op: 'confirm', name: '계획한 끼니', id: null, amount: S.to_confirm.length } : null;
    const op = has(q, UPD.gone) ? 'eat' : has(q, UPD.spoil.concat(UPD.drop)) ? 'drop' : has(q, UPD.freeze) ? 'freeze' : has(q, UPD.left) ? 'left' : has(q, UPD.eat) ? 'eat' : null; if (!op) return null;
    const it = S.fridge.find(i => i.name === e.key && (i.left > 0 || op === 'left') && (op !== 'freeze' || i.status === 'fresh') && i.status !== 'gone'); let amt = null;
    if (it) { const m = q.match(/(\d+)\s*(?:끼|개|번)/);
      if (op === 'left') amt = q.includes('반') ? Math.max(1, pyRound(it.portions / 2)) : q.includes('조금') ? 1 : m ? Math.min(it.portions, +m[1]) : it.left;
      else if (has(q, UPD.gone) || /(^|\s)(다|전부|모두)(\s|$)/.test(q) || (op === 'drop' && !m && !q.includes('반'))) amt = it.left;
      else if (q.includes('반')) amt = Math.max(1, Math.ceil(it.left / 2)); else if (m) amt = Math.min(it.left, +m[1]); else amt = 1; }
    return { op, name: e.key, id: it ? it.id : null, amount: amt }; }
  function applyUpdate(tr, u) { const opn = { eat: '먹음', drop: '버림', freeze: '냉동', left: '남은 양', confirm: '먹음 확인' }[u.op];
    stage(tr, '사전 차단', '통과', `장부를 바꾸는 말 · ${u.name} ${opn}`); stage(tr, 'LLM 판단', '건너뜀', '짧은 기록 문장이라 규칙으로 읽고 LLM을 부르지 않음');
    if (u.op === 'confirm') { const by = {}; for (const i of S.fridge) if (i.status === 'fresh') by[i.name] = i; const used = [];
      for (const uses of S.to_confirm) for (const x of uses) if (by[x] && by[x].left > 0) { by[x].left--; used.push(x); }
      const n = S.to_confirm.length; S.to_confirm = [];
      tr.evidence.push({ field: '장부', quote: `계획한 끼니 ${n}번 · ${used.join(', ')}`, verified: true }); stage(tr, '근거 확인', '장부 반영', `계획한 끼니 ${n}번을 먹은 것으로`);
      tr.answer = { text: `계획한 끼니 ${n}번을 드신 것으로 기록했어요. ${used.join(', ')} 한 끼 분량씩 줄였어요.`, cites: [] };
      return decideRisk({ id: tr.event_id, at: S.clock }, S.clock, tr, `계획한 끼니 ${n}번 먹음 확인`); }
    const it = S.fridge.find(i => i.id === u.id);
    if (!it) { tr.evidence.push({ field: '장부', quote: u.name, verified: false }); stage(tr, '근거 확인', '장부에 없음', `남아 있는 ${u.name}이 장부에 없음`);
      tr.answer = { text: `장부에 남아 있는 ${u.name}이 없어서 반영하지 않았어요.`, cites: [] }; return finishAsk(tr, 'hold', `장부에 남은 ${u.name}이 없어 반영하지 않음`); }
    tr.evidence.push({ field: '장부', quote: `${it.name} · ${it.quote}`, verified: true }); const n = u.amount; let txt;
    if (u.op === 'freeze') { freezeItem(it, S.clock); txt = `${jo(it.name, '을', '를')} 냉동 칸으로 옮겼어요. ${+it.freeze_until.slice(5, 7)}월 ${+it.freeze_until.slice(8, 10)}일까지 드시면 돼요.`; }
    else if (u.op === 'left') { it.left = n; txt = `${it.name} 남은 양을 ${n}끼 분량으로 고쳤어요.`; }
    else { const g = pyRound(it.grams * n / it.portions); it.left -= n; if (u.op === 'drop') { (S.discarded = S.discarded || []).push({ name: it.name, grams: g, at: S.clock }); const dr = S.history.dropped; dr[it.name] = (dr[it.name] || 0) + 1; }
      txt = `${jo(it.name, '을', '를')} ${n}끼 분량(${g}g) ${u.op === 'eat' ? '먹은 것으로' : '버린 것으로'} 기록했어요. 남은 양 ${it.left}끼.`; }
    stage(tr, '근거 확인', '장부 반영', `${it.name} ${opn} ${n || ''}`); tr.answer = { text: txt, cites: [{ item: it.name, id: it.id, quote: it.quote }] };
    return decideRisk({ id: tr.event_id, at: S.clock }, S.clock, tr, `말로 알려 준 ${it.name} ${opn} 반영`); }
  function ask(q) { q = String(q || '').trim().slice(0, 200); S.asked = (S.asked || 0) + 1;
    const tr = { id: uid(), event_id: 'q' + S.asked, type: 'ask', title: '질문: ' + q, at: S.clock, mode: 'demo', stages: [], tool_calls: [], evidence: [], route: [], action: '', reason: '', answer: null };
    stage(tr, '수집', '질문', q); stage(tr, '장부', `재료 ${S.fridge.filter(i => i.left > 0).length}개 읽음`, '냉장고 장부와 지금 일정 기준 끼니 배정');
    const upd = parseUpdate(q); if (upd) return applyUpdate(tr, upd);
    const rule = answerRule(q);
    if (rule.intent === 'none') { stage(tr, '사전 차단', '차단', '장부의 재료나 기한이나 폐기와 관련된 말이 없어 LLM을 부르지 않음'); tr.answer = rule; return finishAsk(tr, 'hold', '장부에 근거가 없어 답하지 않음'); }
    stage(tr, '사전 차단', '통과', '장부로 답할 수 있는 질문'); tr.route.push({ task: '질문 답변', tier: 'low', why: '장부 조회 질문이라 저가 모델', result: '' });
    stage(tr, 'LLM 판단', '답변 작성', judgeName('ask', 'low'));
    const log = verifyAnswer(rule); tr.evidence.push(...log); const bad = log.filter(x => !x.verified).length;
    stage(tr, '근거 확인', `인용 ${log.length - bad} / 어긋남 ${bad}`, '인용한 재료와 근거 문구가 장부에 그대로 있는지 대조');
    tr.answer = { text: rule.text, cites: rule.cites }; return finishAsk(tr, 'answer', rule.text.slice(0, 120)); }
  function finishAsk(tr, action, reason) { tr.action = action; tr.reason = reason; stage(tr, '알림', ACT[action], reason); S.traces.push(tr); return tr; }
  function freezeItem(it, clock) { it.status = 'frozen'; it.frozen_at = clock.slice(0, 10); it.freeze_until = addDays(clock.slice(0, 10), CAT.freeze_days || 30); }
  function applyPlan(st, p) { const by = {}; for (const i of st.fridge) if (i.status === 'fresh') by[i.name] = i;
    for (const f of p.freeze) if (by[f.name]) freezeItem(by[f.name], st.clock);
    st.todo = p.freeze.map(f => ({ name: f.name, note: f.note, done: false }));
    for (const s of p.share) if (by[s.name]) by[s.name].left = Math.max(0, by[s.name].left - s.units);
    for (const m of p.meals) st.meals.push({ ...m, done: false }); }
  const NIGHTS = 6;
  function tripEnd(a, n) { return fromMs(ms(a) + (n === 0 ? 12 * 36e5 : n * 864e5)); }
  function whatif(start, nights) { const a = start.slice(0, 16), cal = e => ({ ...S, calendar: S.calendar.concat([{ id: 'whatif', title: '가정', kind: 'away', status: 'confirmed', start: a, end: e }]) });
    const base = risk(S, S.clock), b = tripEnd(a, nights), r = risk(cal(b), S.clock), curve = [];
    for (let n = 0; n <= NIGHTS; n++) curve.push(risk(cal(tripEnd(a, n)), S.clock).grams);
    return { start: a, end: b, grams: r.grams, co2: r.co2, extra: r.grams - base.grams, waste: r.waste, curve }; }
  function preview() { if (!S.pending) return null; const sim = clone(S); applyPlan(sim, sim.pending); const r = risk(sim, S.clock);
    return { fridge: sim.fridge, risk: { grams: r.grams, co2: r.co2, waste: r.waste, assign: r.assign } }; }
  function view() { const r = risk(S, S.clock);
    return { ...clone(S), mode: 'demo', model: null, events: clone(events()), risk: { grams: r.grams, co2: r.co2, waste: r.waste, assign: r.assign, slots: r.slots }, preview: preview() }; }

  return {
    init(data) { CAT = data.catalog; FAC = CAT.factors; MIXED = CAT.dishes.mixed; MAIN = CAT.dishes.main; SIDE = CAT.dishes.side; WAY = CAT.dishes.way; BASE = data.events; PROF = data.profile; S = empty(); },
    call(path, body = {}) { let m;
      if (path === '/api/state') return view();
      if (path === '/api/reset') { S = empty(); return view(); }
      if (path === '/api/profile') { for (const k of ['breakfast', 'share', 'min_alert_g', 'per_meal', 'auto_eat']) if (body[k] !== undefined && body[k] !== null) S.profile[k] = body[k]; return view(); }
      if (path === '/api/ask') { if (!norm(body.q)) throw new Error('질문을 적어 주세요'); return { trace: ask(body.q), state: view() }; }
      if (path === '/api/lab') { const ex = body.expiry || {}, ids = new Set(S.fridge.map(i => i.id));
        for (const k in ex) if (!ids.has(k) || !/^\d{4}-\d{2}-\d{2}$/.test(ex[k])) throw new Error('재료 id나 날짜 형식이 맞지 않습니다');
        return compare(S, S.clock, ex); }
      if (path === '/api/whatif') { const n = +body.nights; if (!(n >= 0 && n <= NIGHTS)) throw new Error('박수는 0에서 6 사이'); return whatif(body.start, n); }
      if ((m = path.match(/^\/api\/run\/(.+)$/))) return { trace: run(m[1]), state: view() };
      if ((m = path.match(/^\/api\/decide\/(.+)$/))) return { trace: decide(m[1], body.approve, body.parts, body.reason), state: view() };
      if (path === '/api/dates') return datesView(body.names || []);
      if (path === '/api/undo') return { trace: undo(), state: view() };
      if (path === '/api/events') { const n = S.custom.length + 1, ev = { ...clone(body), id: 'u' + n, source: 'user', note: '직접 입력' };
        if (ev.type === 'mail' && !(norm(ev.subject) && norm(ev.body))) throw new Error('제목과 본문을 모두 적어 주세요');
        if (ev.type === 'calendar') { if (!ev.event || !norm(ev.event.title)) throw new Error('일정 이름을 적어 주세요'); if (ev.event.end <= ev.event.start) throw new Error('일정의 끝이 시작보다 뒤여야 해요');
          ev.event.id = ev.event.id || 'cu' + n; ev.event.status = ev.event.status || 'confirmed'; ev.op = ev.op || 'add'; }
        if (ev.type === 'consume') { if (!norm(ev.item)) throw new Error('먹은 재료를 골라 주세요'); ev.text = ev.text || `${ev.item} ${ev.amount === 'all' ? '다' : ev.amount + '끼 분량'} 먹음`; }
        S.custom.push(ev); return { trace: run(ev.id), state: view() }; }
      throw new Error('알 수 없는 요청'); }
  };
})();
