import html
import re
from decimal import Decimal
from core.money import format_inr, EXCEL_INR_FORMAT_2, EXCEL_INR_FORMAT_0, EXCEL_NUMBER_FORMAT_2, EXCEL_NUMBER_FORMAT_0
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from customers.models import Customer
from master_data.models import CustomerType
from trips.models import Trip


class CustomerSortReturnTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='sort-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        customer_type, _ = CustomerType.objects.get_or_create(
            code='SORT-TEST',
            defaults={'name': 'Sort Test'},
        )
        self.alpha = Customer.objects.create(
            customer_code='SORT-ALPHA',
            name='Alpha Customer',
            customer_type=customer_type,
            opening_balance=Decimal('100.00'),
            is_active=True,
        )
        self.beta = Customer.objects.create(
            customer_code='SORT-BETA',
            name='Beta Customer',
            customer_type=customer_type,
            opening_balance=Decimal('200.00'),
            is_active=True,
        )
        self.list_path = reverse('core:customer_report')
        self.sorted_list_path = f'{self.list_path}?sort=asc'

    def test_view_statement_preserves_customer_name_sort_on_back(self):
        list_response = self.client.get(self.sorted_list_path)

        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(
            [row['customer_name'] for row in list_response.context['customer_rows']],
            ['Alpha Customer', 'Beta Customer'],
        )

        statement_hrefs = re.findall(
            r'/ledger/customer/\d+/\?next=[^"\s<>]+',
            html.unescape(list_response.content.decode()),
        )
        self.assertTrue(
            statement_hrefs,
            'View Statement links must carry the sorted Customers URL as next',
        )

        statement_response = self.client.get(statement_hrefs[0])
        self.assertEqual(statement_response.status_code, 200)
        self.assertEqual(
            statement_response.content.decode().count(
                f'href="{self.sorted_list_path}"'
            ),
            2,
        )


class VendorSupplyBalanceTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='vendor-balance-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        customer_type, _ = CustomerType.objects.get_or_create(
            code='VENDOR-BAL-TEST',
            defaults={'name': 'Vendor Balance Test'},
        )
        self.customer = Customer.objects.create(
            customer_code='VB-001',
            name='Inward Vendor',
            customer_type=customer_type,
            opening_balance=Decimal('0.00'),
            is_active=True,
        )
        self.trip = Trip.objects.create(
            trip_date=timezone.localdate(),
            transaction_type='VENDOR_SUPPLY',
            customer=self.customer,
            quantity=2,
            rate=500,
            trip_status='COMPLETED',
        )

    def test_vendor_supply_reduces_outstanding(self):
        response = self.client.get(
            reverse('core:customer_report'),
            {'search': 'Inward Vendor'},
        )

        self.assertEqual(response.status_code, 200)
        rows = response.context['customer_rows']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['total_revenue'], Decimal('-1000.00'))
        self.assertEqual(rows[0]['total_received'], Decimal('0.00'))
        self.assertEqual(rows[0]['total_outstanding'], Decimal('-1000.00'))

    def test_vendor_supply_shows_as_credit_in_statement(self):
        response = self.client.get(
            reverse('ledger:customer_statement', args=[self.customer.id])
        )

        self.assertEqual(response.status_code, 200)
        transactions = response.context['transactions']
        vendor_rows = [t for t in transactions if t['type'] == 'VENDOR_SUPPLY']
        self.assertEqual(len(vendor_rows), 1)
        self.assertEqual(vendor_rows[0]['debit'], Decimal('0.00'))
        self.assertEqual(vendor_rows[0]['credit'], Decimal('1000.00'))
        self.assertEqual(response.context['closing_balance'], Decimal('-1000.00'))

    def test_vendor_supply_has_no_pay_button_in_statement(self):
        outward = Trip.objects.create(
            trip_date=timezone.localdate(),
            transaction_type='CUSTOMER_DELIVERY',
            customer=self.customer,
            quantity=1,
            rate=500,
            trip_status='COMPLETED',
        )
        response = self.client.get(
            reverse('ledger:customer_statement', args=[self.customer.id])
        )

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        # Outward sale keeps its Pay action (mobile + desktop markup)...
        self.assertContains(response, f'Pay ')
        self.assertContains(response, f'{outward.outstanding_amount:,.0f}')
        # ...but the inward vendor row must not offer Pay (2 Pay actions = mobile+desktop for outward only).
        self.assertEqual(content.count('class="stmt-act is-primary"'), 2)


class CustomerMobileUiTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='mobile-ui-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        customer_type, _ = CustomerType.objects.get_or_create(
            code='MOBILE-UI-TEST',
            defaults={'name': 'Mobile UI Test'},
        )
        Customer.objects.create(
            customer_code='MOB-ALPHA',
            name='Alpha Customer',
            customer_type=customer_type,
            opening_balance=Decimal('100.00'),
            is_active=True,
        )
        Customer.objects.create(
            customer_code='MOB-BETA',
            name='Beta Customer',
            customer_type=customer_type,
            opening_balance=Decimal('200.00'),
            is_active=True,
        )
        self.list_path = reverse('core:customer_report')

    def test_mobile_sort_dropdown_with_selected(self):
        response = self.client.get(f'{self.list_path}?sort=desc')

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('id="mobile-sort"', content)
        self.assertIn(
            f'<option value="{response.context["sort_desc_url"]}" selected>',
            content,
        )
        self.assertIn(
            f'<option value="{response.context["sort_asc_url"]}" >',
            content,
        )

    def test_overdue_pill_count(self):
        response = self.client.get(self.list_path)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['overdue_count'], 2)
        self.assertContains(response, '2 Overdue')

    def test_search_keeps_sort_param(self):
        response = self.client.get(f'{self.list_path}?sort=asc')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="sort" value="asc"')

    def test_mobile_cards_have_initials(self):
        response = self.client.get(self.list_path)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '>AC<')
        self.assertContains(response, '>BC<')

    def test_mobile_back_is_icon_only(self):
        response = self.client.get(self.list_path)

        self.assertEqual(response.status_code, 200)
        # Mobile V2 uses a labeled pill in the hero card; keep back target explicit.
        self.assertContains(response, 'id="btn-back-dashboard"')
        self.assertContains(response, 'Back to Dashboard')


class QuickAddCustomerTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='quick-add-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)

    def test_quick_add_returns_usable_customer(self):
        from customers.models import Customer

        response = self.client.post(
            reverse('core:quick_add_customer'),
            data={'name': 'Instant Customer', 'mobile': '', 'city': ''},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload['success'])
        customer = Customer.objects.get(pk=payload['id'])
        self.assertTrue(customer.is_active)
        self.assertEqual(customer.name, 'Instant Customer')
        # Trip form me turant select ho sake (fresh queryset me mile).
        from trips.forms import TripForm
        form = TripForm()
        self.assertIn(
            customer.pk,
            list(form.fields['customer'].queryset.values_list('pk', flat=True)),
        )


class DesktopNavNoOverflowTest(TestCase):
    """Top navbar original design + bina visible scrollbar line ke.

    Original layout (full text labels, subtitle, max-w-7xl) intact rehta hai.
    Grey line sirf isliye gayab hai kyunki links row par scoped .nav-scroll
    hai (visible scrollbar bar hidden, scroll function barkarar) — page/body
    overflow ko touch nahi karta. Koi icons-only mode nahi.
    """

    def setUp(self):
        user_model = get_user_model()
        self.admin = user_model.objects.create_superuser(
            username='nav-tester',
            password='test-password-123',
            email='nav@test.local',
        )
        self.client.force_login(self.admin)

    def _nav_html(self):
        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.status_code, 200)
        html_text = response.content.decode()
        start = html_text.find('DESKTOP TOP NAV')
        end = html_text.find('</nav>', start)
        return html_text[start:end]

    def test_desktop_nav_original_layout_intact(self):
        nav = self._nav_html()
        # Original container/brand/subtitle wapas
        self.assertIn('max-w-7xl mx-auto px-6 h-16', nav)
        self.assertIn('Shri Raj Construction', nav)
        self.assertIn('Building Materials Supplier', nav)
        # Full text labels plain (koi icons-only hidden span nahi)
        for label in ('Home', 'Customers', 'Trips', 'Labour', 'Payments',
                      'Vehicles', 'Expenses', 'Admin', 'Staff', 'Logout'):
            with self.subTest(label=label):
                self.assertIn(label, nav)
        self.assertNotIn('min-[1400px]:inline', nav)

    def test_nav_links_row_hides_scrollbar_bar_only(self):
        nav = self._nav_html()
        # Scroll function barkarar (narrow screens), sirf bar hidden
        self.assertIn('overflow-x-auto nav-scroll', nav)
        response = self.client.get(reverse('core:dashboard'))
        page = response.content.decode()
        self.assertIn('.nav-scroll::-webkit-scrollbar', page)
        self.assertIn('scrollbar-width: none', page)


