/* ============================================================
   MOBILE HOME (<768px) — progressive enhancement only.
   Real GET form, real routes, real server-rendered metrics.
   Genie panel, date-range panel, expiry banner dismiss.
   ============================================================ */
(function () {
    'use strict';

    var root = document.getElementById('homeMobile');
    if (!root) return;

    var mobileQuery = window.matchMedia('(max-width: 767px)');
    var reducedMotion = false;
    try {
        reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    } catch (e) {}

    /* ---------- Expiry alerts: aaj ke liye hide (same key as desktop) ---------- */
    function expiryBanner() {
        return document.getElementById('mExpiryAlertsBanner');
    }

    function hideExpiryBanner(banner, animate) {
        if (!banner) return;
        if (!animate) {
            banner.hidden = true;
            return;
        }
        banner.style.maxHeight = banner.offsetHeight + 'px';
        banner.style.transition = 'all .35s ease';
        banner.style.overflow = 'hidden';
        requestAnimationFrame(function () {
            banner.style.opacity = '0';
            banner.style.transform = 'translateY(-12px)';
            banner.style.maxHeight = '0';
            banner.style.paddingTop = '0';
            banner.style.paddingBottom = '0';
            banner.style.marginTop = '0';
            banner.style.marginBottom = '0';
        });
        setTimeout(function () { banner.hidden = true; }, reducedMotion ? 0 : 360);
    }

    var storedUntil = null;
    try { storedUntil = localStorage.getItem('expiry_alerts_hide_until'); } catch (e) {}
    if (storedUntil && Date.now() < parseInt(storedUntil, 10)) {
        hideExpiryBanner(expiryBanner(), false);
    }

    window.mDismissExpiryAlerts = function () {
        var banner = expiryBanner();
        if (!banner) return;
        hideExpiryBanner(banner, true);
        try {
            var midnight = new Date();
            midnight.setHours(24, 0, 0, 0);
            localStorage.setItem('expiry_alerts_hide_until', String(midnight.getTime()));
        } catch (e) {}
    };

    /* ---------- Date range panel (real GET form) ---------- */
    var filterSection = document.getElementById('m-date-filter-section');
    var hasAppliedFilter = !!(filterSection && filterSection.getAttribute('data-has-filter') === 'true');
    var rangeSwitch = document.getElementById('m-range-switch');
    var rangeIndicator = document.getElementById('m-range-indicator');
    var rangeAll = document.getElementById('m-range-all');
    var rangeBtn = document.getElementById('m-btn-range');
    var rangeBtns = root.querySelectorAll('.range-btn');
    var datePanelWrap = document.getElementById('m-date-panel-wrap');
    var datePanel = document.getElementById('m-date-panel');
    var fromInput = document.getElementById('m-from-date');
    var clearBtn = document.getElementById('m-btn-clear-dates');

    function isDatePanelOpen() {
        return !!(datePanelWrap && datePanelWrap.classList.contains('is-open'));
    }

    function activeRangeBtn() {
        return root.querySelector('.range-btn[aria-pressed="true"]') || rangeAll;
    }

    function moveRangeIndicator(btn, instant) {
        if (!rangeSwitch || !rangeIndicator || !btn) return;
        if (instant) rangeIndicator.style.transition = 'none';
        rangeIndicator.style.width = btn.offsetWidth + 'px';
        rangeIndicator.style.height = btn.offsetHeight + 'px';
        rangeIndicator.style.transform = 'translate3d(' + btn.offsetLeft + 'px,' + btn.offsetTop + 'px,0)';
        if (instant) {
            // force style flush before restoring the CSS transition
            void rangeIndicator.offsetWidth;
            rangeIndicator.style.transition = '';
        }
    }

    function setRangeActive(btn) {
        if (!btn) return;
        rangeBtns.forEach(function (b) {
            b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
        });
        moveRangeIndicator(btn, false);
    }

    function setDatePanel(open) {
        if (!datePanel || !rangeBtn || !datePanelWrap) return;
        datePanelWrap.classList.toggle('is-open', open);
        datePanel.inert = !open;
        datePanel.setAttribute('aria-hidden', open ? 'false' : 'true');
        rangeBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
        setRangeActive(open || hasAppliedFilter ? rangeBtn : rangeAll);
        if (open && fromInput) {
            // panel visible hone ke baad focus (keyboard users ke liye)
            setTimeout(function () { fromInput.focus(); }, 0);
        }
    }

    if (rangeBtn && datePanel && datePanelWrap) {
        var initialOpen = isDatePanelOpen();
        datePanel.inert = !initialOpen;
        datePanel.setAttribute('aria-hidden', initialOpen ? 'false' : 'true');
        rangeBtn.addEventListener('click', function () {
            setDatePanel(!isDatePanelOpen());
        });
    }

    // All tab: with no applied filter it just closes the panel and slides
    // the pill back (no reload); with a filter it stays a real link to clear it.
    if (rangeAll) {
        rangeAll.addEventListener('click', function (e) {
            if (hasAppliedFilter) return;
            e.preventDefault();
            if (isDatePanelOpen()) {
                setDatePanel(false);
            } else {
                setRangeActive(rangeAll);
            }
        });
    }

    // Segmented control indicator: initial placement, font load and resize re-measure
    if (rangeSwitch && rangeIndicator) {
        moveRangeIndicator(activeRangeBtn(), true);
        requestAnimationFrame(function () {
            rangeSwitch.classList.add('is-ready');
        });
        if (document.fonts && document.fonts.ready) {
            document.fonts.ready.then(function () {
                if (isDatePanelOpen() || !hasAppliedFilter) {
                    moveRangeIndicator(activeRangeBtn(), true);
                }
            });
        }
        if (typeof ResizeObserver !== 'undefined') {
            var rangeResizeObserver = new ResizeObserver(function () {
                moveRangeIndicator(activeRangeBtn(), true);
            });
            rangeResizeObserver.observe(rangeSwitch);
            rangeBtns.forEach(function (b) { rangeResizeObserver.observe(b); });
        }
        window.addEventListener('resize', function () {
            moveRangeIndicator(activeRangeBtn(), true);
        });
    }

    if (clearBtn) {
        clearBtn.addEventListener('click', function () {
            var url = clearBtn.getAttribute('data-clear-url');
            if (!url) return;
            if (window.__beginNavSkeleton) window.__beginNavSkeleton(url);
            window.location.href = url;
        });
    }

    /* ---------- Genie sheet (Admin / Staff Mode + Daily Activity) ---------- */
    var modal = document.getElementById('genie-modal');
    var backdrop = document.getElementById('genie-backdrop');
    var panel = document.getElementById('genie-panel');
    var body = document.getElementById('genie-body');
    var iconWrap = document.getElementById('genie-icon-wrap');
    var iconUse = document.getElementById('genie-icon');
    var eyebrow = document.getElementById('genie-eyebrow');
    var title = document.getElementById('genie-title');
    var cta = document.getElementById('genie-cta');
    var ctaLabel = document.getElementById('genie-cta-label');
    var closeBtn = document.getElementById('btn-genie-close');
    var triggers = document.querySelectorAll('[data-genie-kind]');
    var activeTrigger = null;
    var pendingFocusTrigger = null;
    var closeTimer = null;
    var closeTransitionHandler = null;
    var focusTimer = null;
    var openRaf1 = 0;
    var openRaf2 = 0;
    var scrollLockApplied = false;
    var GENIE_CLOSE_FALLBACK_MS = 520;
    var GENIE_NAV_KEY = '__sr_genie_da_nav';
    var GENIE_NAV_FALLBACK_MS = 360;
    var navigating = false;
    var navTimer = null;
    var navTransitionHandler = null;
    var vtClassTimer = null;
    var vtNavPending = false;
    var prefetchInflight = {};

    function setGenieIcon(ref) {
        if (!iconUse) return;
        var use = iconUse.querySelector('use');
        if (use && ref) use.setAttribute('href', ref);
    }

    function fillGenie(trigger) {
        var templateId = trigger.getAttribute('data-genie-metrics');
        var template = templateId ? document.getElementById(templateId) : null;
        if (body) {
            body.innerHTML = '';
            if (template) {
                body.appendChild(template.content.cloneNode(true));
            }
        }
        if (title) title.textContent = trigger.getAttribute('data-genie-title') || '';
        if (eyebrow) eyebrow.textContent = trigger.getAttribute('data-genie-eyebrow') || '';
        if (iconWrap) iconWrap.setAttribute('data-kind', trigger.getAttribute('data-genie-kind') || 'daily');
        setGenieIcon(trigger.getAttribute('data-genie-icon'));

        if (cta) {
            var href = trigger.getAttribute('data-genie-cta') || '';
            if (href) {
                cta.href = href;
                cta.hidden = false;
                if (ctaLabel) ctaLabel.textContent = trigger.getAttribute('data-genie-cta-label') || 'Open';
                var target = trigger.getAttribute('data-genie-cta-target') || '';
                if (target) {
                    cta.target = target;
                    cta.rel = 'noopener';
                } else {
                    cta.removeAttribute('target');
                    cta.removeAttribute('rel');
                }
            } else {
                cta.hidden = true;
                cta.setAttribute('href', '#');
            }
        }
    }

    function positionGenie(trigger) {
        if (!panel || !trigger) return;
        var r = trigger.getBoundingClientRect();
        var m = modal ? modal.getBoundingClientRect() : { left: 0, top: 0, width: window.innerWidth, height: window.innerHeight };
        var tx = r.left + r.width / 2;
        var ty = r.top + r.height / 2;
        var px = m.left + m.width / 2;
        var py = m.top + m.height / 2;
        // Measure the untransformed panel box; the flex-centered modal gives its final center.
        var top = py - panel.offsetHeight / 2;
        panel.style.setProperty('--genie-origin-x', '50%');
        panel.style.setProperty('--genie-origin-y', '0%');
        panel.style.setProperty('--genie-dx', (tx - px) + 'px');
        panel.style.setProperty('--genie-dy', (ty - top) + 'px');
    }

    function lockScroll(lock) {
        if (lock === scrollLockApplied) return;
        scrollLockApplied = lock;
        document.body.style.overflow = lock ? 'hidden' : '';
    }

    function clearGenieOpenFrames() {
        if (openRaf1) {
            cancelAnimationFrame(openRaf1);
            openRaf1 = 0;
        }
        if (openRaf2) {
            cancelAnimationFrame(openRaf2);
            openRaf2 = 0;
        }
        if (focusTimer) {
            clearTimeout(focusTimer);
            focusTimer = null;
        }
    }

    function clearGenieCloseWait() {
        if (closeTimer) {
            clearTimeout(closeTimer);
            closeTimer = null;
        }
        if (closeTransitionHandler && panel) {
            panel.removeEventListener('transitionend', closeTransitionHandler);
            closeTransitionHandler = null;
        }
    }

    function finishGenieClose() {
        clearGenieCloseWait();
        setVtOptIn(false);
        if (!modal || modal.hidden) return;
        modal.hidden = true;
        modal.classList.remove('is-navigating');
        if (panel) panel.classList.remove('is-open');
        if (backdrop) backdrop.classList.remove('is-open');
        lockScroll(false);
        var target = pendingFocusTrigger;
        pendingFocusTrigger = null;
        if (target && document.contains(target)) {
            try { target.focus({ preventScroll: true }); } catch (e) { target.focus(); }
        }
    }

    function prefersReducedMotion() {
        try {
            return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        } catch (e) {
            return reducedMotion;
        }
    }

    function crossDocVtEngineOk() {
        // Cross-document View Transitions ship: Chromium 126+, Safari/iOS 18.2+.
        // onpagereveal alone is NOT a safe gate — Chrome 123-125 and Safari
        // 18.0/18.1 can expose it (and same-doc VT) without cross-doc support,
        // so a feature-only check sends those browsers down the VT path where
        // nothing triggers and the user gets a plain navigation flash. Gate on
        // engine version; anything unparseable -> false -> smooth fallback.
        var ua = navigator.userAgent;
        var m;
        // iOS/iPadOS WebKit: engine tied to OS build; cross-doc from 18.2.
        if (/iPhone|iPad|iPod/.test(ua)) {
            m = /OS (\d+)[_.](\d+)/.exec(ua);
            if (!m) return false;
            return Number(m[1]) > 18 || (Number(m[1]) === 18 && Number(m[2]) >= 2);
        }
        // Desktop Safari (no Chromium token): Version/18.2+
        if (/Safari\//.test(ua) && !/Chrome\/|Chromium\//.test(ua)) {
            m = /Version\/(\d+)(?:\.(\d+))?/.exec(ua);
            if (!m) return false;
            return Number(m[1]) > 18 || (Number(m[1]) === 18 && Number(m[2] || 0) >= 2);
        }
        // Chromium (Chrome/Edge/Brave...): 126+
        m = /Chrome\/(\d+)/.exec(ua);
        if (!m) return false;
        return Number(m[1]) >= 126;
    }

    function supportsCrossDocVt() {
        try {
            // Safari fires pagereveal but may not expose window.onpagereveal as an
            // IDL property; do not gate on that. CSS VT support + engine version
            // gate is sufficient (crossDocVtEngineOk excludes old/partial engines).
            if (!(window.CSS && CSS.supports && CSS.supports('view-transition-name', 'none'))) return false;
            return crossDocVtEngineOk();
        } catch (e) {
            return false;
        }
    }

    function isDebugVT() {
        try {
            if (window.__debugVT === true) return true;
            if (sessionStorage.getItem('__sr_debug_vt') === '1') return true;
            return /[?&]debugvt=1(?:&|$)/.test(window.location.search);
        } catch (e) { return false; }
    }
    function dbgVT() {
        if (!isDebugVT()) return;
        try {
            var args = ['[genie-nav]'].concat([].slice.call(arguments));
            (console.debug || console.log).apply(console, args);
        } catch (e) {}
    }

    function dailyActivityUrl() {
        var daily = document.querySelector('[data-genie-kind="daily"]');
        var raw = daily ? (daily.getAttribute('data-genie-cta') || '') : '';
        if (!raw && cta && !cta.getAttribute('target')) raw = cta.getAttribute('href') || '';
        if (!raw) return '';
        try {
            var u = new URL(raw, window.location.href);
            return u.origin === window.location.origin ? u.href : '';
        } catch (e) {
            return '';
        }
    }

    function prefetchDailyActivity() {
        if (typeof window.fetch !== 'function') return;
        var href = dailyActivityUrl();
        if (!href || prefetchInflight[href]) return;
        prefetchInflight[href] = true;
        var done = function () { prefetchInflight[href] = false; };
        try {
            var p = window.fetch(href, {
                method: 'GET',
                credentials: 'same-origin',
                headers: { 'X-SR-Prefetch': '1' }
            });
            if (p && p.then) p.then(done, done);
            else done();
        } catch (e) {
            done();
        }
    }

    function setGenieNavFlag(mode) {
        try { sessionStorage.setItem(GENIE_NAV_KEY, mode + ':' + Date.now()); } catch (e) {}
    }

    function setVtOptIn(enabled) {
        var link = document.getElementById('pt-optin');
        if (!link) return;
        var want = enabled ? 'all' : 'not all';
        if (link.media !== want) link.media = want;
    }

    function clearVtNavClass() {
        if (vtClassTimer) {
            clearTimeout(vtClassTimer);
            vtClassTimer = null;
        }
        vtNavPending = false;
        document.documentElement.classList.remove('vt-genie-nav');
        setVtOptIn(false);
    }

    function markVtNavClass() {
        if (vtClassTimer) {
            clearTimeout(vtClassTimer);
            vtClassTimer = null;
        }
        document.documentElement.classList.remove('vt-genie-nav');
        document.documentElement.classList.add('vt-genie-nav');
        vtNavPending = true;
        setVtOptIn(true);
        // Safety fallback only: slow mobile/network navigations can take several
        // seconds to commit. Disarm on pagehide/beforeunload handles normal exits.
        vtClassTimer = setTimeout(clearVtNavClass, 10000);
    }

    function clearGenieNavWait() {
        if (navTimer) {
            clearTimeout(navTimer);
            navTimer = null;
        }
        if (navTransitionHandler && panel) {
            panel.removeEventListener('transitionend', navTransitionHandler);
            navTransitionHandler = null;
        }
    }

    function navigateWithGenieCollapse(href) {
        if (!modal || !panel) {
            window.location.href = href;
            return;
        }
        navigating = true;
        clearVtNavClass();
        setGenieNavFlag('fallback');
        clearGenieOpenFrames();
        clearGenieCloseWait();
        clearGenieNavWait();
        if (activeTrigger) activeTrigger.setAttribute('aria-expanded', 'false');
        activeTrigger = null;
        pendingFocusTrigger = null;
        // Start the reverse-genie collapse, then navigate on the next paint so
        // the collapse frame is committed before navigation; the network wait
        // happens in parallel instead of adding 280-360ms artificial delay.
        modal.classList.add('is-navigating');
        panel.classList.remove('is-open');
        if (backdrop) backdrop.classList.remove('is-open');
        var startedAt = Date.now();
        dbgVT('fallback collapse start', { href: href });
        var go = function () {
            dbgVT('fallback navigate now', { collapseMs: Date.now() - startedAt, href: href });
            window.location.href = href;
        };
        if (typeof requestAnimationFrame === 'function') {
            requestAnimationFrame(function () { requestAnimationFrame(go); });
        } else {
            go();
        }
    }

    function openGenie(trigger) {
        if (!modal || !panel) return;
        navigating = false;
        clearGenieNavWait();
        clearVtNavClass();
        modal.classList.remove('is-navigating');
        clearGenieCloseWait();
        clearGenieOpenFrames();
        pendingFocusTrigger = null;
        var vtPathReady = supportsCrossDocVt() && !prefersReducedMotion();
        if (vtPathReady) setVtOptIn(true);
        dbgVT('genie open', { vtPath: vtPathReady, optin: (document.getElementById('pt-optin') || {}).media || 'missing' });
        prefetchDailyActivity();
        if (activeTrigger && activeTrigger !== trigger) {
            activeTrigger.setAttribute('aria-expanded', 'false');
        }
        activeTrigger = trigger;
        fillGenie(trigger);
        modal.hidden = false;
        panel.classList.remove('is-open');
        if (backdrop) backdrop.classList.remove('is-open');
        // force layout so initial (collapsed) state is painted before transition
        positionGenie(trigger);
        void panel.offsetWidth;
        trigger.setAttribute('aria-expanded', 'true');
        lockScroll(true);
        openRaf1 = requestAnimationFrame(function () {
            openRaf1 = 0;
            openRaf2 = requestAnimationFrame(function () {
                openRaf2 = 0;
                panel.classList.add('is-open');
                if (backdrop) backdrop.classList.add('is-open');
                if (closeBtn) {
                    if (reducedMotion) {
                        closeBtn.focus();
                    } else {
                        focusTimer = setTimeout(function () {
                            focusTimer = null;
                            if (modal && !modal.hidden && closeBtn) closeBtn.focus();
                        }, 120);
                    }
                }
            });
        });
    }

    function closeGenie() {
        if (!modal || modal.hidden || navigating) return;
        setVtOptIn(false);
        clearGenieOpenFrames();
        clearGenieCloseWait();
        var wasOpen = !!(panel && panel.classList.contains('is-open'));
        pendingFocusTrigger = activeTrigger;
        if (activeTrigger) activeTrigger.setAttribute('aria-expanded', 'false');
        activeTrigger = null;
        if (panel) panel.classList.remove('is-open');
        if (backdrop) backdrop.classList.remove('is-open');
        if (reducedMotion || !panel || !wasOpen) {
            finishGenieClose();
            return;
        }
        closeTransitionHandler = function (e) {
            if (e.target !== panel || e.propertyName !== 'transform') return;
            finishGenieClose();
        };
        panel.addEventListener('transitionend', closeTransitionHandler);
        closeTimer = setTimeout(finishGenieClose, GENIE_CLOSE_FALLBACK_MS);
    }

    triggers.forEach(function (trigger) {
        trigger.addEventListener('click', function () {
            openGenie(trigger);
        });
    });

    if (closeBtn) closeBtn.addEventListener('click', closeGenie);
    if (backdrop) backdrop.addEventListener('click', closeGenie);

    if (cta) {
        cta.addEventListener('click', function (e) {
            if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
            var target = (cta.getAttribute('target') || '').toLowerCase();
            if (target && target !== '_self') return;
            var rawHref = cta.getAttribute('href') || '';
            if (!rawHref || rawHref === '#') return;
            if (navigating) {
                e.preventDefault();
                return;
            }
            if (prefersReducedMotion()) {
                setVtOptIn(false);
                dbgVT('cta click -> reduced motion: instant navigation');
                return;
            }
            if (supportsCrossDocVt()) {
                // Normal anchor navigation -> browser cross-document View Transition.
                setGenieNavFlag('vt');
                markVtNavClass();
                dbgVT('cta click -> VT path', { optin: (document.getElementById('pt-optin') || {}).media || 'missing' });
                return;
            }
            e.preventDefault();
            dbgVT('cta click -> fallback collapse');
            navigateWithGenieCollapse(cta.href);
        });
        cta.addEventListener('pointerenter', function () {
            if (!cta.getAttribute('target')) prefetchDailyActivity();
        });
        cta.addEventListener('focus', function () {
            if (!cta.getAttribute('target')) prefetchDailyActivity();
        });
    }

    window.addEventListener('pageshow', function (e) {
        if (!e.persisted) return;
        clearVtNavClass();
        clearGenieNavWait();
        if (modal) modal.classList.remove('is-navigating');
        if (navigating) {
            navigating = false;
            finishGenieClose();
        }
    });

    function disarmVtOnLeave() {
        // Leaving the page without the CTA click (e.g. browser Back while the
        // genie is open) must not carry the VT opt-in into an unrelated nav.
        if (vtNavPending) return;
        setVtOptIn(false);
    }
    window.addEventListener('beforeunload', disarmVtOnLeave);
    window.addEventListener('pagehide', disarmVtOnLeave);

    prefetchDailyActivity();

    dbgVT('init', {
        ua: navigator.userAgent,
        engineOk: crossDocVtEngineOk(),
        crossDoc: supportsCrossDocVt(),
        onpagereveal: typeof window.onpagereveal,
        cssVt: !!(window.CSS && CSS.supports && CSS.supports('view-transition-name: none')),
        optin: (document.getElementById('pt-optin') || {}).media || 'missing'
    });

    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape' && modal && !modal.hidden) {
            closeGenie();
        }
        if (e.key === 'Tab' && modal && !modal.hidden && panel) {
            var focusables = panel.querySelectorAll('a[href], button:not([disabled]), input');
            if (!focusables.length) return;
            var first = focusables[0];
            var last = focusables[focusables.length - 1];
            if (e.shiftKey && document.activeElement === first) {
                e.preventDefault();
                last.focus();
            } else if (!e.shiftKey && document.activeElement === last) {
                e.preventDefault();
                first.focus();
            }
        }
    });

    /* ---------- Mobile shell rubber-band overscroll ----------
       Empty trips: no real scroll; touch drag gives a damped elastic pull
       (Labour card can hook at header bottom + 12px, never above).
       Records present + overflowing: native scroll inside #mScroll, with
       custom rubber-band only at the top/bottom bounds. Header + fixed
       bottom nav never move (only #mScrollInner is translated). */
    var mShell = document.getElementById('mShell');
    var mHeader = document.getElementById('mHeader');
    var mScroll = document.getElementById('mScroll');
    var mInner = document.getElementById('mScrollInner');
    var mLabour = document.getElementById('m-labour-card');
    var hasRecords = !!document.querySelector('[aria-labelledby="m-trip-records-heading"]');
    var MAX_BOUNCE = 72;
    var RESISTANCE = 0.35;
    var SNAP_MS = 440;
    var rubber = {
        tracking: false,
        axis: null,
        mode: 'elastic',
        boundary: null,
        moved: false,
        startX: 0,
        startY: 0,
        baseY: 0,
        offset: 0,
        upLimit: MAX_BOUNCE,
        snapTimer: null
    };

    function clamp(v, min, max) {
        return v < min ? min : (v > max ? max : v);
    }

    function setRubberTransform(y) {
        if (!mInner) return;
        rubber.offset = y;
        mInner.style.transform = 'translate3d(0, ' + y.toFixed(2) + 'px, 0)';
    }

    function cancelSnap() {
        if (rubber.snapTimer) {
            clearTimeout(rubber.snapTimer);
            rubber.snapTimer = null;
        }
        if (mInner) {
            mInner.classList.remove('is-snapping');
            mInner.removeEventListener('transitionend', onSnapEnd);
        }
    }

    function finishSnap() {
        cancelSnap();
        if (mInner) {
            mInner.style.transform = '';
            mInner.classList.remove('is-dragging');
        }
        rubber.offset = 0;
    }

    function onSnapEnd(e) {
        if (e.target !== mInner || e.propertyName !== 'transform') return;
        finishSnap();
    }

    function snapBack() {
        if (!mInner) return;
        var hadOffset = Math.abs(rubber.offset) > 0.05;
        mInner.classList.remove('is-dragging');
        if (!hadOffset || reducedMotion) {
            finishSnap();
            return;
        }
        cancelSnap();
        mInner.classList.add('is-snapping');
        // Flush layout so the transition starts from the current drag offset.
        void mInner.offsetWidth;
        setRubberTransform(0);
        mInner.addEventListener('transitionend', onSnapEnd);
        rubber.snapTimer = setTimeout(finishSnap, SNAP_MS + 80);
    }

    function shellNeedsRealScroll() {
        if (!mScroll || !mInner) return false;
        return mInner.scrollHeight > mScroll.clientHeight + 1;
    }

    function updateRubberMode() {
        var elastic = !shellNeedsRealScroll();
        if (root.classList.contains('is-elastic') !== elastic) {
            root.classList.toggle('is-elastic', elastic);
            if (elastic && mScroll) mScroll.scrollTop = 0;
        }
    }

    function computeUpLimit() {
        if (!mScroll || !mHeader || !mLabour) return MAX_BOUNCE;
        var headerBottom = mHeader.getBoundingClientRect().bottom;
        var labourTop = mLabour.getBoundingClientRect().top;
        var hookLimit = Math.max(0, labourTop - (headerBottom + 12));
        var fits = mScroll.scrollHeight <= mScroll.clientHeight + 1;
        if (hasRecords && fits) return Math.min(MAX_BOUNCE, hookLimit);
        return hookLimit;
    }

    function rubberAllowed(target) {
        if (!mobileQuery.matches) return false;
        if (!mScroll || !mInner) return false;
        if (modal && !modal.hidden) return false;
        if (target && target.closest) {
            if (target.closest('input, textarea, select, button, [contenteditable="true"], #m-date-panel, #mDashTripScroll')) {
                return false;
            }
        }
        return true;
    }

    function onRubberStart(e) {
        if (!rubberAllowed(e.target) || e.touches.length !== 1) return;
        cancelSnap();
        if (rubber.offset !== 0) finishSnap();
        var t = e.touches[0];
        rubber.tracking = true;
        rubber.axis = null;
        rubber.moved = false;
        rubber.boundary = null;
        rubber.startX = t.clientX;
        rubber.startY = t.clientY;
        rubber.baseY = t.clientY;
        rubber.mode = shellNeedsRealScroll() ? 'scroll' : 'elastic';
        if (rubber.mode === 'scroll') {
            var max = mScroll.scrollHeight - mScroll.clientHeight;
            var top = mScroll.scrollTop;
            if (top <= 0.5) rubber.boundary = 'top';
            else if (top >= max - 0.5) rubber.boundary = 'bottom';
        } else {
            rubber.upLimit = computeUpLimit();
        }
    }

    function onRubberMove(e) {
        if (!rubber.tracking || e.touches.length !== 1) return;
        if (!mobileQuery.matches) {
            rubber.tracking = false;
            return;
        }
        var t = e.touches[0];
        var dx = t.clientX - rubber.startX;
        var dy = t.clientY - rubber.startY;
        if (!rubber.axis) {
            if (Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
            rubber.axis = Math.abs(dy) >= Math.abs(dx) ? 'y' : 'x';
            if (rubber.axis !== 'y') return;
        }
        if (rubber.axis !== 'y') return;

        if (rubber.mode === 'elastic') {
            if (e.cancelable) e.preventDefault();
            rubber.moved = true;
            mInner.classList.add('is-dragging');
            var elasticOffset = dy >= 0
                ? clamp(dy * RESISTANCE, 0, MAX_BOUNCE)
                : -clamp(-dy * RESISTANCE, 0, rubber.upLimit);
            setRubberTransform(elasticOffset);
            return;
        }

        // Native scroll mode — only capture at top/bottom bounds.
        if (!rubber.boundary) {
            var max = mScroll.scrollHeight - mScroll.clientHeight;
            var st = mScroll.scrollTop;
            if (dy > 6 && st <= 0.5) {
                rubber.boundary = 'top';
                rubber.baseY = t.clientY;
                return;
            }
            if (dy < -6 && st >= max - 0.5) {
                rubber.boundary = 'bottom';
                rubber.baseY = t.clientY;
                return;
            }
            return;
        }

        if (rubber.boundary === 'top') {
            if (dy <= 0) {
                if (rubber.moved && rubber.offset > 0) {
                    if (e.cancelable) e.preventDefault();
                    setRubberTransform(0);
                }
                return;
            }
            var downRaw = (t.clientY - rubber.baseY) * RESISTANCE;
            if (downRaw <= 0) return;
            if (e.cancelable) e.preventDefault();
            rubber.moved = true;
            mInner.classList.add('is-dragging');
            setRubberTransform(clamp(downRaw, 0, MAX_BOUNCE));
        } else if (rubber.boundary === 'bottom') {
            if (dy >= 0) {
                if (rubber.moved && rubber.offset < 0) {
                    if (e.cancelable) e.preventDefault();
                    setRubberTransform(0);
                }
                return;
            }
            var upRaw = (t.clientY - rubber.baseY) * RESISTANCE;
            if (upRaw >= 0) return;
            if (e.cancelable) e.preventDefault();
            rubber.moved = true;
            mInner.classList.add('is-dragging');
            setRubberTransform(clamp(upRaw, -MAX_BOUNCE, 0));
        }
    }

    function onRubberEnd(e) {
        if (!rubber.tracking) return;
        if (e.touches && e.touches.length > 0) return;
        rubber.tracking = false;
        rubber.axis = null;
        rubber.boundary = null;
        if (rubber.moved || rubber.offset !== 0) {
            snapBack();
        } else {
            finishSnap();
        }
        rubber.moved = false;
    }

    function onRubberResize() {
        if (!mobileQuery.matches) {
            finishSnap();
            root.classList.remove('is-elastic');
            return;
        }
        updateRubberMode();
        if (!rubber.tracking && rubber.offset !== 0) finishSnap();
    }

    if (mScroll && mInner && mShell) {
        mScroll.addEventListener('touchstart', onRubberStart, { passive: false });
        mScroll.addEventListener('touchmove', onRubberMove, { passive: false });
        mScroll.addEventListener('touchend', onRubberEnd, { passive: false });
        mScroll.addEventListener('touchcancel', onRubberEnd, { passive: false });
        updateRubberMode();
        if (typeof ResizeObserver !== 'undefined') {
            var rubberResizeObserver = new ResizeObserver(function () {
                onRubberResize();
            });
            rubberResizeObserver.observe(mInner);
            rubberResizeObserver.observe(mScroll);
        }
        window.addEventListener('resize', onRubberResize);
        window.addEventListener('orientationchange', onRubberResize);
        // Date panel open/close changes content height: re-evaluate scroll mode.
        var rangeBtnForRubber = document.getElementById('m-btn-range');
        if (rangeBtnForRubber) {
            rangeBtnForRubber.addEventListener('click', function () {
                setTimeout(onRubberResize, 0);
            });
        }
    }
})();
