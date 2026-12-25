# Daily Activity Page Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restructure the Daily Activity page (`labour/templates/labour/daily_activity.html`) to match the provided design: banner, 2-column grid (left: filter card, period summary, trips by load type; right: day-wise rollup card), and a day-detail slide-over drawer opened by clicking a day row.

**Architecture:** Template-only change. Keep `{% extends 'base.html' %}` and all Django data bindings. Replace the content block markup, move the per-day detail markup into the drawer, and remove the inline day-detail expansion. Scoped CSS goes into the template's `head` block.

**Tech Stack:** Django templates, JavaScript (client-side), Python (tests only).

**Spec:** `docs/superpowers/specs/2026-12-25-daily-activity-design.md`

## Global Constraints
- Modify only `labour/templates/labour/daily_activity.html` (and this plan/doc).
- No Python/view/model changes.
- Keep all existing filters (from_date, to_date, GO, month preset, This Month), export Excel/CSV links, money formatting (`{% inr_icon %}{{ x|inr:0 }}`), and the empty state.
- Keep the app shell nav (base.html) untouched.
- No Tailwind.
- Net Balance formula is TBD (see spec Open calls).

## Review Focus
- Filters still submit (from_date/to_date/GO/month preset) → Task 1 step verifies form fields remain.
- Export links (export=excel/csv) still present → Task 1 step verifies.
- Money formatting unchanged in new cards/table → Task 2/3 steps verify `inr` filter usage.
- Day rows clickable → Task 3 step verifies JS wiring (drawer opens on row click, close button works).
- Empty state still renders when no data → Task 2 step verifies.
- Drawer dismiss via close button, backdrop click, and Escape → Task 3 step verifies.
- Mobile: 1 column grid, drawer full width → Task 2 step 3 CSS media query + Task 3 drawer CSS.

---

### Task 1: Banner + filter card + period summary card

**Files:**
- Modify: `labour/templates/labour/daily_activity.html`

**Interfaces:**
- Consumes: `data.trip_count_total`, `data.trip_total`, `data.extra_total`, `data.advance_total`, `data.driver_total` (Decimal), existing filter form.

- [ ] **Step 1: Replace the hero block with a banner** — keep the Export dropdown; heading "Daily Activity"; subtitle "Saari daily transactions — trips, extras, advances, driver pmt, settlement."
- [ ] **Step 2: Keep the filter form as-is** (from_date, to_date, GO, month preset select, "This Month" link).
- [ ] **Step 3: Replace the collapsible stats block with a Period Summary card** containing 5 stat items:
  - Trips Total: count = `data.trip_count_total`, amount = `data.trip_total|inr:0`.
  - Rozi/Bhatta: amount = `data.extra_total|inr:0`.
  - Advance: amount = `data.advance_total|inr:0`.
  - Net Balance: amount = TBD (see spec Open calls).
  - Period payments: amount = `data.driver_total|inr:0`.
- [ ] **Step 3b: Compute Net Balance without Python changes** — add a small inline script in the template's `scripts` block that reads the four rendered stat values (Trips Total amount, Rozi/Bhatta, Advance, Period payments), computes `net = tripsTotal + rozi - advance - periodPayments`, and writes the result into the Net Balance stat using `window.inrFormat` (already loaded by base.html).
- [ ] **Step 4: Run** `DB_ENGINE=sqlite DJANGO_DEBUG=true .venv/bin/python manage.py check` → clean.
- [ ] **Step 5: Commit** `design: restructure daily activity banner, filter card and period summary card`

### Task 2: Trips by load type card + day-wise rollup table + empty state + grid CSS

**Files:**
- Modify: `labour/templates/labour/daily_activity.html`

**Interfaces:**
- Consumes: `data.trip_by_type` (label → {count, amount}), `data.day_list` (date, trips, extra, advance).

- [ ] **Step 1: In the left column, render Trips by Load Type from `data.trip_by_type`** (label, count, amount with `|inr:0`).
- [ ] **Step 2: In the right column, render the Day-wise Rollup table** from `data.day_list`: columns Date | Trips | Rozi/Bhatta | Advance | chevron; rows: `row.date|date:'d M Y'`, `row.trips|inr:0`, `row.extra|inr:0`, `row.advance|inr:0`.
- [ ] **Step 3: Add scoped CSS for the 2-column grid (`da-grid`, `da-left`, `da-right`)** with a mobile single-column fallback (below lg, `da-grid` becomes 1 column).
- [ ] **Step 4: Keep the empty state** ("Is period me koi entry nahi hai") when there is no data.
- [ ] **Step 5: Run** `DB_ENGINE=sqlite DJANGO_DEBUG=true .venv/bin/python manage.py test labour` → pass.
- [ ] **Step 6: Commit** `design: daily activity 2-column grid with rollup table`

### Task 3: Day detail slide-over drawer (remove inline details)

**Files:**
- Modify: `labour/templates/labour/daily_activity.html`

**Interfaces:**
- Consumes: per-day detail data on each `data.day_list` row (`day_holidays`, `loadings`, `trip_materials`, `hyva_materials`, `tractor_lines`, `tractor_records`, `rozi_tables`, `day_settlements`).

- [ ] **Step 1: Remove the inline `.day-detail` blocks and `days_toggle` JS.**
- [ ] **Step 2: Move the existing per-day detail markup (the `{% if row.day_holidays %}…{% endif %}` blocks currently inside each row's `.day-detail` cell) into a `<template class="da-day-detail">` per day row, keyed by `row.date`; the drawer clones the template matching the clicked date.**
- [ ] **Step 3: Add a drawer markup (`data-day-drawer`) with close button; when opened, fill date, day totals (row.trips/row.extra/row.advance), and the cloned day detail. Period-level driver payments are NOT in the drawer.**
- [ ] **Step 4: Wire row click (and Enter/Space for a11y) to open the drawer with that day's data; backdrop, close button, and Escape dismiss it.**
- [ ] **Step 5: Add scoped CSS for the drawer** — full width below lg; dark mode support via `html[data-theme="dark"]` overrides (follow the pattern in `static/css/customer-statement.css`).
- [ ] **Step 6: Run** `DB_ENGINE=sqlite DJANGO_DEBUG=true .venv/bin/python manage.py test` → all pass (299+ tests).
- [ ] **Step 7: Commit** `design: day detail in slide-over drawer, remove inline expansion`

### Task 4: Final verification

- [ ] Run full test suite + `manage.py check`; report results.
