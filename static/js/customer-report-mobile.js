/* ============================================================
   MOBILE CUSTOMER REPORT V2 — page-scoped interactions (<768px)
   Scoped to #crMobile so desktop customer_report behaviour untouched.
   ============================================================ */
(function () {
    'use strict';

    var root = document.getElementById('crMobile');
    if (!root || root.getAttribute('data-cr-ready') === '1') return;
    root.setAttribute('data-cr-ready', '1');

    function q(sel) { return root.querySelector(sel); }
    function qa(sel) { return Array.prototype.slice.call(root.querySelectorAll(sel)); }
    function reducedMotion() {
        try { return window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
        catch (e) { return false; }
    }

    var savePill = q('#save-feedback-pill');
    var saveText = q('#save-feedback-text');
    var searchInput = q('#customer-search-input');
    var listCard = q('#customer-list-card');
    var sortAz = q('#sort-az');
    var sortZa = q('#sort-za');
    var segControl = q('#sort-seg-control');
    var countBadge = q('#customer-count-badge');
    var countBadgeText = countBadge ? countBadge.querySelector('span') : null;
    var totalCount = root.getAttribute('data-total-count') || '0';
    var feedbackTimer = null;

    /* ---------- Smooth count-up on load ---------- */
    function runCountUp() {
        if (reducedMotion()) return;
        var intEls = [];
        var heroEl = q('#hero-outstanding-count');
        if (heroEl) intEls.push(heroEl);
        qa('.count-up-int').forEach(function (el) { intEls.push(el); });
        var decEls = qa('.count-up-decimal');
        if (!intEls.length && !decEls.length) return;

        var duration = 950;
        var start = null;
        function step(now) {
            if (start === null) start = now;
            var t = Math.min((now - start) / duration, 1);
            var eased = 1 - Math.pow(1 - t, 3);
            intEls.forEach(function (el) {
                var target = parseInt(el.getAttribute('data-count-to') || '0', 10);
                if (!isFinite(target)) target = 0;
                el.textContent = Math.round(target * eased).toLocaleString('en-IN');
            });
            decEls.forEach(function (el) {
                var target = parseFloat(el.getAttribute('data-count-to') || '0');
                if (!isFinite(target)) target = 0;
                el.textContent = (target * eased).toFixed(2);
            });
            if (t < 1) requestAnimationFrame(step);
        }
        requestAnimationFrame(step);
    }
    runCountUp();

    /* ---------- Toast ---------- */
    function showToast(msg) {
        if (!savePill || !saveText) return;
        saveText.textContent = msg;
        savePill.hidden = false;
        if (feedbackTimer) clearTimeout(feedbackTimer);
        feedbackTimer = setTimeout(function () {
            savePill.hidden = true;
        }, 2400);
    }

    /* ---------- Click-to-expand search pill ---------- */
    var searchShell = q('#search-shell');
    var btnSearchToggle = q('#btn-search-toggle');
    var searchInputWrap = q('#search-input-wrap');
    var btnSearchClose = q('#btn-search-close');
    var searchToggleLabel = q('#search-toggle-label');

    function expandSearch() {
        if (searchShell) searchShell.classList.add('is-expanded');
        if (searchInputWrap) { searchInputWrap.hidden = false; searchInputWrap.style.display = 'flex'; }
        if (btnSearchToggle) btnSearchToggle.setAttribute('aria-expanded', 'true');
        if (searchToggleLabel) searchToggleLabel.hidden = true;
        if (searchInput) {
            try { searchInput.focus({ preventScroll: true }); } catch (e) { searchInput.focus(); }
        }
    }

    function collapseSearch() {
        if (searchInput) searchInput.value = '';
        filterList('');
        if (searchInputWrap) { searchInputWrap.hidden = true; searchInputWrap.style.display = 'none'; }
        if (searchShell) searchShell.classList.remove('is-expanded');
        if (btnSearchToggle) btnSearchToggle.setAttribute('aria-expanded', 'false');
        if (searchToggleLabel) searchToggleLabel.hidden = false;
    }

    function filterList(val) {
        if (!listCard) return;
        var query = (val || '').trim().toLowerCase();
        var visible = 0;
        qa('#customer-list-card .customer-row').forEach(function (row) {
            var match = !query || (row.getAttribute('data-name') || '').toLowerCase().indexOf(query) !== -1;
            row.hidden = !match;
            if (match) visible++;
        });
        if (countBadgeText) {
            countBadgeText.textContent = query ? (visible + ' Found') : (totalCount + ' Customers');
        }
    }

    if (btnSearchToggle) {
        btnSearchToggle.addEventListener('click', function () {
            if (searchInputWrap && searchInputWrap.hidden) expandSearch();
            else if (searchInput) {
                try { searchInput.focus({ preventScroll: true }); } catch (e) { searchInput.focus(); }
            }
        });
    }
    if (btnSearchClose) btnSearchClose.addEventListener('click', collapseSearch);
    if (searchInput) {
        searchInput.addEventListener('input', function () { filterList(searchInput.value); });
    }

    /* ---------- Sort control: A–Z / Z–A (click + touch swipe) ---------- */
    function sortRows(dir) {
        if (!listCard) return;
        var rows = Array.prototype.slice.call(listCard.querySelectorAll('.customer-row'));
        rows.sort(function (a, b) {
            var na = a.getAttribute('data-name') || '';
            var nb = b.getAttribute('data-name') || '';
            return dir === 'az' ? na.localeCompare(nb) : nb.localeCompare(na);
        });
        rows.forEach(function (r) { listCard.appendChild(r); });
        if (segControl) segControl.setAttribute('data-active', dir);
        if (sortAz) sortAz.setAttribute('aria-pressed', dir === 'az' ? 'true' : 'false');
        if (sortZa) sortZa.setAttribute('aria-pressed', dir === 'za' ? 'true' : 'false');
    }
    if (sortAz) sortAz.addEventListener('click', function () { sortRows('az'); });
    if (sortZa) sortZa.addEventListener('click', function () { sortRows('za'); });

    if (segControl) {
        var swipeStartX = 0;
        segControl.addEventListener('touchstart', function (e) {
            if (e.touches && e.touches.length) swipeStartX = e.touches[0].clientX;
        }, { passive: true });
        segControl.addEventListener('touchend', function (e) {
            if (!e.changedTouches || !e.changedTouches.length) return;
            var dx = e.changedTouches[0].clientX - swipeStartX;
            if (Math.abs(dx) > 18) sortRows(dx > 0 ? 'za' : 'az');
        }, { passive: true });
    }

    /* ---------- Filter & Range drawer ---------- */
    var btnOpenFilter = q('#btn-open-filter');
    var inlineFilterDrawer = q('#inline-filter-drawer');
    var inlineFilterForm = q('#inline-filter-form');
    var btnResetFilter = q('#btn-reset-inline-filter');

    function setDrawerOpen(open) {
        if (!inlineFilterDrawer || !btnOpenFilter) return;
        inlineFilterDrawer.classList.toggle('is-open', open);
        inlineFilterDrawer.setAttribute('aria-hidden', open ? 'false' : 'true');
        btnOpenFilter.classList.toggle('is-open', open);
        btnOpenFilter.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
    if (btnOpenFilter) {
        btnOpenFilter.addEventListener('click', function () {
            setDrawerOpen(!(inlineFilterDrawer && inlineFilterDrawer.classList.contains('is-open')));
        });
    }
    if (inlineFilterForm) {
        inlineFilterForm.addEventListener('submit', function () {
            setDrawerOpen(false);
            showToast('Filters applied & ledger synced');
        });
    }
    if (btnResetFilter) {
        btnResetFilter.addEventListener('click', function (e) {
            showToast('Filters reset to all records');
            if (reducedMotion()) return;
            e.preventDefault();
            var href = btnResetFilter.getAttribute('href');
            setTimeout(function () { window.location.href = href; }, 260);
        });
    }

    var params = new URLSearchParams(window.location.search);
    var hasMobileFilters = ['from_date', 'to_date', 'min_amount', 'max_amount'].some(function (key) {
        return (params.get(key) || '').trim() !== '';
    });
    if (hasMobileFilters) {
        setDrawerOpen(true);
        showToast('Filters applied & ledger synced');
    }

    /* ---------- Genie sheet (export + customer statement) ---------- */
    var genieModal = q('#crGenieModal');
    var genieBackdrop = q('#cr-genie-backdrop');
    var geniePanel = q('#cr-genie-panel');
    var genieEyebrow = q('#cr-genie-eyebrow');
    var genieTitle = q('#cr-genie-title');
    var genieContent = q('#cr-genie-content');
    var btnGenieClose = q('#cr-btn-genie-close');
    var exportTpl = q('#cr-export-tpl');
    var lastGenieTrigger = null;
    var genieOpen = false;
    var genieHideTimer = null;

    function make(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }
    function makeMoney(tag, className, text) {
        var node = make(tag, className);
        var value = text || '';
        if (value.charAt(0) === '₹') {
            node.appendChild(make('span', 'hm-font-body', '₹'));
            node.appendChild(document.createTextNode(value.slice(1)));
        } else {
            node.textContent = value;
        }
        return node;
    }

    function genieFocusable() {
        if (!geniePanel) return [];
        return Array.prototype.filter.call(
            geniePanel.querySelectorAll('a[href], button:not([disabled]), input, select, textarea, [tabindex]:not([tabindex="-1"])'),
            function (el) { return !el.hidden && el.offsetParent !== null; }
        );
    }

    function openGenie(trigger, eyebrow, title, content) {
        if (!genieModal || !geniePanel || !genieBackdrop || !genieContent) return;
        if (genieHideTimer) { clearTimeout(genieHideTimer); genieHideTimer = null; }
        lastGenieTrigger = trigger || document.activeElement;
        if (genieEyebrow) genieEyebrow.textContent = eyebrow;
        if (genieTitle) genieTitle.textContent = title;
        if (typeof content === 'string') {
            genieContent.innerHTML = content;
        } else {
            genieContent.innerHTML = '';
            if (content) genieContent.appendChild(content);
        }
        if (trigger && trigger.getBoundingClientRect) {
            var rect = trigger.getBoundingClientRect();
            geniePanel.style.setProperty('--genie-dx', (rect.left + rect.width / 2 - window.innerWidth / 2) + 'px');
            geniePanel.style.setProperty('--genie-dy', (rect.top + rect.height / 2 - window.innerHeight / 2) + 'px');
        } else {
            geniePanel.style.setProperty('--genie-dx', '0px');
            geniePanel.style.setProperty('--genie-dy', '40px');
        }
        genieBackdrop.classList.remove('is-open');
        geniePanel.classList.remove('is-open');
        genieModal.hidden = false;
        genieModal.style.display = 'flex';
        genieOpen = true;
        requestAnimationFrame(function () {
            requestAnimationFrame(function () {
                genieBackdrop.classList.add('is-open');
                geniePanel.classList.add('is-open');
            });
        });
        if (btnGenieClose) {
            try { btnGenieClose.focus({ preventScroll: true }); } catch (e) { btnGenieClose.focus(); }
        }
    }

    function closeGenie() {
        if (!genieModal || !genieOpen) return;
        genieOpen = false;
        genieBackdrop.classList.remove('is-open');
        geniePanel.classList.remove('is-open');
        if (genieHideTimer) clearTimeout(genieHideTimer);
        genieHideTimer = setTimeout(function () {
            genieModal.hidden = true;
            genieModal.style.display = 'none';
            genieHideTimer = null;
            if (lastGenieTrigger && typeof lastGenieTrigger.focus === 'function') {
                try { lastGenieTrigger.focus({ preventScroll: true }); } catch (e) { lastGenieTrigger.focus(); }
            }
        }, 400);
    }

    if (btnGenieClose) btnGenieClose.addEventListener('click', closeGenie);
    if (genieBackdrop) genieBackdrop.addEventListener('click', closeGenie);

    document.addEventListener('keydown', function (e) {
        if (!genieModal || genieModal.hidden || !genieOpen) return;
        if (e.key === 'Escape' || e.keyCode === 27) {
            e.preventDefault();
            closeGenie();
            return;
        }
        if (e.key === 'Tab') {
            var focusable = genieFocusable();
            if (!focusable.length) return;
            var first = focusable[0];
            var last = focusable[focusable.length - 1];
            if (e.shiftKey && document.activeElement === first) {
                e.preventDefault();
                last.focus();
            } else if (!e.shiftKey && document.activeElement === last) {
                e.preventDefault();
                first.focus();
            }
        }
    });

    var btnOpenExport = q('#btn-open-export');
    if (btnOpenExport) {
        btnOpenExport.addEventListener('click', function () {
            var markup = exportTpl ? exportTpl.innerHTML : '';
            openGenie(btnOpenExport, 'Export Reports', 'Download & Share', markup);
        });
    }

    function buildCustomerGenie(row) {
        var name = row.getAttribute('data-name') || '';
        var opening = row.getAttribute('data-opening') || '';
        var trips = row.getAttribute('data-trips') || '0';
        var jcb = row.getAttribute('data-jcb') || '—';
        var revenue = row.getAttribute('data-revenue') || '';
        var received = row.getAttribute('data-received') || '';
        var outstanding = row.getAttribute('data-outstanding') || '';
        var urlPay = row.getAttribute('data-url-pay') || '';
        var urlPdf = row.getAttribute('data-url-pdf') || '';
        var urlStatement = row.getAttribute('data-url-statement') || '';

        var frag = document.createDocumentFragment();
        var metaText = trips + ' Trips' + (jcb && jcb !== '—' ? ' · ' + jcb + ' JCB' : '');
        frag.appendChild(make('div', 'hm-font-mono hm-text-mono-label hm-uppercase hm-text-light-on-surface-variant', metaText));

        var grid = make('div', 'hm-grid hm-grid-cols-2 hm-gap-sm');
        function card(label, value, boxCls, labelCls, valueCls, moneyTag) {
            var box = make('div', 'hm-rounded-xl hm-p-sm hm-border hm-flex hm-flex-col hm-gap-xs ' + boxCls);
            box.appendChild(make('span', 'hm-font-mono hm-text-mono-label hm-uppercase ' + labelCls, label));
            box.appendChild(makeMoney(moneyTag || 'span', valueCls, value));
            return box;
        }
        grid.appendChild(card(
            'Opening', opening,
            'hm-bg-light-surface-container-low hm-border-light-outline-variant/50',
            'hm-text-light-on-surface-variant',
            'hm-font-mono hm-text-title-md hm-tabular-nums hm-text-light-on-surface'
        ));
        grid.appendChild(card(
            'Total Billed', revenue,
            'hm-bg-light-surface-container-low hm-border-light-outline-variant/50',
            'hm-text-light-on-surface-variant',
            'hm-font-mono hm-text-title-md hm-tabular-nums hm-text-light-on-surface'
        ));
        grid.appendChild(card(
            'Received', received,
            'hm-bg-light-surface-container-low hm-border-light-outline-variant/50',
            'hm-text-success',
            'hm-font-mono hm-text-title-md hm-tabular-nums hm-text-success'
        ));
        grid.appendChild(card(
            'Outstanding', outstanding,
            'hm-bg-light-secondary-container/60 hm-border-light-secondary/25',
            'hm-text-warning',
            'hm-font-headline hm-text-title-md hm-tabular-nums hm-text-warning'
        ));
        frag.appendChild(grid);

        if (urlPay || urlPdf || urlStatement) {
            var actions = make('div', 'hm-grid hm-grid-cols-2 hm-gap-sm');
            if (urlPay) {
                var pay = make('a', 'genie-action-btn apple-press hm-py-sm hm-px-md hm-rounded-full hm-bg-light-primary hm-text-light-on-primary hm-font-label hm-text-label-md hm-flex hm-items-center hm-justify-center hm-no-underline', 'Record Pay');
                pay.href = urlPay;
                pay.setAttribute('data-toast', 'Opening payment record for ' + name);
                actions.appendChild(pay);
            }
            if (urlPdf) {
                var pdf = make('a', 'genie-action-btn apple-press hm-py-sm hm-px-md hm-rounded-full hm-bg-light-surface-container-low hm-text-light-on-surface hm-border hm-border-light-outline-variant hm-font-label hm-text-label-md hm-flex hm-items-center hm-justify-center hm-no-underline', 'Statement PDF');
                pdf.href = urlPdf;
                pdf.setAttribute('download', 'Statement_' + name.replace(/[^a-zA-Z0-9]+/g, '_') + '.pdf');
                pdf.setAttribute('data-toast', name + ' statement PDF downloaded');
                actions.appendChild(pdf);
            }
            if (urlStatement) {
                var view = make('a', 'genie-action-btn apple-press hm-col-span-2 hm-py-sm hm-px-md hm-rounded-xl hm-bg-light-surface-container-low hm-text-light-on-surface hm-border hm-border-light-outline-variant hm-font-label hm-text-label-md hm-flex hm-items-center hm-justify-center hm-no-underline', 'Open Customer Statement');
                view.href = urlStatement;
                actions.appendChild(view);
            }
            frag.appendChild(actions);
        }
        return frag;
    }

    if (listCard) {
        listCard.addEventListener('click', function (e) {
            var row = e.target && e.target.closest ? e.target.closest('.customer-row') : null;
            if (!row || !listCard.contains(row)) return;
            var name = row.getAttribute('data-name') || 'Customer';
            openGenie(row, 'Customer Statement', name, buildCustomerGenie(row));
        });
    }

    if (genieContent) {
        genieContent.addEventListener('click', function (e) {
            var btn = e.target && e.target.closest ? e.target.closest('.genie-action-btn') : null;
            if (!btn) return;
            var msg = btn.getAttribute('data-toast');
            closeGenie();
            if (msg) showToast(msg);
        });
    }

    /* ---------- Smooth skeleton transition on Back to Dashboard ---------- */
    var btnBackDashboard = q('#btn-back-dashboard');
    var skeletonOverlay = q('#dashboard-skeleton-overlay');
    if (skeletonOverlay) {
        /* Defensive: never show overlay on normal page load (stale CSS/bfcache). */
        skeletonOverlay.hidden = true;
        skeletonOverlay.style.display = 'none';
        skeletonOverlay.classList.remove('is-active');
    }
    if (genieModal) {
        genieModal.hidden = true;
        genieModal.style.display = 'none';
        genieBackdrop.classList.remove('is-open');
        geniePanel.classList.remove('is-open');
        genieOpen = false;
    }
    if (searchInputWrap) {
        searchInputWrap.hidden = true;
        searchInputWrap.style.display = 'none';
    }
    if (btnBackDashboard && skeletonOverlay) {
        var leavingToDashboard = false;
        btnBackDashboard.addEventListener('click', function (e) {
            if (reducedMotion()) return;
            if (leavingToDashboard) { e.preventDefault(); return; }
            e.preventDefault();
            leavingToDashboard = true;
            var targetHref = btnBackDashboard.getAttribute('href');
            skeletonOverlay.hidden = false;
            skeletonOverlay.style.display = 'flex';
            requestAnimationFrame(function () {
                requestAnimationFrame(function () {
                    skeletonOverlay.classList.add('is-active');
                });
            });
            setTimeout(function () {
                window.location.href = targetHref;
            }, 560);
        });
        window.addEventListener('pageshow', function () {
            leavingToDashboard = false;
            skeletonOverlay.classList.remove('is-active');
            skeletonOverlay.hidden = true;
            skeletonOverlay.style.display = 'none';
            if (genieModal) {
                genieBackdrop.classList.remove('is-open');
                geniePanel.classList.remove('is-open');
                genieModal.hidden = true;
                genieModal.style.display = 'none';
                genieOpen = false;
            }
        });
    }
})();
