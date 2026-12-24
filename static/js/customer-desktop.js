/* ============================================================
   CUSTOMER REPORT — DESKTOP MOTION / FILTER UX (>= 1024px only)
   Progressive enhancement only: real GET forms, real links,
   real skeleton handoff. Below 1024px (and on every other
   page) this file does nothing — mobile/tablet stays native.
   Loaded from customer_report.html before its motion script
   so __sr_instant_nav is captured first.
   ============================================================ */
(function () {
    'use strict';

    if (!document.body || !document.body.classList.contains('customer-desktop')) return;

    var desktopQuery = window.matchMedia('(min-width: 1024px)');
    var motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    var reducedMotion = motionQuery.matches;
    // Page motion script iske baad __sr_instant_nav hata deta hai — pehle capture karo.
    var instantHandoff = false;
    try {
        var instantAt = Number(sessionStorage.getItem('__sr_instant_nav') || 0);
        instantHandoff = instantAt > 0 && Date.now() - instantAt < 15000;
    } catch (e) {}

    if (motionQuery.addEventListener) {
        motionQuery.addEventListener('change', function (e) { reducedMotion = e.matches; });
    }

    function $(sel, ctx) { return (ctx || document).querySelector(sel); }
    function $$(sel, ctx) { return Array.prototype.slice.call((ctx || document).querySelectorAll(sel)); }
    function isDesktop() { return desktopQuery.matches; }

    var frame = $('#crFrame');
    var savePill = $('#crSavePill');
    var saveText = $('#crSaveText');
    var filterForm = $('#customer-filter-form');
    var fromInput = $('#from_date');
    var toInput = $('#to_date');
    var minInput = $('#min_amount');
    var maxInput = $('#max_amount');
    var applyBtn = $('#crApplyBtn');
    var filterStatus = $('#crFilterStatus');
    var filterStatusText = $('#crFilterStatusText');
    var searchInput = $('#customer-search-input');
    var countBadge = $('#customer-count-badge');
    var searchCount = $('#crSearchCount');
    var table = $('#customer-table');

    /* ---------- 1. "FEEL SAVED" PILL ---------- */
    var pillTimer = null;
    function showPill(message) {
        if (!savePill || !saveText || !isDesktop()) return;
        saveText.textContent = message;
        savePill.classList.add('is-show');
        if (pillTimer) clearTimeout(pillTimer);
        pillTimer = setTimeout(function () { savePill.classList.remove('is-show'); }, 2600);
    }
    function hidePill() {
        if (pillTimer) clearTimeout(pillTimer);
        pillTimer = null;
        if (savePill) savePill.classList.remove('is-show');
    }

    /* ---------- 2. PULSE TO CONFIRM (state-changing actions only) ---------- */
    function spawnPulse(el) {
        if (reducedMotion || !isDesktop() || !el || !el.getBoundingClientRect) return;
        var r = el.getBoundingClientRect();
        if (!r.width || !r.height) return;
        var cs = getComputedStyle(el);
        var radius = cs.borderTopLeftRadius || '999px';
        var pulseColor = cs.getPropertyValue('--cr-pulse-color').trim() || '18 53 36';
        var ring = document.createElement('span');
        ring.className = 'cr-pulse-ring';
        ring.setAttribute('aria-hidden', 'true');
        ring.style.left = r.left + 'px';
        ring.style.top = r.top + 'px';
        ring.style.width = r.width + 'px';
        ring.style.height = r.height + 'px';
        ring.style.setProperty('--cr-pulse-radius', radius);
        ring.style.setProperty('--cr-pulse-color', pulseColor);
        document.body.appendChild(ring);
        if (!ring.animate) { ring.remove(); return; }
        var anim = ring.animate([
            { transform: 'scale(.96)', opacity: .75 },
            { transform: 'scale(1.115)', opacity: 0 }
        ], { duration: 540, easing: 'cubic-bezier(.16, 1, .3, 1)' });
        anim.onfinish = function () { ring.remove(); };
        anim.oncancel = function () { ring.remove(); };
    }

    document.addEventListener('pointerdown', function (e) {
        if (reducedMotion || !isDesktop()) return;
        if (e.button !== undefined && e.button !== 0) return;
        var el = e.target && e.target.closest ? e.target.closest('[data-cr-pulse]') : null;
        if (el && !el.disabled) spawnPulse(el);
    });
    document.addEventListener('click', function (e) {
        if (reducedMotion || !isDesktop() || e.detail !== 0) return;
        var el = e.target && e.target.closest ? e.target.closest('[data-cr-pulse]') : null;
        if (el && !el.disabled) spawnPulse(el);
    });

    /* Icon crossfade "confirm" flash (reset/export buttons) */
    function flashConfirmed(btn) {
        if (!btn || !isDesktop()) return;
        btn.classList.remove('is-confirmed');
        void btn.offsetWidth;
        btn.classList.add('is-confirmed');
        setTimeout(function () { btn.classList.remove('is-confirmed'); }, 1400);
    }

    /* Exports: real links/downloads proceed — pill says only "Export started". */
    $$('.cr-export-btn').forEach(function (btn) {
        btn.addEventListener('click', function () {
            flashConfirmed(btn);
            showPill('Export started');
        });
    });

    /* ---------- 3. FILTER APPLY (optimistic state + real GET navigation) ---------- */
    function parseIsoDate(iso) {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(String(iso || ''))) return null;
        var parts = iso.split('-');
        var year = Number(parts[0]);
        var month = Number(parts[1]);
        var day = Number(parts[2]);
        if (!year || month < 1 || month > 12 || day < 1 || day > 31) return null;
        var d = new Date(Date.UTC(year, month - 1, day));
        if (d.getUTCFullYear() !== year || d.getUTCMonth() !== month - 1 || d.getUTCDate() !== day) return null;
        return d.getTime();
    }

    function setStatus(state, text) {
        if (!filterStatus || !filterStatusText) return;
        filterStatus.dataset.state = state;
        filterStatusText.textContent = text;
    }

    function clearFieldError(input) {
        if (!input) return;
        input.removeAttribute('aria-invalid');
        var field = input.closest('.cr-field');
        if (field) field.classList.remove('is-invalid');
    }

    function markFieldError(input) {
        if (!input) return;
        input.setAttribute('aria-invalid', 'true');
        var field = input.closest('.cr-field');
        if (field) field.classList.add('is-invalid');
    }

    function clearAllFieldErrors() {
        clearFieldError(fromInput);
        clearFieldError(toInput);
        clearFieldError(minInput);
        clearFieldError(maxInput);
    }

    function resetAppliedVisuals() {
        if (applyBtn) {
            applyBtn.classList.remove('is-success');
            applyBtn.removeAttribute('aria-label');
        }
    }

    function syncInitialStatus() {
        if (!filterStatus) return;
        var hasFilter = !!((fromInput && fromInput.value) || (toInput && toInput.value) ||
            (minInput && minInput.value) || (maxInput && maxInput.value));
        if (hasFilter) setStatus('success', 'Filters applied');
        else setStatus('info', 'All customers · no filter');
    }

    [fromInput, toInput, minInput, maxInput].forEach(function (input) {
        if (!input) return;
        input.addEventListener('input', function () {
            if (!isDesktop()) return;
            clearFieldError(input);
            resetAppliedVisuals();
            hidePill();
            setStatus('info', 'Filters changed — press Apply Filter.');
        });
        input.addEventListener('change', function () {
            if (!isDesktop()) return;
            clearFieldError(input);
        });
    });

    var submitting = false;

    if (filterForm) {
        filterForm.addEventListener('submit', function (e) {
            if (!isDesktop()) return; // mobile/tablet submits the real GET form natively
            // Stop the page double-submit guard + skeleton submit handlers:
            // we show the optimistic state, then navigate ourselves below.
            e.preventDefault();
            e.stopPropagation();
            if (submitting) return;

            clearAllFieldErrors();
            resetAppliedVisuals();

            var fromVal = fromInput ? fromInput.value.trim() : '';
            var toVal = toInput ? toInput.value.trim() : '';
            var minVal = minInput ? minInput.value.trim() : '';
            var maxVal = maxInput ? maxInput.value.trim() : '';

            var nativeBad = [fromInput, toInput].some(function (input) {
                return input && input.validity && input.validity.badInput;
            });
            if (nativeBad) {
                setStatus('error', "Date isn't valid. Pick a date from the calendar.");
                return;
            }

            var fromTime = fromVal ? parseIsoDate(fromVal) : null;
            var toTime = toVal ? parseIsoDate(toVal) : null;

            if (fromVal && fromTime === null) {
                markFieldError(fromInput);
                setStatus('error', "From date isn't valid. Pick a date from the calendar.");
                if (fromInput) fromInput.focus();
                return;
            }
            if (toVal && toTime === null) {
                markFieldError(toInput);
                setStatus('error', "To date isn't valid. Pick a date from the calendar.");
                if (toInput) toInput.focus();
                return;
            }
            if (fromTime !== null && toTime !== null && fromTime > toTime) {
                markFieldError(toInput);
                setStatus('error', 'From date must be before or equal to To date.');
                if (toInput) toInput.focus();
                return;
            }

            var minNum = minVal === '' ? null : Number(minVal);
            var maxNum = maxVal === '' ? null : Number(maxVal);
            if ((minVal !== '' && (minNum === null || isNaN(minNum))) ||
                (maxVal !== '' && (maxNum === null || isNaN(maxNum)))) {
                setStatus('error', 'Amount must be a number.');
                return;
            }
            if (minNum !== null && maxNum !== null && minNum > maxNum) {
                markFieldError(maxInput);
                setStatus('error', 'Min amount must be less than or equal to Max amount.');
                if (maxInput) maxInput.focus();
                return;
            }

            /* Optimistic "feel saved" state before the real navigation. */
            if (applyBtn) {
                applyBtn.classList.add('is-success');
                applyBtn.setAttribute('aria-label', 'Filters applied');
            }
            setStatus('success', 'Filters applied');
            showPill('Filters applied');
            submitting = true;

            var params = new URLSearchParams(new FormData(filterForm));
            var qs = params.toString();
            var navUrl = window.location.pathname + (qs ? '?' + qs : '');

            window.setTimeout(function () {
                resetRubber(true);
                if (window.__beginNavSkeleton) window.__beginNavSkeleton(navUrl);
                window.location.href = navUrl;
            }, reducedMotion ? 0 : 240);
        });
    }

    /* ---------- 4. INSTANT SEARCH (loaded rows only; Enter = server search) ----------
       Filters only the rows already rendered on this page. The form is
       never intercepted: pressing Enter submits the real GET search and
       the server re-renders with its own results + count. */
    /* Rows hamesha fresh query karo — sort AJAX ke baad tbody replace hota
       hai, purane element references stale ho jayenge. */
    function currentRows() {
        return table ? $$('.cr-row', table) : [];
    }

    function applyInstantSearch() {
        if (!searchInput || !table) return;
        var rows = currentRows();
        var total = rows.length;
        var q = searchInput.value.trim().toLowerCase();
        var visible = 0;
        rows.forEach(function (row) {
            var haystack = (row.dataset.customerSearch || row.dataset.name || row.textContent || '').toLowerCase();
            var match = !q || haystack.indexOf(q) !== -1;
            row.hidden = !match;
            if (match) visible++;
        });
        /* Badge always reflects what is actually visible on this page. */
        if (countBadge) countBadge.textContent = String(q ? visible : total);
        if (searchCount) {
            searchCount.textContent = q ? ' · ' + visible + ' of ' + total + ' loaded rows' : '';
        }
    }

    function clearInstantSearch() {
        if (searchInput) searchInput.value = '';
        currentRows().forEach(function (row) { row.hidden = false; });
        if (countBadge) countBadge.textContent = String(currentRows().length);
        if (searchCount) searchCount.textContent = '';
    }

    if (searchInput) {
        searchInput.addEventListener('input', function () {
            if (!isDesktop()) return; // below 1024px the form submits to the server
            applyInstantSearch();
        });
    }

    /* ---------- 5. SORT VIA FETCH (no full reload, scroll preserved) ----------
       A→Z / Z→A / Clear links keep their real hrefs: this handler only
       intercepts on desktop, fetches the same URL and swaps rows/badge/
       sort segment/export hrefs in place. Fetch fail = normal navigation.
       Rapid clicks: AbortController + sequence token — only the last
       click's result is ever applied. Back/Forward (popstate) refetches. */
    var sortSeg = $('.cr-sort-seg');
    var sortSeq = 0;
    var sortAbort = null;

    function loadSort(url, push, triggerAnchor) {
        if (!table) return;
        var targetUrl;
        try { targetUrl = new URL(url, window.location.href); } catch (e) { return; }
        var seq = ++sortSeq;
        if (sortAbort) { try { sortAbort.abort(); } catch (e) {} }
        var controller = (typeof AbortController !== 'undefined') ? new AbortController() : null;
        sortAbort = controller;

        var tbody = table.querySelector('tbody');
        var fadeMs = reducedMotion ? 0 : 200;
        var scrollX = window.scrollX;
        var scrollY = window.scrollY;

        clearStaged();
        table.setAttribute('aria-busy', 'true');
        if (sortSeg) sortSeg.setAttribute('aria-busy', 'true');
        if (tbody) {
            tbody.style.transition = 'opacity ' + fadeMs + 'ms ease';
            tbody.style.opacity = '0';
        }

        var wait = fadeMs > 0 ? new Promise(function (res) { setTimeout(res, fadeMs); }) : Promise.resolve();

        wait.then(function () {
            return fetch(targetUrl.href, {
                credentials: 'same-origin',
                signal: controller ? controller.signal : undefined
            });
        }).then(function (res) {
            if (!res.ok) throw new Error('sort fetch ' + res.status);
            return res.text();
        }).then(function (html) {
            if (seq !== sortSeq) return; // superseded by a newer click
            var doc = new DOMParser().parseFromString(html, 'text/html');
            var newTbody = doc.querySelector('#customer-table tbody');
            if (!newTbody) throw new Error('sort response has no table');

            if (tbody) tbody.innerHTML = newTbody.innerHTML;

            var newBadge = doc.getElementById('customer-count-badge');
            if (newBadge && countBadge) countBadge.textContent = newBadge.textContent.trim();

            var newSeg = doc.querySelector('.cr-sort-seg');
            if (newSeg && sortSeg) sortSeg.innerHTML = newSeg.innerHTML;

            var newExports = $$('.cr-export-btn', doc);
            $$('.cr-export-btn').forEach(function (btn, i) {
                var fresh = newExports[i];
                if (!fresh) return;
                ['href', 'download', 'target'].forEach(function (attr) {
                    var v = fresh.getAttribute(attr);
                    if (v === null) btn.removeAttribute(attr);
                    else btn.setAttribute(attr, v);
                });
            });

            var newSearch = doc.getElementById('customer-search-input');
            if (newSearch && searchInput) searchInput.value = newSearch.value;

            /* Instant page-search state re-applies to the fresh rows. */
            applyInstantSearch();

            if (tbody) {
                void tbody.offsetWidth;
                requestAnimationFrame(function () { tbody.style.opacity = '1'; });
            }

            if (push) {
                try { history.pushState({ crSort: true }, '', targetUrl.href); } catch (e) {}
            }

            /* Scroll bilkul same jagah par rakho. */
            window.scrollTo({ left: scrollX, top: scrollY, behavior: 'instant' });

            if (triggerAnchor && sortSeg) {
                var match = $$('a[href]', sortSeg).filter(function (a) {
                    try { return new URL(a.getAttribute('href'), window.location.href).href === targetUrl.href; }
                    catch (e) { return false; }
                })[0];
                if (match) match.focus({ preventScroll: true });
            }

            table.removeAttribute('aria-busy');
            if (sortSeg) sortSeg.removeAttribute('aria-busy');
        }).catch(function (err) {
            if (seq !== sortSeq) return; // aborted/superseded — newer request owns the UI
            if (err && err.name === 'AbortError') return;
            if (tbody) tbody.style.opacity = '1';
            table.removeAttribute('aria-busy');
            if (sortSeg) sortSeg.removeAttribute('aria-busy');
            /* Fetch fail: real link ki tarah normal navigation (fallback). */
            if (window.__beginNavSkeleton) window.__beginNavSkeleton(targetUrl.href);
            window.location.href = targetUrl.href;
        });
    }

    if (sortSeg) {
        /* Capture phase: skeleton click handler (document bubble) se pehle
           intercept karo — preventDefault dekh kar wo khud ruk jata hai. */
        sortSeg.addEventListener('click', function (e) {
            if (!isDesktop()) return;
            var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
            if (!a || !sortSeg.contains(a)) return;
            e.preventDefault();
            e.stopPropagation();
            loadSort(a.href, true, a);
        }, true);
    }

    window.addEventListener('popstate', function () {
        if (!isDesktop()) return;
        loadSort(window.location.href, false, null);
    });

    /* ---------- 6. STAGED FOCUS (table rows) ---------- */
    function clearStaged() {
        if (!table) return;
        table.classList.remove('has-staged-row');
        $$('.cr-row.is-staged', table).forEach(function (r) { r.classList.remove('is-staged'); });
    }
    function stageRow(row) {
        if (!table || !row || !isDesktop()) return;
        clearStaged();
        row.classList.add('is-staged');
        table.classList.add('has-staged-row');
    }
    if (table) {
        table.addEventListener('mouseover', function (e) {
            if (!isDesktop()) return;
            var viewBtn = e.target && e.target.closest ? e.target.closest('.cr-view-btn') : null;
            if (viewBtn) stageRow(viewBtn.closest('.cr-row'));
        });
        table.addEventListener('focusin', function (e) {
            if (!isDesktop()) return;
            var row = e.target && e.target.closest ? e.target.closest('.cr-row') : null;
            if (row) stageRow(row);
        });
        table.addEventListener('focusout', function (e) {
            if (!isDesktop()) return;
            if (e.relatedTarget && table.contains(e.relatedTarget)) return;
            clearStaged();
        });
        table.addEventListener('mouseleave', function () { if (isDesktop()) clearStaged(); });
    }

    /* ---------- 7. INTRO MASK REVEAL (first desktop visit only) ---------- */
    function runIntroReveal() {
        if (!isDesktop() || reducedMotion || instantHandoff) return;
        try {
            if (sessionStorage.getItem('sr-customer-intro-v1') === '1') return;
            sessionStorage.setItem('sr-customer-intro-v1', '1');
        } catch (e) {}
        if (!document.body.animate) return;
        $$('[data-cr-mask]').forEach(function (el, index) {
            var anim = el.animate([
                { clipPath: 'inset(-14% 100% -14% -2%)' },
                { clipPath: 'inset(-14% -3% -14% -2%)' }
            ], {
                duration: 360,
                delay: Math.min(index * 38, 230),
                easing: 'cubic-bezier(.16, 1, .3, 1)',
                fill: 'both'
            });
            anim.onfinish = function () {
                try { anim.cancel(); } catch (e) {}
                el.style.clipPath = 'none';
            };
        });
    }

    /* ---------- 8. RUBBER-BAND PAST THE EDGE (desktop pointer wheel) ---------- */
    var rubber = { acc: 0, pull: 0, dir: 0, idle: 0, anim: null };
    var RUBBER_MAX = 42;

    function resetRubber(immediate) {
        clearTimeout(rubber.idle);
        rubber.acc = 0;
        rubber.pull = 0;
        rubber.dir = 0;
        if (rubber.anim) {
            var old = rubber.anim;
            rubber.anim = null;
            try { old.cancel(); } catch (e) {}
        }
        if (frame) frame.style.transform = '';
    }

    function springBack(immediate) {
        if (!frame) return;
        clearTimeout(rubber.idle);
        var pull = rubber.pull;
        rubber.acc = 0;
        rubber.pull = 0;
        rubber.dir = 0;
        if (rubber.anim) {
            var old = rubber.anim;
            rubber.anim = null;
            try { old.cancel(); } catch (e) {}
        }
        frame.style.transform = '';
        if (immediate || reducedMotion || Math.abs(pull) < 0.4 || !frame.animate) return;
        var overshoot = -pull * 0.14;
        var anim = frame.animate([
            { transform: 'translate3d(0,' + pull.toFixed(2) + 'px,0)', easing: 'cubic-bezier(.22, 1, .36, 1)' },
            { transform: 'translate3d(0,' + overshoot.toFixed(2) + 'px,0)', offset: 0.62, easing: 'cubic-bezier(.45, 0, .55, 1)' },
            { transform: 'translate3d(0,0,0)' }
        ], {
            duration: Math.round(Math.min(680, 360 + Math.abs(pull) * 5)),
            easing: 'linear'
        });
        rubber.anim = anim;
        anim.onfinish = function () {
            if (rubber.anim === anim) { rubber.anim = null; frame.style.transform = ''; }
        };
        anim.oncancel = function () {
            if (rubber.anim === anim) { rubber.anim = null; frame.style.transform = ''; }
        };
    }

    function edgeState() {
        var se = document.scrollingElement || document.documentElement;
        return {
            atTop: se.scrollTop <= 0,
            atBottom: se.scrollTop + window.innerHeight >= se.scrollHeight - 1,
            scrollable: se.scrollHeight > window.innerHeight + 2
        };
    }

    function insideInnerScroller(target) {
        var node = target;
        while (node && node !== document.body && node !== document.documentElement) {
            if (node.nodeType === 1) {
                var style = window.getComputedStyle(node);
                var oy = style.overflowY;
                if ((oy === 'auto' || oy === 'scroll') && node.scrollHeight > node.clientHeight + 2) return true;
            }
            node = node.parentElement;
        }
        return false;
    }

    function onWheel(e) {
        if (!isDesktop() || reducedMotion || !frame || e.ctrlKey) return;
        var dy = e.deltaY;
        if (!dy) return;
        if (e.deltaMode === 1) dy *= 32;
        else if (e.deltaMode === 2) dy *= window.innerHeight;
        if (insideInnerScroller(e.target)) {
            if (rubber.anim || rubber.pull !== 0) springBack(true);
            return;
        }
        var edge = edgeState();
        var dir = 0;
        if (edge.atTop && dy < 0) dir = 1;
        else if (edge.atBottom && edge.scrollable && dy > 0) dir = -1;
        if (!dir) {
            if (rubber.anim || rubber.pull !== 0) springBack(true);
            return;
        }
        e.preventDefault();
        if (rubber.anim) {
            var oldAnim = rubber.anim;
            rubber.anim = null;
            try { oldAnim.cancel(); } catch (err) {}
        }
        if (rubber.dir !== 0 && rubber.dir !== dir) rubber.acc = 0;
        rubber.dir = dir;
        rubber.acc = Math.min(rubber.acc + Math.abs(dy), 520);
        rubber.pull = dir * RUBBER_MAX * (1 - Math.exp(-rubber.acc / 190));
        frame.style.transform = 'translate3d(0,' + rubber.pull.toFixed(2) + 'px,0)';
        clearTimeout(rubber.idle);
        rubber.idle = setTimeout(function () { springBack(false); }, 130);
    }

    if (frame && window.WheelEvent) {
        window.addEventListener('wheel', onWheel, { passive: false });
    }

    /* ---------- 9. INIT / VIEWPORT SYNC ---------- */
    function onViewportChange() {
        if (isDesktop()) {
            syncInitialStatus();
        } else {
            // Leaving desktop: undo every enhancement so mobile is native again.
            resetRubber(true);
            clearInstantSearch();
            if (searchInput) searchInput.value = '';
            resetAppliedVisuals();
            hidePill();
            clearStaged();
        }
    }

    if (desktopQuery.addEventListener) desktopQuery.addEventListener('change', onViewportChange);

    window.addEventListener('pageshow', function (e) {
        submitting = false;
        resetRubber(true);
        hidePill();
        clearStaged();
        if (e.persisted) {
            resetAppliedVisuals();
            clearInstantSearch();
            if (searchInput) searchInput.value = '';
            syncInitialStatus();
        }
    });

    syncInitialStatus();
    runIntroReveal();
})();
