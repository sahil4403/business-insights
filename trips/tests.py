from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from customers.models import Customer
from labour.models import Labour
from master_data.models import CustomerType

from .models import Trip


class VendorDriverTripCreateTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='vendor-trip-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        customer_type, _ = CustomerType.objects.get_or_create(
            code='VENDOR-TRIP-TEST',
            defaults={'name': 'Vendor Trip Test'},
        )
        self.customer = Customer.objects.create(
            customer_code='VT-001',
            name='Sharma Construction',
            customer_type=customer_type,
            opening_balance=0,
            is_active=True,
        )

    def test_vendor_supply_accepts_option_text_vendor_driver(self):
        option_text_driver = f'{self.customer} Driver'
        response = self.client.post(
            reverse('trips:create'),
            data={
                'trip_date': timezone.localdate().isoformat(),
                'transaction_type': 'VENDOR_SUPPLY',
                'customer': str(self.customer.pk),
                'vehicle_category': 'HYVA',
                'quantity': '1',
                'rate': '0',
                'trip_status': 'COMPLETED',
                'vendor_driver_name': option_text_driver,
                'vendor_driver_count': '1',
            },
        )

        self.assertEqual(response.status_code, 302)
        trip = Trip.objects.get(customer=self.customer)
        self.assertEqual(
            [driver.name for driver in trip.drivers.all()],
            [option_text_driver],
        )
        self.assertTrue(
            Labour.objects.filter(name=option_text_driver).exists()
        )


class VendorDriverTripEditTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='vendor-trip-edit-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        customer_type, _ = CustomerType.objects.get_or_create(
            code='VENDOR-TRIP-EDIT-TEST',
            defaults={'name': 'Vendor Trip Edit Test'},
        )
        self.customer = Customer.objects.create(
            customer_code='VE-001',
            name='Verma Suppliers',
            customer_type=customer_type,
            opening_balance=0,
            is_active=True,
        )
        self.option_text_driver = f'{self.customer} Driver'

    def _make_trip(self):
        return Trip.objects.create(
            trip_date=timezone.localdate(),
            transaction_type='VENDOR_SUPPLY',
            customer=self.customer,
            quantity=1,
            rate=0,
            trip_status='COMPLETED',
        )

    def test_edit_page_shows_linked_vendor_driver(self):
        trip = self._make_trip()
        driver = Labour.objects.create(
            name=self.option_text_driver,
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
            is_vendor=True,
        )
        trip.drivers.add(driver)

        response = self.client.get(reverse('trips:edit', args=[trip.id]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.option_text_driver)

    def test_edit_assigns_vendor_driver_to_old_trip(self):
        trip = self._make_trip()
        response = self.client.post(
            reverse('trips:edit', args=[trip.id]),
            data={
                'trip_date': timezone.localdate().isoformat(),
                'transaction_type': 'VENDOR_SUPPLY',
                'customer': str(self.customer.pk),
                'vehicle_category': 'HYVA',
                'quantity': '1',
                'rate': '0',
                'trip_status': 'COMPLETED',
                'vendor_driver_name': self.option_text_driver,
                'vendor_driver_count': '1',
            },
        )

        self.assertEqual(response.status_code, 302)
        trip.refresh_from_db()
        self.assertEqual(
            [driver.name for driver in trip.drivers.all()],
            [self.option_text_driver],
        )

    def test_edit_save_shows_popup_then_returns_to_origin(self):
        trip = self._make_trip()
        response = self.client.post(
            reverse('trips:edit', args=[trip.id]) + '?next=/trips/',
            data={
                'trip_date': timezone.localdate().isoformat(),
                'transaction_type': 'VENDOR_SUPPLY',
                'customer': str(self.customer.pk),
                'vehicle_category': 'HYVA',
                'quantity': '1',
                'rate': '0',
                'trip_status': 'COMPLETED',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn('updated=1', response['Location'])
        self.assertIn('next=/trips/', response['Location'])

        popup_response = self.client.get(response['Location'])
        self.assertEqual(popup_response.status_code, 200)
        self.assertContains(popup_response, 'id="updated_modal"')
        self.assertContains(popup_response, 'href="/trips/"')

    def test_edit_success_message_reaches_origin_page(self):
        trip = self._make_trip()
        response = self.client.post(
            reverse('trips:edit', args=[trip.id]) + '?next=/trips/',
            data={
                'trip_date': timezone.localdate().isoformat(),
                'transaction_type': 'VENDOR_SUPPLY',
                'customer': str(self.customer.pk),
                'vehicle_category': 'HYVA',
                'quantity': '1',
                'rate': '0',
                'trip_status': 'COMPLETED',
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        messages = [str(message) for message in response.context['messages']]
        self.assertTrue(
            any('updated successfully' in message for message in messages),
            f'success toast missing, got: {messages}',
        )

    def test_edit_keeps_existing_driver_and_adds_vendor_driver(self):
        trip = self._make_trip()
        existing = Labour.objects.create(
            name='Gaju Bhau',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        trip.drivers.add(existing)
        response = self.client.post(
            reverse('trips:edit', args=[trip.id]),
            data={
                'trip_date': timezone.localdate().isoformat(),
                'transaction_type': 'VENDOR_SUPPLY',
                'customer': str(self.customer.pk),
                'vehicle_category': 'HYVA',
                'quantity': '1',
                'rate': '0',
                'trip_status': 'COMPLETED',
                'drivers': [str(existing.pk)],
                'vendor_driver_name': self.option_text_driver,
                'vendor_driver_count': '1',
            },
        )

        self.assertEqual(response.status_code, 302)
        trip.refresh_from_db()
        self.assertEqual(
            sorted(driver.name for driver in trip.drivers.all()),
            sorted(['Gaju Bhau', self.option_text_driver]),
        )


    def test_outward_edit_keeps_linked_vendor_driver(self):
        vendor_driver = Labour.objects.create(
            name=f'{self.customer} Driver',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
            is_vendor=True,
        )
        trip = Trip.objects.create(
            trip_date=timezone.localdate(),
            transaction_type='CUSTOMER_DELIVERY',
            customer=self.customer,
            quantity=1,
            rate=100,
            trip_status='COMPLETED',
        )
        trip.drivers.add(vendor_driver)
        response = self.client.post(
            reverse('trips:edit', args=[trip.id]),
            data={
                'trip_date': timezone.localdate().isoformat(),
                'transaction_type': 'CUSTOMER_DELIVERY',
                'customer': str(self.customer.pk),
                'destination': 'New Place',
                'vehicle_category': 'HYVA',
                'quantity': '1',
                'rate': '100',
                'trip_status': 'COMPLETED',
                'drivers': [str(vendor_driver.pk)],
            },
        )

        self.assertEqual(response.status_code, 302)
        trip.refresh_from_db()
        self.assertEqual(
            [driver.name for driver in trip.drivers.all()],
            [vendor_driver.name],
        )
        self.assertEqual(trip.destination, 'New Place')


class PaymentDeleteResilienceTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='payment-delete-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)

    def test_missing_payment_delete_redirects_instead_of_404(self):
        url = reverse('trips:payment_delete', args=[999999]) + '?next=/trips/'

        get_response = self.client.get(url)
        post_response = self.client.post(url)

        self.assertEqual(get_response.status_code, 302)
        self.assertEqual(get_response['Location'], '/trips/')
        self.assertEqual(post_response.status_code, 302)
        self.assertEqual(post_response['Location'], '/trips/')

    def test_valid_payment_delete_still_works(self):
        customer_type, _ = CustomerType.objects.get_or_create(
            code='PAY-DEL-TEST',
            defaults={'name': 'Pay Delete Test'},
        )
        customer = Customer.objects.create(
            customer_code='PD-001',
            name='Pay Delete Customer',
            customer_type=customer_type,
            opening_balance=0,
            is_active=True,
        )
        trip = Trip.objects.create(
            trip_date=timezone.localdate(),
            transaction_type='CUSTOMER_DELIVERY',
            customer=customer,
            quantity=1,
            rate=100,
            trip_status='COMPLETED',
        )
        payment = trip.payments.create(
            payment_date=timezone.localdate(),
            amount=100,
            payment_type='RECEIVED',
        )

        response = self.client.post(
            reverse('trips:payment_delete', args=[payment.id]) + '?next=/trips/'
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/trips/')
        self.assertFalse(
            trip.payments.filter(pk=payment.id).exists()
        )


class TripPaymentPrefetchTest(TestCase):
    def test_received_uses_prefetched_payments_without_extra_queries(self):
        trip = Trip.objects.create(
            trip_date=timezone.localdate(),
            transaction_type='CUSTOMER_DELIVERY',
            quantity=1,
            rate=100,
            trip_status='COMPLETED',
        )
        trip.payments.create(
            payment_date=timezone.localdate(),
            amount=40,
            payment_type='RECEIVED',
        )

        trip = Trip.objects.prefetch_related('payments').get(pk=trip.pk)
        with self.assertNumQueries(0):
            received = trip.total_received
            outstanding = trip.outstanding_amount
            status = trip.calculated_payment_status

        self.assertEqual(received, 40)
        self.assertEqual(outstanding, trip.total_amount - 40)
        self.assertEqual(status, 'PARTIAL')


class TripListPaginationTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='trip-paging-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        for i in range(55):
            Trip.objects.create(
                trip_date=timezone.localdate(),
                transaction_type='CUSTOMER_DELIVERY',
                quantity=1,
                rate=100,
                trip_status='COMPLETED',
            )

    def test_list_paginates_fifty_per_page(self):
        page_one = self.client.get(reverse('trips:list'))
        page_two = self.client.get(reverse('trips:list'), {'page': 2})

        self.assertEqual(page_one.status_code, 200)
        self.assertEqual(page_two.status_code, 200)
        self.assertEqual(page_one.context['page_obj'].paginator.count, 55)
        self.assertEqual(len(page_one.context['page_obj'].object_list), 50)
        self.assertEqual(len(page_two.context['page_obj'].object_list), 5)
        # Summary full filtered set par based hai, page par nahi.
        self.assertEqual(page_one.context['summary']['total_count'], 55)
        self.assertContains(page_one, 'page=2')

    def test_dashboard_caps_trip_records(self):
        for _i in range(50):
            Trip.objects.create(
                trip_date=timezone.localdate(),
                transaction_type='CUSTOMER_DELIVERY',
                quantity=1,
                rate=100,
                trip_status='COMPLETED',
            )
        response = self.client.get(reverse('core:dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['trips']), 100)
        self.assertTrue(response.context['trips_truncated'])


class TripDetailBackUrlTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='trip-back-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.trip = Trip.objects.create(
            trip_date=timezone.localdate(),
            transaction_type='CUSTOMER_DELIVERY',
            quantity=1,
            rate=100,
            trip_status='COMPLETED',
        )
        self.detail_url = reverse('trips:detail', args=[self.trip.pk])
        self.list_url = reverse('trips:list')

    def test_back_skips_payment_form_referer(self):
        response = self.client.get(
            self.detail_url,
            HTTP_REFERER=(
                f'http://testserver/trips/payment/add/'
                f'?next={self.detail_url}'
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['back_url'], self.list_url)

    def test_back_keeps_list_referer(self):
        response = self.client.get(
            self.detail_url,
            HTTP_REFERER=f'http://testserver{self.list_url}',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['back_url'], f'http://testserver{self.list_url}'
        )

    def test_back_prefers_explicit_next(self):
        statement_url = '/ledger/customer/1/'
        response = self.client.get(
            f'{self.detail_url}?next={statement_url}',
            HTTP_REFERER=f'http://testserver/trips/payment/add/',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['back_url'], statement_url)


class TripCreateRedirectTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='trip-create-redirect-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        customer_type, _ = CustomerType.objects.get_or_create(
            code='CREATE-REDIRECT-TEST',
            defaults={'name': 'Create Redirect Test'},
        )
        self.customer = Customer.objects.create(
            customer_code='CR-001',
            name='Redirect Customer',
            customer_type=customer_type,
            opening_balance=0,
            is_active=True,
        )

    def test_create_opens_new_trip_detail_after_popup(self):
        response = self.client.post(
            reverse('trips:create'),
            data={
                'trip_date': timezone.localdate().isoformat(),
                'transaction_type': 'CUSTOMER_DELIVERY',
                'customer': str(self.customer.pk),
                'destination': 'Site A',
                'vehicle_category': 'HYVA',
                'quantity': '2',
                'rate': '100',
                'trip_status': 'COMPLETED',
            },
        )

        self.assertEqual(response.status_code, 302)
        trip = Trip.objects.get(customer=self.customer)
        detail_url = reverse('trips:detail', args=[trip.pk])
        self.assertIn(detail_url, response['Location'])
        self.assertIn('created=1', response['Location'])

        detail_response = self.client.get(response['Location'])
        self.assertEqual(detail_response.status_code, 200)
        self.assertContains(detail_response, 'id="created_modal"')
        self.assertEqual(
            detail_response.context['back_url'], reverse('trips:create')
        )


class QuickDriverCreateTest(TestCase):
    """Add Trip: one-day naya driver naam se — get_or_create + auto-select."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='quick-driver-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        customer_type, _ = CustomerType.objects.get_or_create(
            code='QUICK-DRIVER-TEST',
            defaults={'name': 'Quick Driver Test'},
        )
        self.customer = Customer.objects.create(
            customer_code='QD-001',
            name='Quick Driver Customer',
            customer_type=customer_type,
            opening_balance=0,
            is_active=True,
        )

    def _base_post(self, **over):
        data = {
            'trip_date': timezone.localdate().isoformat(),
            'transaction_type': 'CUSTOMER_DELIVERY',
            'customer': str(self.customer.pk),
            'destination': 'Site Q',
            'vehicle_category': 'HYVA',
            'quantity': '2',
            'rate': '100',
            'trip_status': 'COMPLETED',
        }
        data.update(over)
        return self.client.post(reverse('trips:create'), data=data)

    def test_new_driver_created_and_linked(self):
        response = self._base_post(new_driver_name='One Day Driver', new_driver_count='3')
        self.assertEqual(response.status_code, 302)
        driver = Labour.objects.get(name='One Day Driver')
        self.assertEqual(driver.category, 'HYVA_DRIVER')
        self.assertTrue(driver.is_driver)
        trip = Trip.objects.get(customer=self.customer)
        self.assertIn(driver, trip.drivers.all())
        self.assertEqual(trip.driver_trip_counts.get(str(driver.id)), 3)

    def test_existing_name_reused_no_duplicate(self):
        Labour.objects.create(
            name='Repeat Driver', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE', is_driver=True,
        )
        before = Labour.objects.filter(name__iexact='repeat driver').count()
        response = self._base_post(new_driver_name='repeat DRIVER')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Labour.objects.filter(name__iexact='repeat driver').count(), before)

    def test_tractor_maps_tractor_category(self):
        response = self._base_post(
            new_driver_name='Tractor Temp', vehicle_category='TRACTOR',
            drivers=[str(d.pk) for d in Labour.objects.filter(category='TRACTOR', is_active=True)[:1]],
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Labour.objects.get(name='Tractor Temp').category, 'TRACTOR')

    def test_existing_tractor_driver_still_blocked_on_hyva(self):
        Labour.objects.create(
            name='Ankush Bhau', category='TRACTOR',
            is_active=True, status='ACTIVE', is_driver=True,
        )
        response = self._base_post(
            new_driver_name='Ankush Bhau', vehicle_category='HYVA',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Trip.objects.filter(customer=self.customer).count(), 0)

    def test_quick_driver_flagged_and_reusable(self):
        self._base_post(new_driver_name='Flag Check', new_driver_count='2')
        drv = Labour.objects.get(name='Flag Check')
        self.assertTrue(drv.is_one_day)
        # Dobara use: picker me dikhe (Trips), duplicate na bane.
        before = Labour.objects.filter(name__iexact='flag check').count()
        self._base_post(new_driver_name='flag CHECK')
        self.assertEqual(Labour.objects.filter(name__iexact='flag check').count(), before)
        from trips.forms import TripForm
        form = TripForm()
        self.assertIn(drv, form.fields['drivers'].queryset)


class TripCleanNoneGuardTest(TestCase):
    """Trip.clean()/save() must tolerate None quantity/rate (form-invalid path)."""

    def _trip(self, **overrides):
        defaults = {'trip_date': timezone.localdate()}
        defaults.update(overrides)
        return Trip(**defaults)

    def test_clean_with_none_quantity_and_rate_does_not_raise(self):
        trip = self._trip()
        trip.clean()

    def test_clean_with_none_rate_does_not_raise(self):
        trip = self._trip(quantity=Decimal('2.00'))
        trip.clean()

    def test_clean_with_zero_quantity_raises_validation_error(self):
        trip = self._trip(quantity=Decimal('0'))
        with self.assertRaises(ValidationError):
            trip.clean()

    def test_clean_with_negative_quantity_raises_validation_error(self):
        trip = self._trip(quantity=Decimal('-1'))
        with self.assertRaises(ValidationError):
            trip.clean()

    def test_clean_with_negative_rate_raises_validation_error(self):
        trip = self._trip(quantity=Decimal('1'), rate=Decimal('-1'))
        with self.assertRaises(ValidationError):
            trip.clean()

    def test_clean_with_valid_values_does_not_raise(self):
        trip = self._trip(quantity=Decimal('2'), rate=Decimal('100'))
        trip.clean()

    def test_save_with_none_quantity_and_rate_raises_integrity_not_typeerror(self):
        trip = self._trip()
        with self.assertRaises(IntegrityError):
            trip.save()


class TripCreateMissingQuantityTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='trip-missing-q-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)

    def test_create_without_quantity_returns_form_error_not_500(self):
        response = self.client.post(
            reverse('trips:create'),
            data={
                'trip_date': timezone.localdate().isoformat(),
                'transaction_type': 'CUSTOMER_DELIVERY',
                'quantity': '',
                'trip_status': 'COMPLETED',
            },
        )
        self.assertEqual(response.status_code, 200)


class TripEditMissingQuantityTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='trip-edit-missing-q-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)

    def test_edit_without_quantity_returns_form_error_not_500(self):
        trip = Trip.objects.create(
            trip_date=timezone.localdate(),
            quantity=Decimal('1'),
            rate=Decimal('0'),
            trip_status='COMPLETED',
        )
        response = self.client.post(
            reverse('trips:edit', args=[trip.id]),
            data={
                'trip_date': timezone.localdate().isoformat(),
                'transaction_type': 'CUSTOMER_DELIVERY',
                'quantity': '',
                'trip_status': 'COMPLETED',
            },
        )
        self.assertEqual(response.status_code, 200)


class TripCreateValidationMatrixTest(TestCase):
    """Create: khali/0/negative/valid — 500 kabhi nahi, sahi response."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='trip-create-matrix-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        customer_type, _ = CustomerType.objects.get_or_create(
            code='TRIP-CREATE-MATRIX',
            defaults={'name': 'Trip Create Matrix'},
        )
        self.customer = Customer.objects.create(
            customer_code='TCM-001',
            name='Create Matrix Customer',
            customer_type=customer_type,
            opening_balance=0,
            is_active=True,
        )

    def _post(self, **over):
        data = {
            'trip_date': timezone.localdate().isoformat(),
            'transaction_type': 'CUSTOMER_DELIVERY',
            'customer': str(self.customer.pk),
            'vehicle_category': 'HYVA',
            'quantity': '2',
            'rate': '100',
            'trip_status': 'COMPLETED',
        }
        data.update(over)
        return self.client.post(reverse('trips:create'), data=data)

    def _form_errors(self, response):
        return str(response.context['form'].errors)

    def test_khali_quantity_shows_form_error(self):
        response = self._post(quantity='')
        self.assertEqual(response.status_code, 200)
        self.assertIn('This field is required', self._form_errors(response))

    def test_zero_quantity_shows_form_error(self):
        response = self._post(quantity='0')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Quantity must be greater than zero', self._form_errors(response))

    def test_negative_quantity_shows_form_error(self):
        response = self._post(quantity='-1')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Quantity must be greater than zero', self._form_errors(response))

    def test_negative_rate_shows_form_error(self):
        response = self._post(rate='-50')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Rate cannot be negative', self._form_errors(response))

    def test_khali_rate_defaults_to_zero_and_creates(self):
        response = self._post(rate='')
        self.assertEqual(response.status_code, 302)
        trip = Trip.objects.get(customer=self.customer)
        self.assertEqual(trip.rate, Decimal('0'))
        self.assertEqual(trip.quantity, Decimal('2'))
        self.assertEqual(trip.total_amount, Decimal('0'))

    def test_zero_rate_creates(self):
        response = self._post(rate='0')
        self.assertEqual(response.status_code, 302)
        trip = Trip.objects.get(customer=self.customer)
        self.assertEqual(trip.total_amount, Decimal('0'))

    def test_valid_trip_creates(self):
        response = self._post()
        self.assertEqual(response.status_code, 302)
        trip = Trip.objects.get(customer=self.customer)
        self.assertEqual(trip.quantity, Decimal('2'))
        self.assertEqual(trip.rate, Decimal('100'))
        self.assertEqual(trip.total_amount, Decimal('200'))


class TripEditValidationMatrixTest(TestCase):
    """Edit: khali/0/negative/valid — 500 kabhi nahi, sahi response."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='trip-edit-matrix-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        customer_type, _ = CustomerType.objects.get_or_create(
            code='TRIP-EDIT-MATRIX',
            defaults={'name': 'Trip Edit Matrix'},
        )
        self.customer = Customer.objects.create(
            customer_code='TEM-001',
            name='Edit Matrix Customer',
            customer_type=customer_type,
            opening_balance=0,
            is_active=True,
        )
        self.trip = Trip.objects.create(
            trip_date=timezone.localdate(),
            transaction_type='CUSTOMER_DELIVERY',
            customer=self.customer,
            quantity=Decimal('2'),
            rate=Decimal('100'),
            trip_status='COMPLETED',
        )

    def _post(self, **over):
        data = {
            'trip_date': timezone.localdate().isoformat(),
            'transaction_type': 'CUSTOMER_DELIVERY',
            'customer': str(self.customer.pk),
            'vehicle_category': 'HYVA',
            'quantity': '2',
            'rate': '100',
            'trip_status': 'COMPLETED',
        }
        data.update(over)
        return self.client.post(
            reverse('trips:edit', args=[self.trip.pk]), data=data
        )

    def _form_errors(self, response):
        return str(response.context['form'].errors)

    def test_khali_quantity_shows_form_error(self):
        response = self._post(quantity='')
        self.assertEqual(response.status_code, 200)
        self.assertIn('This field is required', self._form_errors(response))

    def test_zero_quantity_shows_form_error(self):
        response = self._post(quantity='0')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Quantity must be greater than zero', self._form_errors(response))

    def test_negative_quantity_shows_form_error(self):
        response = self._post(quantity='-1')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Quantity must be greater than zero', self._form_errors(response))

    def test_negative_rate_shows_form_error(self):
        response = self._post(rate='-50')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Rate cannot be negative', self._form_errors(response))

    def test_khali_rate_defaults_to_zero_and_updates(self):
        response = self._post(rate='')
        self.assertEqual(response.status_code, 302)
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.rate, Decimal('0'))
        self.assertEqual(self.trip.total_amount, Decimal('0'))

    def test_valid_trip_updates(self):
        response = self._post(quantity='3', rate='150')
        self.assertEqual(response.status_code, 302)
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.quantity, Decimal('3'))
        self.assertEqual(self.trip.rate, Decimal('150'))
        self.assertEqual(self.trip.total_amount, Decimal('450'))
