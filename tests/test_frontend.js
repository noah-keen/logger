'use strict';
/**
 * Tests for the pure logic inside templates/index.html.
 *
 * The page's own script is loaded with a stub for the browser, so these run
 * against the shipped code and cannot drift away from it.
 *
 * Run: node tests/test_frontend.js
 */
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const html = fs.readFileSync(path.join(__dirname, '../templates/index.html'), 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1].replace(/App\.init\(\);\s*$/, '');
const BOOT = { demo: false, version: 'test', settings: { week_start: 1, show_empty: true, weight_unit: 'lb', fields: {} } };
const { App, Day } = new Function('BOOT', 'document', 'window', 'navigator', script + '\nreturn { App, Day };')(BOOT, {}, {}, { platform: 'MacIntel' });

let failed = 0;
function test(name, fn) {
  try { fn(); console.log('PASS  ' + name); } catch (e) { failed++; console.log('FAIL  ' + name + '\n      ' + e.message.split('\n').slice(0, 6).join('\n      ')); }
}
const eq = assert.deepStrictEqual;

test('quick entry reads durations, times and notes', () => {
  const p = (s, name, minutes = null, start_time = null, note = null) => eq(App._parseQuick(s), { name, minutes, start_time, note }, s);
  p('Reading', 'Reading');
  p('  Reading   45m ', 'Reading', 45);
  p('Reading 45 min', 'Reading', 45);
  p('Reading for 1h', 'Reading', 60);
  p('Reading 1.5h', 'Reading', 90);
  p('Pottery 1h30', 'Pottery', 90);
  p('Pottery 1h 30m', 'Pottery', 90);
  p('Pottery 2 hours', 'Pottery', 120);
  p('Yoga at 7am', 'Yoga', null, '07:00');
  p('Yoga 30m at 7:15pm', 'Yoga', 30, '19:15');
  p('Yoga at 12am', 'Yoga', null, '00:00');
  p('Yoga at 12:30 pm', 'Yoga', null, '12:30');
  p('Cello 45m - scales - slowly', 'Cello', 45, null, 'scales - slowly');
  p('Cello — new piece', 'Cello', null, null, 'new piece');
});
test('quick entry leaves names that only look like times alone', () => {
  for (const s of ['Movie 2001', 'Dinner at 8', 'Lunch at Pier 39', 'Route 66', 'Co-op', '5k', 'Formula 1', '45m', 'Ran 5 miles', 'Meeting 9000m']) {
    const r = App._parseQuick(s);
    eq([r.name, r.minutes, r.start_time, r.note], [s, null, null, null], s);
  }
});
test('typed durations', () => {
  const m = App._parseMinutes;
  eq([m(''), m('90'), m('45 min'), m('1:05'), m('1h'), m('1h 30 min'), m('2.5 hours')], [null, 90, 45, 65, 60, 90, 150]);
  eq([m('abc'), m('-5'), m('1:5')], [undefined, undefined, undefined]);
});
test('a formatted duration reads back as itself', () => {
  for (let n = 1; n <= 1440; n++) assert.strictEqual(App._parseMinutes(App.fmtMinutes(n)), n, App.fmtMinutes(n));
});

test('typed dates', () => {
  const T = '2026-12-22';                                    // a Tuesday
  const d = (s, want) => eq(App._parseDate(s, T), want, s);
  d('today', { date: T });
  d('Yesterday', { date: '2026-12-21' });
  d('last tuesday', { date: '2026-12-15' });                 // never today itself
  d('monday', { date: '2026-12-21' });
  d('last wed', { date: '2026-12-16' });
  d('3 days ago', { date: '2026-12-19' });
  d('2 weeks ago', { date: '2026-12-08' });
  d('6 months ago', { date: '2026-06-22' });
  d('1 year ago', { date: '2025-12-22' });
  d('mar 5 2023', { date: '2023-03-05' });
  d('March 5th, 2023', { date: '2023-03-05' });
  d('5 march 2023', { date: '2023-03-05' });
  d('dec 25', { date: '2025-12-25' });                       // the most recent one
  d('dec 1', { date: '2026-12-01' });
  d('3/5/2023', { date: '2023-03-05' });
  d('2023-03-05', { date: '2023-03-05' });
  d('march 2024', { ym: '2024-03' });
  d('march', { ym: '2026-03' });
  d('2024', { year: 2024 });
  d('feb 29 2024', { date: '2024-02-29' });
  d('feb 29 2023', null);
  d('2023-02-30', null);
  d('2024-13', null);
  for (const s of ['mom', 'marathon', 'may be', 'sundae', 'august rush', 'friday night dinner', '12345', '']) d(s, null);
  eq(App._parseDate('1 month ago', '2026-03-31'), { date: '2026-02-28' });
  eq(App._parseDate('1 year ago', '2024-02-29'), { date: '2023-02-28' });
});
test('date steps cross month ends, leap days and clock changes', () => {
  eq(App._dateAdd('2024-02-28', 1), '2024-02-29');
  eq(App._dateAdd('2023-02-28', 1), '2023-03-01');
  eq(App._dateAdd('2026-01-01', -1), '2025-12-31');
  let s = '2023-01-01';
  for (let i = 0; i < 1100; i++) { const n = App._dateAdd(s, 1); assert(n > s, n); assert.strictEqual(App._daysBetween(s, n), 1, n); s = n; }
  eq(s, '2026-01-05');
  eq(App._daysBetween('2020-02-28', '2020-03-01'), 2);
});
test('stretches with nothing recorded', () => {
  eq(App._gapBetween(0, 0, 1), null);                        // neighbouring days
  eq(App._gapBetween(0, 0, 4), { days: 3, folded: false });
  eq(App._gapBetween(0, 0, 5), { days: 4, folded: true });
});

