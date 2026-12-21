# Native Fast Motion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** App-wide smooth motion and scrolling with less loading work, using CSS/IntersectionObserver instead of the Motion One library.

**Architecture:** Keep the existing Django template shell. Replace Motion One with CSS keyframes plus one IntersectionObserver for `[data-reveal]`, add cross-document View Transitions for supported browsers, and collapse the two full-screen loading overlays into one delayed top progress bar. Remove duplicate prefetch/touch listeners.

**Tech Stack:** Django templates, vanilla CSS/JS, Service Worker, Django TestCase.

**Spec:** Approved chat design (2026-12-21); no separate spec file.

## Global Constraints

- No new dependencies.
- Respect `prefers-reduced-motion: reduce`.
- No migration changes.
- `manage.py check` must report 0 issues.
- Existing form double-submit guard and `Saving...` button state must remain.
- Only the top progress bar may indicate navigation; no full-screen blur overlay.

## Review Focus

- Fast page loads: progress bar must not flash for navigations under ~120ms.
- Slow page loads: bar still appears and resets on `load`/`pageshow`.
- Keyboard/modifier clicks: no inline handler may prevent default navigation.
- Reduced motion: no entrance/reveal/page transition animation.
- No-JS: all content stays visible.

---

### Task 1: Shell contract tests

**Files:**
- Modify: `core/tests.py`

**Interfaces:**
- Produces: `MotionShellTest` with authenticated dashboard, login, and service worker assertions.

- [ ] **Step 1: Add failing tests**

```python
class MotionShellTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='motion-shell-tester', password='test-password-123'
        )
        self.client.force_login(self.user)

    def test_dashboard_uses_native_motion_and_single_loader(self):
        html = self.client.get(reverse('core:dashboard')).content.decode()
        self.assertIn('@view-transition', html)
        self.assertIn('data-reveal-pending', html)
        self.assertNotIn('vendor-motion.js', html)
        self.assertNotIn('page-loader-overlay', html)
        self.assertNotIn('nav-overlay', html)

    def test_login_page_has_css_entrance_only(self):
        html = self.client.get('/login/').content.decode()
        self.assertNotIn('vendor-motion.js', html)
        self.assertIn('data-anim-pending', html)

    def test_service_worker_does_not_precache_motion_library(self):
        js = self.client.get('/serviceworker.js').content.decode()
        self.assertNotIn('vendor-motion.js', js)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python manage.py test core.tests.MotionShellTest -v 2`
Expected: FAIL on Motion One / overlay assertions.

- [ ] **Step 3: Commit test contract**

```bash
git add core/tests.py
git commit -m "test: pin native motion shell contract"
```

### Task 2: Base shell CSS and script cleanup

**Files:**
- Modify: `templates/base.html`

**Interfaces:**
- Produces: `window.__showPageLoader()` and `window.__navLoading()` as top-bar-only helpers.

- [ ] **Step 1: Add CSS motion**

In the base `<style>` block:

```css
html { scroll-behavior: smooth; scroll-padding-top: 4.5rem; }
@media (prefers-reduced-motion: no-preference) {
    @view-transition { navigation: auto; }
    ::view-transition-old(page-content) { animation: pageOut .16s ease both; }
    ::view-transition-new(page-content) { animation: pageIn .24s cubic-bezier(.22,1,.36,1) both; }
}
main, #page-content { view-transition-name: page-content; }
@keyframes fadeUp { from { opacity: 0; transform: translateY(14px); } to { opacity: 1; transform: none; } }
@keyframes pageOut { to { opacity: 0; transform: translateY(-4px); } }
@keyframes pageIn { from { opacity: 0; transform: translateY(8px); } }
.has-js[data-anim-pending] [data-animate] {
    animation: fadeUp .5s cubic-bezier(.22,1,.36,1) backwards;
    animation-delay: calc(var(--i, 0) * 45ms);
}
.has-js[data-reveal-pending] [data-reveal] {
    opacity: 0; transform: translateY(16px);
    transition: opacity .5s cubic-bezier(.22,1,.36,1), transform .5s cubic-bezier(.22,1,.36,1);
}
.has-js[data-reveal-pending] [data-reveal].is-inview { opacity: 1; transform: none; }
@media (prefers-reduced-motion: reduce) {
    html { scroll-behavior: auto; }
    .has-js[data-anim-pending] [data-animate],
    .has-js[data-reveal-pending] [data-reveal] { animation: none; transition: none; opacity: 1; transform: none; }
}
```

- [ ] **Step 2: Replace Motion entrance/reveal JS**

