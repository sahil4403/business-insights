# Daily Activity Page Redesign — Spec

## Goal
Port the provided Daily Activity design structure into the Django app while keeping the app shell (base.html nav), real data, filters, and export links.

## Why
The current Daily Activity page (`labour/templates/labour/daily_activity.html`) has a different layout: a hero card, a filter card, a collapsible stats block, a trips-by-load-type block, and a day-wise rollup with inline expandable details. The provided design restructures the page: a banner, a 2-column grid (left: filter card, period summary, trips by load type; right: day-wise rollup card), and a day-detail slide-over drawer opened by clicking a day row.

## Decisions
- Keep `{% extends 'base.html' %}`; do NOT port the design's own nav (app nav stays).
- Modify only `labour/templates/labour/daily_activity.html` (template markup + scoped CSS in its `head` block + JS in its `scripts` block). No Python/view changes.
- Banner: keep the existing Export dropdown (Excel/CSV links preserved). Heading "Daily Activity", subtitle "Saari daily transactions — trips, extras, advances, driver pmt, settlement."
- Left column (4/12; single column below lg) with three cards:
  1. Date Range Filter card — existing form (from_date, to_date, GO, month preset select, "This Month" link) unchanged.
  2. Period Summary card — 5 stat items:
     - Trips Total: count = `data.trip_count_total`, amount = `data.trip_total`.
     - Rozi/Bhatta: amount = `data.extra_total`.
     - Advance: amount = `data.advance_total`.
     - Net Balance: amount = TBD (see Open calls).
     - Period payments: amount = `data.driver_total`.
- Right column (8/12) with Day-wise Rollup card:
  - Card header: "Day-wise Rollup", total day count, hint "Tap any date row to view daily trip & settlement breakdown".
  - Table columns: Date | Trips | Rozi/Bhatta | Advance | chevron (›). One row per `data.day_list` entry: date (`d M Y`), trips (`row.trips|inr:0`), extra (`row.extra|inr:0`), advance (`row.advance|inr:0`).
  - Clicking a day row opens a slide-over drawer (`data-day-drawer` markup + JS) showing only that day's breakdown: reuse the existing per-day detail markup (day_holidays, loadings, trip_materials, hyva_materials, tractor_lines, tractor_records, rozi_tables, day_settlements) for that day.
- Period-level driver payments are NOT in the drawer; they are shown in the Period Summary card under the label "Period payments".
- Remove the inline expandable day details (`days_toggle`, `.day-detail` rows) — replaced by the drawer.
- Keep the empty state ("Is period me koi entry nahi hai") and all money formatting (`{% inr_icon %}{{ x|inr:0 }}`).
- Styling: scoped CSS in the template's `head` block (new classes prefixed `da-`), reusing existing utility classes (app-surface, card, btn, input) where possible.
- Mobile: grid is 1 column below lg. Drawer is full width below lg.
- Drawer dismiss: close button, backdrop click, and Escape key.

## Non-goals
- No backend/view/model changes.
- No nav changes (base.html nav stays).
- No Tailwind.

## Resolved decisions (from design sample check)
1. Net Balance formula: `net = trip_total + extra_total - advance_total - driver_total`.
   The design sample confirms this: 2,38,450 + 42,800 − 68,496 − 85,600 (Period payments) = 1,27,154 = Net Balance.
   Settle cash / settle deduct are NOT netted (they are not part of this summary).
2. Without Python changes, the Net Balance arithmetic is computed client-side: a small inline script in the template's `scripts` block reads the four rendered stat values (Trips Total amount, Rozi/Bhatta, Advance, Period payments) and writes the result into the Net Balance stat using `window.inrFormat` (already loaded by base.html).
