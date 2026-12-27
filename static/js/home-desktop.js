/* ============================================================
   HOME — DESKTOP MOTION / FILTER UX (>= 1024px only)
   Progressive enhancement only: real GET form, real routes,
   real skeleton handoff. Mobile behaviour stays native.
   ============================================================ */
(function () {
    'use strict';

    if (!document.body || !document.body.classList.contains('home-desktop')) return;

    var root = document.documentElement;
    var desktopQuery = window.matchMedia('(min-width: 1024px)');
    var motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    var reducedMotion = motionQuery.matches;
    // Base motion script iske baad __sr_instant_nav hata deta hai — pehle capture karo.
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

    var navScroll = $('.lq-nav .nav-scroll');
    var navIndicator = navScroll ? $('.home-nav-indicator', navScroll) : null;
    if (navScroll && !navIndicator) {
        navIndicator = document.createElement('span');
        navIndicator.className = 'home-nav-indicator';
        navIndicator.setAttribute('aria-hidden', 'true');
        navScroll.insertBefore(navIndicator, navScroll.firstChild);
    }

    var scopeTabs = $('.home-scope-tabs');
    var scopeIndicator = scopeTabs ? $('.home-seg-indicator', scopeTabs) : null;
    var allLink = scopeTabs ? $('[data-scope-all]', scopeTabs) : null;
    var rangeToggle = $('#filter-toggle');
    var filterPanel = $('#filter-panel');
    var filterForm = $('#dashboard_filter_form');
    var fromInput = $('#from_date');
    var toInput = $('#to_date');
    var applyBtn = $('#homeApplyBtn');
    var filterStatus = $('#homeFilterStatus');
    var filterStatusText = $('#homeFilterStatusText');
    var frame = $('#homeFrame');

    /* ---------- 1. SLIDING INDICATORS (nav shared pill + scope switch) ---------- */
    var SCOPE_MOTION_GUARD_MS = 340;
    var scopeMotionGuardUntil = 0;
    var scopeLayoutSyncTimer = 0;

    function holdScopeLayoutSync() {
        scopeMotionGuardUntil = Date.now() + SCOPE_MOTION_GUARD_MS;
        if (scopeLayoutSyncTimer) {
            clearTimeout(scopeLayoutSyncTimer);
            scopeLayoutSyncTimer = 0;
        }
    }

    function syncScopeAfterLayoutChange() {
        var remaining = scopeMotionGuardUntil - Date.now();
        if (remaining > 0) {
            if (scopeLayoutSyncTimer) clearTimeout(scopeLayoutSyncTimer);
            scopeLayoutSyncTimer = window.setTimeout(function () {
                scopeLayoutSyncTimer = 0;
                if (Date.now() < scopeMotionGuardUntil) {
                    syncScopeAfterLayoutChange();
                    return;
                }
                syncIndicators(false);
            }, remaining + 20);
            return;
        }
        syncIndicators(false);
    }

    function positionIndicator(container, indicator, active, animate) {
        if (!container || !indicator || !active) return;
        var cr = container.getBoundingClientRect();
        var ar = active.getBoundingClientRect();
        var x = ar.left - cr.left - (container.clientLeft || 0) + (container.scrollLeft || 0);
        var canAnimate = !!animate && container.classList.contains('is-ready') && !reducedMotion;
        if (canAnimate) {
            if (container === scopeTabs) holdScopeLayoutSync();
            indicator.style.transition = '';
        } else {
            indicator.style.transition = 'none';
        }
        indicator.style.width = Math.round(ar.width) + 'px';
        indicator.style.transform = 'translateX(' + Math.round(x) + 'px)';
        if (!canAnimate) {
            void indicator.offsetWidth;
            indicator.style.transition = '';
        }
        container.classList.add('is-ready');
    }

    function syncIndicators(animate) {
        if (!isDesktop()) return;
        var activeNav = navScroll ? $('a.nav-link.active', navScroll) : null;
        positionIndicator(navScroll, navIndicator, activeNav, !!animate);
        var activeScope = scopeTabs ? $('.home-seg-btn.active', scopeTabs) : null;
        positionIndicator(scopeTabs, scopeIndicator, activeScope, !!animate);
    }

    /* ---------- 2. PULSE TO CONFIRM (state-changing action only) ---------- */
    function spawnPulse(el) {
        if (reducedMotion || !isDesktop() || !el || !el.getBoundingClientRect) return;
        var r = el.getBoundingClientRect();
        if (!r.width || !r.height) return;
        var cs = getComputedStyle(el);
        var radius = cs.borderTopLeftRadius || '14px';
        var pulseColor = cs.getPropertyValue('--hd-pulse-color').trim() || '18 53 36';
        var ring = document.createElement('span');
        ring.className = 'home-pulse-ring';
        ring.setAttribute('aria-hidden', 'true');
        ring.style.left = r.left + 'px';
        ring.style.top = r.top + 'px';
        ring.style.width = r.width + 'px';
        ring.style.height = r.height + 'px';
        ring.style.setProperty('--hd-pulse-radius', radius);
        ring.style.setProperty('--hd-pulse-color', pulseColor);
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
        if (e.button !== undefined && e.button !== 0) return;
        var el = e.target && e.target.closest ? e.target.closest('[data-home-pulse]') : null;
        if (el && !el.disabled) spawnPulse(el);
    });
    document.addEventListener('click', function (e) {
        if (e.detail !== 0) return;
        var el = e.target && e.target.closest ? e.target.closest('[data-home-pulse]') : null;
        if (el && !el.disabled) spawnPulse(el);
    });

    /* ---------- 3. DATE FILTER (optimistic Apply + validation) ---------- */
    var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

    function pad2(n) { return n < 10 ? '0' + n : String(n); }

    function parseIsoDate(iso) {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(String(iso || ''))) return null;
        var parts = iso.split('-');
        var year = Number(parts[0]);
        var month = Number(parts[1]);
        var day = Number(parts[2]);
        if (year < 1900 || year > 2100 || month < 1 || month > 12 || day < 1 || day > 31) return null;
        var dt = new Date(year, month - 1, day);
        if (dt.getFullYear() !== year || dt.getMonth() !== month - 1 || dt.getDate() !== day) return null;
        return {
            iso: iso,
            label: pad2(day) + ' ' + MONTHS[month - 1] + ' ' + year,
            time: dt.getTime()
        };
    }

    function setStatus(kind, text) {
        if (!filterStatus || !filterStatusText) return;
        filterStatus.dataset.state = kind;
        filterStatusText.textContent = text;
    }

    function clearFieldError(input) {
        if (!input) return;
        input.removeAttribute('aria-invalid');
        var field = input.closest('.home-field');
        if (field) field.classList.remove('is-invalid');
    }

    function markFieldError(input) {
        if (!input) return;
        input.setAttribute('aria-invalid', 'true');
        var field = input.closest('.home-field');
        if (field) field.classList.add('is-invalid');
    }

    function clearAllFieldErrors() {
        clearFieldError(fromInput);
        clearFieldError(toInput);
    }

    function resetAppliedVisuals() {
        if (applyBtn) {
            applyBtn.classList.remove('is-success');
            applyBtn.removeAttribute('aria-label');
        }
        if (filterPanel) filterPanel.classList.remove('is-confirmed');
    }

    function markApplied() {
        if (!applyBtn || !filterPanel) return;
        applyBtn.classList.add('is-success');
        applyBtn.setAttribute('aria-label', 'Filter applied');
        filterPanel.classList.add('is-confirmed');
        window.setTimeout(function () {
            if (applyBtn && applyBtn.classList.contains('is-success')) spawnPulse(applyBtn);
        }, 110);
    }

    function syncScopePressed() {
        if (!rangeToggle) return;
        var rangeActive = rangeToggle.classList.contains('active');
        rangeToggle.setAttribute('aria-pressed', rangeActive ? 'true' : 'false');
        if (allLink) {
            if (rangeActive || (fromInput && fromInput.value) || (toInput && toInput.value)) {
                allLink.removeAttribute('aria-current');
            } else {
                allLink.setAttribute('aria-current', 'page');
            }
        }
    }

    function rangeReadyText() {
        var f = fromInput ? parseIsoDate(fromInput.value) : null;
        var t = toInput ? parseIsoDate(toInput.value) : null;
        if (f && t) return 'Dates ready · ' + f.label + ' – ' + t.label + '. Press Apply.';
        if (f) return 'From ' + f.label + ' ready — press Apply.';
        if (t) return 'Until ' + t.label + ' ready — press Apply.';
        return 'Choose a start and end date, then press Apply.';
    }

    function refreshPendingStatus() {
        resetAppliedVisuals();
        setStatus('info', rangeReadyText());
    }

    function activateRangeMode(animate) {
        if (allLink) {
            allLink.classList.remove('active');
            allLink.removeAttribute('aria-current');
        }
        if (rangeToggle) {
            rangeToggle.classList.add('active');
            rangeToggle.setAttribute('aria-pressed', 'true');
        }
        if (filterPanel) filterPanel.classList.remove('hidden');
        syncScopePressed();
        syncIndicators(!!animate);
    }

    function activateAllMode(animate) {
        if (allLink) {
            allLink.classList.add('active');
            allLink.setAttribute('aria-current', 'page');
        }
        if (rangeToggle) {
            rangeToggle.classList.remove('active');
            rangeToggle.setAttribute('aria-pressed', 'false');
        }
        if (filterPanel) filterPanel.classList.add('hidden');
        syncScopePressed();
        if (allLink) allLink.setAttribute('aria-current', 'page');
        resetAppliedVisuals();
        setStatus('info', 'All trips · no date filter');
        syncIndicators(!!animate);
    }

    function onDateInput(input) {
        if (!input) return;
        clearFieldError(input);
        if (rangeToggle && !rangeToggle.classList.contains('active')) {
            activateRangeMode(true);
        }
        refreshPendingStatus();
    }

    var submitting = false;

    if (fromInput) {
        fromInput.addEventListener('input', function () { onDateInput(fromInput); });
        fromInput.addEventListener('change', function () { onDateInput(fromInput); });
    }
    if (toInput) {
        toInput.addEventListener('input', function () { onDateInput(toInput); });
        toInput.addEventListener('change', function () { onDateInput(toInput); });
    }

    if (rangeToggle) {
        rangeToggle.addEventListener('click', function () {
            if (!isDesktop()) return; // mobile keeps the existing toggle behaviour
            activateRangeMode(true);
            resetAppliedVisuals();
            if (!fromInput || !toInput || (!fromInput.value && !toInput.value)) {
                setStatus('info', rangeReadyText());
            } else {
                setStatus('success', 'Date range active — adjust dates or press Apply.');
            }
            if (fromInput && !fromInput.value) fromInput.focus({ preventScroll: true });
        });
    }

    if (allLink) {
        allLink.addEventListener('click', function (e) {
            if (!isDesktop()) return;
            if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
            // Real applied filter keeps the anchor navigation so the GET URL
            // reload clears it; without one, slide back in-page (no reload).
            if (scopeTabs && scopeTabs.getAttribute('data-has-filter') === 'true') return;
            e.preventDefault();
            activateAllMode(true);
        });
    }

    if (filterForm) {
        filterForm.addEventListener('submit', function (e) {
            if (!isDesktop()) return; // mobile submits the real GET form natively
            e.preventDefault();
            if (submitting) return;

            clearAllFieldErrors();
            resetAppliedVisuals();

            var fromVal = fromInput ? fromInput.value.trim() : '';
            var toVal = toInput ? toInput.value.trim() : '';
            var nativeBad = (fromInput && fromInput.validity && fromInput.validity.badInput) ||
                (toInput && toInput.validity && toInput.validity.badInput);
            if (nativeBad) {
                setStatus('error', "Date isn't valid. Pick a date from the calendar.");
                return;
            }

            var from = fromVal ? parseIsoDate(fromVal) : null;
            var to = toVal ? parseIsoDate(toVal) : null;

            if (fromVal && !from) {
                markFieldError(fromInput);
                setStatus('error', "From date isn't valid. Pick a date from the calendar.");
                if (fromInput) fromInput.focus();
                return;
            }
            if (toVal && !to) {
                markFieldError(toInput);
                setStatus('error', "To date isn't valid. Pick a date from the calendar.");
                if (toInput) toInput.focus();
                return;
            }
            if (from && to && from.time > to.time) {
                markFieldError(toInput);
                setStatus('error', 'From date must be before or equal to To date.');
                if (toInput) toInput.focus();
                return;
            }

            var appliedText;
            if (from && to) appliedText = 'Dates applied · ' + from.label + ' – ' + to.label;
            else if (from) appliedText = 'From date applied · ' + from.label;
            else if (to) appliedText = 'To date applied · ' + to.label;
            else appliedText = 'All trips applied.';

            activateRangeMode(false);
            markApplied();
            setStatus('success', appliedText);
            submitting = true;

            var params = new URLSearchParams();
            if (fromVal) params.set('from_date', fromVal);
            if (toVal) params.set('to_date', toVal);
            var qs = params.toString();
            var navUrl = window.location.pathname + (qs ? '?' + qs : '');

            window.setTimeout(function () {
                resetRubber(true);
                if (window.__beginNavSkeleton) window.__beginNavSkeleton(navUrl);
                window.location.href = navUrl;
            }, reducedMotion ? 0 : 240);
        });
    }

    /* ---------- 4. INTRO MASK REVEAL (first desktop visit only) ---------- */
    function runIntroReveal() {
        if (!isDesktop() || reducedMotion || instantHandoff) return;
        try {
            if (sessionStorage.getItem('sr-home-intro-v1') === '1') return;
            sessionStorage.setItem('sr-home-intro-v1', '1');
        } catch (e) {}
        if (!document.body.animate) return;
        var masked = $$('[data-home-mask]');
        masked.forEach(function (el, index) {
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

    /* ---------- 5. RUBBER-BAND PAST THE EDGE (desktop pointer wheel) ---------- */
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
        var se = document.scrollingElement || root;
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
            var old = rubber.anim;
            rubber.anim = null;
            try { old.cancel(); } catch (err) {}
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

    /* ---------- 6. INIT / SYNC ---------- */
    function syncInitialStatus() {
        if (!fromInput || !toInput) return;
        var f = parseIsoDate(fromInput.value);
        var t = parseIsoDate(toInput.value);
        if (f || t) {
            if (f && t) setStatus('success', 'Dates applied · ' + f.label + ' – ' + t.label);
            else if (f) setStatus('success', 'From date applied · ' + f.label);
            else setStatus('success', 'To date applied · ' + t.label);
        } else if (rangeToggle && rangeToggle.classList.contains('active')) {
            setStatus('info', 'Choose a start and end date, then press Apply.');
        } else {
            setStatus('info', 'All trips · no date filter');
        }
    }

    function onViewportChange() {
        if (isDesktop()) {
            if (filterPanel) filterPanel.classList.remove('hidden');
            syncScopePressed();
            syncIndicators(false);
        } else {
            resetRubber(true);
            // Match the legacy mobile default when leaving desktop with an
            // untouched filter: collapsed panel + All scope.
            if (window.innerWidth < 768 && filterPanel && fromInput && toInput &&
                !fromInput.value && !toInput.value &&
                !(rangeToggle && rangeToggle.classList.contains('active'))) {
                if (allLink) {
                    allLink.classList.add('active');
                    allLink.setAttribute('aria-current', 'page');
                }
                filterPanel.classList.add('hidden');
            }
        }
    }

    if (desktopQuery.addEventListener) desktopQuery.addEventListener('change', onViewportChange);

    var resizeRaf = 0;
    window.addEventListener('resize', function () {
        cancelAnimationFrame(resizeRaf);
        resizeRaf = requestAnimationFrame(function () {
            if (isDesktop()) syncScopeAfterLayoutChange();
            else resetRubber(true);
        });
    });

    window.addEventListener('load', function () { syncIndicators(false); });
    if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
        document.fonts.ready.then(function () { syncIndicators(false); });
    }
    if (window.ResizeObserver) {
        var layoutObserver = new ResizeObserver(function () { syncScopeAfterLayoutChange(); });
        if (navScroll) layoutObserver.observe(navScroll);
        if (scopeTabs) layoutObserver.observe(scopeTabs);
    }

    window.addEventListener('pageshow', function (e) {
        submitting = false;
        resetRubber(true);
        if (e.persisted) {
            resetAppliedVisuals();
            if (filterPanel) {
                if (isDesktop()) filterPanel.classList.remove('hidden');
                else if (!fromInput.value && !toInput.value) filterPanel.classList.add('hidden');
            }
            if (rangeToggle && fromInput && toInput && !fromInput.value && !toInput.value && allLink) {
                rangeToggle.classList.remove('active');
                allLink.classList.add('active');
            }
            syncScopePressed();
            syncInitialStatus();
        }
        syncIndicators(false);
    });
    window.addEventListener('pagehide', function () { resetRubber(true); });

    syncScopePressed();
    syncInitialStatus();
    syncIndicators(false);
    window.requestAnimationFrame(function () {
        syncIndicators(false);
        runIntroReveal();
    });
})();