class DarkModeToggleTest(TestCase):
    """Dark glass toggle: markup + persistence wiring maujood hona chahiye.

    Theme pure frontend hai (localStorage + data-theme) — koi permission
    ya backend logic change nahi. Light mode default rehta hai.
    """

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='theme-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)

    def test_dark_css_and_prerender_script_present(self):
        html = self.client.get(reverse('core:dashboard')).content.decode()
        self.assertEqual(
            self.client.get(reverse('core:dashboard')).status_code, 200
        )
        # dark-glass.css load hoti hai (light mode par uske rules inert hain)
        self.assertIn('css/dark-glass.css', html)
        # First-paint se pehle theme lagane wali script + default light
        self.assertIn('sr-theme', html)
        self.assertIn("setAttribute('data-theme'", html)

    def test_toggle_buttons_on_home(self):
        html = self.client.get(reverse('core:dashboard')).content.decode()
        # Desktop topnav + Home mobile icon row — dono jagah toggle
        self.assertEqual(html.count('__toggleTheme()'), 2)
        self.assertIn('theme-icon-moon', html)
        self.assertIn('theme-icon-sun', html)
        self.assertIn('Toggle dark mode', html)

    def test_theme_persistence_helpers_present(self):
        html = self.client.get(reverse('core:dashboard')).content.decode()
        self.assertIn('__applyTheme', html)
        self.assertIn("localStorage.setItem('sr-theme'", html)
        self.assertIn('localStorage.getItem', html)

    def test_standalone_pages_follow_theme(self):
        from customers.models import Customer
        from master_data.models import CustomerType

        ct, _ = CustomerType.objects.get_or_create(
            code='THEME-TEST', defaults={'name': 'Theme Test'}
        )
        Customer.objects.create(
            customer_code='THEME-1', name='Theme Customer',
            customer_type=ct, is_active=True,
        )
        for url in (reverse('core:customer_report'),):
            with self.subTest(url=url):
                html = self.client.get(url).content.decode()
                self.assertIn('css/dark-glass.css', html)
                self.assertIn('sr-theme', html)
                self.assertIn('__toggleTheme()', html)
        # Login page anonymous dekhta hai (logged-in redirect hota hai)
        from django.test import Client

        html = Client().get('/login/').content.decode()
        self.assertIn('css/dark-glass.css', html)
        self.assertIn('sr-theme', html)
        self.assertIn('__toggleTheme()', html)


class MysqlBackupDueTest(TestCase):
    def test_due_logic(self):
        import tempfile
        from datetime import date
        from unittest import mock
        from core import backup

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(backup.os.path, 'expanduser', return_value=tmp):
                root = backup.Path(tmp)
                root.mkdir(exist_ok=True)
                self.assertTrue(backup._mysql_backup_due())
                (root / '.last_success').write_text(date.today().isoformat() + 'T08:00:00')
                self.assertFalse(backup._mysql_backup_due())
                (root / '.last_success').unlink()
                (root / '.last_attempt').write_text('x')
                self.assertFalse(backup._mysql_backup_due())
                old = backup.time.time() - 3600
                import os
                os.utime(root / '.last_attempt', (old, old))
                self.assertTrue(backup._mysql_backup_due())


class MotionShellTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='motion-shell-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)

    def test_dashboard_uses_native_motion_and_single_loader(self):
        html = self.client.get(reverse('core:dashboard')).content.decode()
        # Skeleton handoff delay fix: cross-document view transition off.
        self.assertNotIn('@view-transition', html)
        self.assertNotIn('view-transition-name', html)
        self.assertIn('data-reveal-pending', html)
        self.assertNotIn('vendor-motion.js', html)
        self.assertNotIn('page-loader-overlay', html)
        self.assertNotIn('nav-overlay', html)

    def test_login_page_has_css_entrance_only(self):
        self.client.logout()
        html = self.client.get(reverse('authentication:login')).content.decode()
        self.assertNotIn('vendor-motion.js', html)
        self.assertIn('data-anim-pending', html)

    def test_service_worker_does_not_precache_motion_library(self):
        js = self.client.get('/serviceworker.js').content.decode()
        self.assertNotIn('vendor-motion.js', js)

    def test_top_progress_loader_removed_everywhere(self):
        files = [
            Path(settings.BASE_DIR) / 'templates' / 'base.html',
            Path(settings.BASE_DIR) / 'templates' / 'partials' / 'nav_skeleton.html',
            Path(settings.BASE_DIR) / 'core' / 'templates' / 'core' / 'customer_report.html',
            Path(settings.BASE_DIR) / 'static' / 'js' / 'liquid-tabbar.js',
        ]
        for path in files:
            src = path.read_text()
            for needle in ('page-loader', '__showPageLoader', '__hidePageLoader', '__navLoading'):
                self.assertNotIn(needle, src, f'{needle} still present in {path.name}')