test('text from the journal can never become markup', () => {
  eq(App._esc(`<img src=x onerror='a("b")'>&`), '&lt;img src=x onerror=&#39;a(&quot;b&quot;)&#39;&gt;&amp;');
  eq(App.highlight('<b>Mom</b> & mom', 'mom'), '&lt;b&gt;<mark>Mom</mark>&lt;/b&gt; &amp; <mark>mom</mark>');
  eq(App.highlight('a+b (c)', '(c)'), 'a+b <mark>(c)</mark>');
  eq(App.highlight('plain', ''), 'plain');
});
test('suggestions: exact, then prefix, then word, then inside', () => {
  const acts = [{ name: 'Short run', days: 90 }, { name: 'Running', days: 5 }, { name: 'Run', days: 1 }, { name: 'Brunch', days: 50 }, { name: 'Trail runs', days: 2, archived: 1 }];
  eq(App._matchActs(acts, 'run').map(a => a.name), ['Run', 'Running', 'Short run', 'Brunch']);
  eq(App._matchActs(acts, 'zzz'), []);
});
test('an empty day is empty whichever field it is missing', () => {
  const blank = App._blank('2024-01-01');
  assert(App._entryIsEmpty(blank));
  assert(App._entryIsEmpty({ ...blank, preview: ' \n ', alcohol: '0' }));
  for (const f of [{ preview: 'x' }, { acts: [{}] }, { quiet: 1 }, { weight: 0 }, { dinner: 'x' }, { alcohol: '2' }, { calories: 'Good' }, { workout: 'x' }, { wellness: 'x' }, { sex: 1 }])
    assert(!App._entryIsEmpty({ ...blank, ...f }), JSON.stringify(f));
});
test('the journal box asks about the right day', () => {
  App.today = () => '2026-12-22';
  const p = n => App._logPlaceholder(App._dateAdd('2026-12-22', n));
  eq([p(0), p(-1), p(1), p(-6), p(-7), p(6), p(7), p(-14), p(30)],
    ['What happened today?', 'What happened yesterday?', "What's happening tomorrow?", 'What happened Wednesday?', 'What happened last Tuesday?',
     "What's happening Monday?", "What's happening next Tuesday?", 'What happened?', "What's happening?"]);
});

test('rings: bands add up, bare days stay bare, a lone day is not a peak', () => {
  const day = (date, w, cats) => ({ date, w, cats });
  const one = App._ringsFrom([day('2026-12-22', 0, [[1, 1]])], '2026-12-22', [1, 2]);
  eq(one.length, 1); eq(one[0].end, 356); assert(Math.max(...one[0].m) < .05);
  const days = [];
  for (let d = '2023-11-01'; d <= '2025-02-10'; d = App._dateAdd(d, 1)) if (d.slice(0, 7) !== '2024-06') days.push(day(d, d < '2024-01' ? 60 : 0, [[1, 3], [2, 1]]));
  const m = App._ringsFrom(days, '2025-02-10', [1, 2]);
  eq(m.map(r => [r.y, r.n, r.end]), [[2023, 365, 365], [2024, 366, 366], [2025, 365, 41]]);
  m.forEach(r => r.hi[2].forEach(v => assert(Math.abs(v - 1) < 1e-6)));
  assert(Math.abs(m[1].hi[0][250] - .75) < 1e-6);             // three things in four were category 1
  eq(m[1].day.slice(152, 182).filter(Boolean).length, 0);     // June 2024
  const rad = App._ringRadii(m, 100, 10);
  rad.forEach((a, k) => a.forEach((v, i) => assert(v >= (k ? rad[k - 1][i] : 10) - 1e-9)));
  assert(Math.abs(Math.max(...rad.flat()) - 100) < 1e-9);
  assert(Math.abs((rad[1][365] - rad[0][365]) - (rad[1][0] - rad[0][0])) < 1.5, 'a finished ring closes');
});
test('chart axis tops are round and never below the data', () => {
  for (const v of [0, 1, 3, 7, 9, 11, 26, 61, 99, 101, 7443]) assert(App._niceMax(v) >= v, v);
  eq([1, 7, 45, 101].map(App._niceMax), [1, 8, 50, 200]);
});
test('phases that overlap get their own lanes, others share', () => {
  const l = App._assignPhaseLanes([{ id: 1, start_date: '2020-01-01', end_date: '2021-01-01' }, { id: 2, start_date: '2020-06-01', end_date: null }, { id: 3, start_date: '2021-01-01', end_date: null }]);
  eq([l.get(1), l.get(2), l.get(3)], [0, 1, 0]);
});

(async () => {
  // Saves: one at a time, only what changed, nothing typed in between is lost.
  const sent = []; let gate;
  App.api = (url, method, body) => { sent.push(body); return new Promise(r => { gate = r; }); };
  App._repaintDay = () => {};
  const d = Object.assign(new Day(), { date: '2026-12-22', entry: { weight: 150, gerd: 'x' }, log: [], dirty: {}, _status: '' });
  d.dirty.log = 'first'; const a = d.save(); await null; await null;
  d.dirty.log = 'first and second'; const b = d.save(); gate({}); await a; await null; await null; gate({}); await b;
  test('autosave sends only changed fields, in order, and keeps later typing', () => { eq(sent, [{ log: 'first' }, { log: 'first and second' }]); eq(d.dirty, {}); eq(d.entry.gerd, 'x'); });
  App.api = () => Promise.reject(new Error('down')); d.dirty.log = 'third'; const ok = await d.save(); clearTimeout(d.timer);
  test('a failed save keeps the text and says so', () => { eq(ok, false); eq(d.dirty, { log: 'third' }); assert(d._status.startsWith('Not saved')); });
  process.exit(failed ? 1 : 0);
})();
