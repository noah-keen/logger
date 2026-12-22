'use strict';
/**
 * Tests for the two pure helpers behind the map view.
 *
 * _mpChrono — homes must be numbered in chronological order and a null
 * end_date must resolve to the *next* home's start date. Getting this wrong
 * draws the yarn lines between the wrong pins and makes the "N entries logged
 * here" count cover the wrong date range.
 *
 * _mpSnapshot / _mpMoves — the timeline scrubber's model of "who is where on
 * date D". Getting these wrong paints the wrong people at the wrong pins, or
 * strings yarn to a home nobody has moved into yet.
 *
 * _mpPickLabels — pins are labelled with the place's name, and at low zoom
 * those chips land on top of each other. The wrong pin winning the overlap
 * hides the home someone actually lives in behind one they left years ago.
 *
 * _mpArc — the connector between two homes is a quadratic bezier bowed
 * perpendicular to the chord. A straight line reads as a flight path; a bow on
 * the wrong side makes consecutive moves cross each other.
 *
 * Both are extracted from templates/index.html so this test cannot drift
 * away from the shipped implementation.
 *
 * Run: node tests/test_map_arc.js
 */

const fs = require('fs');
const path = require('path');

let passed = 0;
let failed = 0;

function assert(label, condition) {
  if (condition) { console.log(`  PASS  ${label}`); passed++; }
  else { console.error(`  FAIL  ${label}`); failed++; }
}

function close(a, b, eps = 1e-9) { return Math.abs(a - b) < eps; }

// ── Extract the helpers from the single-file frontend ────────────────────────

const html = fs.readFileSync(
  path.join(__dirname, '..', 'templates', 'index.html'), 'utf8');

function extract(name) {
  const start = html.indexOf(`  ${name}(`);
  if (start === -1) throw new Error(`${name} not found in templates/index.html`);
  // Methods are indented two spaces and terminated by "\n  },"
  const end = html.indexOf('\n  },', start);
  if (end === -1) throw new Error(`end of ${name} not found`);
  return html.slice(start, end + 4).trim().replace(/,$/, '');
}

const App = eval(`({ ${extract('_mpChrono')}, ${extract('_mpArc')}, ` +
                  `${extract('_mpSnapshot')}, ${extract('_mpMoves')}, ` +
                  `${extract('_mpPickLabels')} })`);

// ── _mpChrono ────────────────────────────────────────────────────────────────

console.log('\n_mpChrono');

const places = [
  { id: 3, kind: 'home', start_date: '2019-06-01', end_date: null,         lat: 3, lng: 3 },
  { id: 1, kind: 'home', start_date: '2012-09-08', end_date: null,         lat: 1, lng: 1 },
  { id: 4, kind: 'trip', start_date: '2015-03-01', end_date: '2015-03-10', lat: 9, lng: 9 },
  { id: 2, kind: 'home', start_date: '2016-08-01', end_date: '2019-05-20', lat: 2, lng: 2 },
];

const homes = App._mpChrono(places);

assert('trips are excluded', homes.length === 3);
assert('sorted by start_date', homes.map(h => h.id).join(',') === '1,2,3');
assert('numbered from 1 in order', homes.map(h => h.n).join(',') === '1,2,3');
assert('null end_date runs until the next home starts',
  homes[0].effective_end === '2016-08-01');
assert('explicit end_date is preserved over the next start',
  homes[1].effective_end === '2019-05-20');
assert('last home with no end_date stays open-ended',
  homes[2].effective_end === null);
assert('input array is not mutated', places[0].id === 3 && places[0].n === undefined);

assert('missing kind defaults to home',
  App._mpChrono([{ id: 7, start_date: '2020-01-01', end_date: null }]).length === 1);
assert('no homes yields an empty list',
  App._mpChrono([{ id: 8, kind: 'trip', start_date: '2020-01-01' }]).length === 0);

// ── _mpSnapshot ──────────────────────────────────────────────────────────────

console.log('\n_mpSnapshot');

const ann = { id: 1, name: 'Ann', color: '#a00' };
const bob = { id: 2, name: 'Bob', color: '#00a' };