Delete the `Motion.animate` blocks and the `vendor-motion.js` script tag. Keep `data-anim-pending`/`data-reveal-pending`; set `--i` per `[data-animate]`; reveal via `IntersectionObserver` adding `.is-inview`, with the existing 2600ms safety reveal. Remove pending attributes after ~1800ms.

- [ ] **Step 3: Collapse loading systems**

Delete `#page-loader-overlay` and `#nav-overlay` CSS and both IIFEs. Keep one `#page-loader` top bar created in a single IIFE:

```js
var bar = document.createElement('div');
bar.id = 'page-loader';
document.body.appendChild(bar);
var timer = 0;
function start() {
    clearTimeout(timer);
    timer = setTimeout(function () {
        bar.className = 'active';
        bar.style.width = '35%';
        setTimeout(function () { if (bar.className === 'active') bar.style.width = '70%'; }, 300);
    }, 120);
}
function reset() { clearTimeout(timer); bar.className = ''; bar.style.width = '0'; }
window.__showPageLoader = start;
window.__navLoading = start;
window.addEventListener('load', reset);
window.addEventListener('pageshow', reset);
document.addEventListener('click', function (e) {
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (!a || a.target === '_blank' || a.hasAttribute('download')) return;
    if (a.origin !== location.origin || /([?&])export=/.test(a.getAttribute('href') || '')) return;
    start();
}, true);
document.addEventListener('submit', function (e) {
    if (!e.defaultPrevented) start();
}, true);
```

- [ ] **Step 4: Remove duplicate prefetch and touch listeners**

Delete the eager `<link rel="prefetch">` head entries, the second prefetch IIFE, and the `DOMContentLoaded` touch-feedback loop. Keep one `pointerenter` + `touchstart` + `focusin` prefetch IIFE. Defer `liquid-tabbar.js`.

- [ ] **Step 5: Run shell tests**

Run: `.venv/bin/python manage.py test core.tests.MotionShellTest -v 2`
Expected: dashboard and service worker tests still fail only on service worker; login passes.

### Task 3: Remove inline loader handlers and simplify standalone report

**Files:**
- Modify: 8 templates containing the shared `onclick` pattern.
- Modify: `core/templates/core/customer_report.html`

- [ ] **Step 1: Remove the shared inline handler**

Remove all 24 exact occurrences of:

```html
onclick="event.preventDefault();var pl=document.getElementById('page-loader-overlay');if(pl)pl.classList.add('active');var tb=document.getElementById('page-loader');if(tb){tb.className='active';tb.style.width='35%';}window.location.href=this.href;return false;"
```

- [ ] **Step 2: Simplify `customer_report.html`**

Remove its `#nav-overlay` CSS/JS and duplicate loader IIFE; keep one top-bar script identical to base (delayed show, reset on load/pageshow). Remove its inline handlers in the same pass.

- [ ] **Step 3: Verify no leftovers**

Run: `grep -rn "page-loader-overlay\|nav-overlay" --include="*.html" .`
Expected: no output.

### Task 4: Login page and service worker

**Files:**
- Modify: `authentication/templates/authentication/login.html`
- Modify: `templates/serviceworker.js`
- Delete: `static/js/vendor-motion.js`

- [ ] **Step 1: Replace login Motion with CSS**

Remove the `vendor-motion.js` script tag and `Motion.animate` block. Add the same `fadeUp` keyframes and `data-anim-pending` rule, assigning `--i` per `[data-animate]`.

- [ ] **Step 2: Update service worker**

Remove `/static/js/vendor-motion.js` from `PRECACHE_ASSETS`; bump `CACHE_VERSION` to `bizinsights-v20261221.1`.

- [ ] **Step 3: Delete the library**

```bash
git rm static/js/vendor-motion.js
```

- [ ] **Step 4: Run shell tests**

Run: `.venv/bin/python manage.py test core.tests.MotionShellTest -v 2`
Expected: PASS.

### Task 5: Final verification

- [ ] **Step 1: Run Django checks**

Run: `.venv/bin/python manage.py check`
Expected: `System check identified no issues (0 silenced).`

- [ ] **Step 2: Run full suite**

Run: `.venv/bin/python manage.py test`
Expected: all tests pass (253 + new MotionShellTest = 256).

- [ ] **Step 3: Confirm no migration changes**

Run: `.venv/bin/python manage.py makemigrations --check --dry-run`
Expected: `No changes detected`.

- [ ] **Step 4: Commit**

```bash
git add -A
git commit -m "perf(ui): native CSS motion, view transitions, single top loader"
```
