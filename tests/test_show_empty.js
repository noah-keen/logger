'use strict';
/**
 * Tests for the "Show empty days" feature.
 * Covers: _entryHasContent, _dateAdd, _getPhaseCoveredYMs, calendar year filtering.
 *
 * Run:  node tests/test_show_empty.js
 */

let passed = 0;
let failed = 0;

function assert(label, condition) {
  if (condition) {
    console.log(`  PASS  ${label}`);
    passed++;
  } else {
    console.error(`  FAIL  ${label}`);
    failed++;
  }
}

function assertEq(label, got, expected) {
  const ok = JSON.stringify(got) === JSON.stringify(expected);
  if (ok) {
    console.log(`  PASS  ${label}`);
    passed++;
  } else {
    console.error(`  FAIL  ${label}`);
    console.error(`        expected: ${JSON.stringify(expected)}`);
    console.error(`        got:      ${JSON.stringify(got)}`);
    failed++;
  }
}

// ── Isolated helpers (mirrors app logic) ─────────────────────────────────────

function entryHasContent(e, phases) {
  if (e.preview || e.wellness || e.breakfast || e.lunch || e.dinner ||
      e.weight || e.calories || e.workout || e.sex) return true;
  return phases.some(p =>
    e.date >= p.start_date && (!p.end_date || e.date <= p.end_date)
  );
}

function dateAdd(dateStr, days) {
  const d = new Date(dateStr + 'T12:00:00');
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
}

function getPhaseCoveredYMs(phases, today) {
  const covered = new Set();
  phases.forEach(p => {
    let ym = p.start_date.slice(0, 7);
    const endYM = ((p.end_date || today) < today
      ? (p.end_date || today)
      : today).slice(0, 7);
    while (ym <= endYM) {
      covered.add(ym);
      const [y, m] = ym.split('-').map(Number);
      ym = m === 12 ? `${y+1}-01` : `${y}-${String(m+1).padStart(2,'0')}`;
    }
  });
  return covered;
}

function filterVisiblePhaseCards(cards, phase) {
  return cards.filter(c => c.offsetParent !== null)
    .filter(c => c.dataset.date >= phase.start_date && (!phase.end_date || c.dataset.date <= phase.end_date));
}

// Calendar year list when not showing empty days: entries + phase years only
function getFilteredYears(calData, phaseCovered) {
  const yearSet = new Set(Object.keys(calData));
  phaseCovered.forEach(ym => yearSet.add(ym.slice(0, 4)));
  return [...yearSet].sort();
}

// Calendar year list when showing empty days: fill gaps from min year to today
function getAllYears(calData, phaseCovered, todayY) {
  const yearSet = new Set(Object.keys(calData));
  phaseCovered.forEach(ym => yearSet.add(ym.slice(0, 4)));
  if (yearSet.size === 0) return [];
  const min = Math.min(...[...yearSet].map(Number));
  const years = [];
  for (let y = min; y <= parseInt(todayY, 10); y++) years.push(String(y));
  return years;
}


// ── _entryHasContent ─────────────────────────────────────────────────────────
console.log('\n── _entryHasContent ─────────────────────────────');

const noPhases = [];
const collegePhase = [{ name: 'College', start_date: '2012-09-08', end_date: '2016-08-01' }];

assert('empty entry (all null) → false',
  !entryHasContent({ date: '2010-04-02' }, noPhases));

assert('entry with log → true',
  entryHasContent({ date: '2010-04-02', preview: 'hi' }, noPhases));

assert('entry with weight only → true',
  entryHasContent({ date: '2010-04-02', weight: 180 }, noPhases));

assert('entry with workout only → true',
  entryHasContent({ date: '2010-04-02', workout: 'ran 5k' }, noPhases));

assert('entry with sex=1 → true',
  entryHasContent({ date: '2010-04-02', sex: 1 }, noPhases));

assert('entry with sex=0 → false',
  !entryHasContent({ date: '2010-04-02', sex: 0 }, noPhases));

assert('empty entry inside College phase → true',
  entryHasContent({ date: '2014-03-15' }, collegePhase));

assert('empty entry before College phase → false',
  !entryHasContent({ date: '2011-12-01' }, collegePhase));

assert('empty entry after College phase → false',
  !entryHasContent({ date: '2017-01-01' }, collegePhase));

assert('empty entry on phase start date → true',
  entryHasContent({ date: '2012-09-08' }, collegePhase));

assert('empty entry on phase end date → true',
  entryHasContent({ date: '2016-08-01' }, collegePhase));

assert('empty entry one day after phase end → false',
  !entryHasContent({ date: '2016-08-02' }, collegePhase));


// ── _dateAdd ─────────────────────────────────────────────────────────────────
console.log('\n── _dateAdd ─────────────────────────────────────');

assertEq('+1 day', dateAdd('2026-05-29', 1), '2026-05-30');
assertEq('+1 day across month',  dateAdd('2026-05-31', 1),  '2026-06-01');
assertEq('+1 day across year',   dateAdd('2025-12-31', 1),  '2026-01-01');
assertEq('-1 day',               dateAdd('2026-05-29', -1), '2026-05-28');
assertEq('-1 day across month',  dateAdd('2026-06-01', -1), '2026-05-31');
assertEq('+59 days (window)',     dateAdd('1993-11-01', 59), '1993-12-30');
assertEq('+0 days',              dateAdd('2026-05-29', 0),  '2026-05-29');
assertEq('+90 days (CHUNK)',      dateAdd('1993-01-01', 90), '1993-04-01');


