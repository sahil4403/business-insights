import csv
from datetime import date
from decimal import Decimal
from core.money import format_inr, EXCEL_INR_FORMAT_2, EXCEL_INR_FORMAT_0, EXCEL_NUMBER_FORMAT_2, EXCEL_NUMBER_FORMAT_0
from io import BytesIO, StringIO

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from openpyxl import load_workbook

from .models import Labour, LabourAdvance, LabourDriverPayment, LabourExtraPayment, LabourHoliday, LabourRozi, LabourTripGroup
from .views import _labour_statement_for_period, _labour_type_label


class MistriStatementTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='mistri-statement-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.mistri = Labour.objects.create(
            name='Raju Bhau',
            category='MISTRI',
            sub_category='MISTRI',
            base_daily_rate=Decimal('500.00'),
            is_active=True,
            status='ACTIVE',
        )
        self.day_full = date(2026, 9, 10)
        self.day_half = date(2026, 9, 9)
        LabourRozi.objects.create(
            labour=self.mistri, date=self.day_full, day_type='FULL',
        )
        LabourRozi.objects.create(
            labour=self.mistri, date=self.day_half, day_type='HALF',
        )
        LabourExtraPayment.objects.create(
            labour=self.mistri, date=self.day_full, amount=Decimal('100.00'),
        )
        LabourAdvance.objects.create(
            labour=self.mistri, date=self.day_full, amount=Decimal('200.00'),
        )
        self.period_start = date(2026, 9, 1)
        self.period_end = date(2026, 9, 14)

    def test_statement_has_rozi_breakdown_per_day(self):
        st = _labour_statement_for_period(
            self.mistri, self.period_start, self.period_end,
        )

        rozi = st['rozi_by_date'][self.day_full]
        self.assertEqual(rozi['day_type'], 'FULL')
        self.assertEqual(rozi['day_label'], 'Full Day')
        self.assertEqual(rozi['rate'], Decimal('800'))
        self.assertEqual(rozi['amount'], Decimal('800'))

        half = st['rozi_by_date'][self.day_half]
        self.assertEqual(half['day_label'], 'Half Day')
        self.assertEqual(half['amount'], Decimal('400'))

        self.assertEqual(st['rozi_total'], Decimal('1200'))

    def test_labour_summary_counts_present(self):
        # Mistri rozi day-type counts statement me jane chahiye (PDF box).
        st = _labour_statement_for_period(
            self.mistri, date(2026, 9, 1), date(2026, 9, 14),
        )
        self.assertEqual(st['rozi_day_counts']['FULL'], 1)
        self.assertEqual(st['rozi_day_counts']['HALF'], 1)
        self.assertEqual(st['rozi_day_counts']['ONE_HALF'], 0)
        response = self.client.get(
            reverse('labour:statement_export', args=[self.mistri.id]),
            {'from_date': '2026-09-01', 'to_date': '2026-09-14', 'export': 'pdf'},
        )
        self.assertEqual(response.status_code, 200)

    def test_type_label_shows_mistri_roles(self):
        self.assertEqual(_labour_type_label(self.mistri), 'Mistri')
        helper = Labour.objects.create(
            name='Helper Lal',
            category='MISTRI',
            sub_category='HELPER',
            base_daily_rate=Decimal('500.00'),
            is_active=True,
            status='ACTIVE',
        )
        self.assertEqual(_labour_type_label(helper), 'Mistri Helper')
        driver = Labour.objects.create(
            name='Gaju Bhau',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        self.assertEqual(_labour_type_label(driver), 'Hyva Driver')

    def test_pdf_export_works_for_mistri(self):
        from io import BytesIO

        from pypdf import PdfReader

        response = self.client.get(
            reverse('labour:statement_export', args=[self.mistri.id]),
            {'from_date': '2026-09-01', 'to_date': '2026-09-14'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        text = '\n'.join(
            (page.extract_text() or '') for page in PdfReader(BytesIO(response.content)).pages
        )
        self.assertIn('LABOUR SUMMARY', text)
        self.assertIn('Half Day', text)
        self.assertIn('Full Day', text)
        self.assertIn('One & Half Day', text)

    def test_excel_export_shows_day_type_rows_for_mistri(self):
        response = self.client.get(
            reverse('labour:statement_export', args=[self.mistri.id]),
            {
                'from_date': '2026-09-01',
                'to_date': '2026-09-14',
                'export': 'excel',
            },
        )
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(filename=BytesIO(response.content), read_only=True)
        rows = [
            [cell.value for cell in row]
            for row in workbook.active.iter_rows()
        ]
        values = [cell for row in rows for cell in row]
        self.assertIn('Day Type', values)
        self.assertIn('Full Day', values)
        self.assertIn('Half Day', values)
        # Rate ek baar top par, har line me nahi.
        self.assertNotIn('Rate', values)
        self.assertTrue(
            any(
                isinstance(cell, str)
                and 'Full Day' in cell
                and 'Half Day' in cell
                and 'Overtime' in cell
                for cell in values
            ),
            'rate info line missing from mistri sheet',
        )
        # TOTAL net hona chahiye: Rozi + Extra - Advance = 1200 + 100 - 200.
        header = next(
            row for row in rows
            if 'Day Type' in row
        )
        total_row = next(row for row in rows if 'TOTAL' in row)
        total_col = header.index('Total ₹')
        rozi_col = header.index('Rozi ₹')
        self.assertEqual(total_row[rozi_col], 1200)
        self.assertEqual(total_row[total_col], 1100)

    def test_excel_export_dates_ascending_for_mistri(self):
        response = self.client.get(
            reverse('labour:statement_export', args=[self.mistri.id]),
            {
                'from_date': '2026-09-01',
                'to_date': '2026-09-14',
                'export': 'excel',
            },
        )

        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(filename=BytesIO(response.content), read_only=True)
        rows = [
            [cell.value for cell in row]
            for row in workbook.active.iter_rows()
        ]
        header_idx = next(
            idx for idx, row in enumerate(rows)
            if 'Day Type' in row
        )
        date_col = rows[header_idx].index('Date')
        data_dates = [
            row[date_col] for row in rows[header_idx + 1:]
            if row[date_col] and row[date_col] != 'TOTAL'
        ]
        self.assertEqual(data_dates, ['09-Sep-2026', '10-Sep-2026'])

    def test_pdf_mistri_rows_ascending(self):
        from core.pdf_utils import get_pdf_styles, get_registered_font
        from .views import _rozi_entries_data

        st = _labour_statement_for_period(
            self.mistri, self.period_start, self.period_end,
        )
        styles = get_pdf_styles(get_registered_font())
        data = _rozi_entries_data(st, styles)
        dates = [
            row[0].text for row in data[1:-1]
        ]
        self.assertEqual(dates, ['09-Sep-2026', '10-Sep-2026'])


class HyvaStatementTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='hyva-statement-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.driver = Labour.objects.create(
            name='Gaju Bhau',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        self.group_later = LabourTripGroup.objects.create(
            date=date(2026, 9, 10),
            trip_count=2,
            load_type='FLYASH_HYVA',
        )
        self.group_later.labourers.add(self.driver)
        self.group_earlier = LabourTripGroup.objects.create(
            date=date(2026, 9, 8),
            trip_count=3,
            load_type='WHITE_HYVA',
        )
        self.group_earlier.labourers.add(self.driver)
        LabourExtraPayment.objects.create(
            labour=self.driver, date=date(2026, 9, 9), amount=Decimal('500.00'),
        )
        LabourDriverPayment.objects.create(
            labour=self.driver,
            period_start=date(2026, 9, 1),
            period_end=date(2026, 9, 14),
            amount=Decimal('12000.00'),
        )
        self.period_start = date(2026, 9, 1)
        self.period_end = date(2026, 9, 14)

    def _statement(self):
        return _labour_statement_for_period(
            self.driver, self.period_start, self.period_end,
        )

    def test_hyva_rate_info_shows_each_rate_once(self):
        from .views import _hyva_rate_info

        info = _hyva_rate_info(self._statement())

        self.assertIn('Fly Ash Hyva: ₹ 100', info)
        self.assertIn('White Sand Hyva: ₹ 200', info)
        self.assertEqual(info.count('₹ 100'), 1)
        self.assertEqual(info.count('₹ 200'), 1)

    def test_rate_pairs_split_two_columns(self):
        from .views import _hyva_rate_pairs, _rate_box_rows

        pairs = _hyva_rate_pairs(self._statement())
        rows = _rate_box_rows(pairs)

        self.assertEqual(len(pairs), 2)
        self.assertEqual(rows, [[pairs[0], pairs[1]]])

    def test_mistri_rate_pairs(self):
        from .views import _mistri_rate_pairs, _rate_box_rows

        mistri = Labour.objects.create(
            name='Rate Mistri',
            category='MISTRI',
            sub_category='MISTRI',
            base_daily_rate=Decimal('500.00'),
            is_active=True,
            status='ACTIVE',
        )
        pairs = _mistri_rate_pairs(mistri)
        rows = _rate_box_rows(pairs)

        self.assertEqual(
            [label for label, _rate in pairs],
            ['Full Day', 'Half Day', 'Overtime'],
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(rows[0]), 2)
        self.assertEqual(len(rows[1]), 1)

    def test_compact_cards_wrap_two_per_row(self):
        from core.pdf_utils import build_summary_cards

        table = build_summary_cards(
            [
                {'label': f'C{i}', 'value': f'{format_inr(i)}.00'}
                for i in range(8)
            ],
            columns=2,
            value_size=10.5,
            pad=5,
        )

        self.assertEqual(len(table._cellvalues), 4)
        self.assertTrue(
            all(len(row) == 2 for row in table._cellvalues)
        )

    def test_ordered_day_entries_interleave_ascending(self):
        from .views import _ordered_day_entries

        entries = _ordered_day_entries(self._statement())

        self.assertEqual(
            [
                (kind, item.date if kind == 'group' else item['date'])
                for kind, item in entries
            ],
            [
                ('group', date(2026, 9, 8)),
                ('extra', date(2026, 9, 9)),
                ('group', date(2026, 9, 10)),
            ],
        )

    def test_category_summary_groups_by_load(self):
        from .views import _category_summary

        summary, grand_trips, grand_amount = _category_summary(self._statement())

        self.assertEqual(
            summary,
            [
                ('Hyva (Fly Ash Hyva)', 2, Decimal('200')),
                ('Hyva (White Sand Hyva)', 3, Decimal('600')),
            ],
        )
        self.assertEqual(grand_trips, 5)
        self.assertEqual(grand_amount, Decimal('800'))

    def test_excel_hyva_layout(self):
        response = self.client.get(
            reverse('labour:statement_export', args=[self.driver.id]),
            {
                'from_date': '2026-09-01',
                'to_date': '2026-09-14',
                'export': 'excel',
            },
        )

        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(filename=BytesIO(response.content), read_only=True)
        rows = [
            [cell.value for cell in row]
            for row in workbook.active.iter_rows()
        ]
        values = [cell for row in rows for cell in row]
        # Rate ek baar top par.
        self.assertTrue(
            any(
                isinstance(cell, str) and 'Fly Ash Hyva' in cell and '₹ 200' in cell
                for cell in values
            ),
            'hyva rate info line missing',
        )
        # Bhatta row date-position par (9th, groups ke beech me).
        entries_header_idx = next(
            idx for idx, row in enumerate(rows)
            if 'Description' in row
        )
        summary_idx = next(
            idx for idx, row in enumerate(rows)
            if 'WORK SUMMARY' in row
        )
        date_col = rows[entries_header_idx].index('Date')
        entry_dates = [
            row[date_col]
            for row in rows[entries_header_idx + 1:summary_idx]
            if row[date_col]
        ]
        self.assertEqual(
            entry_dates,
            ['08-Sep-2026', '09-Sep-2026', '10-Sep-2026'],
        )
        # Entries table ka TOTAL row hata diya.
        self.assertNotIn('TOTAL', entry_dates)
        # Category summary + grand total.
        summary_values = [
            cell for row in rows[summary_idx:] for cell in row
        ]
        self.assertIn(800, summary_values)

    def test_payment_summary_rows_split_month_payment(self):
        from .views import _payment_summary_rows

        rows = _payment_summary_rows(self._statement(), 'Total Bhatta')

        self.assertEqual(
            [label for label, _value in rows],
            [
                'Total Earning',
                'Total Bhatta',
                'Month Payment',
                None,
                'Total Income Earned',
                None,
                'Total Advanced',
                'Old Balance',
                'Final Payment',
            ],
        )
        values = dict(
            (label, value) for label, value in rows if label is not None
        )
        self.assertEqual(values['Total Earning'], Decimal('800'))
        self.assertEqual(values['Total Bhatta'], Decimal('500'))
        self.assertEqual(values['Month Payment'], Decimal('12000'))
        self.assertEqual(values['Total Income Earned'], Decimal('13300'))

    def test_payment_summary_without_month_payment(self):
        from .views import _payment_summary_rows

        LabourDriverPayment.objects.all().delete()
        rows = _payment_summary_rows(self._statement(), 'Total Bhatta')

        self.assertEqual(
            [label for label, _value in rows],
            [
                'Total Earning',
                'Total Bhatta',
                None,
                'Total Income Earned',
                None,
                'Total Advanced',
                'Old Balance',
                'Final Payment',
            ],
        )
        values = dict(
            (label, value) for label, value in rows if label is not None
        )
        self.assertEqual(values['Total Income Earned'], Decimal('1300'))

    def test_excel_payment_summary_block(self):
        response = self.client.get(
            reverse('labour:statement_export', args=[self.driver.id]),
            {
                'from_date': '2026-09-01',
                'to_date': '2026-09-14',
                'export': 'excel',
            },
        )

        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(filename=BytesIO(response.content), read_only=True)
        rows = [
            [cell.value for cell in row]
            for row in workbook.active.iter_rows()
        ]
        pay_idx = next(
            idx for idx, row in enumerate(rows)
            if 'PAYMENT SUMMARY' in row
        )
        work_idx = next(
            idx for idx, row in enumerate(rows)
            if 'WORK SUMMARY' in row
        )
        # Payment Summary neeche (stacked), alag section me.
        self.assertGreater(pay_idx, work_idx)
        pay_col = rows[pay_idx].index('PAYMENT SUMMARY')
        self.assertEqual(pay_col, 0)
        pay_labels = [
            row[pay_col] for row in rows[pay_idx + 1:]
            if row[pay_col]
        ]
        self.assertEqual(
            pay_labels,
            [
                'Description',
                'Total Earning',
                'Total Bhatta',
                'Month Payment',
                'Total Income Earned',
                'Total Advanced',
                'Old Balance',
                'Final Payment',
            ],
        )
        pay_values = {
            row[pay_col]: row[pay_col + 1] for row in rows[pay_idx + 1:]
            if row[pay_col] and row[pay_col] != 'Description'
        }
        self.assertEqual(pay_values['Month Payment'], 12000)
        self.assertEqual(pay_values['Total Income Earned'], 13300)

        # Total Advanced amount red me.
        cells = list(workbook.active.iter_rows())
        advanced_row = next(
            row for row in cells
            if row[pay_col].value == 'Total Advanced'
        )
        self.assertEqual(
            advanced_row[pay_col + 1].font.color.rgb, '00DC2626'
        )

        # Final Payment bold.
        cells = list(workbook.active.iter_rows())
        final_row = next(
            row for row in cells
            if row[pay_col].value == 'Final Payment'
        )
        self.assertTrue(final_row[pay_col].font.bold)
        self.assertTrue(final_row[pay_col + 1].font.bold)

    def test_summary_sections_stay_together(self):
        from reportlab.platypus import KeepTogether, PageBreak

        from core.pdf_utils import get_pdf_styles, get_registered_font
        from .views import _summary_flowables

        st = self._statement()
        styles = get_pdf_styles(get_registered_font())
        blocks = _summary_flowables(st, self.driver, styles, get_registered_font())

        # Order: PageBreak, Attendance, Work (KeepTogether), phir Payment flow.
        # Summaries hamesha naye page se shuru hoti hain.
        self.assertEqual(len(blocks), 6)
        self.assertIsInstance(blocks[0], PageBreak)
        self.assertTrue(
            all(isinstance(block, KeepTogether) for block in blocks[1:3])
        )
        self.assertIn('ATTENDANCE', blocks[1]._content[1].text)
        self.assertIn('WORK', blocks[2]._content[1].text)

    def test_pdf_has_no_labour_summary_for_hyva(self):
        from io import BytesIO

        from pypdf import PdfReader

        response = self.client.get(
            reverse('labour:statement_export', args=[self.driver.pk]),
            {'from_date': '2026-09-01', 'to_date': '2026-09-14'},
        )

        self.assertEqual(response.status_code, 200)
        text = '\n'.join(
            (page.extract_text() or '') for page in PdfReader(BytesIO(response.content)).pages
        )
        self.assertNotIn('LABOUR SUMMARY', text)


class TractorStatementTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='tractor-statement-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.labour = Labour.objects.create(
            name='Ankush Bhau',
            category='TRACTOR',
            base_daily_rate=Decimal('450.00'),
            trip_rate=Decimal('450.00'),
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        group = LabourTripGroup.objects.create(
            date=date(2026, 9, 10),
            trip_count=6,
            rate_per_trip=Decimal('450.00'),
        )
        group.labourers.add(self.labour)
        LabourExtraPayment.objects.create(
            labour=self.labour, date=date(2026, 9, 10), amount=Decimal('300.00'),
        )
        LabourAdvance.objects.create(
            labour=self.labour, date=date(2026, 9, 10), amount=Decimal('500.00'),
        )
        self.period_start = date(2026, 9, 1)
        self.period_end = date(2026, 9, 14)

    def _statement(self):
        return _labour_statement_for_period(
            self.labour, self.period_start, self.period_end,
        )

    def test_tractor_entries_have_no_trip_columns(self):
        from core.pdf_utils import get_pdf_styles, get_registered_font
        from .views import _rozi_entries_data

        st = self._statement()
        styles = get_pdf_styles(get_registered_font())
        data = _rozi_entries_data(st, styles, show_day_type=False)

        headers = [cell.text for cell in data[0]]
        self.assertEqual(
            headers,
            ['<b>Date</b>', '<b>Rozi (₹)</b>', '<b>Extra (₹)</b>', '<b>Advance ₹</b>', '<b>Total ₹</b>'],
        )
        # Day earning 2700 + extra 300 - advance 500 = net 2500.
        totals = [cell.text for cell in data[-1]]
        self.assertTrue(any('₹ 2,700.00' in cell for cell in totals))
        self.assertTrue(any('₹ 2,500.00' in cell for cell in totals))

    def test_tractor_rate_info_once_on_top(self):
        from .views import _tractor_rate_info

        info = _tractor_rate_info(self._statement())

        self.assertIn('₹ 450', info)
        self.assertEqual(info.count('₹ 450'), 1)

    def test_tractor_rate_info_describes_hand_and_jcb(self):
        from .views import _tractor_rate_info

        jcb_group = LabourTripGroup.objects.create(
            date=date(2026, 9, 11),
            trip_count=2,
            rate_per_trip=Decimal('100.00'),
            fill_type='JCB',
        )
        jcb_group.labourers.add(self.labour)
        info = _tractor_rate_info(self._statement())

        self.assertIn('Hand Trip: ₹ 450', info)
        self.assertIn('JCB Loading: ₹ 100', info)

    def test_mixed_trip_rates_per_person(self):
        sammer = Labour.objects.create(
            name='Sammer', category='TRACTOR', trip_rate=Decimal('450'),
            is_active=True, status='ACTIVE',
        )
        ram = Labour.objects.create(
            name='Ram', category='TRACTOR', trip_rate=Decimal('500'),
            is_active=True, status='ACTIVE',
        )
        group = LabourTripGroup.objects.create(
            date=date(2026, 12, 12), trip_count=10, rate_per_trip=Decimal('500'),
        )
        group.labourers.set([sammer, ram])
        group.recalc_total()
        group.refresh_from_db()

        self.assertEqual(group.total_amount, Decimal('4750'))
        self.assertEqual(group.amount_for(sammer), Decimal('2250'))
        self.assertEqual(group.amount_for(ram), Decimal('2500'))
        self.assertTrue(group.mixed_trip_rates)

    def test_jcb_fill_trip_rate_is_150_per_trip(self):
        op1 = Labour.objects.create(
            name='Jcb One', category='JCB_OPERATOR',
            is_active=True, status='ACTIVE',
        )
        op2 = Labour.objects.create(
            name='Jcb Two', category='JCB_OPERATOR',
            is_active=True, status='ACTIVE',
        )
        group = LabourTripGroup.objects.create(
            date=date(2026, 12, 12), trip_count=10, rate_per_trip=Decimal('150'),
            fill_type='JCB', load_type='',
        )
        group.labourers.set([op1, op2])
        group.recalc_total()
        group.refresh_from_db()

        self.assertEqual(group.total_amount, Decimal('1500'))
        self.assertEqual(group.amount_for(op1), Decimal('750'))
        self.assertEqual(group.amount_for(op2), Decimal('750'))
        self.assertEqual(group.trip_rate_for(op1), Decimal('150'))

    def test_pre_dec_groups_keep_recorded_amounts(self):
        ravi = Labour.objects.create(
            name='Ravi', category='TRACTOR', trip_rate=Decimal('500'),
            is_active=True, status='ACTIVE',
        )
        shankar = Labour.objects.create(
            name='Shankar', category='TRACTOR', trip_rate=Decimal('500'),
            is_active=True, status='ACTIVE',
        )
        group = LabourTripGroup.objects.create(
            date=date(2026, 11, 30), trip_count=10,
            rate_per_trip=Decimal('450'), fill_type='JCB', load_type='',
        )
        group.labourers.set([ravi, shankar])
        group.refresh_from_db()

        # History freeze: recorded total (10 × 450) ÷ 2, naye rates nahi.
        self.assertEqual(group.total_amount, Decimal('4500'))
        self.assertEqual(group.amount_for(ravi), Decimal('2250'))
        self.assertEqual(group.amount_for(shankar), Decimal('2250'))
        self.assertEqual(group.trip_rate_for(ravi), Decimal('450'))

    def test_excel_tractor_layout(self):
        response = self.client.get(
            reverse('labour:statement_export', args=[self.labour.id]),
            {
                'from_date': '2026-09-01',
                'to_date': '2026-09-14',
                'export': 'excel',
            },
        )

        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(filename=BytesIO(response.content), read_only=True)
        rows = [
            [cell.value for cell in row]
            for row in workbook.active.iter_rows()
        ]
        values = [cell for row in rows for cell in row]
        # Trip columns nahi, Work Summary nahi.
        self.assertNotIn('Trips', values)
        self.assertNotIn('WORK SUMMARY', values)
        header = next(row for row in rows if 'Rozi ₹' in row)
        self.assertEqual(
            [cell for cell in header if cell],
            ['Date', 'Rozi ₹', 'Extra ₹', 'Advance ₹', 'Total ₹'],
        )
        total_row = next(row for row in rows if 'TOTAL' in row)
        self.assertEqual(total_row[header.index('Total ₹')], 2500)

    def test_pdf_has_no_labour_summary_for_tractor(self):
        from io import BytesIO

        from pypdf import PdfReader

        response = self.client.get(
            reverse('labour:statement_export', args=[self.labour.id]),
            {'from_date': '2026-09-01', 'to_date': '2026-09-14'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        text = '\n'.join(
            (page.extract_text() or '') for page in PdfReader(BytesIO(response.content)).pages
        )
        self.assertNotIn('LABOUR SUMMARY', text)


class HyvaBhattaOnlyTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='hyva-bhatta-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.driver = Labour.objects.create(
            name='Gaju Bhau',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )

    def test_create_bhatta_without_load_lines(self):
        from .models import LabourExtraPayment, LabourTripGroup

        response = self.client.post(
            reverse('labour:hyva_trip_add'),
            data={
                'date': '2026-09-10',
                'labourers': [str(self.driver.pk)],
                'bhatta': 'on',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            LabourTripGroup.objects.filter(
                date=date(2026, 9, 10), labourers=self.driver
            ).count(),
            0,
        )
        self.assertTrue(
            LabourExtraPayment.objects.filter(
                labour=self.driver, date=date(2026, 9, 10), note='Bhatta'
            ).exists()
        )

    def test_edit_bhatta_without_load_lines(self):
        from .models import LabourExtraPayment, LabourTripGroup

        group = LabourTripGroup.objects.create(
            date=date(2026, 9, 10),
            trip_count=2,
            load_type='FLYASH_HYVA',
        )
        group.labourers.add(self.driver)
        response = self.client.post(
            reverse('labour:hyva_trip_edit', args=[group.pk]),
            data={
                'date': '2026-09-10',
                'labourers': [str(self.driver.pk)],
                'bhatta': 'on',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            LabourTripGroup.objects.filter(pk=group.pk).exists()
        )
        self.assertTrue(
            LabourExtraPayment.objects.filter(
                labour=self.driver, date=date(2026, 9, 10), note='Bhatta'
            ).exists()
        )


class TripEditDateChangeTest(TestCase):
    """JCB/Hyva edit me date badlo to entry nayi date par move honi chahiye.

    Bug: form me date field dikhta tha par POST par view purani date se
    save karta tha (date = group.date) — date change silently lost.
    """

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='trip-date-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.jcb_op = Labour.objects.create(
            name='JCB Op Date',
            category='JCB_OPERATOR',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        self.hyva_op = Labour.objects.create(
            name='Hyva Op Date',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )

    def test_jcb_edit_changes_date(self):
        from .models import LabourExtraPayment, LabourTripGroup

        day_a = date(2026, 10, 1)
        day_b = date(2026, 10, 5)
        group = LabourTripGroup.objects.create(
            date=day_a, trip_count=2, load_type='WHITE_HYVA',
            fill_type='JCB',
        )
        group.labourers.add(self.jcb_op)
        LabourExtraPayment.objects.create(
            labour=self.jcb_op, date=day_a,
            amount=Decimal('200'), note='Bhatta',
        )
        response = self.client.post(
            reverse('labour:jcb_trip_edit', args=[group.pk]),
            data={
                'date': '2026-10-05',
                'labourers': [str(self.jcb_op.pk)],
                'load_type_0': 'WHITE_HYVA',
                'trip_count_0': '2',
                'bhatta': 'on',
            },
        )

        self.assertEqual(response.status_code, 302)
        group.refresh_from_db()
        self.assertEqual(group.date, day_b)
        self.assertFalse(
            LabourTripGroup.objects.filter(
                date=day_a, labourers=self.jcb_op
            ).exists()
        )
        self.assertTrue(
            LabourExtraPayment.objects.filter(
                labour=self.jcb_op, date=day_b, note='Bhatta'
            ).exists()
        )
        self.assertFalse(
            LabourExtraPayment.objects.filter(
                labour=self.jcb_op, date=day_a, note='Bhatta'
            ).exists()
        )

    def test_jcb_edit_moves_advance_with_date(self):
        from .models import LabourAdvance, LabourTripGroup

        day_a = date(2026, 10, 1)
        day_b = date(2026, 10, 5)
        group = LabourTripGroup.objects.create(
            date=day_a, trip_count=2, load_type='WHITE_HYVA',
            fill_type='JCB',
        )
        group.labourers.add(self.jcb_op)
        response = self.client.post(
            reverse('labour:jcb_trip_edit', args=[group.pk]),
            data={
                'date': '2026-10-05',
                'labourers': [str(self.jcb_op.pk)],
                'load_type_0': 'WHITE_HYVA',
                'trip_count_0': '2',
                'advance': '500',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            LabourAdvance.objects.filter(
                labour=self.jcb_op, date=day_b, amount=Decimal('500')
            ).exists()
        )
        self.assertFalse(
            LabourAdvance.objects.filter(
                labour=self.jcb_op, date=day_a
            ).exists()
        )

    def test_hyva_edit_changes_date(self):
        from .models import LabourExtraPayment, LabourTripGroup

        day_a = date(2026, 10, 1)
        day_b = date(2026, 10, 5)
        group = LabourTripGroup.objects.create(
            date=day_a, trip_count=3, load_type='WHITE_HYVA',
            fill_type='HAND',
        )
        group.labourers.add(self.hyva_op)
        LabourExtraPayment.objects.create(
            labour=self.hyva_op, date=day_a,
            amount=Decimal('200'), note='Bhatta',
        )
        response = self.client.post(
            reverse('labour:hyva_trip_edit', args=[group.pk]),
            data={
                'date': '2026-10-05',
                'labourers': [str(self.hyva_op.pk)],
                'load_type_0': 'WHITE_HYVA',
                'trip_count_0': '3',
                'bhatta': 'on',
            },
        )

        self.assertEqual(response.status_code, 302)
        group.refresh_from_db()
        self.assertEqual(group.date, day_b)
        self.assertTrue(
            LabourExtraPayment.objects.filter(
                labour=self.hyva_op, date=day_b, note='Bhatta'
            ).exists()
        )
        self.assertFalse(
            LabourExtraPayment.objects.filter(
                labour=self.hyva_op, date=day_a, note='Bhatta'
            ).exists()
        )


class SameNameLabourTest(TestCase):
    """Same naam ke 2 records (Mamaji: Tractor + Mistri Helper).

    Bug (16-Oct): Quick Rozi page (MISTRI filter) me Tractor-Mamaji dikhta
    hi nahi tha — Rozi galat record par save hoti thi, Advance sahi par.
    Daily Activity me Rozi alag section, Advance alag section (split).
    Fix: filter ke saath same-naam wale rows bhi dikho (badge ke saath),
    aur Daily Activity me duplicate-naam flag dikhao.
    """

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='samename-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.day = date(2026, 10, 16)
        self.mamaji_tractor = Labour.objects.create(
            name='Mamaji', category='TRACTOR',
            trip_rate=Decimal('450'),
            is_active=True, status='ACTIVE',
        )
        self.mamaji_mistri = Labour.objects.create(
            name='Mamaji', category='MISTRI', sub_category='HELPER',
            is_active=True, status='ACTIVE',
        )

    def _create_split_day(self):
        from .models import LabourTripGroup

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=4, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g.labourers.set([self.mamaji_tractor])
        LabourRozi.objects.create(
            labour=self.mamaji_mistri, date=self.day,
            day_type='FULL', amount=Decimal('500'),
        )
        LabourAdvance.objects.create(
            labour=self.mamaji_tractor, date=self.day,
            amount=Decimal('1000'),
        )
        return g

    def test_rozi_page_lists_both_mamajis(self):
        response = self.client.get(
            reverse('labour:rozi_multi'), {'category': 'MISTRI'}
        )
        self.assertEqual(response.status_code, 200)
        ids = {l.id for l in response.context['labours']}
        self.assertIn(self.mamaji_tractor.id, ids)
        self.assertIn(self.mamaji_mistri.id, ids)
        self.assertIn('Mamaji', response.context['dup_names'])

    def test_rozi_saves_on_tractor_record(self):
        response = self.client.post(
            reverse('labour:rozi_multi') + '?category=MISTRI',
            data={
                'date': '2026-10-16',
                'category': 'MISTRI',
                f'day_type_{self.mamaji_tractor.pk}': 'FULL',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            LabourRozi.objects.filter(
                labour=self.mamaji_tractor, date=self.day
            ).exists()
        )

    def test_advance_saves_on_mistri_record(self):
        response = self.client.post(
            reverse('labour:advance_multi') + '?category=TRACTOR',
            data={
                'date': '2026-10-16',
                'category': 'TRACTOR',
                f'amount_{self.mamaji_mistri.pk}': '500',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            LabourAdvance.objects.filter(
                labour=self.mamaji_mistri, date=self.day
            ).exists()
        )

    def test_advance_save_redirects_to_labour_list(self):
        """Advance save → labour:list, NOT back to advance_multi page."""
        response = self.client.post(
            reverse('labour:advance_multi'),
            data={
                'date': '2026-10-16',
                f'amount_{self.mamaji_tractor.pk}': '1000',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/labour/')

    def test_space_case_variant_still_matched(self):
        # Prod me naam me space/case farak ho tab bhi pakdo + badge chhota.
        tractor_caps = Labour.objects.create(
            name='MAMAJI', category='TRACTOR',
            is_active=True, status='ACTIVE',
        )
        response = self.client.get(
            reverse('labour:rozi_multi'), {'category': 'MISTRI'}
        )
        self.assertEqual(response.status_code, 200)
        ids = {l.id for l in response.context['labours']}
        self.assertIn(tractor_caps.id, ids)
        badges = {
            l.id: l.role_badge
            for l in response.context['labours'] if l.show_badge
        }
        self.assertEqual(badges[tractor_caps.id], 'Tractor')
        self.assertEqual(badges[self.mamaji_mistri.id], 'Mistri Helper')
        tractor_caps.delete()

    def test_split_stays_normal_without_flag(self):
        # Bina trip-kaam ke split: alag rows, normal display, koi flag nahi.
        from .views import _daily_activity_data

        LabourRozi.objects.create(
            labour=self.mamaji_mistri, date=self.day,
            day_type='FULL', amount=Decimal('500'),
        )
        LabourAdvance.objects.create(
            labour=self.mamaji_tractor, date=self.day,
            amount=Decimal('1000'),
        )
        data = _daily_activity_data(self.day, self.day)
        rows = [r for r in data['day_list'] if r['date'] == self.day]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(len(row['rozi_tables']['mistri']), 1)
        self.assertEqual(len(row['rozi_tables']['tractor']), 1)
        self.assertNotIn('dup_names', row)

    def test_daily_activity_rozi_priority_order(self):
        # Daily Activity Rozi table: regulars → priority → less priority,
        # baaki naam uske baad A-Z.
        from .models import LabourRozi
        from .views import _daily_activity_data

        for nm in ['Tilak', 'Zzz Kumar', 'Durgesh', 'Ravi', 'Sandeep',
                   'Bimlesh', 'Ankush Bhau', 'Manoj (CH)', 'Omkar',
                   'Rameshwar', 'Aaa Unknown', 'Lelaram']:
            lab = Labour.objects.create(
                name=nm, category='TRACTOR', trip_rate=Decimal('450'),
                is_active=True, status='ACTIVE',
            )
            LabourRozi.objects.create(
                labour=lab, date=self.day, day_type='FULL', amount=Decimal('500'),
            )
        data = _daily_activity_data(self.day, self.day)
        row = [r for r in data['day_list'] if r['date'] == self.day][0]
        got = [r['name'] for r in row['rozi_tables']['tractor']]
        self.assertEqual(got, [
            'Ankush Bhau', 'Ravi', 'Omkar', 'Manoj (CH)', 'Sandeep',
            'Rameshwar', 'Bimlesh', 'Durgesh', 'Lelaram', 'Tilak',
            'Aaa Unknown', 'Zzz Kumar',
        ])
        self.assertEqual([r['sr'] for r in row['rozi_tables']['tractor']],
                         list(range(1, 13)))
        gaps = [r['gap_before'] for r in row['rozi_tables']['tractor']]
        self.assertEqual(gaps, [
            False, False,
            True, False, False, False, False,
            True, False, False,
            True, False,
        ])

    def test_extra_stays_on_own_record(self):
        # 15-Oct case: Mistri Extra 100 + tractor trip kaam → alag-alag,
        # Extra apne record par, koi flag/note nahi.
        from .models import LabourExtraPayment, LabourTripGroup
        from .views import _daily_activity_data

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=4, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g.labourers.set([self.mamaji_tractor])
        LabourExtraPayment.objects.create(
            labour=self.mamaji_mistri, date=self.day,
            amount=Decimal('100'), note='Chhota kaam',
        )
        data = _daily_activity_data(self.day, self.day)
        rows = [r for r in data['day_list'] if r['date'] == self.day]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(len(row['rozi_tables']['mistri']), 1)
        self.assertEqual(row['rozi_tables']['mistri'][0]['rozi'], Decimal('100'))
        self.assertEqual(len(row['rozi_tables']['tractor']), 1)
        self.assertNotIn('dup_names', row)

    def test_entry_warning_only_on_split_day(self):
        # Warning sirf problem wale din; saaf din normal page.
        response = self.client.get(
            reverse('labour:rozi_multi'),
            {'category': 'MISTRI', 'date': '2026-10-16'},
        )
        self.assertEqual(response.context['split_names'], [])
        LabourRozi.objects.create(
            labour=self.mamaji_mistri, date=self.day,
            day_type='FULL', amount=Decimal('500'),
        )
        LabourAdvance.objects.create(
            labour=self.mamaji_tractor, date=self.day,
            amount=Decimal('1000'),
        )
        response = self.client.get(
            reverse('labour:rozi_multi'),
            {'category': 'MISTRI', 'date': '2026-10-16'},
        )
        self.assertIn('Mamaji', response.context['split_names'])

    def test_same_name_merges_into_worked_section(self):
        # Same-naam grouping/merged metadata waise hi; Rozi apne Mistri
        # section me aur Tractor trip apne Tractor section me.
        from .views import _daily_activity_data

        self._create_split_day()
        data = _daily_activity_data(self.day, self.day)
        rows = [r for r in data['day_list'] if r['date'] == self.day]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.get('dup_names', []), [])

        self.assertEqual(len(row['rozi_tables']['mistri']), 1)
        mrow = row['rozi_tables']['mistri'][0]
        self.assertEqual(mrow['name'], 'Mamaji')
        self.assertEqual(mrow['rozi'], Decimal('500'))
        self.assertEqual(mrow['advance'], Decimal('0'))

        self.assertEqual(len(row['rozi_tables']['tractor']), 1)
        trow = row['rozi_tables']['tractor'][0]
        self.assertEqual(trow['name'], 'Mamaji')
        self.assertEqual(trow['rozi'], Decimal('1800'))
        self.assertEqual(trow['advance'], Decimal('1000'))
        self.assertEqual(trow.get('merged'), 2)

        total_rozi = sum(
            (r['rozi'] for trows in row['rozi_tables'].values() for r in trows),
            Decimal('0'),
        )
        self.assertEqual(total_rozi, Decimal('2300'))

        self.assertEqual(data['trip_total'], Decimal('1800'))
        self.assertEqual(data['extra_total'], Decimal('500'))
        self.assertEqual(data['advance_total'], Decimal('1000'))
        self.assertEqual(data['grand_trips'], Decimal('1800'))
        self.assertEqual(data['grand_extra'], Decimal('500'))
        self.assertEqual(data['grand_advance'], Decimal('1000'))
        self.assertEqual(
            data['day_rollup'][self.day],
            {'trips': Decimal('1800'), 'extra': Decimal('500'),
             'advance': Decimal('1000')},
        )
        self.assertEqual(row['trips'], Decimal('1800'))
        self.assertEqual(row['extra'], Decimal('500'))
        self.assertEqual(row['advance'], Decimal('1000'))

    def test_page_and_exports_show_split_amounts(self):
        self._create_split_day()
        params = {'from_date': '2026-10-16', 'to_date': '2026-10-16'}

        response = self.client.get(reverse('labour:daily_activity'), params)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count('Rozi — Mistri'), 1)
        self.assertEqual(html.count('Rozi — Tractor Labour'), 1)

        mistri_html = html.split('Rozi — Mistri', 1)[1].split('</table>', 1)[0]
        self.assertEqual(mistri_html.count('Mamaji'), 1)
        self.assertIn('inr-sym', mistri_html)
        self.assertIn('>500<', mistri_html)
        self.assertNotIn('>1,800<', mistri_html)

        tractor_html = (
            html.split('Rozi — Tractor Labour', 1)[1]
            .split('</table>', 1)[0]
        )
        self.assertEqual(tractor_html.count('Mamaji'), 1)
        self.assertIn('1,800', tractor_html)
        self.assertIn('1,000', tractor_html)
        self.assertNotIn('2,300', html)

        response = self.client.get(
            reverse('labour:daily_activity'), {**params, 'export': 'excel'},
        )
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(
            filename=BytesIO(response.content), read_only=True,
        )
        rows = [[cell.value for cell in row] for row in workbook.active.iter_rows()]
        self.assertEqual(len([r for r in rows if r[0] == 'Rozi — Mistri']), 1)
        self.assertEqual(
            len([r for r in rows if r[0] == 'Rozi — Tractor Labour']), 1,
        )

        def row_after(title):
            index = next(i for i, r in enumerate(rows) if r[0] == title)
            return rows[index + 1]

        self.assertEqual(row_after('Rozi — Mistri')[:4], [1, 'Mamaji', 500.0, 0.0])
        self.assertEqual(
            row_after('Rozi — Tractor Labour')[:4],
            [1, 'Mamaji', 1800.0, 1000.0],
        )

        response = self.client.get(
            reverse('labour:daily_activity'), {**params, 'export': 'csv'},
        )
        self.assertEqual(response.status_code, 200)
        lines = response.content.decode().splitlines()
        mistri_rows = [
            line.split(',') for line in lines if line.startswith('Rozi-Mistri,')
        ]
        tractor_rows = [
            line.split(',') for line in lines
            if line.startswith('Rozi-Tractor,')
        ]
        self.assertEqual(len(mistri_rows), 1)
        self.assertEqual(len(tractor_rows), 1)
        self.assertEqual(mistri_rows[0][:3], ['Rozi-Mistri', '1', 'Mamaji'])
        self.assertEqual(float(mistri_rows[0][3]), 500.0)
        self.assertEqual(float(mistri_rows[0][4]), 0.0)
        self.assertEqual(tractor_rows[0][:3], ['Rozi-Tractor', '1', 'Mamaji'])
        self.assertEqual(float(tractor_rows[0][3]), 1800.0)
        self.assertEqual(float(tractor_rows[0][4]), 1000.0)

    def test_mistri_only_rozi_unchanged(self):
        from .views import _daily_activity_data

        LabourRozi.objects.create(
            labour=self.mamaji_mistri, date=self.day,
            day_type='FULL', amount=Decimal('500'),
        )
        data = _daily_activity_data(self.day, self.day)
        row = next(r for r in data['day_list'] if r['date'] == self.day)
        self.assertEqual(len(row['rozi_tables']['mistri']), 1)
        self.assertEqual(
            row['rozi_tables']['mistri'][0]['rozi'], Decimal('500'),
        )
        self.assertEqual(row['rozi_tables']['mistri'][0]['advance'], Decimal('0'))
        self.assertEqual(row['rozi_tables']['tractor'], [])
        self.assertEqual(row['rozi_tables']['hyva_jcb'], [])
        self.assertEqual(data['trip_total'], Decimal('0'))
        self.assertEqual(data['extra_total'], Decimal('500'))
        self.assertEqual(data['advance_total'], Decimal('0'))
        self.assertEqual(
            data['day_rollup'][self.day],
            {'trips': Decimal('0'), 'extra': Decimal('500'),
             'advance': Decimal('0')},
        )

    def test_tractor_only_trip_unchanged(self):
        from .views import _daily_activity_data

        self._create_split_day()
        LabourRozi.objects.filter(labour=self.mamaji_mistri).delete()
        data = _daily_activity_data(self.day, self.day)
        row = next(r for r in data['day_list'] if r['date'] == self.day)
        self.assertEqual(row['rozi_tables']['mistri'], [])
        self.assertEqual(len(row['rozi_tables']['tractor']), 1)
        self.assertEqual(
            row['rozi_tables']['tractor'][0]['rozi'], Decimal('1800'),
        )
        self.assertEqual(
            row['rozi_tables']['tractor'][0]['advance'], Decimal('1000'),
        )
        self.assertEqual(row['rozi_tables']['hyva_jcb'], [])
        self.assertEqual(data['trip_total'], Decimal('1800'))
        self.assertEqual(data['extra_total'], Decimal('0'))
        self.assertEqual(data['advance_total'], Decimal('1000'))
        self.assertEqual(
            data['day_rollup'][self.day],
            {'trips': Decimal('1800'), 'extra': Decimal('0'),
             'advance': Decimal('1000')},
        )

    def test_same_name_stays_split_when_both_worked(self):
        # Dono roles me aaj trip kaam → alag rows + flag (user ka rule).
        from .models import LabourTripGroup
        from .views import _daily_activity_data

        g1 = LabourTripGroup.objects.create(
            date=self.day, trip_count=4, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g1.labourers.set([self.mamaji_tractor])
        g2 = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g2.labourers.set([self.mamaji_mistri])
        LabourRozi.objects.create(
            labour=self.mamaji_mistri, date=self.day,
            day_type='FULL', amount=Decimal('500'),
        )
        LabourAdvance.objects.create(
            labour=self.mamaji_tractor, date=self.day,
            amount=Decimal('1000'),
        )
        data = _daily_activity_data(self.day, self.day)
        rows = [r for r in data['day_list'] if r['date'] == self.day]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(len(row['rozi_tables']['tractor']), 1)
        self.assertEqual(len(row['rozi_tables']['mistri']), 1)
        self.assertNotIn('dup_names', row)


class OutstandingAdjustTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='outstanding-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.driver = Labour.objects.create(
            name='Gaju Bhau',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        from .models import LabourOldBalance
        LabourOldBalance.objects.create(labour=self.driver, amount=Decimal('500.00'))

    def _balance(self):
        from .models import LabourOldBalance
        return LabourOldBalance.objects.get(labour=self.driver).amount

    def test_add_mode_adds_on_top(self):
        response = self.client.post(
            reverse('labour:outstanding_set', args=[self.driver.pk]),
            data={'outstanding_amount': '300', 'mode': 'add'},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self._balance(), Decimal('800.00'))

    def test_default_still_sets_absolute(self):
        response = self.client.post(
            reverse('labour:outstanding_set', args=[self.driver.pk]),
            data={'outstanding_amount': '300'},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self._balance(), Decimal('300.00'))


class SettlementMathTest(TestCase):
    def test_period_earning_reduces_old_balance(self):
        from .models import LabourExtraPayment, LabourSettlement

        driver = Labour.objects.create(
            name='Gaju Bhau',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        LabourExtraPayment.objects.create(
            labour=driver, date=date(2026, 9, 10), amount=Decimal('15600.00'),
        )
        settlement = LabourSettlement(
            labour=driver,
            settlement_date=date(2026, 9, 14),
            period_start=date(2026, 9, 1),
            period_end=date(2026, 9, 14),
            old_balance_before=Decimal('15000.00'),
            old_balance_deducted=Decimal('0'),
            cash_paid=Decimal('0'),
        )

        settlement.recalculate()

        self.assertEqual(settlement.net_payable, Decimal('15600.00'))
        self.assertEqual(settlement.final_old_balance, Decimal('-600.00'))

    def test_cash_paid_settles_remaining(self):
        from .models import LabourExtraPayment, LabourSettlement

        driver = Labour.objects.create(
            name='Gaju Bhau',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        LabourExtraPayment.objects.create(
            labour=driver, date=date(2026, 9, 10), amount=Decimal('15600.00'),
        )
        settlement = LabourSettlement(
            labour=driver,
            settlement_date=date(2026, 9, 14),
            period_start=date(2026, 9, 1),
            period_end=date(2026, 9, 14),
            old_balance_before=Decimal('15000.00'),
            old_balance_deducted=Decimal('0'),
            cash_paid=Decimal('600.00'),
        )

        settlement.recalculate()

        self.assertEqual(settlement.final_old_balance, Decimal('0.00'))


class LabourRollupCollapsedTest(TestCase):
    def test_daily_rollup_hidden_by_default(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username='rollup-tester',
            password='test-password-123',
        )
        self.client.force_login(user)
        driver = Labour.objects.create(
            name='Gaju Bhau',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        response = self.client.get(
            reverse('labour:detail', args=[driver.pk])
        )

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn(
            '<details class="app-surface overflow-hidden mb-4 group labour-rollup" data-reveal>',
            content,
        )
        self.assertNotIn('labour-rollup" data-reveal open', content)


class QuickAdvancesOrderTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='quick-adv-order-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.old_taker = Labour.objects.create(
            name='Old Taker',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
        )
        self.recent_taker = Labour.objects.create(
            name='Recent Taker',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
        )
        self.never_taker = Labour.objects.create(
            name='Never Taker',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
        )
        LabourAdvance.objects.create(
            labour=self.old_taker, date=date(2026, 1, 5), amount=Decimal('100.00'),
        )
        LabourAdvance.objects.create(
            labour=self.recent_taker, date=date(2026, 9, 13), amount=Decimal('100.00'),
        )

    def test_recent_advance_takers_come_first(self):
        response = self.client.get(reverse('labour:advance_multi'))

        self.assertEqual(response.status_code, 200)
        names = [
            labour.name for labour, _amount, _has in response.context['labour_rows']
        ]
        self.assertEqual(names, ['Recent Taker', 'Old Taker', 'Never Taker'])


class HyvaRoziButtonTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='hyva-rozi-button-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.hyva_driver = Labour.objects.create(
            name='Gaju Bhau',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        self.mistri = Labour.objects.create(
            name='Raju Bhau',
            category='MISTRI',
            sub_category='MISTRI',
            is_active=True,
            status='ACTIVE',
        )

    def test_hyva_driver_has_no_add_rozi_button(self):
        response = self.client.get(
            reverse('labour:detail', args=[self.hyva_driver.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Add Rozi')

    def test_mistri_keeps_add_rozi_button(self):
        response = self.client.get(
            reverse('labour:detail', args=[self.mistri.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Add Rozi')


class StatementDayTotalsTest(TestCase):
    """Day Total = trips + extra - advance (kabhi + advance nahi)."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='stmt-daytotal-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.labour = Labour.objects.create(
            name='Stmt JCB',
            category='JCB_OPERATOR',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        grp = LabourTripGroup.objects.create(
            date=date(2026, 9, 10),
            trip_count=2,
            load_type='WHITE_HYVA',
            fill_type='JCB',
        )
        grp.labourers.add(self.labour)
        LabourExtraPayment.objects.create(
            labour=self.labour, date=date(2026, 9, 10), amount=Decimal('100.00'),
        )
        LabourAdvance.objects.create(
            labour=self.labour, date=date(2026, 9, 10), amount=Decimal('150.00'),
        )
        from labour.models import LabourHoliday
        LabourHoliday.objects.create(
            labour=self.labour, date=date(2026, 9, 11), note='Diwali',
        )

    def _excel_rows(self):
        from openpyxl import load_workbook
        from io import BytesIO

        response = self.client.get(
            reverse('labour:statement_export', args=[self.labour.pk]),
            {'from_date': '2026-09-01', 'to_date': '2026-09-14', 'export': 'excel'},
        )
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(filename=BytesIO(response.content), read_only=True)
        return [[cell.value for cell in row] for row in workbook.active.iter_rows()]

    def test_day_total_subtracts_advance(self):
        rows = self._excel_rows()
        day = next(r for r in rows if r[0] == '10-Sep-2026')
        # trips 400 + extra 100 - advance 150 = 350 (kabhi + advance nahi).
        self.assertEqual(day[7], 350)

    def test_holiday_row_present(self):
        rows = self._excel_rows()
        hol = next(r for r in rows if r[0] == '11-Sep-2026')
        self.assertTrue(str(hol[1]).startswith('Holiday'))
        self.assertEqual(hol[7], 0)

    def test_statement_present_and_holiday_counts(self):
        from .views import _labour_statement_for_period

        st = _labour_statement_for_period(
            self.labour, date(2026, 9, 1), date(2026, 9, 14),
        )
        # 10-Sep trips+extra = present; 11-Sep sirf holiday = present nahi.
        self.assertEqual(st['present_days'], 1)
        self.assertEqual(st['holiday_count'], 1)

    def test_excel_bhatta_header_for_jcb(self):
        rows = self._excel_rows()
        flat = [' | '.join(str(v) for v in r if v) for r in rows]
        self.assertTrue(any('Bhatta' in line for line in flat))

    def test_pdf_has_no_labour_summary_for_jcb(self):
        from io import BytesIO

        from pypdf import PdfReader

        response = self.client.get(
            reverse('labour:statement_export', args=[self.labour.pk]),
            {'from_date': '2026-09-01', 'to_date': '2026-09-14'},
        )

        self.assertEqual(response.status_code, 200)
        text = '\n'.join(
            (page.extract_text() or '') for page in PdfReader(BytesIO(response.content)).pages
        )
        self.assertNotIn('LABOUR SUMMARY', text)


class OneDayDriverHiddenTest(TestCase):
    """Quick-add one-day drivers Labour section me kahin nahi dikhte."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='oneday-hidden-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.temp = Labour.objects.create(
            name='Temp One Day', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE', is_driver=True, is_one_day=True,
        )

    def test_hidden_from_list_category_and_forms(self):
        from labour.forms import LabourTripGroupForm, LabourHyvaTripForm

        self.assertNotContains(
            self.client.get(reverse('labour:list')), 'Temp One Day'
        )
        self.assertNotContains(
            self.client.get(
                reverse('labour:category_detail', args=['HYVA_DRIVER'])
            ),
            'Temp One Day',
        )
        self.assertNotIn(
            self.temp, LabourTripGroupForm(category='HYVA_DRIVER').fields['labourers'].queryset
        )
        self.assertNotIn(self.temp, LabourHyvaTripForm().fields['labourers'].queryset)


class AdvanceMultiNoCategoryTest(TestCase):
    def test_quick_advance_without_category(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username='adv-multi-tester',
            password='test-password-123',
        )
        self.client.force_login(user)
        response = self.client.get(reverse('labour:advance_multi'))
        self.assertEqual(response.status_code, 200)


class LabourBackNavigationTest(TestCase):
    """Detail Back button category-aware hona chahiye — hardcoded /labour/ nahi.

    Flows: Labour -> category list -> detail -> Back = SAME category list.
    Direct URL (bina from) -> fallback apni category list (main list nahi).
    Bahar ki URLs (open redirect) reject honi chahiye.
    """

    CATS = ['TRACTOR', 'HYVA_DRIVER', 'JCB_OPERATOR', 'MISTRI']

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='back-nav-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.labours = {}
        for cat in self.CATS:
            self.labours[cat] = Labour.objects.create(
                name=f'Back Nav {cat}',
                category=cat,
                is_active=True,
                status='ACTIVE',
            )

    def test_detail_falls_back_to_own_category_list(self):
        for cat in self.CATS:
            with self.subTest(category=cat):
                response = self.client.get(
                    reverse('labour:detail', args=[self.labours[cat].id])
                )
                self.assertEqual(response.status_code, 200)
                expected = reverse('labour:category_detail', args=[cat])
                self.assertEqual(response.context['back_url'], expected)
                # Kabhi bhi main list fallback NA ho
                self.assertNotEqual(
                    response.context['back_url'], reverse('labour:list')
                )

    def test_detail_preserves_from_parent_list(self):
        labour = self.labours['HYVA_DRIVER']
        parent = reverse('labour:category_detail', args=['HYVA_DRIVER'])
        response = self.client.get(
            reverse('labour:detail', args=[labour.id]), {'from': parent}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['back_url'], parent)

    def test_detail_rejects_outside_from(self):
        labour = self.labours['TRACTOR']
        for bad in ('https://evil.example/x', '//evil.example', '/staff/', '/login/', '/'):
            with self.subTest(bad=bad):
                response = self.client.get(
                    reverse('labour:detail', args=[labour.id]), {'from': bad}
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.context['back_url'],
                    reverse('labour:category_detail', args=['TRACTOR']),
                )

    def test_category_list_links_carry_from(self):
        response = self.client.get(
            reverse('labour:category_detail', args=['MISTRI'])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'from=')

    def test_edit_keeps_back_context(self):
        labour = self.labours['JCB_OPERATOR']
        parent = reverse('labour:category_detail', args=['JCB_OPERATOR'])
        # Edit page kholo (from ke saath) -> form ka Back detail par jaye
        response = self.client.get(
            reverse('labour:edit', args=[labour.id]), {'from': parent}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['back_url'],
            reverse('labour:detail', args=[labour.id]),
        )
        # Save ke baad detail par from barkarar rahe
        response = self.client.post(
            reverse('labour:edit', args=[labour.id]) + f'?from={parent}',
            {
                'name': labour.name,
                'category': 'JCB_OPERATOR',
                'sub_category': '',
                'mobile': '',
                'joining_date': '',
                'status': 'ACTIVE',
                'description': '',
                'base_daily_rate': '500',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn('from=', response['Location'])


class DailyActivityAuthTest(TestCase):
    """daily_activity me login_required hona chahiye (anon 500 deta tha)."""

    def test_anonymous_redirects_to_login(self):
        response = Client().get(reverse('labour:daily_activity'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response['Location'])

    def test_authenticated_ok(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username='daily-auth-tester',
            password='test-password-123',
        )
        self.client.force_login(user)
        response = self.client.get(reverse('labour:daily_activity'))
        self.assertEqual(response.status_code, 200)


class DailyActivityDetailTest(TestCase):
    """Day drill-down: Loading vs Trips vs Tractor vs Rozi tables."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='daily-detail-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.day = date(2026, 10, 9)
        self.santosh = Labour.objects.create(
            name='Santosh', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE',
        )
        self.d1 = Labour.objects.create(
            name='Driver1', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE',
        )
        self.d2 = Labour.objects.create(
            name='Driver2', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE',
        )
        self.raju = Labour.objects.create(
            name='Raju', category='MISTRI', sub_category='MISTRI',
            is_active=True, status='ACTIVE',
        )
        self.kishan = Labour.objects.create(
            name='Kishan', category='TRACTOR',
            is_active=True, status='ACTIVE',
        )

    def _day_row(self, day=None):
        from .views import _daily_activity_data

        data = _daily_activity_data(self.day, self.day)
        rows = [r for r in data['day_list'] if r['date'] == (day or self.day)]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_loadings_grouped_by_operator_and_label(self):
        from labour.models import LabourTripGroup

        jcb = Labour.objects.create(
            name='JCB Op', category='JCB_OPERATOR',
            is_active=True, status='ACTIVE',
        )
        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=3, rate_per_trip=Decimal('200'),
            fill_type='HAND', load_type='WHITE_HYVA',
        )
        g.labourers.set([jcb])
        row = self._day_row()
        # JCB operator ka loading LOADING me
        self.assertEqual(len(row['loadings']), 1)
        self.assertEqual(row['loadings'][0]['worker'], 'JCB Op')
        self.assertEqual(row['loadings'][0]['count'], 3)
        self.assertIn('White Sand', row['loadings'][0]['label'])
        self.assertEqual(row['hyva_loadings'], [])

    def test_hyva_line_suppressed_when_covered_by_records(self):
        # Oct 9 bug: Gaju ka kaam records me bhi, Hyva line me bhi (double).
        from labour.models import LabourTripGroup
        from master_data.models import Material
        from trips.models import Trip

        gaju = Labour.objects.create(
            name='Gaju2', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE',
        )
        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('200'),
            fill_type='HAND', load_type='WHITE_HYVA',
        )
        g.labourers.set([gaju])
        sand, _ = Material.objects.get_or_create(
            code='SAND-DUP', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='MIDC',
            trip_status='COMPLETED',
            driver_trip_counts={str(gaju.pk): 2},
        )
        t.drivers.set([gaju])
        row = self._day_row()
        # Hyva line gayab (records cover karte hain), record line maujood
        self.assertEqual(row['hyva_loadings'], [])
        mats = {m['material']: m for m in row['trip_materials']}
        self.assertIn('White Sand', mats)
        self.assertEqual(
            [(d['name'], d['total']) for d in mats['White Sand']['drivers']],
            [('Gaju2', 2)],
        )

    def test_hyva_materials_grouped_driverwise(self):
        from labour.models import LabourTripGroup

        g1 = LabourTripGroup.objects.create(
            date=self.day, trip_count=3, rate_per_trip=Decimal('200'),
            fill_type='HAND', load_type='FLYASH_HYVA',
        )
        g1.labourers.set([self.d1])
        g2 = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('200'),
            fill_type='HAND', load_type='FLYASH_HYVA',
        )
        g2.labourers.set([self.d2])
        row = self._day_row()
        self.assertEqual(len(row['hyva_materials']), 1)
        hm = row['hyva_materials'][0]
        self.assertEqual(hm['label'], 'Fly Ash Hyva')
        self.assertEqual(hm['total'], 5)
        # Zyada trips wala driver pehle, pura hissa ek saath
        self.assertEqual(
            [(d['name'], d['total']) for d in hm['drivers']],
            [('Driver1', 3), ('Driver2', 2)],
        )

    def test_hyva_loadings_separate_heading(self):
        from labour.models import LabourTripGroup

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=3, rate_per_trip=Decimal('200'),
            fill_type='HAND', load_type='WHITE_HYVA',
        )
        g.labourers.set([self.santosh])
        row = self._day_row()
        # Hyva driver ka load LOADING me nahi, HYVA heading me
        self.assertEqual(row['loadings'], [])
        self.assertEqual(len(row['hyva_loadings']), 1)
        self.assertEqual(row['hyva_loadings'][0]['worker'], 'Santosh')
        self.assertEqual(row['hyva_loadings'][0]['count'], 3)
        # Page par Hyva line Trips block ke andar, alag heading nahi
        html = self.client.get(
            reverse('labour:daily_activity'),
            {'from_date': '2026-10-09', 'to_date': '2026-10-09'},
        ).content.decode()
        self.assertNotIn('Hyva Loading (', html)
        self.assertIn('White Sand Hyva (3)', html)
        self.assertIn('Santosh', html)

    def test_trip_materials_driverwise(self):
        from master_data.models import CustomerType, Material
        from customers.models import Customer
        from trips.models import Trip

        ctype, _ = CustomerType.objects.get_or_create(
            code='TRIPLINE-TEST', defaults={'name': 'Tripline Test'}
        )
        cust = Customer.objects.create(
            customer_code='TL-001', name='Sharma Construction',
            customer_type=ctype, is_active=True,
        )
        fly, _ = Material.objects.get_or_create(
            code='FLY-TEST', defaults={'name': 'Fly Ash', 'unit': 'TRIP'}
        )
        sand, _ = Material.objects.get_or_create(
            code='SAND-TEST', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        t1 = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=fly, destination='Pune',
            customer=cust, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 3, str(self.d2.pk): 3},
        )
        t1.drivers.set([self.d1, self.d2])
        Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=fly, destination='Pune',
            customer=cust, trip_status='COMPLETED',
        )
        Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='Mumbai',
            trip_status='COMPLETED',
        )
        Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=fly, destination='Pune',
            trip_status='CANCELLED',
        )
        row = self._day_row()
        by_mat = {m['material']: m for m in row['trip_materials']}
        # White Sand block me sirf White Sand; Fly Ash me sirf Fly Ash
        self.assertEqual(sorted(by_mat), ['Fly Ash', 'White Sand'])
        flym = by_mat['Fly Ash']
        # Header records nahi, actual trips: 3 + 3 driver lines + 1 unassigned.
        self.assertEqual(flym['total'], 7)
        # Har driver ka pura hisaab ek saath, Driver1 pehle
        self.assertEqual(
            [(d['name'], d['total']) for d in flym['drivers']],
            [('Driver1', 3), ('Driver2', 3)],
        )
        d1lines = flym['drivers'][0]['lines']
        self.assertEqual(len(d1lines), 1)
        self.assertEqual(d1lines[0]['destination'], 'Pune')
        self.assertEqual(d1lines[0]['customer'], 'Sharma Construction')
        self.assertEqual(d1lines[0]['count'], 3)
        # Cancelled trip count nahi hota (7 Fly Ash + 1 White Sand)
        self.assertEqual(
            sum(m['total'] for m in row['trip_materials']), 8
        )

    def test_same_material_merges_name_variants(self):
        # "Halfton White" aur "White Sand" ek hi maal — ek block me.
        from master_data.models import Material
        from trips.models import Trip

        ws, _ = Material.objects.get_or_create(
            code='WS-MERGE', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        hw, _ = Material.objects.get_or_create(
            code='HW-MERGE', defaults={'name': 'Halfton White', 'unit': 'TRIP'}
        )
        Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=ws, destination='A',
            trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 1},
        ).drivers.set([self.d1])
        Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=hw, destination='B',
            trip_status='COMPLETED',
            driver_trip_counts={str(self.d2.pk): 1},
        ).drivers.set([self.d2])
        row = self._day_row()
        mats = [m['material'] for m in row['trip_materials']]
        # Double block nahi — ek hi, poore naam ke saath
        self.assertEqual(mats, ['White Sand'])
        self.assertEqual(row['trip_materials'][0]['total'], 2)

    def test_trip_lines_carry_vehicle_label(self):
        # Same maal Hyva + Halfton se: ek block, par har line me
        # vehicle (Hyva/Halfton) alag — Daily Activity me wahi dikhta hai.
        from master_data.models import Material, VehicleType
        from trips.models import Trip
        from vehicles.models import Vehicle

        sand, _ = Material.objects.get_or_create(
            code='SAND-VEH', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        hyva_vt = VehicleType.objects.get(code='HYVA')
        half_vt = VehicleType.objects.get(code='HALFTON')
        hyva_veh = Vehicle.objects.create(
            vehicle_code='VEH-HYVA-T1', vehicle_type=hyva_vt,
            registration_number='MH-HYVA-T1',
        )
        half_veh = Vehicle.objects.create(
            vehicle_code='VEH-HALF-T1', vehicle_type=half_vt,
            registration_number='MH-HALF-T1',
        )
        t1 = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('2'), rate=Decimal('100'),
            total_amount=Decimal('200'), material=sand, destination='MIDC',
            vehicle=hyva_veh, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 2},
        )
        t1.drivers.set([self.d1])
        t2 = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('3'), rate=Decimal('100'),
            total_amount=Decimal('300'), material=sand, destination='MIDC',
            vehicle=half_veh, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 3},
        )
        t2.drivers.set([self.d1])
        row = self._day_row()
        self.assertEqual(len(row['trip_materials']), 1)
        lines = row['trip_materials'][0]['drivers'][0]['lines']
        self.assertEqual(
            sorted(l['vehicle'] for l in lines), ['Halfton', 'Hyva']
        )

    def test_internal_stock_trips_excluded(self):
        from master_data.models import Material
        from trips.models import Trip

        from .views import _daily_activity_data

        sand, _ = Material.objects.get_or_create(
            code='SAND-STOCK', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='Stock',
            transaction_type='INTERNAL_STOCK', trip_status='COMPLETED',
        )
        data = _daily_activity_data(self.day, self.day)
        # Stock transfer lines kahin nahi: na day rows me, na trip lines me
        self.assertFalse(data['has_trip_records'])
        self.assertEqual(
            [r for r in data['day_list'] if r['date'] == self.day], []
        )

    def test_vendor_supply_trips_excluded(self):
        # Vendor se inward maal nahi — sirf outward entries dikhti hain.
        from master_data.models import Material
        from trips.models import Trip

        from .views import _daily_activity_data

        sand, _ = Material.objects.get_or_create(
            code='SAND-VENDOR', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='Site',
            transaction_type='VENDOR_SUPPLY', trip_status='COMPLETED',
        )
        data = _daily_activity_data(self.day, self.day)
        self.assertFalse(data['has_trip_records'])
        self.assertEqual(
            [r for r in data['day_list'] if r['date'] == self.day], []
        )

    def test_tractor_fill_line_never_shows_unverified_location(self):
        from labour.models import LabourTripGroup
        from master_data.models import Material, VehicleType
        from trips.models import Trip
        from vehicles.models import Vehicle

        g1 = LabourTripGroup.objects.create(
            date=self.day, trip_count=5, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g1.labourers.set([self.kishan])
        g2 = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('200'),
            fill_type='JCB', load_type='',
        )
        g2.labourers.set([self.kishan])
        # Loading wala group tractor me NA gina jaye (double-count fix)
        g3 = LabourTripGroup.objects.create(
            date=self.day, trip_count=7, rate_per_trip=Decimal('200'),
            fill_type='JCB', load_type='WHITE_HYVA',
        )
        g3.labourers.set([self.kishan])
        fly, _ = Material.objects.get_or_create(
            code='FLY-TEST2', defaults={'name': 'Fly Ash', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-TEST', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-TEST-01', vehicle_type=vtype,
            registration_number='MH-TEST-TRAC',
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=fly, destination='Pune',
            vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 5},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        by_fill = {l['fill']: l for l in row['tractor_lines']}
        self.assertEqual(by_fill['HAND']['count'], 5)
        self.assertEqual(by_fill['JCB']['count'], 2)
        # Aggregate fill line ka koi verified order link nahi — destination
        # blank. Driver names display ke liye rehte hain.
        self.assertEqual(by_fill['HAND']['location'], '')
        self.assertEqual(by_fill['HAND']['drivers'], [('Driver1', 5)])
        self.assertEqual(by_fill['JCB']['location'], '')
        self.assertEqual(by_fill['JCB']['drivers'], [])
        # Loading me sirf load wale groups; pure tractor trips bahar.
        # g3 me JCB/Hyva member nahi (Kishan tractor hai) → fallback loadings.
        self.assertEqual(
            [(l['count'], l['label']) for l in row['loadings']],
            [(7, 'White Sand Hyva')],
        )
        self.assertEqual(row['hyva_loadings'], [])

    def test_trips_exclude_tractor_vehicles(self):
        # Tractor trip ka detail sirf TRACTOR me; customer completed Trips me.
        from labour.models import LabourTripGroup
        from master_data.models import Material, VehicleType
        from trips.models import Trip
        from vehicles.models import Vehicle

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-TRAC-EX', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-EX', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-EX-01', vehicle_type=vtype,
            registration_number='MH-EX-TRAC',
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='Pune',
            vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 2},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        # Trips section me tractor trip nahi
        self.assertEqual(row['trip_materials'], [])
        # Bina customer wala Trip stock hai — fill line par destination nahi.
        self.assertEqual(len(row['tractor_lines']), 1)
        self.assertEqual(row['tractor_lines'][0]['location'], '')
        self.assertEqual(row['tractor_records'][0]['destination'], 'Stock')
        self.assertEqual(row['tractor_records'][0]['customer'], '')

    def test_tractor_records_listed_in_tractor_section(self):
        # Tractor-vehicle record Trips me nahi, Tractor me detail ke saath.
        from labour.models import LabourTripGroup
        from master_data.models import Material, VehicleType
        from trips.models import Trip
        from vehicles.models import Vehicle

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=5, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-TRAC-REC', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-REC', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-REC-01', vehicle_type=vtype,
            registration_number='MH-REC-TRAC',
        )
        cust = None
        from master_data.models import CustomerType
        from customers.models import Customer
        ctype, _ = CustomerType.objects.get_or_create(
            code='TRAC-REC-CT', defaults={'name': 'TracRec'}
        )
        cust = Customer.objects.create(
            customer_code='TR-REC-01', name='Chauhan',
            customer_type=ctype, is_active=True,
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='MIDC',
            customer=cust, vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 1},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        # Trips section me tractor record nahi
        self.assertEqual(row['trip_materials'], [])
        # Tractor section me fill line + record detail line
        self.assertEqual(len(row['tractor_lines']), 1)
        recs = row['tractor_records']
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]['material'], 'White Sand')
        self.assertEqual(recs[0]['destination'], 'MIDC')
        self.assertEqual(recs[0]['customer'], 'Chauhan')
        self.assertEqual(recs[0]['drivers'], [('Driver1', 1)])

    def test_tractor_ignores_stock_destination(self):
        # Destination "Stock" internal hai: location "Stock", driver blank.
        from labour.models import LabourTripGroup
        from master_data.models import Material, VehicleType
        from trips.models import Trip
        from vehicles.models import Vehicle

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('450'),
            fill_type='JCB', load_type='',
        )
        g.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-STOCKDEST2', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-STOCK2', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-STOCK2-01', vehicle_type=vtype,
            registration_number='MH-STOCK2-TRAC',
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='Stock',
            vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 1},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        self.assertEqual(len(row['tractor_lines']), 1)
        self.assertEqual(row['tractor_lines'][0]['location'], 'Stock')
        self.assertEqual(row['tractor_lines'][0]['drivers'], [])

    def test_tractor_count_mismatch_stays_blank(self):
        # Oct 8 bug: 8 HAND trips par 1-trip wale record ki location/driver
        # aa gayi thi. Count exact mile tabhi details — warna blank.
        from labour.models import LabourTripGroup
        from master_data.models import Material, VehicleType
        from trips.models import Trip
        from vehicles.models import Vehicle

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=8, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-MISMATCH', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-MISMATCH', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-MIS-01', vehicle_type=vtype,
            registration_number='MH-MIS-TRAC',
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='Vichoda',
            vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 1},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        self.assertEqual(len(row['tractor_lines']), 1)
        self.assertEqual(row['tractor_lines'][0]['count'], 8)
        self.assertEqual(row['tractor_lines'][0]['location'], '')
        self.assertEqual(row['tractor_lines'][0]['drivers'], [])

    def test_tractor_stock_destination_shows_stock(self):
        # Kosara/Stock internal jagah hai: "Stock" likho, driver mat dikhao.
        from labour.models import LabourTripGroup
        from master_data.models import Material, VehicleType
        from trips.models import Trip
        from vehicles.models import Vehicle

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=11, rate_per_trip=Decimal('450'),
            fill_type='JCB', load_type='',
        )
        g.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-KOSARA', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-KOS', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-KOS-01', vehicle_type=vtype,
            registration_number='MH-KOS-TRAC',
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='Kosara',
            vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 1},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        self.assertEqual(len(row['tractor_lines']), 1)
        self.assertEqual(row['tractor_lines'][0]['location'], 'Stock')
        self.assertEqual(row['tractor_lines'][0]['drivers'], [])
        self.assertTrue(row['tractor_lines'][0]['is_stock'])
        # Detail record line me bhi Kosara nahi — Stock, bina drivers
        self.assertEqual(len(row['tractor_records']), 1)
        self.assertEqual(row['tractor_records'][0]['destination'], 'Stock')
        self.assertEqual(row['tractor_records'][0]['drivers'], [])
        self.assertEqual(row['tractor_records'][0]['plain_drivers'], [])

    def test_tractor_kosara_with_customer_place_on_verified_record(self):
        # Customer ke saath Kosara real place hai, par wo sirf verified
        # per-Trip record line par dikhega — aggregate fill line par nahi.
        from labour.models import LabourTripGroup
        from master_data.models import CustomerType, Material, VehicleType
        from customers.models import Customer
        from trips.models import Trip
        from vehicles.models import Vehicle

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-KOS-CUST', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-KOS-CUST', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-KOSC-01', vehicle_type=vtype,
            registration_number='MH-KOSC-TRAC',
        )
        ctype, _ = CustomerType.objects.get_or_create(
            code='KOSC-CT', defaults={'name': 'KosCust'}
        )
        cust = Customer.objects.create(
            customer_code='KOSC-CHAUHAN', name='Chauhan',
            customer_type=ctype, is_active=True,
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='Kosara',
            customer=cust, vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 2},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        self.assertEqual(len(row['tractor_lines']), 1)
        self.assertEqual(row['tractor_lines'][0]['location'], '')
        self.assertEqual(row['tractor_lines'][0]['drivers'], [('Driver1', 2)])
        self.assertFalse(row['tractor_lines'][0]['is_stock'])
        self.assertEqual(len(row['tractor_records']), 1)
        self.assertEqual(row['tractor_records'][0]['destination'], 'Kosara')
        self.assertEqual(row['tractor_records'][0]['customer'], 'Chauhan')

    def test_stock_jcb_fill_never_inherits_customer_destination(self):
        # 22-Oct bug: sirf 1 verified customer trip tha, par JCB stock fill
        # line par usi customer ka destination/driver chadh gaya. Aggregate
        # fill line ka koi verified order link nahi hota — destination blank.
        from labour.models import LabourTripGroup
        from master_data.models import CustomerType, Material, VehicleType
        from customers.models import Customer
        from trips.models import Trip
        from vehicles.models import Vehicle

        gj = LabourTripGroup.objects.create(
            date=self.day, trip_count=1, rate_per_trip=Decimal('450'),
            fill_type='JCB', load_type='',
        )
        gj.labourers.set([self.kishan])
        gh = LabourTripGroup.objects.create(
            date=self.day, trip_count=5, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        gh.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-DEST-LEAK', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-DEST-LEAK', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-LEAK-01', vehicle_type=vtype,
            registration_number='MH-LEAK-TRAC',
        )
        ctype, _ = CustomerType.objects.get_or_create(
            code='LEAK-CT', defaults={'name': 'LeakCust'}
        )
        cust = Customer.objects.create(
            customer_code='LEAK-RAHIM', name='Rahim Bhaiya',
            customer_type=ctype, is_active=True,
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand,
            destination='Itta Bhatti, Pipe Line', customer=cust,
            vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.kishan.pk): 1},
        )
        t.drivers.set([self.kishan])
        row = self._day_row()
        by_fill = {l['fill']: l for l in row['tractor_lines']}
        self.assertEqual(by_fill['JCB']['count'], 1)
        self.assertEqual(by_fill['JCB']['location'], '')
        self.assertEqual(by_fill['JCB']['drivers'], [('Kishan', 1)])
        self.assertEqual(by_fill['HAND']['count'], 4)
        self.assertEqual(by_fill['HAND']['location'], '')
        self.assertEqual(len(row['tractor_records']), 1)
        rec = row['tractor_records'][0]
        self.assertEqual(rec['destination'], 'Itta Bhatti, Pipe Line')
        self.assertEqual(rec['customer'], 'Rahim Bhaiya')
        self.assertEqual(rec['drivers'], [('Kishan', 1)])
        # Render check: destination sirf verified record line par, JCB stock
        # line driver ke saath par bina destination ke.
        response = self.client.get(
            reverse('labour:daily_activity'),
            {'from_date': '2026-10-09', 'to_date': '2026-10-09'},
        )
        html = response.content.decode()
        self.assertEqual(html.count('Itta Bhatti, Pipe Line'), 1)
        self.assertIn('1 Trip JCB | 1 Kishan', html)

    def test_only_stock_trips_show_no_destination(self):
        # Unlinked/no-customer Trip stock hai — fill line par destination nahi.
        from labour.models import LabourTripGroup
        from master_data.models import Material, VehicleType
        from trips.models import Trip
        from vehicles.models import Vehicle

        gj = LabourTripGroup.objects.create(
            date=self.day, trip_count=1, rate_per_trip=Decimal('450'),
            fill_type='JCB', load_type='',
        )
        gj.labourers.set([self.kishan])
        gh = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        gh.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-ONLY-STOCK', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-ONLY-STOCK', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-STOCK-ONLY-01', vehicle_type=vtype,
            registration_number='MH-STOCK-ONLY-TRAC',
        )
        Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='MIDC',
            vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 1},
        )
        row = self._day_row()
        for line in row['tractor_lines']:
            self.assertEqual(line['location'], '')
        by_fill = {l['fill']: l for l in row['tractor_lines']}
        # Driver names display-only hain — destination ke saath hi nahi hate.
        self.assertEqual(by_fill['JCB']['drivers'], [('Driver1', 1)])
        self.assertEqual(by_fill['HAND']['drivers'], [])
        self.assertEqual(len(row['tractor_records']), 1)
        rec = row['tractor_records'][0]
        self.assertEqual(rec['destination'], 'Stock')
        self.assertEqual(rec['customer'], '')
        self.assertEqual(rec['drivers'], [])
        self.assertEqual(rec['plain_drivers'], [])

    def test_two_customer_orders_keep_their_own_destinations(self):
        # Do alag orders: aggregate fill line par ek bhi destination na aaye;
        # har verified record apna destination/customer rakhe.
        from labour.models import LabourTripGroup
        from master_data.models import CustomerType, Material, VehicleType
        from customers.models import Customer
        from trips.models import Trip
        from vehicles.models import Vehicle

        gh = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        gh.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-TWO-ORDERS', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-TWO-ORDERS', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-TWO-ORDERS-01', vehicle_type=vtype,
            registration_number='MH-TWO-ORDERS-TRAC',
        )
        ctype, _ = CustomerType.objects.get_or_create(
            code='TWO-ORDERS-CT', defaults={'name': 'TwoOrders'}
        )
        expected = set()
        for code, name, dest in (
            ('TWO-ORDERS-A', 'Customer A', 'Site A'),
            ('TWO-ORDERS-B', 'Customer B', 'Site B'),
        ):
            cust = Customer.objects.create(
                customer_code=code, name=name,
                customer_type=ctype, is_active=True,
            )
            t = Trip.objects.create(
                trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
                total_amount=Decimal('100'), material=sand, destination=dest,
                customer=cust, vehicle=vehicle, trip_status='COMPLETED',
                driver_trip_counts={str(self.d1.pk): 1},
            )
            t.drivers.set([self.d1])
            expected.add((dest, name))
        row = self._day_row()
        by_fill = {l['fill']: l for l in row['tractor_lines']}
        self.assertEqual(by_fill['HAND']['count'], 2)
        self.assertEqual(by_fill['HAND']['location'], '')
        self.assertEqual(len(row['tractor_records']), 2)
        self.assertEqual(
            {(r['destination'], r['customer']) for r in row['tractor_records']},
            expected,
        )

    def test_tractor_customer_trips_subtracted_hand_first(self):
        # 12-Oct bug: fill 39 JCB + 5 HAND (= 44 labour trips) aur usi me
        # se 2 customer trips (1+1) — screen par 39+5+1+1 = 46 dikhta tha.
        # Customer trips fill me se nikalo (HAND pehle) taaki total 44 mile.
        from labour.models import LabourTripGroup
        from master_data.models import CustomerType, Material, VehicleType
        from customers.models import Customer
        from trips.models import Trip
        from vehicles.models import Vehicle

        gj = LabourTripGroup.objects.create(
            date=self.day, trip_count=39, rate_per_trip=Decimal('450'),
            fill_type='JCB', load_type='',
        )
        gj.labourers.set([self.kishan])
        gh = LabourTripGroup.objects.create(
            date=self.day, trip_count=5, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        gh.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-SUB12', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-SUB12', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-SUB12-01', vehicle_type=vtype,
            registration_number='MH-SUB12-TRAC',
        )
        ctype, _ = CustomerType.objects.get_or_create(
            code='SUB12-CT', defaults={'name': 'Sub12'}
        )
        for i, (code, name, dest) in enumerate([
            ('SUB12-A', 'CustomerA', 'SiteA'),
            ('SUB12-B', 'CustomerB', 'SiteB'),
        ]):
            cust = Customer.objects.create(
                customer_code=code, name=name,
                customer_type=ctype, is_active=True,
            )
            t = Trip.objects.create(
                trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
                total_amount=Decimal('100'), material=sand, destination=dest,
                customer=cust, vehicle=vehicle, trip_status='COMPLETED',
                driver_trip_counts={str(self.d1.pk): 1},
            )
            t.drivers.set([self.d1])
        row = self._day_row()
        by_fill = {l['fill']: l for l in row['tractor_lines']}
        # 2 customer trips HAND (5) me se — JCB untouched.
        self.assertEqual(by_fill['JCB']['count'], 39)
        self.assertEqual(by_fill['HAND']['count'], 3)
        self.assertEqual(len(row['tractor_records']), 2)
        shown = (
            sum(l['count'] for l in row['tractor_lines'])
            + sum(t['trips'] for t in row['tractor_records'])
        )
        self.assertEqual(shown, 44)

    def test_tractor_customer_subtract_spills_to_jcb(self):
        # HAND se zyada customer trips hon to bacha hua JCB me se —
        # HAND line zero par gayab, JCB net dikhe.
        from labour.models import LabourTripGroup
        from master_data.models import CustomerType, Material, VehicleType
        from customers.models import Customer
        from trips.models import Trip
        from vehicles.models import Vehicle

        gj = LabourTripGroup.objects.create(
            date=self.day, trip_count=39, rate_per_trip=Decimal('450'),
            fill_type='JCB', load_type='',
        )
        gj.labourers.set([self.kishan])
        gh = LabourTripGroup.objects.create(
            date=self.day, trip_count=1, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        gh.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-SPILL', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-SPILL', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-SPILL-01', vehicle_type=vtype,
            registration_number='MH-SPILL-TRAC',
        )
        ctype, _ = CustomerType.objects.get_or_create(
            code='SPILL-CT', defaults={'name': 'Spill'}
        )
        cust = Customer.objects.create(
            customer_code='SPILL-A', name='SpillCust',
            customer_type=ctype, is_active=True,
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='SiteX',
            customer=cust, vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 3},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        by_fill = {l['fill']: l for l in row['tractor_lines']}
        # 3 me se 1 HAND gaya (line gayab), 2 JCB me se.
        self.assertNotIn('HAND', by_fill)
        self.assertEqual(by_fill['JCB']['count'], 37)

    def test_tractor_record_counts_trips_not_rows(self):
        # 15-Oct bug: 1 Trip row me 2 trips (driver count 2) — record line
        # me "1" dikhta tha ("1 hi order"), jabki 2 trips gaye the.
        # Record line me actual trip count aana chahiye.
        from labour.models import LabourTripGroup
        from master_data.models import CustomerType, Material, VehicleType
        from customers.models import Customer
        from trips.models import Trip
        from vehicles.models import Vehicle

        gh = LabourTripGroup.objects.create(
            date=self.day, trip_count=4, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        gh.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-REC15', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        vtype, _ = VehicleType.objects.get_or_create(
            code='TRACTOR-REC15', defaults={'name': 'Tractor Trolley'}
        )
        vehicle = Vehicle.objects.create(
            vehicle_code='TRAC-REC15-01', vehicle_type=vtype,
            registration_number='MH-REC15-TRAC',
        )
        ctype, _ = CustomerType.objects.get_or_create(
            code='REC15-CT', defaults={'name': 'Rec15'}
        )
        cust = Customer.objects.create(
            customer_code='REC15-HARI', name='Hari Thekar',
            customer_type=ctype, is_active=True,
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('2'), rate=Decimal('100'),
            total_amount=Decimal('200'), material=sand, destination='Padoli',
            customer=cust, vehicle=vehicle, trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 2},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        self.assertEqual(len(row['tractor_records']), 1)
        self.assertEqual(row['tractor_records'][0]['trips'], 2)
        self.assertEqual(
            row['tractor_records'][0]['drivers'], [('Driver1', 2)]
        )
        # Fill net (4-2=2) + records (2) = 4 actual.
        shown = (
            sum(l['count'] for l in row['tractor_lines'])
            + sum(r['trips'] for r in row['tractor_records'])
        )
        self.assertEqual(shown, 4)

    def test_trip_material_header_counts_trips(self):
        # Header "(N trips)" records nahi, actual trips gine — lines ka
        # total header se mile (1 row × 3 trips = "(3 trips)").
        from master_data.models import Material
        from trips.models import Trip

        sand, _ = Material.objects.get_or_create(
            code='SAND-HDR', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('3'), rate=Decimal('100'),
            total_amount=Decimal('300'), material=sand, destination='MIDC',
            trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 3},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        self.assertEqual(len(row['trip_materials']), 1)
        self.assertEqual(row['trip_materials'][0]['total'], 3)

    def test_tractor_never_uses_hyva_trips(self):
        # Oct 9 bug: tractor line me Hyva trip ki location/driver aa gayi thi.
        # Ab tractor-vehicle trip na ho to blank — koi fallback nahi.
        from labour.models import LabourTripGroup
        from master_data.models import Material
        from trips.models import Trip

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=5, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g.labourers.set([self.kishan])
        sand, _ = Material.objects.get_or_create(
            code='SAND-HYVA-ONLY', defaults={'name': 'White Sand', 'unit': 'TRIP'}
        )
        t = Trip.objects.create(
            trip_date=self.day, quantity=Decimal('1'), rate=Decimal('100'),
            total_amount=Decimal('100'), material=sand, destination='MIDC',
            trip_status='COMPLETED',
            driver_trip_counts={str(self.d1.pk): 1},
        )
        t.drivers.set([self.d1])
        row = self._day_row()
        self.assertEqual(len(row['tractor_lines']), 1)
        self.assertEqual(row['tractor_lines'][0]['location'], '')
        self.assertEqual(row['tractor_lines'][0]['drivers'], [])

    def test_tractor_blank_without_trips(self):
        from labour.models import LabourTripGroup

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=5, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g.labourers.set([self.kishan])
        row = self._day_row()
        self.assertEqual(len(row['tractor_lines']), 1)
        self.assertEqual(row['tractor_lines'][0]['location'], '')
        self.assertEqual(row['tractor_lines'][0]['drivers'], [])

    def test_rozi_tables_include_trip_earnings(self):
        from labour.models import LabourTripGroup

        gaju = Labour.objects.create(
            name='Gaju', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE',
        )
        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='WHITE_HYVA',
        )
        g.labourers.set([gaju])
        LabourAdvance.objects.create(
            labour=gaju, date=self.day, amount=Decimal('300'),
        )
        row = self._day_row()
        tables = row['rozi_tables']
        sprows = [(r['name'], r['rozi'], r['advance'])
                  for r in tables['hyva_jcb']]
        # WHITE_HYVA rate auto 200 hota hai: 2 trips x 200 = 400 kamai
        # + 300 advance; Gaju missing nahi
        self.assertEqual(sprows, [('Gaju', Decimal('400'), Decimal('300'))])

    def test_rozi_tables_by_category(self):
        LabourRozi.objects.create(
            labour=self.raju, date=self.day, day_type='FULL',
        )
        LabourAdvance.objects.create(
            labour=self.raju, date=self.day, amount=Decimal('1000'),
        )
        LabourAdvance.objects.create(
            labour=self.kishan, date=self.day, amount=Decimal('200'),
        )
        row = self._day_row()
        tables = row['rozi_tables']
        self.assertEqual(
            [(r['name'], r['advance']) for r in tables['mistri']],
            [('Raju', Decimal('1000'))],
        )
        self.assertEqual(tables['mistri'][0]['sr'], 1)
        self.assertEqual(tables['mistri'][0]['rozi'], Decimal('800'))
        self.assertEqual(
            [(r['name'], r['rozi']) for r in tables['tractor']],
            [('Kishan', Decimal('0'))],
        )


class DailyActivityPageRenderTest(TestCase):
    """Naya drill-down render hota hai; excel/csv me day detail aata hai."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='daily-render-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.day = date(2026, 10, 9)
        self.op = Labour.objects.create(
            name='Santosh', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE',
        )
        self.mistri = Labour.objects.create(
            name='Raju', category='MISTRI', sub_category='MISTRI',
            is_active=True, status='ACTIVE',
        )

    def test_page_shows_new_sections(self):
        from labour.models import LabourTripGroup

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=3, rate_per_trip=Decimal('200'),
            fill_type='HAND', load_type='WHITE_HYVA',
        )
        g.labourers.set([self.op])
        LabourRozi.objects.create(
            labour=self.mistri, date=self.day, day_type='FULL',
        )
        response = self.client.get(
            reverse('labour:daily_activity'),
            {'from_date': '2026-10-09', 'to_date': '2026-10-09'},
        )
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        # Hyva-operator nahi → Trips block me Hyva line
        self.assertIn('>Trips<', html)
        self.assertIn('White Sand Hyva (3)', html)
        self.assertIn('Santosh', html)
        self.assertIn('White Sand', html)
        self.assertIn('Rozi — Mistri', html)
        self.assertIn('Raju', html)
        # Purana confusing ×count block gaya
        self.assertNotIn('day_trips', html)

    def test_excel_csv_day_detail(self):
        from labour.models import LabourTripGroup

        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('450'),
            fill_type='HAND', load_type='',
        )
        g.labourers.set([self.op])
        for export in ('excel', 'csv'):
            with self.subTest(export=export):
                response = self.client.get(
                    reverse('labour:daily_activity'),
                    {'from_date': '2026-10-09', 'to_date': '2026-10-09',
                     'export': export},
                )
                self.assertEqual(response.status_code, 200)
                if export == 'csv':
                    text = response.content.decode()
                    self.assertIn('DAY DETAIL', text)
                    self.assertIn('Tractor HAND', text)
                else:
                    self.assertIn(
                        'vnd.openxmlformats-officedocument',
                        response['Content-Type'],
                    )


class DailyActivityHolidayTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='daily-holiday-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.day = date(2026, 10, 9)
        self.holiday_only_day = date(2026, 10, 10)
        self.working = Labour.objects.create(
            name='Working Hyva', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE',
        )
        self.holiday_hyva = Labour.objects.create(
            name='Holiday Hyva', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE',
        )
        self.holiday_jcb = Labour.objects.create(
            name='Holiday JCB', category='JCB_OPERATOR',
            is_active=True, status='ACTIVE',
        )
        self.mistri = Labour.objects.create(
            name='Holiday Mistri', category='MISTRI', sub_category='MISTRI',
            is_active=True, status='ACTIVE',
        )
        group = LabourTripGroup.objects.create(
            date=self.day, trip_count=2, rate_per_trip=Decimal('100'),
            fill_type='HAND', load_type='WHITE_HYVA',
        )
        group.labourers.set([self.working])
        self.trip_total = group.total_amount

    def _create_holidays(self, day=None, include_working=False, include_mistri=False):
        day = day or self.day
        holidays = [
            LabourHoliday.objects.create(
                labour=self.holiday_hyva, date=day, note='Mela',
            ),
            LabourHoliday.objects.create(
                labour=self.holiday_jcb, date=day, note='Family function',
            ),
        ]
        if include_working:
            holidays.append(LabourHoliday.objects.create(
                labour=self.working, date=day, note='Leave',
            ))
        if include_mistri:
            holidays.append(LabourHoliday.objects.create(
                labour=self.mistri, date=day, note='Not a driver',
            ))
        return holidays

    def _day_row(self, start, end):
        from .views import _daily_activity_data

        data = _daily_activity_data(start, end)
        return data, data['day_list']

    def test_holiday_workers_shown_without_money_impact(self):
        from .views import _daily_activity_data

        before = _daily_activity_data(self.day, self.day)
        self._create_holidays(include_working=True, include_mistri=True)
        after = _daily_activity_data(self.day, self.day)

        row = next(r for r in after['day_list'] if r['date'] == self.day)
        self.assertEqual(
            {h.labour.name for h in row['day_holidays']},
            {'Holiday Hyva', 'Holiday JCB', 'Working Hyva'},
        )
        self.assertNotIn('Holiday Mistri', {
            h.labour.name for h in row['day_holidays']
        })
        self.assertTrue(any(
            r['name'] == 'Working Hyva'
            for r in row['rozi_tables']['hyva_jcb']
        ))

        for key in (
            'trip_count_total', 'trip_total', 'extra_total', 'advance_total',
            'driver_total', 'settle_cash', 'settle_deduct', 'grand_trips',
            'grand_extra', 'grand_advance',
        ):
            self.assertEqual(before[key], after[key], key)
        self.assertEqual(before['days'], after['days'])
        self.assertEqual(before['day_rollup'], after['day_rollup'])

    def test_holiday_only_date_is_day_list_only(self):
        self._create_holidays(day=self.holiday_only_day)

        data, rows = self._day_row(self.day, self.holiday_only_day)
        holiday_row = next(
            r for r in rows if r['date'] == self.holiday_only_day
        )
        self.assertEqual(
            [h.labour.name for h in holiday_row['day_holidays']],
            ['Holiday Hyva', 'Holiday JCB'],
        )
        self.assertEqual(holiday_row['trips'], Decimal('0'))
        self.assertEqual(holiday_row['extra'], Decimal('0'))
        self.assertEqual(holiday_row['advance'], Decimal('0'))
        self.assertEqual(data['days'], [self.day])
        self.assertNotIn(self.holiday_only_day, data['day_rollup'])
        self.assertEqual(data['trip_count_total'], 2)
        self.assertEqual(data['trip_total'], self.trip_total)

    def test_page_renders_holiday_badge_without_actions(self):
        holidays = self._create_holidays(include_working=True)

        response = self.client.get(
            reverse('labour:daily_activity'),
            {'from_date': self.day.isoformat(), 'to_date': self.day.isoformat()},
        )
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('>Holiday</span>', html)
        self.assertIn('Holiday Hyva', html)
        self.assertIn('Holiday JCB', html)
        self.assertIn('Working Hyva', html)
        self.assertIn('Mela', html)
        self.assertIn('Hyva Driver', html)
        self.assertIn('JCB Operator', html)
        for holiday in holidays:
            self.assertNotIn(
                reverse('labour:holiday_delete', args=[holiday.id]), html,
            )

    def test_holiday_only_date_renders_on_page(self):
        self._create_holidays(day=self.holiday_only_day)

        response = self.client.get(
            reverse('labour:daily_activity'),
            {'from_date': self.holiday_only_day.isoformat(),
             'to_date': self.holiday_only_day.isoformat()},
        )
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('Holiday Hyva', html)
        self.assertIn('Holiday JCB', html)
        self.assertNotIn('Is period me koi entry nahi hai', html)

    def test_excel_and_csv_include_holidays_in_day_detail_only(self):
        self._create_holidays()

        response = self.client.get(
            reverse('labour:daily_activity'),
            {'from_date': self.day.isoformat(), 'to_date': self.day.isoformat(),
             'export': 'excel'},
        )
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(filename=BytesIO(response.content), read_only=True)
        rows = [[cell.value for cell in row] for row in workbook.active.iter_rows()]
        holiday_row = next(
            row for row in rows
            if row[0] == 'Holiday' and row[1] == 'Holiday Hyva'
        )
        self.assertEqual(holiday_row[2], 'Hyva Driver')
        self.assertEqual(holiday_row[3], 'Mela')
        self.assertFalse(any(
            'HOLIDAYS DETAIL' in str(value)
            for row in rows for value in row if value
        ))

        response = self.client.get(
            reverse('labour:daily_activity'),
            {'from_date': self.day.isoformat(), 'to_date': self.day.isoformat(),
             'export': 'csv'},
        )
        self.assertEqual(response.status_code, 200)
        text = response.content.decode()
        self.assertIn('Holiday,Holiday Hyva,Hyva Driver,Mela', text)
        self.assertIn('Holiday,Holiday JCB,JCB Operator,Family function', text)
        self.assertNotIn('HOLIDAYS DETAIL', text)

    def test_viewer_can_view_but_gets_no_holiday_actions(self):
        from django.contrib.auth.models import Group

        self._create_holidays()
        viewer = get_user_model().objects.create_user(
            username='daily-holiday-viewer',
            password='test-password-123',
        )
        viewer.groups.add(Group.objects.get_or_create(name='Viewer')[0])
        self.client.force_login(viewer)

        response = self.client.get(
            reverse('labour:daily_activity'),
            {'from_date': self.day.isoformat(), 'to_date': self.day.isoformat()},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('Holiday Hyva', response.content.decode())
        self.assertNotIn(
            reverse('labour:holiday_delete', args=[
                self.holiday_hyva.holidays.get(date=self.day).id
            ]),
            response.content.decode(),
        )


class TripAddAnotherTest(TestCase):
    """Save & Add Another must stay on trip_add page, not redirect to labour:list."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='trip-add-again-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.l1 = Labour.objects.create(
            name='Hand', category='TRACTOR', is_active=True, status='ACTIVE'
        )
        self.l2 = Labour.objects.create(
            name='Ankush', category='TRACTOR', is_active=True, status='ACTIVE'
        )
        self.l3 = Labour.objects.create(
            name='Diwakar', category='TRACTOR', is_active=True, status='ACTIVE'
        )

    def test_save_add_another_stays_on_trip_add(self):
        response = self.client.post(
            reverse('labour:trip_add') + '?category=TRACTOR',
            data={
                'date': '2026-10-16',
                'trip_count': '2',
                'rate_per_trip': '450',
                'fill_type': 'HAND',
                'labourers': [str(self.l1.pk), str(self.l2.pk), str(self.l3.pk)],
                'add_another': '1',
            },
        )
        self.assertEqual(response.status_code, 302)
        # Must redirect back to trip_add page (add_another), NOT to labour:list
        self.assertIn('/labour/trips/add/', response.url)
        self.assertIn('next=add_another', response.url)
        self.assertNotIn('/labour/', response.url.replace('/labour/trips/add/', ''))

    def test_save_redirects_to_labour_list(self):
        """Plain Save (no add_another) redirects to labour:list."""
        response = self.client.post(
            reverse('labour:trip_add') + '?category=TRACTOR',
            data={
                'date': '2026-10-16',
                'trip_count': '2',
                'rate_per_trip': '450',
                'fill_type': 'HAND',
                'labourers': [str(self.l1.pk), str(self.l2.pk), str(self.l3.pk)],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/labour/')


class GudduJcbRateTest(TestCase):
    """Guddu Bhaiya ke JCB White Sand (WHITE_HYVA) rate ₹100 — baaki ₹200."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='guddu-rate-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.guddu = Labour.objects.create(
            name='Guddu Bhaiya',
            category='JCB_OPERATOR',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        self.other = Labour.objects.create(
            name='Santosh Bhaiya',
            category='JCB_OPERATOR',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )

    def _post_create(self, labour, day='2026-10-20'):
        return self.client.post(
            reverse('labour:jcb_trip_add'),
            data={
                'date': day,
                'labourers': [str(labour.pk)],
                'load_type_0': 'WHITE_HYVA',
                'trip_count_0': '3',
                'load_type_1': 'FLYASH_HYVA',
                'trip_count_1': '2',
            },
        )

    def test_guddu_white_hyva_rate_100(self):
        response = self._post_create(self.guddu)
        self.assertEqual(response.status_code, 302)
        white = LabourTripGroup.objects.get(
            date=date(2026, 10, 20), load_type='WHITE_HYVA'
        )
        self.assertEqual(white.rate_per_trip, Decimal('100'))
        self.assertEqual(white.total_amount, Decimal('300'))

    def test_guddu_other_loads_keep_default_rates(self):
        self._post_create(self.guddu)
        fly = LabourTripGroup.objects.get(
            date=date(2026, 10, 20), load_type='FLYASH_HYVA'
        )
        self.assertEqual(fly.rate_per_trip, Decimal('50'))
        self.assertEqual(fly.total_amount, Decimal('100'))

    def test_other_operator_white_hyva_stays_200(self):
        self._post_create(self.other)
        white = LabourTripGroup.objects.get(
            date=date(2026, 10, 20), load_type='WHITE_HYVA'
        )
        self.assertEqual(white.rate_per_trip, Decimal('200'))
        self.assertEqual(white.total_amount, Decimal('600'))

    def test_edit_recalculates_guddu_rate_to_100(self):
        group = LabourTripGroup.objects.create(
            date=date(2026, 10, 21),
            trip_count=2,
            load_type='WHITE_HYVA',
            fill_type='JCB',
        )
        group.labourers.add(self.guddu)
        self.assertEqual(group.rate_per_trip, Decimal('200'))

        response = self.client.post(
            reverse('labour:jcb_trip_edit', args=[group.pk]),
            data={
                'date': '2026-10-21',
                'labourers': [str(self.guddu.pk)],
                'load_type_0': 'WHITE_HYVA',
                'trip_count_0': '2',
            },
        )
        self.assertEqual(response.status_code, 302)
        group.refresh_from_db()
        self.assertEqual(group.rate_per_trip, Decimal('100'))
        self.assertEqual(group.total_amount, Decimal('200'))


class AnshuJcbRateTest(TestCase):
    """Anshu Mishra ke JCB White Hyva par default ₹100; manual rate editable."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='anshu-rate-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.anshu = Labour.objects.create(
            name='Anshu Mishra',
            category='JCB_OPERATOR',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )

    def _post_create(self, day, rows, labour=None):
        data = {
            'date': day,
            'labourers': [str((labour or self.anshu).pk)],
        }
        for i, row in enumerate(rows):
            data[f'load_type_{i}'] = row['load_type']
            data[f'trip_count_{i}'] = str(row['trips'])
            if row.get('rate') is not None:
                data[f'rate_{i}'] = str(row['rate'])
        return self.client.post(reverse('labour:jcb_trip_add'), data=data)

    def test_anshu_white_hyva_defaults_to_100(self):
        response = self._post_create(
            '2026-10-20',
            [
                {'load_type': 'WHITE_HYVA', 'trips': 3},
                {'load_type': 'FLYASH_HYVA', 'trips': 2},
            ],
        )
        self.assertEqual(response.status_code, 302)
        white = LabourTripGroup.objects.get(
            date=date(2026, 10, 20), load_type='WHITE_HYVA'
        )
        fly = LabourTripGroup.objects.get(
            date=date(2026, 10, 20), load_type='FLYASH_HYVA'
        )
        self.assertEqual(white.rate_per_trip, Decimal('100'))
        self.assertEqual(white.total_amount, Decimal('300'))
        self.assertEqual(fly.rate_per_trip, Decimal('50'))
        self.assertEqual(fly.total_amount, Decimal('100'))

    def test_anshu_edit_white_hyva_defaults_to_100(self):
        group = LabourTripGroup.objects.create(
            date=date(2026, 10, 21),
            trip_count=2,
            load_type='WHITE_HYVA',
            fill_type='JCB',
            rate_per_trip=Decimal('200'),
            total_amount=Decimal('400'),
        )
        group._keep_manual_rate = True
        group.save()
        group.labourers.add(self.anshu)

        response = self.client.post(
            reverse('labour:jcb_trip_edit', args=[group.pk]),
            data={
                'date': '2026-10-21',
                'labourers': [str(self.anshu.pk)],
                'load_type_0': 'WHITE_HYVA',
                'trip_count_0': '2',
            },
        )
        self.assertEqual(response.status_code, 302)
        group.refresh_from_db()
        self.assertEqual(group.rate_per_trip, Decimal('100'))
        self.assertEqual(group.total_amount, Decimal('200'))

    def test_manual_rate_200_for_anshu_white_hyva_saved(self):
        response = self._post_create(
            '2026-10-22',
            [{'load_type': 'WHITE_HYVA', 'trips': 4, 'rate': 200}],
        )
        self.assertEqual(response.status_code, 302)
        white = LabourTripGroup.objects.get(
            date=date(2026, 10, 22), load_type='WHITE_HYVA'
        )
        self.assertEqual(white.rate_per_trip, Decimal('200'))
        self.assertEqual(white.total_amount, Decimal('800'))

    def test_manual_rate_for_any_operator_saved(self):
        other = Labour.objects.create(
            name='Other JCB Operator',
            category='JCB_OPERATOR',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        response = self._post_create(
            '2026-10-23',
            [{'load_type': 'WHITE_HYVA', 'trips': 2, 'rate': 150}],
            labour=other,
        )
        self.assertEqual(response.status_code, 302)
        white = LabourTripGroup.objects.get(
            date=date(2026, 10, 23), load_type='WHITE_HYVA'
        )
        self.assertEqual(white.rate_per_trip, Decimal('150'))
        self.assertEqual(white.total_amount, Decimal('300'))

    def test_manual_rate_saved_on_edit_and_in_total(self):
        group = LabourTripGroup.objects.create(
            date=date(2026, 10, 24),
            trip_count=4,
            load_type='WHITE_HYVA',
            fill_type='JCB',
            rate_per_trip=Decimal('100'),
            total_amount=Decimal('400'),
        )
        group._keep_manual_rate = True
        group.save()
        group.labourers.add(self.anshu)

        response = self.client.post(
            reverse('labour:jcb_trip_edit', args=[group.pk]),
            data={
                'date': '2026-10-24',
                'labourers': [str(self.anshu.pk)],
                'load_type_0': 'WHITE_HYVA',
                'trip_count_0': '4',
                'rate_0': '200',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn('total=800', response.url)
        group.refresh_from_db()
        self.assertEqual(group.rate_per_trip, Decimal('200'))
        self.assertEqual(group.total_amount, Decimal('800'))

    def test_edit_page_exposes_saved_rate(self):
        group = LabourTripGroup.objects.create(
            date=date(2026, 10, 25),
            trip_count=3,
            load_type='WHITE_HYVA',
            fill_type='JCB',
            rate_per_trip=Decimal('200'),
            total_amount=Decimal('600'),
        )
        group._keep_manual_rate = True
        group.save()
        group.labourers.add(self.anshu)

        response = self.client.get(
            reverse('labour:jcb_trip_edit', args=[group.pk])
        )
        self.assertEqual(response.status_code, 200)
        row = response.context['existing_rows'][0]
        self.assertEqual(Decimal(str(row['rate_per_trip'])), Decimal('200'))

    def test_negative_rate_is_rejected_without_saving(self):
        response = self._post_create(
            '2026-10-26',
            [{'load_type': 'WHITE_HYVA', 'trips': 2, 'rate': -5}],
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            LabourTripGroup.objects.filter(date=date(2026, 10, 26)).exists()
        )
        self.assertContains(response, 'rate 0 ya usse zyada hona chahiye')

    def test_non_numeric_rate_is_rejected_without_saving(self):
        response = self._post_create(
            '2026-10-27',
            [{'load_type': 'WHITE_HYVA', 'trips': 2, 'rate': 'abc'}],
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            LabourTripGroup.objects.filter(date=date(2026, 10, 27)).exists()
        )
        self.assertContains(response, 'rate sahi number me dalo')


class PersonLinkTest(TestCase):
    """Same person across sections — shared advance, outstanding, settlement."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='person-link-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.tractor = Labour.objects.create(
            name='Mamaji',
            category='TRACTOR',
            trip_rate=Decimal('450'),
            is_active=True,
            status='ACTIVE',
        )
        self.mistri = Labour.objects.create(
            name='Mamaji',
            category='MISTRI',
            sub_category='MISTRI',
            base_daily_rate=Decimal('500.00'),
            is_active=True,
            status='ACTIVE',
        )
        self.day = date(2026, 10, 5)

    def _link(self):
        from . import person_service
        return person_service.link_labours(self.tractor, self.mistri)

    def test_same_date_advance_adds_not_overwrites(self):
        self.client.post(
            reverse('labour:advance_add_for', args=[self.tractor.pk]),
            data={'date': self.day.isoformat(), 'amount': '500', 'note': ''},
        )
        self.client.post(
            reverse('labour:advance_add_for', args=[self.tractor.pk]),
            data={'date': self.day.isoformat(), 'amount': '300', 'note': ''},
        )

        rows = LabourAdvance.objects.filter(labour=self.tractor, date=self.day)
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.first().amount, Decimal('800.00'))

    def test_link_merges_old_balance_into_primary(self):
        from .models import LabourOldBalance

        LabourOldBalance.objects.create(labour=self.tractor, amount=Decimal('500'))
        LabourOldBalance.objects.create(labour=self.mistri, amount=Decimal('300'))

        self._link()

        self.assertEqual(
            LabourOldBalance.objects.get(labour=self.tractor).amount,
            Decimal('800'),
        )
        self.assertEqual(
            LabourOldBalance.objects.get(labour=self.mistri).amount,
            Decimal('0'),
        )

    def test_combined_advance_visible_from_both_sections(self):
        from . import person_service

        self._link()
        LabourAdvance.objects.create(
            labour=self.tractor, date=self.day, amount=Decimal('500'),
        )
        LabourAdvance.objects.create(
            labour=self.mistri, date=self.day, amount=Decimal('300'),
        )

        self.assertEqual(
            person_service.advance_total_for_date(self.tractor, self.day),
            Decimal('800'),
        )
        self.assertEqual(
            person_service.advance_total_for_date(self.mistri, self.day),
            Decimal('800'),
        )

    def test_same_name_is_only_suggestion_until_linked(self):
        from . import person_service

        candidates = person_service.same_name_candidates(self.tractor)
        self.assertIn(self.mistri, candidates)
        self.assertFalse(person_service.is_linked(self.tractor))
        self.assertEqual(
            person_service.advance_total(self.tractor), Decimal('0')
        )

    def test_linked_trip_share_counted_once(self):
        from . import person_service

        self._link()
        group = LabourTripGroup.objects.create(
            date=self.day,
            trip_count=2,
            rate_per_trip=Decimal('450'),
            fill_type='HAND',
        )
        group.labourers.add(self.tractor, self.mistri)

        totals = person_service.salary_totals(
            self.tractor, date(2026, 10, 1), date(2026, 10, 31)
        )
        self.assertEqual(totals['trip_total'], Decimal('900'))

    def test_combined_settlement_no_double_deduction(self):
        from .models import LabourSettlement

        self._link()
        LabourExtraPayment.objects.create(
            labour=self.tractor, date=self.day, amount=Decimal('1000'),
        )
        LabourRozi.objects.create(
            labour=self.mistri, date=self.day, day_type='FULL',
        )
        LabourAdvance.objects.create(
            labour=self.tractor, date=self.day, amount=Decimal('200'),
        )
        LabourAdvance.objects.create(
            labour=self.mistri, date=self.day, amount=Decimal('300'),
        )
        settlement = LabourSettlement(
            labour=self.mistri,
            settlement_date=date(2026, 10, 6),
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 31),
            old_balance_before=Decimal('0'),
            old_balance_deducted=Decimal('0'),
            cash_paid=Decimal('0'),
        )

        settlement.recalculate()

        self.assertEqual(settlement.total_salary, Decimal('1800'))
        self.assertEqual(settlement.total_advance, Decimal('500'))
        self.assertEqual(settlement.net_payable, Decimal('1300'))
        self.assertEqual(settlement.final_old_balance, Decimal('-1300'))

    def test_unlink_leaves_shared_outstanding_with_remaining(self):
        from .models import LabourOldBalance

        LabourOldBalance.objects.create(labour=self.tractor, amount=Decimal('800'))
        self._link()

        response = self.client.post(
            reverse('labour:person_unlink', args=[self.tractor.pk])
        )

        self.assertEqual(response.status_code, 302)
        self.tractor.refresh_from_db()
        self.assertIsNone(self.tractor.person_id)
        self.assertIsNone(
            Labour.objects.get(pk=self.mistri.pk).person_id
        )
        self.assertEqual(
            LabourOldBalance.objects.get(labour=self.tractor).amount,
            Decimal('0'),
        )
        self.assertEqual(
            LabourOldBalance.objects.get(labour=self.mistri).amount,
            Decimal('800'),
        )

    def test_link_view_and_detail_combined_label(self):
        response = self.client.post(
            reverse('labour:person_link', args=[self.tractor.pk, self.mistri.pk])
        )

        self.assertEqual(response.status_code, 302)
        self.tractor.refresh_from_db()
        self.assertIsNotNone(self.tractor.person_id)

        detail = self.client.get(
            reverse('labour:detail', args=[self.mistri.pk])
        )
        content = detail.content.decode()
        self.assertIn('Combined (Tractor + Mistri)', content)
        self.assertIn('Also in Tractor', content)

    def test_overlap_blocks_only_new_settlement(self):
        from .models import LabourSettlement

        self._link()
        existing = LabourSettlement.objects.create(
            labour=self.tractor,
            settlement_date=date(2026, 10, 6),
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 10),
        )

        response = self.client.post(
            reverse('labour:settle', args=[self.mistri.pk]),
            data={
                'settlement_date': '2026-10-11',
                'period_start': '2026-10-05',
                'period_end': '2026-10-15',
                'old_balance_deducted': '0',
                'cash_paid': '0',
                'note': '',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(LabourSettlement.objects.count(), 1)

        edit = self.client.post(
            reverse('labour:settlement_edit', args=[existing.pk]),
            data={
                'settlement_date': '2026-10-06',
                'old_balance_deducted': '0',
                'cash_paid': '100',
                'note': '',
            },
        )
        self.assertEqual(edit.status_code, 302)
        existing.refresh_from_db()
        self.assertEqual(existing.cash_paid, Decimal('100'))

        revert = self.client.post(
            reverse('labour:settlement_revert', args=[existing.pk])
        )
        self.assertEqual(revert.status_code, 302)
        self.assertEqual(LabourSettlement.objects.count(), 0)

    def test_legacy_overlapping_settlements_editable_after_link(self):
        from .models import LabourSettlement

        first = LabourSettlement.objects.create(
            labour=self.tractor,
            settlement_date=date(2026, 10, 3),
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 10),
        )
        second = LabourSettlement.objects.create(
            labour=self.mistri,
            settlement_date=date(2026, 10, 8),
            period_start=date(2026, 10, 5),
            period_end=date(2026, 10, 15),
        )
        self._link()

        edit = self.client.post(
            reverse('labour:settlement_edit', args=[second.pk]),
            data={
                'settlement_date': '2026-10-08',
                'old_balance_deducted': '0',
                'cash_paid': '50',
                'note': '',
            },
        )
        self.assertEqual(edit.status_code, 302)
        second.refresh_from_db()
        self.assertEqual(second.cash_paid, Decimal('50'))

        revert = self.client.post(
            reverse('labour:settlement_revert', args=[second.pk])
        )
        self.assertEqual(revert.status_code, 302)
        self.assertTrue(LabourSettlement.objects.filter(pk=first.pk).exists())

    def test_multi_advance_prefills_combined_and_adds(self):
        self._link()
        LabourAdvance.objects.create(
            labour=self.tractor, date=self.day, amount=Decimal('500'),
        )
        LabourAdvance.objects.create(
            labour=self.mistri, date=self.day, amount=Decimal('300'),
        )

        response = self.client.get(
            reverse('labour:advance_multi'),
            {'date': self.day.isoformat(), 'category': 'MISTRI'},
        )
        rows = response.context['labour_rows']
        mistri_row = next(row for row in rows if row[0].pk == self.mistri.pk)
        self.assertEqual(mistri_row[2], Decimal('800'))

        self.client.post(
            reverse('labour:advance_multi'),
            data={
                'date': self.day.isoformat(),
                'category': 'MISTRI',
                f'amount_{self.mistri.pk}': '200',
            },
        )
        self.assertEqual(
            LabourAdvance.objects.get(labour=self.tractor, date=self.day).amount,
            Decimal('500'),
        )
        self.assertEqual(
            LabourAdvance.objects.get(labour=self.mistri, date=self.day).amount,
            Decimal('500'),
        )


class MinimumTripEarningTest(TestCase):
    """Hyva/JCB minimum trip earning: Bhatta-only when daily trips are low."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='minimum-trip-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.day = date(2026, 10, 20)
        self.hyva = Labour.objects.create(
            name='Min Hyva',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        self.jcb = Labour.objects.create(
            name='Min JCB',
            category='JCB_OPERATOR',
            is_active=True,
            status='ACTIVE',
        )
        self.period_start = date(2026, 10, 1)
        self.period_end = date(2026, 10, 31)

    def _trip(self, labour, amount, day=None, load_type='', trip_count=1):
        group = LabourTripGroup(
            date=day or self.day,
            trip_count=trip_count,
            rate_per_trip=Decimal(str(amount)),
            load_type=load_type,
        )
        group._keep_manual_rate = True
        group.save()
        group.labourers.add(labour)
        return group

    def _bhatta(self, labour, amount=200, day=None):
        return LabourExtraPayment.objects.create(
            labour=labour,
            date=day or self.day,
            amount=Decimal(str(amount)),
            note='Bhatta',
        )

    def _totals(self, labour):
        from . import person_service

        return person_service.salary_totals(
            labour, self.period_start, self.period_end
        )

    def test_below_threshold_with_bhatta_counts_only_bhatta(self):
        self._trip(self.hyva, 100)
        self._bhatta(self.hyva)

        totals = self._totals(self.hyva)

        self.assertEqual(totals['trip_total'], Decimal('100'))
        self.assertEqual(totals['trip_payable'], Decimal('0'))
        self.assertEqual(totals['minimum_adjustment'], Decimal('100'))
        self.assertEqual(totals['bhatta_total'], Decimal('200'))
        self.assertEqual(totals['total_salary'], Decimal('200'))

    def test_at_threshold_with_bhatta_counts_trip_and_bhatta(self):
        self._trip(self.hyva, 200)
        self._bhatta(self.hyva)

        totals = self._totals(self.hyva)

        self.assertEqual(totals['trip_payable'], Decimal('200'))
        self.assertEqual(totals['minimum_adjustment'], Decimal('0'))
        self.assertEqual(totals['total_salary'], Decimal('400'))

    def test_below_threshold_without_bhatta_counts_trip(self):
        self._trip(self.hyva, 100)

        totals = self._totals(self.hyva)

        self.assertEqual(totals['trip_payable'], Decimal('100'))
        self.assertEqual(totals['minimum_adjustment'], Decimal('0'))
        self.assertEqual(totals['total_salary'], Decimal('100'))

    def test_two_trips_same_day_are_summed_before_threshold(self):
        self._trip(self.hyva, 100)
        self._trip(self.hyva, 150)
        self._bhatta(self.hyva)

        totals = self._totals(self.hyva)

        self.assertEqual(totals['trip_total'], Decimal('250'))
        self.assertEqual(totals['trip_payable'], Decimal('250'))
        self.assertEqual(totals['minimum_adjustment'], Decimal('0'))
        self.assertEqual(totals['total_salary'], Decimal('450'))

    def test_linked_same_role_trips_are_summed_before_threshold(self):
        from . import person_service

        hyva_second = Labour.objects.create(
            name='Min Hyva Second',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
        )
        person_service.link_labours(self.hyva, hyva_second)
        self._trip(self.hyva, 100)
        self._trip(hyva_second, 100)
        self._bhatta(self.hyva)

        totals = self._totals(self.hyva)

        self.assertEqual(totals['trip_total'], Decimal('200'))
        self.assertEqual(totals['trip_payable'], Decimal('200'))
        self.assertEqual(totals['minimum_adjustment'], Decimal('0'))
        self.assertEqual(totals['total_salary'], Decimal('400'))

    def test_jcb_uses_its_own_threshold(self):
        from .models import LabourMinimumEarning

        LabourMinimumEarning.objects.update_or_create(
            category='HYVA_DRIVER', defaults={'amount': Decimal('200')},
        )
        LabourMinimumEarning.objects.update_or_create(
            category='JCB_OPERATOR', defaults={'amount': Decimal('300')},
        )
        self._trip(self.jcb, 250)
        self._bhatta(self.jcb)

        totals = self._totals(self.jcb)

        self.assertEqual(totals['trip_payable'], Decimal('0'))
        self.assertEqual(totals['minimum_adjustment'], Decimal('250'))
        self.assertEqual(totals['total_salary'], Decimal('200'))

    def test_detail_shows_not_counted_label_and_payable_amount(self):
        self._trip(self.hyva, 100)
        self._bhatta(self.hyva)

        response = self.client.get(
            reverse('labour:detail', args=[self.hyva.pk]),
            {
                'from_date': self.period_start.isoformat(),
                'to_date': self.period_end.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('Not counted (below minimum)', content)
        self.assertIn('Payable Amount', content)

    def test_statement_exposes_payable_and_adjustment(self):
        self._trip(self.hyva, 100)
        self._bhatta(self.hyva)

        st = _labour_statement_for_period(
            self.hyva, self.period_start, self.period_end,
        )

        self.assertEqual(st['trip_total'], Decimal('100'))
        self.assertEqual(st['minimum_adjustment'], Decimal('100'))
        self.assertEqual(st['trip_payable'], Decimal('0'))
        self.assertEqual(st['total_salary'], Decimal('200'))
        self.assertTrue(st['rows'][0]['below_minimum'])

    def test_breakdown_itemizes_below_minimum_day_and_sums_to_adjustment(self):
        from .models import LabourMinimumEarning

        LabourMinimumEarning.objects.update_or_create(
            category='HYVA_DRIVER', defaults={'amount': Decimal('300')},
        )
        self._trip(self.hyva, 100, load_type='FLYASH_HYVA')
        self._trip(self.hyva, 100, load_type='HALFTON_WHITE')
        self._bhatta(self.hyva)

        st = _labour_statement_for_period(
            self.hyva, self.period_start, self.period_end,
        )

        self.assertEqual(st['minimum_adjustment'], Decimal('200'))
        self.assertEqual(len(st['minimum_breakdown']), 1)
        day = st['minimum_breakdown'][0]
        self.assertEqual(day['date'], self.day)
        self.assertEqual(day['trip_total'], Decimal('200'))
        self.assertEqual(day['bhatta_total'], Decimal('200'))
        self.assertEqual(day['not_counted'], Decimal('200'))
        self.assertEqual(day['thresholds'], [Decimal('300')])
        self.assertEqual(
            {item['label'] for item in day['items']},
            {'Fly Ash Hyva', 'Halfton White'},
        )
        self.assertEqual(
            sum(item['amount'] for item in day['items']),
            day['not_counted'],
        )
        self.assertTrue(all(item['below_minimum'] for item in day['items']))

    def test_no_breakdown_when_minimum_rule_does_not_apply(self):
        self._trip(self.hyva, 200, load_type='FLYASH_HYVA')
        self._bhatta(self.hyva)

        st = _labour_statement_for_period(
            self.hyva, self.period_start, self.period_end,
        )

        self.assertEqual(st['minimum_adjustment'], Decimal('0'))
        self.assertEqual(st['minimum_breakdown'], [])

    def test_statement_pdf_and_excel_include_itemized_breakdown(self):
        from pypdf import PdfReader

        self._trip(self.hyva, 100, load_type='FLYASH_HYVA')
        self._bhatta(self.hyva)
        params = {
            'from_date': self.period_start.isoformat(),
            'to_date': self.period_end.isoformat(),
        }

        pdf = self.client.get(
            reverse('labour:statement_export', args=[self.hyva.id]),
            {**params, 'export': 'pdf'},
        )
        self.assertEqual(pdf.status_code, 200)
        pdf_text = '\n'.join(
            (page.extract_text() or '')
            for page in PdfReader(BytesIO(pdf.content)).pages
        )
        for expected in (
            'Not Counted - Day-wise Breakdown',
            '20-Oct-2026', 'Fly Ash Hyva', '₹ 100.00',
        ):
            self.assertIn(expected, pdf_text)

        excel = self.client.get(
            reverse('labour:statement_export', args=[self.hyva.id]),
            {**params, 'export': 'excel'},
        )
        workbook = load_workbook(filename=BytesIO(excel.content), read_only=True)
        rows = [
            [cell.value for cell in row]
            for row in workbook.active.iter_rows()
        ]
        values = [cell for row in rows for cell in row]
        self.assertIn('Not Counted - Day-wise Breakdown', values)
        self.assertIn('20-Oct-2026', values)
        self.assertIn('Fly Ash Hyva', values)
        self.assertIn(100, values)

    def test_summary_web_pdf_and_excel_include_itemized_breakdown(self):
        from pypdf import PdfReader

        self._trip(self.hyva, 100, load_type='FLYASH_HYVA')
        self._bhatta(self.hyva)
        params = {
            'from_date': self.period_start.isoformat(),
            'to_date': self.period_end.isoformat(),
        }

        web = self.client.get(reverse('labour:summary'), params)
        self.assertEqual(web.status_code, 200)
        content = web.content.decode()
        for expected in ('Fly Ash Hyva', '20-Oct-2026', 'Not Counted'):
            self.assertIn(expected, content)

        pdf = self.client.get(
            reverse('labour:summary'), {**params, 'export': 'pdf'},
        )
        pdf_text = '\n'.join(
            (page.extract_text() or '')
            for page in PdfReader(BytesIO(pdf.content)).pages
        )
        for expected in ('Fly Ash Hyva', '20-Oct-2026', '100'):
            self.assertIn(expected, pdf_text)

        excel = self.client.get(
            reverse('labour:summary'), {**params, 'export': 'excel'},
        )
        workbook = load_workbook(filename=BytesIO(excel.content), read_only=True)
        values = [
            cell.value
            for row in workbook.active.iter_rows()
            for cell in row
        ]
        self.assertIn('Fly Ash Hyva', values)
        self.assertIn('20-Oct-2026', values)

    def test_detail_trip_row_shows_type_and_not_counted(self):
        self._trip(self.hyva, 100, load_type='FLYASH_HYVA')
        self._bhatta(self.hyva)

        response = self.client.get(
            reverse('labour:detail', args=[self.hyva.pk]),
            {
                'from_date': self.period_start.isoformat(),
                'to_date': self.period_end.isoformat(),
            },
        )

        content = response.content.decode()
        self.assertIn('Fly Ash Hyva', content)
        self.assertIn('Not counted', content)

    def test_payment_summary_shows_not_counted_and_payable(self):
        from .views import _payment_summary_rows

        self._trip(self.hyva, 100)
        self._bhatta(self.hyva)

        rows = _payment_summary_rows(self._statement(), 'Total Bhatta')
        values = dict((label, value) for label, value in rows if label)

        self.assertEqual(
            values['Less: Not Counted (below minimum)'],
            Decimal('-100'),
        )
        self.assertEqual(values['Payable Amount'], Decimal('200'))

    def _statement(self):
        return _labour_statement_for_period(
            self.hyva, self.period_start, self.period_end,
        )

    def test_summary_page_and_exports_include_not_counted(self):
        self._trip(self.hyva, 100)
        self._bhatta(self.hyva)

        response = self.client.get(
            reverse('labour:summary'),
            {'from_date': self.period_start.isoformat(),
             'to_date': self.period_end.isoformat()},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('Not Counted', response.content.decode())

        for export in ('excel', 'pdf'):
            response = self.client.get(
                reverse('labour:summary'),
                {'from_date': self.period_start.isoformat(),
                 'to_date': self.period_end.isoformat(),
                 'export': export},
            )
            self.assertEqual(response.status_code, 200)

    def test_new_settlement_preview_uses_minimum_rule(self):
        self._trip(self.hyva, 100)
        self._bhatta(self.hyva)

        response = self.client.get(
            reverse('labour:settle', args=[self.hyva.pk]),
            {'period_start': self.period_start.isoformat(),
             'period_end': self.period_end.isoformat()},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['preview'].total_salary, Decimal('200')
        )

    def test_existing_saved_settlement_is_not_recalculated_on_edit(self):
        from .models import LabourSettlement

        self._trip(self.hyva, 100)
        self._bhatta(self.hyva)
        settlement = LabourSettlement.objects.create(
            labour=self.hyva,
            settlement_date=self.day,
            period_start=self.period_start,
            period_end=self.period_end,
            total_salary=Decimal('999'),
            total_advance=Decimal('0'),
            net_payable=Decimal('999'),
            old_balance_before=Decimal('0'),
            old_balance_deducted=Decimal('0'),
            cash_paid=Decimal('0'),
            final_old_balance=Decimal('-999'),
        )

        response = self.client.post(
            reverse('labour:settlement_edit', args=[settlement.pk]),
            data={
                'settlement_date': self.day.isoformat(),
                'old_balance_deducted': '0',
                'cash_paid': '50',
                'note': '',
            },
        )

        self.assertEqual(response.status_code, 302)
        settlement.refresh_from_db()
        self.assertEqual(settlement.total_salary, Decimal('999'))
        self.assertEqual(settlement.total_advance, Decimal('0'))
        self.assertEqual(settlement.net_payable, Decimal('999'))
        self.assertEqual(settlement.final_old_balance, Decimal('-949'))

    def test_saved_settlement_totals_are_not_rewritten_by_statement_or_exports(self):
        from .models import LabourSettlement

        self._trip(self.hyva, 100)
        self._bhatta(self.hyva)
        settlement = LabourSettlement.objects.create(
            labour=self.hyva,
            settlement_date=self.day,
            period_start=self.period_start,
            period_end=self.period_end,
            total_salary=Decimal('999'),
            total_advance=Decimal('0'),
            net_payable=Decimal('999'),
            old_balance_before=Decimal('0'),
            old_balance_deducted=Decimal('0'),
            cash_paid=Decimal('0'),
            final_old_balance=Decimal('-999'),
        )

        _labour_statement_for_period(self.hyva, self.period_start, self.period_end)
        self.client.get(
            reverse('labour:statement_export', args=[self.hyva.pk]),
            {'from_date': self.period_start.isoformat(),
             'to_date': self.period_end.isoformat(), 'export': 'excel'},
        )
        self.client.get(
            reverse('labour:statement_export', args=[self.hyva.pk]),
            {'from_date': self.period_start.isoformat(),
             'to_date': self.period_end.isoformat()},
        )

        settlement.refresh_from_db()
        self.assertEqual(settlement.total_salary, Decimal('999'))
        self.assertEqual(settlement.net_payable, Decimal('999'))
        self.assertEqual(settlement.final_old_balance, Decimal('-999'))


class MinimumEarningSettingsTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            username='minimum-owner', password='test-password-123',
        )
        self.viewer = user_model.objects.create_user(
            username='minimum-viewer', password='test-password-123',
        )
        from django.contrib.auth.models import Group
        self.viewer.groups.add(Group.objects.get_or_create(name='Viewer')[0])
        self.operator_user = user_model.objects.create_user(
            username='minimum-operator', password='test-password-123',
        )
        self.operator_labour = Labour.objects.create(
            name='Operator Own',
            category='JCB_OPERATOR',
            is_active=True,
            status='ACTIVE',
            user=self.operator_user,
        )
        self.client.force_login(self.owner)

    def test_owner_sees_note_and_can_save_thresholds(self):
        from .models import LabourMinimumEarning

        response = self.client.get(reverse('labour:minimum_earning'))
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'Changing this affects unsettled records.',
            response.content.decode(),
        )

        response = self.client.post(
            reverse('labour:minimum_earning'),
            {'hyva_amount': '250', 'jcb_amount': '300'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            LabourMinimumEarning.objects.get(category='HYVA_DRIVER').amount,
            Decimal('250'),
        )
        self.assertEqual(
            LabourMinimumEarning.objects.get(category='JCB_OPERATOR').amount,
            Decimal('300'),
        )

    def test_viewer_cannot_open_settings(self):
        self.client.force_login(self.viewer)
        response = self.client.get(reverse('labour:minimum_earning'))
        self.assertEqual(response.status_code, 302)

    def test_operator_cannot_open_settings(self):
        self.client.force_login(self.operator_user)
        response = self.client.get(reverse('labour:minimum_earning'))
        self.assertEqual(response.status_code, 302)


class TractorTripExportTest(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='tractor-export-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.tractor = Labour.objects.create(
            name='Tractor Ram',
            category='TRACTOR',
            base_daily_rate=Decimal('450.00'),
            is_active=True,
            status='ACTIVE',
        )
        self.hyva = Labour.objects.create(
            name='Hyva Shyam',
            category='HYVA_DRIVER',
            is_active=True,
            status='ACTIVE',
            is_driver=True,
        )
        self._trip(date(2026, 11, 1), 6, 'HAND', self.tractor)
        self._trip(date(2026, 11, 2), 32, 'JCB', self.tractor)
        self._trip(date(2026, 11, 2), 4, 'HAND', self.tractor)
        self._trip(date(2026, 11, 5), 15, 'JCB', self.tractor)
        self._trip(date(2026, 11, 5), 5, 'HAND', self.tractor)
        self._trip(date(2026, 10, 31), 10, 'HAND', self.tractor)
        self._trip(date(2026, 11, 3), 99, 'HAND', self.hyva)

    def _trip(self, day, trips, fill_type, labour):
        group = LabourTripGroup.objects.create(
            date=day,
            trip_count=trips,
            fill_type=fill_type,
            rate_per_trip=Decimal('450.00'),
        )
        group.labourers.add(labour)
        return group

    def test_tractor_page_shows_export_dialog(self):
        response = self.client.get(
            reverse('labour:trips'),
            {'category': 'TRACTOR'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="tractor-export-dialog"')
        self.assertContains(response, 'Export Tractor Trips')

    def test_non_tractor_page_hides_export_dialog(self):
        response = self.client.get(
            reverse('labour:trips'),
            {'category': 'HYVA_DRIVER'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'id="tractor-export-dialog"')

    def test_viewer_can_open_and_use_tractor_export(self):
        from django.contrib.auth.models import Group

        viewer = get_user_model().objects.create_user(
            username='tractor-export-viewer',
            password='test-password-123',
        )
        viewer.groups.add(Group.objects.get_or_create(name='Viewer')[0])
        self.client.force_login(viewer)

        page = self.client.get(
            reverse('labour:trips'),
            {'category': 'TRACTOR'},
        )
        self.assertContains(page, 'id="tractor-export-dialog"')

        response = self.client.get(
            '/labour/trips/export/',
            {'mode': 'month', 'month': '2026-11', 'export': 'csv'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('02-Nov-2026', response.content.decode())

    def test_month_csv_contains_date_summary_and_month_total(self):
        response = self.client.get(
            '/labour/trips/export/',
            {'mode': 'month', 'month': '2026-11', 'export': 'csv'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('text/csv'))
        self.assertIn(
            'tractor-trips-November-2026.csv',
            response['Content-Disposition'],
        )
        rows = list(csv.reader(StringIO(response.content.decode())))
        self.assertEqual(
            rows[0],
            ['Month', 'Date', 'Total Trips', 'JCB', 'HAND'],
        )
        self.assertIn(
            ['November 2026', '02-Nov-2026', '36', '32', '4'],
            rows,
        )
        self.assertIn(
            ['November 2026', '05-Nov-2026', '20', '15', '5'],
            rows,
        )
        self.assertIn(
            ['November 2026', 'Month Total', '62', '47', '15'],
            rows,
        )
        self.assertFalse(
            any('31-Oct-2026' in cell for row in rows for cell in row)
        )
        self.assertFalse(
            any('03-Nov-2026' in cell for row in rows for cell in row)
        )

    def test_custom_range_excel_contains_only_selected_dates(self):
        response = self.client.get(
            '/labour/trips/export/',
            {
                'mode': 'range',
                'from_date': '2026-11-02',
                'to_date': '2026-11-05',
                'export': 'excel',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response['Content-Type'].startswith(
                'application/vnd.openxmlformats-officedocument'
            )
        )
        workbook = load_workbook(
            filename=BytesIO(response.content),
            read_only=True,
        )
        rows = [
            [cell.value for cell in row]
            for row in workbook.active.iter_rows()
        ]
        header = next(row for row in rows if row[:2] == ['Month', 'Date'])
        self.assertEqual(
            header[:5],
            ['Month', 'Date', 'Total Trips', 'JCB', 'HAND'],
        )
        self.assertTrue(any(
            row[1] == '02-Nov-2026'
            and row[2] == 36
            and row[3] == 32
            and row[4] == 4
            for row in rows
        ))
        self.assertTrue(any(
            row[1] == '05-Nov-2026'
            and row[2] == 20
            and row[3] == 15
            and row[4] == 5
            for row in rows
        ))
        self.assertFalse(any(row[1] == '01-Nov-2026' for row in rows))
        self.assertTrue(any(
            row[1] == 'Month Total'
            and row[2] == 56
            and row[3] == 47
            and row[4] == 9
            for row in rows
        ))

    def test_reversed_custom_range_is_normalized(self):
        response = self.client.get(
            '/labour/trips/export/',
            {
                'mode': 'range',
                'from_date': '2026-11-05',
                'to_date': '2026-11-02',
                'export': 'csv',
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn('02-Nov-2026', body)
        self.assertIn('05-Nov-2026', body)
        self.assertNotIn('01-Nov-2026', body)

    def test_month_pdf_is_valid_and_contains_summary(self):
        from pypdf import PdfReader

        response = self.client.get(
            '/labour/trips/export/',
            {'mode': 'month', 'month': '2026-11', 'export': 'pdf'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('application/pdf'))
        text = '\n'.join(
            (page.extract_text() or '')
            for page in PdfReader(BytesIO(response.content)).pages
        )
        self.assertIn('TRACTOR TRIP SUMMARY', text)
        self.assertIn('02-Nov-2026', text)
        self.assertIn('Month Total', text)

    def test_empty_range_csv_says_no_trips_found(self):
        response = self.client.get(
            '/labour/trips/export/',
            {
                'mode': 'range',
                'from_date': '2025-01-01',
                'to_date': '2025-01-02',
                'export': 'csv',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('No trips found', response.content.decode())


class DailyActivityRedesignTest(TestCase):
    """Daily Activity redesign: Period Summary card, grid columns, day drawer."""

    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='daily-redesign-tester',
            password='test-password-123',
        )
        self.client.force_login(self.user)
        self.day = date(2026, 10, 9)
        self.op = Labour.objects.create(
            name='Santosh', category='HYVA_DRIVER',
            is_active=True, status='ACTIVE',
        )
        g = LabourTripGroup.objects.create(
            date=self.day, trip_count=3, rate_per_trip=Decimal('200'),
            fill_type='HAND', load_type='WHITE_HYVA',
        )
        g.labourers.set([self.op])
        params = {'from_date': '2026-10-09', 'to_date': '2026-10-09'}
        response = self.client.get(reverse('labour:daily_activity'), params)
        self.assertEqual(response.status_code, 200)
        self.html = response.content.decode()

    def test_period_summary_card_present(self):
        self.assertIn('Period Summary', self.html)
        self.assertIn('Period payments', self.html)
        self.assertIn('Net Balance', self.html)
        self.assertIn('Trips Total', self.html)
        self.assertIn('Rozi/Bhatta', self.html)
        self.assertIn('Advance', self.html)
        # Purana collapsible stats block hat gaya
        self.assertNotIn('Show Stats', self.html)

    def test_grid_columns_and_rollup(self):
        self.assertIn('da-grid', self.html)
        self.assertIn('da-left', self.html)
        self.assertIn('da-right', self.html)
        self.assertIn('Day-wise Rollup', self.html)
        self.assertIn('da-day-row', self.html)
        self.assertIn('da-day-detail', self.html)
        # Rollup card header + drawer markup (helper hint copy trimmed)
        self.assertNotIn('Tap any date row to view daily trip & settlement breakdown', self.html)
        self.assertIn('da-day-drawer', self.html)
        self.assertIn('da-drawer-body', self.html)
        # Net Balance stat placeholder for client-side computation
        self.assertIn('da-net-balance', self.html)
        # Purana days_toggle JS hat gaya
        self.assertNotIn('days_toggle', self.html)

    def test_day_details_are_templates(self):
        # Review fix: per-day detail must be a <template>, not a div in tbody
        self.assertIn('<template class="da-day-detail"', self.html)
        self.assertNotIn('<div class="da-day-detail"', self.html)

    def test_drawer_hidden_via_class_not_attribute(self):
        # Review fix (Critical 1): drawer must start hidden via the
        # .hidden class; the hidden attribute must not be used.
        self.assertIn('class="da-day-drawer hidden"', self.html)
        self.assertNotIn('class="da-day-drawer" hidden', self.html)
        self.assertNotIn('.da-day-drawer[hidden]', self.html)

    def test_drawer_shows_day_totals(self):
        # Review fix (Important 3): drawer header has day totals slots
        self.assertIn('id="da-drawer-trips"', self.html)
        self.assertIn('id="da-drawer-extra"', self.html)
        self.assertIn('id="da-drawer-advance"', self.html)
        # Row carries raw totals for the JS (rendered as raw numbers)
        self.assertRegex(self.html, r'data-trips="[0-9.]+"')
        self.assertRegex(self.html, r'data-extra="[0-9.]+"')
        self.assertRegex(self.html, r'data-advance="[0-9.]+"')

    def test_da_stats_css_and_data_values_raw(self):
        # Tokenized page stylesheet + body scope class must be wired in
        self.assertIn('daily-activity.css', self.html)
        self.assertIn('daily-activity', self.html)
        # data-value must contain a raw number (no Indian comma grouping)
        import re
        self.assertRegex(self.html, r'data-value="[0-9.]+"')
        # Net Balance JS must parse data-value (raw numbers) and format via inrFormat
        self.assertIn("parseFloat(t.dataset.value || '0')", self.html)
        self.assertIn("window.inrFormat(n, 0)", self.html)
        self.assertIn("initStatCountUp", self.html)

    def test_day_detail_has_no_period_driver_payments(self):
        self.assertNotIn('Driver Payments (period range)', self.html)

    def test_empty_state(self):
        response = self.client.get(
            reverse('labour:daily_activity'),
            {'from_date': '2026-01-01', 'to_date': '2026-01-02'},
        )
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('Is period me koi entry nahi hai', html)
