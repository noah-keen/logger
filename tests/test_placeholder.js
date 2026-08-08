'use strict';

// Isolated copy of the two helpers under test
function today(fakeToday) { return fakeToday; }

function logPlaceholder(dateStr, fakeToday) {
  const DAYS = ['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];
  const diff = Math.round((new Date(dateStr + 'T12:00:00') - new Date(fakeToday + 'T12:00:00')) / 86400000);
  const dow = DAYS[new Date(dateStr + 'T12:00:00').getDay()];
  if (diff === 0)              return 'What happened today?';
  if (diff === -1)             return 'What happened yesterday?';
  if (diff === 1)              return "What's happening tomorrow?";
  if (diff >= -6 && diff < 0)  return `What happened ${dow}?`;
  if (diff <= 6  && diff > 0)  return `What's happening ${dow}?`;
  if (diff >= -13 && diff < 0) return `What happened last ${dow}?`;
  if (diff <= 13 && diff > 0)  return `What's happening next ${dow}?`;
  return diff < 0 ? 'What happened?' : "What's happening?";
}

// Today = Thursday 2026-05-28
const TODAY = '2026-05-28';

const cases = [
  // Exact anchors
  { date: '2026-05-28', expected: 'What happened today?' },
  { date: '2026-05-27', expected: 'What happened yesterday?' },
  { date: '2026-05-29', expected: "What's happening tomorrow?" },

  // 2-6 days past (diff -2..-6) — no "last"
  { date: '2026-05-26', expected: 'What happened Tuesday?' },   // -2
  { date: '2026-05-22', expected: 'What happened Friday?' },    // -6

  // 2-6 days future (diff 2..6) — no "next"
  { date: '2026-05-30', expected: "What's happening Saturday?" }, // +2
  { date: '2026-06-03', expected: "What's happening Wednesday?" }, // +6

  // 7-13 days past — "last"
  { date: '2026-05-21', expected: 'What happened last Thursday?' }, // -7
  { date: '2026-05-20', expected: 'What happened last Wednesday?' }, // -8 — example from spec
  { date: '2026-05-15', expected: 'What happened last Friday?' },   // -13

  // 7-13 days future — "next"
  { date: '2026-06-04', expected: "What's happening next Thursday?" }, // +7
  { date: '2026-06-10', expected: "What's happening next Wednesday?" }, // +13

  // 14+ days — generic
  { date: '2026-05-14', expected: 'What happened?' },   // -14
  { date: '2026-06-11', expected: "What's happening?" }, // +14
];

let passed = 0;
let failed = 0;

cases.forEach(({ date, expected }) => {
  const got = logPlaceholder(date, TODAY);
  if (got === expected) {
    console.log(`  PASS  ${date}  →  ${got}`);
    passed++;
  } else {
    console.error(`  FAIL  ${date}`);
    console.error(`        expected: ${expected}`);
    console.error(`        got:      ${got}`);
    failed++;
  }
});

console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exit(1);