// ── _getPhaseCoveredYMs ───────────────────────────────────────────────────────
console.log('\n── _getPhaseCoveredYMs ──────────────────────────');

const today = '2026-05-29';

{
  const covered = getPhaseCoveredYMs(collegePhase, today);
  assert('College phase covers 2012-09', covered.has('2012-09'));
  assert('College phase covers 2016-08', covered.has('2016-08'));
  assert('College phase does not cover 2012-08 (before start)', !covered.has('2012-08'));
  assert('College phase does not cover 2016-09 (after end)',    !covered.has('2016-09'));
  assert('College phase covers 2014-06 (mid-phase)', covered.has('2014-06'));
}

{
  // Phase with no end date is capped at today
  const openPhase = [{ name: 'Job', start_date: '2024-01-01', end_date: null }];
  const covered = getPhaseCoveredYMs(openPhase, today);
  assert('Open phase covers 2024-01', covered.has('2024-01'));
  assert('Open phase covers today YM', covered.has('2026-05'));
  assert('Open phase does not cover future month', !covered.has('2026-06'));
}

{
  assertEq('Hidden cards ignored for phase spans',
    filterVisiblePhaseCards(
      [
        { dataset: { date: '2026-01-01' }, offsetParent: {} },
        { dataset: { date: '2026-01-02' }, offsetParent: null },
        { dataset: { date: '2026-01-03' }, offsetParent: {} },
      ],
      { start_date: '2026-01-01', end_date: '2026-01-03' }
    ).map(c => c.dataset.date),
    ['2026-01-01', '2026-01-03']
  );
}

{
  // Phase that ends before today
  const pastPhase = [{ name: 'School', start_date: '2000-09-01', end_date: '2004-06-30' }];
  const covered = getPhaseCoveredYMs(pastPhase, today);
  assert('Past phase covers 2000-09', covered.has('2000-09'));
  assert('Past phase covers 2004-06', covered.has('2004-06'));
  assert('Past phase does not cover 2004-07', !covered.has('2004-07'));
}


// ── Calendar year filtering ───────────────────────────────────────────────────
console.log('\n── Calendar year filtering ──────────────────────');

{
  // Unchecked: only show years with entries or phase coverage
  const calData = { '2012': { '09': 3 }, '2016': { '05': 1 }, '2020': { '01': 2 } };
  const phaseCovered = getPhaseCoveredYMs(collegePhase, today); // 2012–2016
  const years = getFilteredYears(calData, phaseCovered);

  assert('2012 shown (has entries + phase)', years.includes('2012'));
  assert('2013 shown (phase only, no entries)', years.includes('2013'));
  assert('2016 shown (has entries + phase)', years.includes('2016'));
  assert('2020 shown (has entries, no phase)', years.includes('2020'));
  assert('2011 hidden (no entries, no phase)', !years.includes('2011'));
  assert('2017 hidden (no entries, phase ended 2016)', !years.includes('2017'));
}

{
  // Checked: fill year gaps between earliest and today
  const calData = { '2010': { '03': 1 }, '2015': { '07': 2 } };
  const phaseCovered = new Set(); // no phases
  const years = getAllYears(calData, phaseCovered, '2026');

  assert('2010 present', years.includes('2010'));
  assert('2011 filled in (gap)', years.includes('2011'));
  assert('2014 filled in (gap)', years.includes('2014'));
  assert('2015 present', years.includes('2015'));
  assert('2026 present (today year)', years.includes('2026'));
  assert('2009 not present (before earliest)', !years.includes('2009'));
  assert('2027 not present (after today year)', !years.includes('2027'));
}

{
  // Checked: phase years also seed the min
  const calData = {};  // no entries at all
  const phaseCovered = getPhaseCoveredYMs(collegePhase, today); // starts 2012
  const years = getAllYears(calData, phaseCovered, '2026');

  assert('Phase year 2012 is the minimum when no entries', years[0] === '2012');
  assert('2013 included from gap fill', years.includes('2013'));
  assert('2026 is the last year', years[years.length - 1] === '2026');
}


// ── Calendar month clickability ───────────────────────────────────────────────
// Mirrors the `clickable` predicate in _renderMonths.
// A month is clickable when it has entries, is phase-covered, OR show-empty is on.
// The !future guard was intentionally removed: in show-empty mode the user can
// navigate to any date, including future ones.
console.log('\n── Calendar month clickability ──────────────────');

function isMonthClickable(hasEntry, hasPhase, showEmptyDays) {
  return hasEntry || hasPhase || showEmptyDays;
}

// show-empty OFF — future months only clickable if they have data
assert('future, no entry, no phase, show-empty OFF → not clickable',
  !isMonthClickable(false, false, false));
assert('future, has entry, show-empty OFF → clickable',
  isMonthClickable(true, false, false));
assert('future, phase-covered, show-empty OFF → clickable',
  isMonthClickable(false, true, false));

// show-empty ON — all months navigable (window mode covers any date)
assert('future, no entry, no phase, show-empty ON → clickable',
  isMonthClickable(false, false, true));
assert('past, no entry, no phase, show-empty ON → clickable',
  isMonthClickable(false, false, true));
assert('past, no entry, no phase, show-empty OFF → not clickable',
  !isMonthClickable(false, false, false));


// ── Summary ───────────────────────────────────────────────────────────────────
console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exit(1);