// Ann: A → B → back to A.  Bob: C, then moves into A with Ann in 2018.
const cast = [ann, bob];
const homes2 = [
  { id: 1, person_id: 1, kind: 'home', start_date: '2012-09-08', end_date: '2015-01-01', lat: 1, lng: 1, label: 'The first place', address: 'A St, Town' },
  { id: 2, person_id: 1, kind: 'home', start_date: '2015-01-01', end_date: '2018-01-01', lat: 2, lng: 2, address: 'B Ave, City' },
  { id: 3, person_id: 1, kind: 'home', start_date: '2018-01-01', end_date: null,         lat: 1, lng: 1, label: 'The first place', address: 'A St, Town' },
  { id: 4, person_id: 2, kind: 'home', start_date: '2010-01-01', end_date: '2018-01-01', lat: 3, lng: 3, address: 'C Rd, Ville' },
  { id: 5, person_id: 2, kind: 'home', start_date: '2018-01-01', end_date: null,         lat: 1, lng: 1, address: 'A St, Town' },
];

const early = App._mpSnapshot(cast, homes2, '2013-01-01');
assert('only homes reached by the date appear', early.length === 2);
assert('the pin knows who is living there', early[0].here.length === 1 && early[0].here[0].id === 1);
assert('label wins over the address', early[0].label === 'The first place');
assert('a missing label falls back to the first address line', early[1].label === 'C Rd');

const mid = App._mpSnapshot(cast, homes2, '2016-06-01');
assert('a home moved out of keeps its pin', mid.length === 3);
assert('but nobody is shown living there', mid.find(p => p.key === '1,1').here.length === 0);
assert('every stay ever is kept for the popup', mid.find(p => p.key === '1,1').stays.length === 1);

const shared = App._mpSnapshot(cast, homes2, '2019-01-01');
const pinA = shared.find(p => p.key === '1,1');
assert('moving in together shares one pin', pinA.here.length === 2);
assert('shared pin lists both people in people order',
  pinA.here.map(p => p.name).join(',') === 'Ann,Bob');
assert('a return to an old address reuses its pin', pinA.stays.length === 3);
assert('the address left behind has nobody in it',
  shared.find(p => p.key === '3,3').here.length === 0);

assert('hidden people are simply not passed in',
  App._mpSnapshot([bob], homes2, '2019-01-01').length === 2);
assert('the day someone moves in, they are already there',
  App._mpSnapshot(cast, homes2, '2018-01-01').find(p => p.key === '1,1').here.length === 2);
assert('the day someone moves out, they are gone',
  App._mpSnapshot([bob], homes2, '2018-01-01').find(p => p.key === '3,3').here.length === 0);
assert('trips never become pins',
  App._mpSnapshot(cast, [{ id: 9, person_id: 1, kind: 'trip', start_date: '2011-01-01', lat: 8, lng: 8, address: 'Far' }], '2020-01-01').length === 0);
assert('input is not mutated', homes2[0].n === undefined);

// ── _mpMoves ─────────────────────────────────────────────────────────────────

console.log('\n_mpMoves');

assert('no yarn before the first move', App._mpMoves(cast, homes2, '2011-01-01').length === 0);
const m16 = App._mpMoves(cast, homes2, '2016-06-01');
assert('only moves that already happened are strung', m16.length === 1);
assert('the segment runs from the old home to the new',
  m16[0].a.join(',') === '1,1' && m16[0].b.join(',') === '2,2');
assert('segments carry the person colour', m16[0].color === '#a00');
const m19 = App._mpMoves(cast, homes2, '2019-01-01');
assert('every move so far is strung', m19.length === 3);
assert('segment keys are stable per person and leg',
  m19.map(s => s.key).join(' ') === '1:0 1:1 2:0');
assert('a move on the current date counts as done',
  App._mpMoves(cast, homes2, '2018-01-01').length === 3);

// ── _mpPickLabels ────────────────────────────────────────────────────────────

console.log('\n_mpPickLabels');