class LiquidTabbarPerformanceTest(TestCase):
    def test_no_artificial_nav_delay_or_idle_raf_loop(self):
        js = (Path(settings.BASE_DIR) / 'static' / 'js' / 'liquid-tabbar.js').read_text()
        self.assertNotIn('setTimeout(function () { window.location.href = href;', js)
        self.assertEqual(js.count('requestAnimationFrame(tick)'), 1)


class NavSkeletonHandoffTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='nav-skeleton-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)

    def test_base_pages_embed_skeleton_handoff_once(self):
        html = self.client.get(reverse('core:dashboard')).content.decode()
        self.assertEqual(html.count('window.__beginNavSkeleton = begin'), 1)
        self.assertIn('data-skel-zone', html)
        self.assertIn('sk-zone', html)
        self.assertIn('prefers-reduced-motion: reduce', html)
        self.assertIn('data-no-skeleton', html)
        self.assertIn('liquid-tabbar.js?v=20261222skeleton1', html)
        # Whole-shell takeover is gone — skeleton lives only in data zones.
        self.assertNotIn('is-nav-skeleton', html)
        self.assertNotIn('sk-shell', html)

    def test_customer_report_embeds_skeleton_handoff_once(self):
        html = self.client.get(reverse('core:customer_report')).content.decode()
        self.assertEqual(html.count('window.__beginNavSkeleton = begin'), 1)
        self.assertIn('data-skel-zone', html)
        self.assertIn('liquid-tabbar.js?v=20261222skeleton1', html)
        self.assertNotIn('is-nav-skeleton', html)
        self.assertNotIn('sk-shell', html)

    def test_login_page_stays_without_shell_skeleton(self):
        self.client.logout()
        html = self.client.get(reverse('authentication:login')).content.decode()
        self.assertNotIn('__beginNavSkeleton', html)

    def test_tabbar_hands_off_to_skeleton_before_navigation(self):
        js = (Path(settings.BASE_DIR) / 'static' / 'js' / 'liquid-tabbar.js').read_text()
        call_at = js.find('window.__beginNavSkeleton(href)')
        nav_at = js.find('window.location.href = href;')
        self.assertGreaterEqual(call_at, 0)
        self.assertGreater(nav_at, call_at)
        self.assertEqual(js.count('window.__beginNavSkeleton(href)'), 1)

    def test_skeleton_skips_downloads_external_and_synthetic_navigation(self):
        src = (Path(settings.BASE_DIR) / 'templates' / 'partials' / 'nav_skeleton.html').read_text()
        for needle in (
            "hasAttribute('download')",
            'data-no-skeleton',
            'export|download|format',
            'u.origin !== location.origin',
            "linkTarget.toLowerCase() !== '_self'",
            "formTarget.toLowerCase() !== '_self'",
            'e.isTrusted === false',
        ):
            self.assertIn(needle, src)

    def test_programmatic_internal_navigation_requests_skeleton_before_nav(self):
        hooks = {
            'trips/templates/trips/trip_list.html': (
                'window.__beginNavSkeleton(location.href);',
                'HTMLFormElement.prototype.submit.call(form);',
            ),
            'labour/templates/labour/settlement_form.html': (
                'if (window.__beginNavSkeleton) window.__beginNavSkeleton(url);',
                'window.location.href = url;',
            ),
            'core/templates/core/dashboard.html': (
                'if (window.__beginNavSkeleton) window.__beginNavSkeleton(url);',
                'window.location.href = url;',
            ),
            'ledger/templates/ledger/customer_statement.html': (
                'if (window.__beginNavSkeleton) window.__beginNavSkeleton(location.href);',
                'form.submit();',
            ),
        }
        for rel, (hook, nav) in hooks.items():
            src = (Path(settings.BASE_DIR) / rel).read_text()
            hook_at = src.find(hook)
            nav_at = src.find(nav, hook_at)
            self.assertGreaterEqual(hook_at, 0, f'missing skeleton hook in {rel}')
            self.assertGreater(nav_at, hook_at, f'{rel} hook must precede navigation')

    def test_service_worker_precaches_current_tabbar_script(self):
        js = self.client.get('/serviceworker.js').content.decode()
        self.assertIn('liquid-tabbar.js?v=20261222skeleton1', js)
        self.assertIn('bizinsights-v20261223.1', js)

    def test_skeleton_marks_instant_handoff_and_pages_skip_entrance_motion(self):
        skeleton = (Path(settings.BASE_DIR) / 'templates' / 'partials' / 'nav_skeleton.html').read_text()
        self.assertIn("sessionStorage.setItem('__sr_instant_nav'", skeleton)
        dashboard = self.client.get(reverse('core:dashboard')).content.decode()
        report = self.client.get(reverse('core:customer_report')).content.decode()
        for html in (dashboard, report):
            self.assertIn("sessionStorage.getItem('__sr_instant_nav'", html)
            self.assertIn('sessionStorage.removeItem(\'__sr_instant_nav\')', html)
            self.assertNotIn('@view-transition', html)

    def test_skeleton_only_skeletonizes_marked_data_zones_in_place(self):
        src = (Path(settings.BASE_DIR) / 'templates' / 'partials' / 'nav_skeleton.html').read_text()
        for needle in (
            'data-skel-zone',
            'sk-zone',
            'is-skeletonized',
            'cloneNode(true)',
            "classList.remove('is-skeletonized')",
        ):
            self.assertIn(needle, src)
        # No full-screen / whole-shell overlay fallback.
        for forbidden in (
            '#app-shell.is-nav-skeleton',
            'position: fixed',
            '100vh',
            '62vh',
            'skeletonHTML(type)',
            'typeFor(u)',
            'sk-shell',
        ):
            self.assertNotIn(forbidden, src)

    def test_pages_mark_their_own_data_zones_for_skeletons(self):
        base = Path(settings.BASE_DIR)
        cases = {
            'core/templates/core/dashboard.html': ['id="dashTripScroll"', 'data-skel-zone'],
            'core/templates/core/customer_report.html': ['cr-table-wrap', 'data-skel-zone'],
            'trips/templates/trips/trip_list.html': ['tripsTableContainer', 'tripMobileScroll', 'data-skel-zone'],
            'core/templates/core/payment_report.html': ['payScrollBox', 'data-skel-zone'],
            'core/templates/core/vehicle_report.html': ['data-skel-zone'],
            'core/templates/core/overdue_reminders.html': ['data-skel-zone'],
            'ledger/templates/ledger/customer_statement.html': ['data-skel-zone'],
            'ledger/templates/expenses/dashboard.html': ['data-skel-zone'],
            'ledger/templates/expenses/expense_list.html': ['data-skel-zone'],
            'labour/templates/labour/labour_list.html': ['data-skel-zone'],
            'labour/templates/labour/labour_summary.html': ['data-skel-zone'],
            'labour/templates/labour/daily_activity.html': ['data-skel-zone'],
            'authentication/templates/authentication/staff_manage.html': ['data-skel-zone'],
            'trips/templates/trips/trip_detail.html': ['data-skel-zone'],
            'trips/templates/trips/trip_create.html': ['id="trip-form"', 'data-skel-zone'],
        }
        for rel, needles in cases.items():
            src = (base / rel).read_text()
            for needle in needles:
                self.assertIn(needle, src, f'{needle} missing in {rel}')
            self.assertIn('data-skel-zone', src, f'no skeleton data zone in {rel}')

    def test_service_worker_has_fresh_prefetch_cache_and_navigation_fast_path(self):
        js = self.client.get('/serviceworker.js').content.decode()
        for needle in (
            'PREFETCH_CACHE',
            'PREFETCH_TTL_MS',
            'prefetchInflight',
            "request.headers.get('X-SR-Prefetch') === '1'",
            "request.mode === 'navigate'",
            'servePrefetched',
            'response.redirected',
            "headers.delete('Vary')",
            "headers.delete('Set-Cookie')",
            "headers.set('X-SR-Prefetched-At'",
            "caches.delete(PREFETCH_CACHE)",
            '!name.startsWith(`${CACHE_VERSION}-`)',
        ):
            self.assertIn(needle, js)
        # Navigation fast path must run before networkFirst + SPA prefetch
        # script must call SW-backed fetch instead of link rel=prefetch.
        for rel in ('templates/base.html', 'core/templates/core/customer_report.html'):
            src = (Path(settings.BASE_DIR) / rel).read_text()
            self.assertIn("headers: { 'X-SR-Prefetch': '1' }", src)
            self.assertIn("addEventListener('pointerdown', fromEvent, true)", src)
            self.assertNotIn("<link rel=\"prefetch\"", src)
            self.assertNotIn("l.rel = 'prefetch'", src)
