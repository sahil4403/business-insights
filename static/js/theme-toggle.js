/* ============================================================
   THEME TOGGLE ANIMATION (common — base / customer-report / login)
   Theme logic aur saved preference existing __applyTheme /
   localStorage('sr-theme') par hi rehte hain (har page apna
   inline helper define karta hai) — ye file sirf click par
   600ms circular ink-reveal animation add karti hai.
   View Transitions API + clip-path: circle() from button center.
   Unsupported browser / prefers-reduced-motion = instant flip.
   No library, no scroll movement.
   ============================================================ */
(function () {
    'use strict';

    if (window.__srThemeToggleBound) return;
    window.__srThemeToggleBound = true;

    var STYLE_ID = 'sr-theme-vt-style';

    /* Default View Transition cross-fade band karo — sirf humara
       clip-path circle animation chalega (old snapshot opaque neeche,
       new snapshot circle se phailta hua upar). */
    function ensureVtStyle() {
        if (document.getElementById(STYLE_ID)) return;
        var style = document.createElement('style');
        style.id = STYLE_ID;
        style.textContent = '::view-transition-old(root),::view-transition-new(root){animation:none !important;}';
        document.head.appendChild(style);
    }

    function applyTheme(t) {
        if (typeof window.__applyTheme === 'function') {
            window.__applyTheme(t);
            return;
        }
        if (t !== 'dark' && t !== 'light') t = 'light';
        document.documentElement.setAttribute('data-theme', t);
        try { localStorage.setItem('sr-theme', t); } catch (e) {}
    }

    function toggleAnimated(btn) {
        var next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';

        var reduced = false;
        try { reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches; } catch (e) {}

        if (reduced || typeof document.startViewTransition !== 'function') {
            applyTheme(next);
            return;
        }

        var rect = btn ? btn.getBoundingClientRect() : null;
        var cx = rect ? rect.left + rect.width / 2 : window.innerWidth / 2;
        var cy = rect ? rect.top + rect.height / 2 : window.innerHeight / 2;
        var radius = Math.hypot(
            Math.max(cx, window.innerWidth - cx),
            Math.max(cy, window.innerHeight - cy)
        );

        ensureVtStyle();

        var transition;
        try {
            transition = document.startViewTransition(function () {
                applyTheme(next);
            });
        } catch (e) {
            applyTheme(next);
            return;
        }

        if (transition && transition.ready && typeof transition.ready.then === 'function') {
            transition.ready.then(function () {
                try {
                    document.documentElement.animate([
                        { clipPath: 'circle(0px at ' + cx + 'px ' + cy + 'px)' },
                        { clipPath: 'circle(' + radius + 'px at ' + cx + 'px ' + cy + 'px)' }
                    ], {
                        duration: 600,
                        easing: 'ease-in-out',
                        pseudoElement: '::view-transition-new(root)'
                    });
                } catch (e) {}
            }).catch(function () {});
        }
        if (transition && transition.finished && typeof transition.finished.catch === 'function') {
            transition.finished.catch(function () {});
        }
    }

    function closestThemeButton(node) {
        while (node && node !== document) {
            if (node.classList && node.classList.contains('theme-toggle-btn')) return node;
            if (node.getAttribute && node.getAttribute('aria-label') === 'Toggle dark mode') return node;
            node = node.parentNode;
        }
        return null;
    }

    /* Capture phase: inline onclick="__toggleTheme()" se pehle intercept
       karo taaki double-toggle na ho — asal flip animated path se hi hoga. */
    document.addEventListener('click', function (e) {
        var btn = e.target ? closestThemeButton(e.target) : null;
        if (!btn) return;
        e.preventDefault();
        e.stopPropagation();
        toggleAnimated(btn);
    }, true);
})();
