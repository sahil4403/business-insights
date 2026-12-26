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
    var triggers = root.querySelectorAll('[data-genie-kind]');
    var activeTrigger = null;
    var closeTimer = null;
    var scrollLockApplied = false;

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
        var p = panel.getBoundingClientRect();
        var tx = r.left + r.width / 2;
        var ty = r.top + r.height / 2;
        var px = p.left + p.width / 2;
        var py = p.top + p.height / 2;
        panel.style.setProperty('--genie-origin-x', '50%');
        panel.style.setProperty('--genie-origin-y', '0%');
        panel.style.setProperty('--genie-dx', (tx - px) + 'px');
        panel.style.setProperty('--genie-dy', (ty - py) + 'px');
    }

    function lockScroll(lock) {
        if (lock === scrollLockApplied) return;
        scrollLockApplied = lock;
        document.body.style.overflow = lock ? 'hidden' : '';
    }

    function openGenie(trigger) {
        if (!modal || !panel) return;
        if (closeTimer) {
            clearTimeout(closeTimer);
            closeTimer = null;
        }
        activeTrigger = trigger;
        fillGenie(trigger);
        modal.hidden = false;
        panel.classList.remove('is-open');
        if (backdrop) backdrop.classList.remove('is-open');
        // force layout so initial (collapsed) state is painted before transition
        positionGenie(trigger);
        void panel.offsetWidth;
        requestAnimationFrame(function () {
            panel.classList.add('is-open');
            if (backdrop) backdrop.classList.add('is-open');
        });
        trigger.setAttribute('aria-expanded', 'true');
        lockScroll(true);
        if (closeBtn) setTimeout(function () { closeBtn.focus(); }, reducedMotion ? 0 : 120);
    }

    function closeGenie() {
        if (!modal || modal.hidden) return;
        modal.hidden = true;
        if (panel) panel.classList.remove('is-open');
        if (backdrop) backdrop.classList.remove('is-open');
        lockScroll(false);
        if (activeTrigger) {
            activeTrigger.setAttribute('aria-expanded', 'false');
            activeTrigger.focus();
            activeTrigger = null;
        }
    }

    triggers.forEach(function (trigger) {
        trigger.addEventListener('click', function () {
            openGenie(trigger);
        });
    });

    if (closeBtn) closeBtn.addEventListener('click', closeGenie);
    if (backdrop) backdrop.addEventListener('click', closeGenie);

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

    // Genie sirf mobile layout ka hissa hai — viewport bade hone par band karo
    function onViewportChange() {
        if (!mobileQuery.matches && modal && !modal.hidden) {
            closeGenie();
        }
    }
    if (mobileQuery.addEventListener) mobileQuery.addEventListener('change', onViewportChange);
    else if (mobileQuery.addListener) mobileQuery.addListener(onViewportChange);
})();
