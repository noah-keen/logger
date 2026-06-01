'use strict';
/**
 * Tests for drawer navigation ID scoping.
 *
 * Guards against the bug where document.getElementById('active-editor') could
 * return a timeline feed card's editor instead of the mv-drawer body, because
 * both systems used the same id. The fix scopes all drawer lookups to
 * drawer.querySelector('#active-editor') so they never cross-contaminate.
 *
 * Run: node tests/test_drawer_nav.js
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

// ── Minimal DOM simulation ────────────────────────────────────────────────────

function makeEl(tag, attrs = {}) {
  const children = [];
  const el = {
    _tag: tag,
    id: attrs.id || '',
    className: attrs.className || '',
    children,
    style: {},
    classList: {
      _set: new Set((attrs.className || '').split(' ').filter(Boolean)),
      add(c)    { this._set.add(c); el.className = [...this._set].join(' '); },
      remove(c) { this._set.delete(c); el.className = [...this._set].join(' '); },
      contains(c) { return this._set.has(c); },
    },
    appendChild(child) { children.push(child); child._parent = el; return child; },
    remove() {
      if (el._parent) {
        const idx = el._parent.children.indexOf(el);
        if (idx !== -1) el._parent.children.splice(idx, 1);
      }
    },
    get parentElement() { return el._parent || null; },
    querySelector(sel) { return queryEl(el, sel); },
    querySelectorAll(sel) { return queryAll(el, sel); },
    get offsetHeight() { return 100; },
  };
  return el;
}

// Depth-first search within a subtree (excludes root itself).
function queryEl(root, sel) {
  for (const child of root.children) {
    if (matches(child, sel)) return child;
    const found = queryEl(child, sel);
    if (found) return found;
  }
  return null;
}

function queryAll(root, sel) {
  const results = [];
  for (const child of root.children) {
    if (matches(child, sel)) results.push(child);
    results.push(...queryAll(child, sel));
  }
  return results;
}

// Very small subset of CSS selectors needed for these tests.
function matches(el, sel) {
  // Handle comma-separated selectors: '#a,#b'
  if (sel.includes(',')) return sel.split(',').some(s => matches(el, s.trim()));
  if (sel.startsWith('#')) return el.id === sel.slice(1);
  if (sel.startsWith('.')) return el.className.split(' ').includes(sel.slice(1));
  return el._tag === sel;
}

// Simulates document.getElementById — returns FIRST match in document order.
function getElementById(root, id) {
  return queryEl(root, `#${id}`);
}

// ── Scenario builder ──────────────────────────────────────────────────────────

function buildScenario() {
  // document root
  const doc = makeEl('document');

  // Timeline feed card with an expanded editor (id="active-editor")
  const feedInner = makeEl('div', { id: 'feed-inner' });
  const feedCard  = makeEl('div', { className: 'feed-card expanded' });
  const timelineEditor = makeEl('div', { id: 'active-editor', className: 'fc-editor' });
  feedCard.appendChild(timelineEditor);
  feedInner.appendChild(feedCard);
  doc.appendChild(feedInner);

  // mv-drawer with its body (id="mv-drawer-body")
  const mvDrawer = makeEl('div', { id: 'mv-drawer' });
  const drawerBody = makeEl('div', { id: 'mv-drawer-body' });
  mvDrawer.appendChild(drawerBody);
  doc.appendChild(mvDrawer);

  return { doc, feedInner, feedCard, timelineEditor, mvDrawer, drawerBody };
}

// ── Tests ─────────────────────────────────────────────────────────────────────

console.log('\n── active-editor ID scoping ─────────────────────────────────────');

// 1. Document-wide getElementById returns the TIMELINE editor when both exist.
//    This is the OLD (buggy) lookup pattern.
{
  const { doc, timelineEditor, mvDrawer, drawerBody } = buildScenario();

  // Simulate: _mvOpenDay renamed drawerBody to active-editor
  drawerBody.id = 'active-editor';

  const foundByDoc = getElementById(doc, 'active-editor');
  assert(
    'document.getElementById("active-editor") returns timeline card when both share the id',
    foundByDoc === timelineEditor
  );
}

// 2. Scoped querySelector on mv-drawer returns the DRAWER body, not timeline card.
//    This is the NEW (fixed) lookup pattern used by _mvNavTo.
{
  const { doc, timelineEditor, mvDrawer, drawerBody } = buildScenario();

  drawerBody.id = 'active-editor';

  const foundByDrawer = mvDrawer.querySelector('#active-editor');
  assert(
    'mvDrawer.querySelector("#active-editor") returns drawer body, not timeline editor',
    foundByDrawer === drawerBody
  );
  assert(
    'mvDrawer.querySelector("#active-editor") does NOT return timeline editor',
    foundByDrawer !== timelineEditor
  );
}

// 3. Scoped querySelector on mv-drawer for #mv-drawer-body returns drawer body.
//    Used by _mvOpenDay.
{
  const { mvDrawer, drawerBody } = buildScenario();

  const found = mvDrawer.querySelector('#mv-drawer-body');
  assert(
    'mvDrawer.querySelector("#mv-drawer-body") finds the drawer body',
    found === drawerBody
  );
}

// 4. After _mvOpenDay renames body to active-editor, scoped close finder still works.
//    _mvCloseDrawer uses drawer.querySelector('#mv-drawer-body,#active-editor').
{
  const { mvDrawer, drawerBody } = buildScenario();

  drawerBody.id = 'active-editor'; // simulate post-open rename

  const found = mvDrawer.querySelector('#mv-drawer-body,#active-editor');
  assert(
    '_mvCloseDrawer scoped finder locates renamed drawer body (active-editor)',
    found === drawerBody
  );
}

// 5. Close + reopen cycle: after close resets id, next open finds mv-drawer-body again.
{
  const { mvDrawer, drawerBody } = buildScenario();

  // Simulate open: rename to active-editor
  drawerBody.id = 'active-editor';
  assert(
    'after open: mv-drawer-body is gone (renamed)',
    mvDrawer.querySelector('#mv-drawer-body') === null
  );

  // Simulate close: find and reset
  const toReset = mvDrawer.querySelector('#mv-drawer-body,#active-editor');
  toReset.id = 'mv-drawer-body';
  toReset.className = '';

  // Simulate reopen: should find mv-drawer-body again
  const found = mvDrawer.querySelector('#mv-drawer-body');
  assert(
    'after close: mv-drawer-body is findable again for next open',
    found === drawerBody
  );
}

// 6. _mvNavTo scoped lookup returns null (not timeline card) when drawer has no
//    active-editor — triggering the early-return path rather than operating on
//    the wrong element.
{
  const { doc, timelineEditor, mvDrawer } = buildScenario();

  // drawer body still has id='mv-drawer-body' (drawer not yet opened)
  const oldPanel = mvDrawer.querySelector('#active-editor');
  assert(
    '_mvNavTo scoped lookup returns null when drawer body not yet renamed (triggers safe early-return)',
    oldPanel === null
  );

  // Contrast: the OLD document-wide lookup would have found the timeline card.
  const oldPanelWrong = getElementById(doc, 'active-editor');
  assert(
    'OLD document-wide lookup incorrectly finds timeline card instead of null',
    oldPanelWrong === timelineEditor
  );
}

// ── Summary ───────────────────────────────────────────────────────────────────
console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exit(1);