// A chip is 60 wide, 14 tall. Same top row, 100px apart: no overlap.
const box = (left, top, w = 60, h = 14) =>
  ({ left, top, right: left + w, bottom: top + h });

const apart = App._mpPickLabels([
  { r: box(0, 0), occupied: true },
  { r: box(100, 0), occupied: true },
]);
assert('chips that clear each other are all kept', apart.size === 0);

const stacked = App._mpPickLabels([
  { r: box(0, 0), occupied: false },
  { r: box(20, 4), occupied: true },
]);
assert('an overlap hides exactly one chip', stacked.size === 1);
assert('the lived-in pin keeps its name', stacked.has(0) && !stacked.has(1));

// Three in a pile: the winner keeps its name, both losers go.
const pile = App._mpPickLabels([
  { r: box(0, 0), occupied: false },
  { r: box(5, 2), occupied: false },
  { r: box(10, 4), occupied: false },
]);
assert('a pile keeps only the top chip', pile.size === 2 && !pile.has(0));

// Two losers that overlap the winner but not each other both still go —
// the pass compares against what was kept, not against everything.
const fan = App._mpPickLabels([
  { r: box(30, 0), occupied: true },
  { r: box(0, 2), occupied: false },
  { r: box(60, 2), occupied: false },
]);
assert('both chips overlapping the winner are hidden',
  fan.size === 2 && fan.has(1) && fan.has(2));

// A chip freed up by a hidden neighbour is still allowed to show.
const chain = App._mpPickLabels([
  { r: box(0, 0), occupied: true },
  { r: box(40, 0), occupied: false },
  { r: box(90, 0), occupied: false },
]);
assert('hiding a chip does not cascade to its far neighbour',
  chain.size === 1 && chain.has(1));

assert('touching edges do not count as an overlap',
  App._mpPickLabels([{ r: box(0, 0), occupied: true },
                     { r: box(60, 0), occupied: true }]).size === 0);
assert('nothing to lay out is not an error', App._mpPickLabels([]).size === 0);

// Ties resolve the same way every pass, so the map does not flicker.
const tie = [{ r: box(0, 0), occupied: true }, { r: box(0, 0), occupied: true }];
assert('identical chips resolve deterministically',
  App._mpPickLabels(tie).has(1) && App._mpPickLabels(tie).has(1));

// ── _mpArc ───────────────────────────────────────────────────────────────────

console.log('\n_mpArc');

const a = [40, -74];   // [lat, lng]
const b = [34, -118];
const arc = App._mpArc(a, b);

assert('returns steps + 1 points', arc.length === 25);
assert('starts exactly at a', close(arc[0][0], 40) && close(arc[0][1], -74));
assert('ends exactly at b',
  close(arc[arc.length - 1][0], 34) && close(arc[arc.length - 1][1], -118));
assert('honours a custom step count', App._mpArc(a, b, 0.18, 6).length === 7);

// The midpoint must sit off the straight chord — that is the whole point.
const chordMid = [(40 + 34) / 2, (-74 + -118) / 2];
const arcMid = arc[12];
assert('midpoint is bowed off the chord',
  Math.hypot(arcMid[0] - chordMid[0], arcMid[1] - chordMid[1]) > 1);

// Bow is perpendicular to the chord, so the sign of the offset is stable:
// reversing the endpoints must bow the other way (lines out, lines back).
const back = App._mpArc(b, a);
assert('reversing endpoints bows the opposite way',
  Math.sign(arcMid[0] - chordMid[0]) === -Math.sign(back[12][0] - chordMid[0]));

// bow: 0 degenerates to a straight line — useful as a sanity anchor.
const straight = App._mpArc(a, b, 0);
assert('bow of 0 is a straight line',
  close(straight[12][0], chordMid[0], 1e-9) && close(straight[12][1], chordMid[1], 1e-9));

// Same point twice (two homes at one address) must not produce NaN.
const degenerate = App._mpArc([10, 10], [10, 10]);
assert('identical endpoints produce no NaN',
  degenerate.every(p => Number.isFinite(p[0]) && Number.isFinite(p[1])));

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
