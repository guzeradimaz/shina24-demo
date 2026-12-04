/* Tyre service engine for the site and the bot emulator.
   JS port of bot/shina_bot/pricing.py + schedule.py (same rules; tests compare outputs).
   Time = minutes from today 00:00 (tomorrow 00:30 = 1470), so bookings across midnight just work.
   Data: ../data/prices.json (price matrix vehicle x radius x job, options, posts, slot step). */
(function (root) {
  'use strict';
  const hm = s => { const [h, m] = s.split(':').map(Number); return h * 60 + m; };
  const fmt = m => { m = ((m % 1440) + 1440) % 1440; return String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0'); };
  const job = (cfg, id) => cfg.jobs.find(j => j.id === id);
  const veh = (cfg, id) => cfg.vehicles.find(v => v.id === id);
  const opt = (cfg, id) => cfg.options.find(o => o.id === id);
  const money = v => v == null ? 'уточняется' : v + ' BYN';
  const ACTIVE = b => b.status === 'booked' || b.status === 'in_work';

  /* ---------- pricing ---------- */
  function basePrice(cfg, jid, vid, r) {
    const j = job(cfg, jid);
    if (!j.price) return null;
    const p = j.price[vid][String(r)];
    return p == null ? null : p;
  }
  const radiiFor = (cfg, vid) => cfg.radii.filter(r => cfg.jobs.some(j => j.price && j.price[vid][String(r)] != null));
  const optionsFor = (cfg, jid) => cfg.options.filter(o => o.add[jid]);
  const duration = (cfg, jid, vid) => job(cfg, jid).duration[vid];
  function quote(cfg, vid, r, jid, options) {
    if (!veh(cfg, vid) || !job(cfg, jid) || !cfg.radii.includes(r)) throw new Error('bad quote params');
    const j = job(cfg, jid), base = basePrice(cfg, jid, vid, r);
    const lines = [{ name: j.name + ' (' + j.unit + ')', price: base }];
    const allowed = optionsFor(cfg, jid).map(o => o.id);
    const used = (options || []).filter(o => allowed.includes(o));
    used.forEach(o => lines.push({ name: opt(cfg, o).name, price: opt(cfg, o).add[jid] }));
    const total = base == null ? null : lines.reduce((s, l) => s + l.price, 0);
    return { vehicle: vid, radius: r, job: jid, options: used, lines, total, included: j.included.slice(), excluded: j.excluded.slice(), duration: duration(cfg, jid, vid) };
  }
  const label = (cfg, vid, r, jid) => veh(cfg, vid).name + ' R' + r + ' · ' + job(cfg, jid).short;
  function extraPrice(cfg, xid, vid, r) {
    const x = cfg.extras.find(e => e.id === xid);
    return x.job ? [x.name, basePrice(cfg, x.job, vid, r)] : [x.name, x.price];
  }

  /* ---------- slots: posts work 24/7 ---------- */
  const postIds = cfg => cfg.posts.map(p => p.id);
  function postIsFree(bs, pid, start, dur, ignore) {
    return !bs.some(b => b.id !== ignore && b.post === pid && ACTIVE(b) && start < b.start + b.dur && b.start < start + dur);
  }
  const pickPost = (cfg, bs, start, dur, ignore) => postIds(cfg).find(p => postIsFree(bs, p, start, dur, ignore)) || null;
  /* free starts for day `day` (0 = today), optionally inside a period {from,to}; nowMin = minutes now (today) */
  function freeSlots(cfg, bs, dur, day, nowMin, period) {
    const d0 = day * 1440;
    let t = d0, last = d0 + 1440;
    if (period) { t = d0 + hm(period.from); last = d0 + (period.to === '24:00' ? 1440 : hm(period.to)); }
    const earliest = nowMin == null ? -Infinity : nowMin + cfg.min_lead_min;
    const out = [];
    for (; t < last; t += cfg.slot_step_min) {
      if (t < earliest) continue;
      const p = pickPost(cfg, bs, t, dur);
      if (p) out.push({ t, post: p });
    }
    return out;
  }
  function dayLoad(cfg, bs, day) {
    const a = day * 1440, z = a + 1440, out = {};
    postIds(cfg).forEach(pid => {
      const busy = bs.filter(b => b.post === pid && ACTIVE(b)).reduce((s, b) => s + Math.max(0, Math.min(b.start + b.dur, z) - Math.max(b.start, a)), 0);
      out[pid] = Math.round(100 * busy / 1440);
    });
    return out;
  }
  /* client is late: shift him, then push or move the following bookings on his post */
  function applyLate(cfg, bs, id, minutes) {
    const b = bs.find(x => x.id === id), since = b.start;
    const changes = [{ id, from: b.start, to: b.start + minutes, fromPost: b.post, toPost: b.post }];
    b.start += minutes;
    let prevEnd = b.start + b.dur;
    const followers = bs.filter(x => x.id !== id && x.post === b.post && x.status === 'booked' && x.start >= since).sort((a, c) => a.start - c.start);
    for (const f of followers) {
      if (f.start >= prevEnd) break;
      const alt = postIds(cfg).find(pid => pid !== f.post && postIsFree(bs, pid, f.start, f.dur, f.id));
      if (alt) { changes.push({ id: f.id, from: f.start, to: f.start, fromPost: f.post, toPost: alt }); f.post = alt; continue; }
      changes.push({ id: f.id, from: f.start, to: prevEnd, fromPost: f.post, toPost: f.post });
      f.start = prevEnd; prevEnd = f.start + f.dur;
    }
    return changes;
  }
  /* post is free from `freeFrom`: offer the next client (within 12 h) to come earlier */
  function earlyOffer(cfg, bs, pid, freeFrom, nowMin) {
    const step = cfg.slot_step_min;
    freeFrom = Math.ceil(Math.max(freeFrom, nowMin == null ? -Infinity : nowMin) / step) * step;
    const next = bs.filter(b => b.post === pid && b.status === 'booked' && b.start >= freeFrom && b.start < freeFrom + 720).sort((a, c) => a.start - c.start)[0];
    if (!next) return null;
    const ends = bs.filter(b => b.post === pid && ACTIVE(b) && b.start + b.dur > freeFrom && b.start + b.dur <= next.start).map(b => b.start + b.dur);
    const gap = Math.max(freeFrom, ...ends);
    if (next.start - gap < cfg.early_notice_min) return null;
    if (!postIsFree(bs, pid, gap, next.dur, next.id)) return null;
    return { id: next.id, from: next.start, to: gap, post: pid };
  }
  const walkinWait = (cfg, n) => n <= 0 ? 0 : Math.ceil(n * cfg.walkin.min_per_car / 5) * 5;
  function plural(n, one, few, many) {
    const a = n % 10, b = n % 100;
    if (a === 1 && b !== 11) return one;
    if (a >= 2 && a <= 4 && !(b >= 12 && b <= 14)) return few;
    return many;
  }
  const walkinText = (cfg, n) => n <= 0 ? 'Сейчас свободно - можно подъезжать' : 'Сейчас перед вами ' + n + ' ' + plural(n, 'машина', 'машины', 'машин') + ', ~' + walkinWait(cfg, n) + ' мин';

  /* demo bookings - same list as bot/shina_bot/seed.py */
  const DEMO = [
    [0, 'p1', 'car', 15, 'balance', '18:00', 'Ольга'],
    [0, 'p1', 'car', 16, 'season', '21:30', 'Игорь'],
    [0, 'p2', 'car', 17, 'puncture', '20:00', 'Сергей'],
    [0, 'p2', 'suv', 19, 'season', '21:00', 'Павел'],
    [0, 'p2', 'van', 16, 'season', '23:30', 'Виктор'],
    [1, 'p1', 'crossover', 17, 'puncture', '00:30', 'Денис'],
    [1, 'p1', 'car', 15, 'season', '09:00', 'Наталья']
  ];
  function demoBookings(cfg) {
    return DEMO.map((d, i) => {
      const q = quote(cfg, d[2], d[3], d[4], []);
      return { id: i + 1, post: d[1], vehicle: d[2], radius: d[3], job: d[4], start: d[0] * 1440 + hm(d[5]), dur: q.duration, price: q.total, status: 'booked', name: d[6] };
    });
  }
  root.ShinaEngine = { hm, fmt, money, job, veh, basePrice, radiiFor, optionsFor, duration, quote, label, extraPrice, postIsFree, pickPost, freeSlots, dayLoad, applyLate, earlyOffer, walkinWait, walkinText, plural, demoBookings };
  if (typeof module !== 'undefined') module.exports = root.ShinaEngine;
})(typeof window !== 'undefined' ? window : globalThis);
