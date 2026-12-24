"""
Labour views — flexible per-trip groups, extras, advances, driver payments,
old balance tracking & settlement.

All views require login. Mobile-first styling. Date filters use the same
"from / to" pattern as the rest of the app.
"""

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from core.money import format_inr, EXCEL_INR_FORMAT_2, EXCEL_INR_FORMAT_0, EXCEL_NUMBER_FORMAT_2, EXCEL_NUMBER_FORMAT_0
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.cache import never_cache
from django.db import transaction
from django.db.models import F, Max, Sum
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.urls import reverse
from django.views.decorators.http import require_POST

from openpyxl import Workbook
from openpyxl.styles import Font
from io import BytesIO

from .forms import (
    LabourForm,
    LabourTripGroupForm,
    LabourHyvaTripForm,
    LabourJcbTripForm,
    LabourExtraPaymentForm,
    LabourAdvanceForm,
    LabourDriverPaymentForm,
    LabourSettlementForm,
    LabourRoziForm,
    LabourMinimumEarningForm,
)
from .models import (
    Labour,
    LabourTripGroup,
    LabourExtraPayment,
    LabourAdvance,
    LabourDriverPayment,
    LabourSettlement,
    LabourRozi,
    LabourHoliday,
    LabourMinimumEarning,
)
from . import person_service


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------

@login_required(login_url='/login/')
def minimum_earning(request):
    """Owner-only Hyva/JCB minimum trip-earning thresholds."""
    if getattr(request, 'is_operator', False) or getattr(request, 'is_viewer', False):
        return redirect('labour:list')

    amounts = person_service.minimum_amounts()
    if request.method == 'POST':
        form = LabourMinimumEarningForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                for category, field in (
                    ('HYVA_DRIVER', 'hyva_amount'),
                    ('JCB_OPERATOR', 'jcb_amount'),
                ):
                    LabourMinimumEarning.objects.update_or_create(
                        category=category,
                        defaults={'amount': form.cleaned_data[field]},
                    )
            messages.success(request, 'Minimum trip earning settings saved.')
            return redirect('labour:minimum_earning')
    else:
        form = LabourMinimumEarningForm(initial={
            'hyva_amount': amounts.get('HYVA_DRIVER'),
            'jcb_amount': amounts.get('JCB_OPERATOR'),
        })

    return render(request, 'labour/minimum_earning.html', {
        'form': form,
        'page_title': 'Minimum Trip Earning',
    })


def _parse_date(s, default=None):
    if not s:
        return default
    try:
        return date.fromisoformat(s)
    except (TypeError, ValueError):
        return default


def _ensure_old_balance(labour):
    """Shared outstanding — linked person ka ek hi figure (person_service)."""
    return person_service.ensure_old_balance(labour)


def _safe_back_url(request, fallback):
    """Detail/Form Back button ke liye category-aware parent URL.

    `?from=` sirf tabhi maana jata hai jab wo isi app ka path ho
    (/labour/ se start) — bahar ki URL (open redirect) ya doosre section
    ki URL reject karke fallback milta hai. Fallback = relevant category
    list, kabhi hardcoded main list nahi.
    """
    raw = (request.GET.get('from') or '').strip()
    if raw.startswith('/labour/'):
        return raw
    return fallback


def _day_aggregates_for_labour(labour, period_start, period_end, combined=False):
    """
    Build per-day rows: Date | Trips amount | Extra | Payable | Advance.

    combined=True → linked person ke saare sections ka day-wise data
    (Book/statement/PDF ke liye); detail page section-specific rehta hai.
    Trip amounts remain raw; `trip_payable`/`payable_amount` include the
    Hyva/JCB minimum-earning rule, and `below_minimum` marks affected days.
    """
    members = (
        person_service.person_members(labour) if combined else [labour]
    )
    day_data = person_service.day_earnings(
        members, period_start, period_end, combined=combined,
    )

    zero = Decimal('0')
    rows = []
    for day, data in sorted(day_data.items(), reverse=True):
        rows.append({
            'date': day,
            'trips_amount': data['trip_total'],
            'trip_payable': data['trip_payable'],
            'bhatta_amount': data['bhatta_total'],
            'minimum_adjustment': data['minimum_adjustment'],
            'below_minimum': data['below_minimum'],
            'extra_amount': data['extra_amount'],
            'payable_amount': data['payable_amount'],
            'advance_amount': zero,
            'trip_items': data['trip_items'],
            'minimum_thresholds': data['minimum_thresholds'],
        })

    rows_by_date = {row['date']: row for row in rows}

    def _row(day):
        if day not in rows_by_date:
            rows_by_date[day] = {
                'date': day,
                'trips_amount': zero,
                'trip_payable': zero,
                'bhatta_amount': zero,
                'minimum_adjustment': zero,
                'below_minimum': False,
                'extra_amount': zero,
                'payable_amount': zero,
                'advance_amount': zero,
                'trip_items': [],
                'minimum_thresholds': [],
            }
            rows.append(rows_by_date[day])
        return rows_by_date[day]

    # Advances — linked person ke saare sections ka combined pool.
    for advance in person_service.advance_qs(labour, period_start, period_end):
        _row(advance.date)['advance_amount'] += advance.amount

    rows.sort(key=lambda row: row['date'], reverse=True)
    return rows


def _minimum_breakdown_rows(rows):
    """Day-wise minimum-rule breakdown from the central day rows."""
    breakdown = []
    for row in sorted(rows, key=lambda r: r['date']):
        if not row['minimum_adjustment']:
            continue
        breakdown.append({
            'date': row['date'],
            'trip_total': row['trips_amount'],
            'bhatta_total': row['bhatta_amount'],
            'not_counted': row['minimum_adjustment'],
            'thresholds': row['minimum_thresholds'],
            'items': row['trip_items'],
        })
    return breakdown


# Rozi day-type labels as the Mistri understands them.
ROZI_DAY_LABELS = {
    'FULL': 'Full Day',
    'ONE_HALF': 'Overtime',
    'HALF': 'Half Day',
}


def _labour_type_label(labour):
    """Proper role label: Mistri / Mistri Helper / Tractor Driver / ..."""
    if labour.category == 'MISTRI':
        if labour.sub_category == 'HELPER':
            return 'Mistri Helper'
        return 'Mistri'
    display = labour.get_category_display()
    if labour.is_driver and not display.endswith('Driver'):
        return f'{display} Driver'
    return display


def _rozi_rate_for(labour, day_type):
    """Per-day rate behind a rozi entry (fixed for Mistri, base rate otherwise)."""
    if labour.category == 'MISTRI' and labour.sub_category == 'MISTRI':
        return LabourRozi.MISTRI_RATES[day_type]
    return labour.base_daily_rate


# ----------------------------------------------------------------------------
# List
# ----------------------------------------------------------------------------

@login_required(login_url='/login/')
def labour_list(request):
    category_filter = request.GET.get('category', '')

    labours_qs = Labour.objects.filter(is_active=True).exclude(is_vendor=True).exclude(is_one_day=True).order_by('name')

    # Pre-compute outstanding per labour (linked person ka shared figure)
    ob_map = person_service.old_balance_map(labours_qs)

    # Count trip groups this month for context
    today = timezone.localdate()
    month_start = today.replace(day=1)

    def _card_for(l):
        return {
            'obj': l,
            'old_balance': ob_map.get(l.id, Decimal('0')),
            'also_in': person_service.also_in_labels(l),
            'month_trip_groups': l.trip_groups.filter(date__gte=month_start).count(),
        }

    total_outstanding = Decimal('0')
    driver_count_total = 0

    # Build per-category tiles (main labour page shows category cards only)
    category_meta_map = {
        'TRACTOR': {'icon': '🚜', 'bg': '#ecfdf5'},
        'HYVA_DRIVER': {'icon': '🚛', 'bg': '#eff6ff'},
        'JCB_OPERATOR': {'icon': '🏗️', 'bg': '#fef3c7'},
        'MISTRI': {'icon': '👷', 'bg': '#fdf2f8'},
    }
    categories = []
    for code, label in Labour.CATEGORY_CHOICES:
        cat_labours = labours_qs.filter(category=code)
        cat_count = cat_labours.count()
        driver_count_total += sum(1 for l in cat_labours if l.is_driver)
        meta = category_meta_map.get(code, {'icon': '👷', 'bg': '#f1f5f9'})
        add_url = None
        add_label = ''
        if code == 'TRACTOR':
            add_url = 'labour:trip_add'
            add_label = 'Add Trip'
        elif code == 'HYVA_DRIVER':
            add_url = 'labour:hyva_trip_add'
            add_label = 'Add Hyva Trip'
        elif code == 'JCB_OPERATOR':
            add_url = 'labour:jcb_trip_add'
            add_label = 'Add JCB Loading'
        elif code == 'MISTRI':
            add_url = 'labour:rozi_multi'
            add_label = 'Add Mistri Rozi'
        categories.append({
            'code': code,
            'label': label,
            'count': cat_count,
            'icon': meta['icon'],
            'bg': meta['bg'],
            'add_url': add_url,
            'add_label': add_label,
            'add_query': 'category=MISTRI' if code == 'MISTRI' else '',
            'coming_soon': False,
        })

    cards = []
    for l in labours_qs:
        cards.append(_card_for(l))
    total_outstanding = sum((c['old_balance'] for c in cards), Decimal('0'))

    categories_meta = [
        {'code': c['code'], 'label': c['label'], 'count': c['count']}
        for c in categories
    ]
    active_category = category_filter or ''
    active_category_label = ''
    if active_category:
        for code, label in Labour.CATEGORY_CHOICES:
            if code == active_category:
                active_category_label = label
                break

    # -----------------------------------
    # EXPORTS — labour summary (list)
    # -----------------------------------

    export = request.GET.get('export')
    if export in ('pdf', 'pdf_preview'):
        response = HttpResponse(content_type='application/pdf')

        from core.pdf_utils import (
            get_registered_font,
            build_pdf_header_elements,
            get_indian_current_time_str,
            apply_data_table_style,
            finish_document,
        )
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.platypus import SimpleDocTemplate, Table
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph

        font_name = get_registered_font()

        buffer = BytesIO()
        document = SimpleDocTemplate(
            buffer,
            pagesize=landscape(A4),
            rightMargin=25,
            leftMargin=25,
            topMargin=25,
            bottomMargin=25,
        )

        styles = getSampleStyleSheet()
        header_style = ParagraphStyle(
            'HeaderStyle', parent=styles['Normal'],
            fontName=font_name, fontSize=9, leading=11, textColor=colors.white,
        )
        header_right = ParagraphStyle('HeaderRight', parent=header_style, alignment=2)
        header_center = ParagraphStyle('HeaderCenter', parent=header_style, alignment=1)
        body_style = ParagraphStyle(
            'BodyStyle', parent=styles['Normal'],
            fontName=font_name, fontSize=8.5, leading=11,
            textColor=colors.HexColor('#0F172A'),
        )
        right_body = ParagraphStyle('RightBody', parent=body_style, alignment=2)
        center_body = ParagraphStyle('CenterBody', parent=body_style, alignment=1)

        elements = build_pdf_header_elements(
            font_name=font_name,
            report_title="Labour Wise Summary Report",
            report_subtitle="All labour — driver status, monthly trip entries and outstanding",
            extra_meta=f"Generated on: {get_indian_current_time_str()}",
        )

        data = [
            [
                Paragraph('<b>Labour</b>', header_style),
                Paragraph('<b>Driver</b>', header_center),
                Paragraph('<b>Mobile</b>', header_center),
                Paragraph('<b>Trip Entries (Month)</b>', header_center),
                Paragraph('<b>Outstanding (Rs.)</b>', header_right),
            ]
        ]

        total_trips = 0
        for c in cards:
            l = c['obj']
            data.append([
                Paragraph(str(l.name or '—'), body_style),
                Paragraph('Yes' if l.is_driver else 'No', center_body),
                Paragraph(str(l.mobile or '—'), center_body),
                Paragraph(str(c.get('month_trip_groups', 0)), center_body),
                Paragraph(f"{format_inr(c['old_balance'], 2)}", right_body),
            ])
            total_trips += c.get('month_trip_groups', 0)

        data.append([
            Paragraph('<b>TOTAL</b>', body_style),
            Paragraph('', center_body),
            Paragraph('', center_body),
            Paragraph(f'<b>{total_trips}</b>', center_body),
            Paragraph(f'<b>{format_inr(total_outstanding, 2)}</b>', right_body),
        ])

        table = Table(data, repeatRows=1, colWidths=[180, 70, 130, 150, 150])
        apply_data_table_style(table, total_row=True)
        elements.append(table)
        finish_document(document, elements, font_name=font_name)
        buffer.seek(0)

        response = HttpResponse(buffer, content_type='application/pdf')
        disposition = 'inline' if request.GET.get('preview') == 'true' or export == 'pdf_preview' else 'attachment'
        response['Content-Disposition'] = f'{disposition}; filename="labour_report.pdf"'
        return response

    if export == 'excel':
        from openpyxl import Workbook
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = 'Labour Report'
        worksheet.append(['Labour', 'Driver', 'Mobile', 'Trip Entries (Month)', 'Outstanding (Rs.)'])
        for cell in worksheet[1]:
            cell.font = Font(bold=True)
        for c in cards:
            l = c['obj']
            worksheet.append([
                l.name,
                'Yes' if l.is_driver else 'No',
                l.mobile or '',
                c.get('month_trip_groups', 0),
                float(c['old_balance']),
            ])
        worksheet.append(['TOTAL', '', '', sum(c.get('month_trip_groups', 0) for c in cards), float(total_outstanding)])
        for row in worksheet.iter_rows(min_row=2, max_col=5):
            for cell in row:
                if cell.column == 5:
                    cell.number_format = EXCEL_INR_FORMAT_2
        worksheet.column_dimensions['A'].width = 24
        worksheet.column_dimensions['C'].width = 16
        worksheet.column_dimensions['D'].width = 22
        worksheet.column_dimensions['E'].width = 18
        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = 'attachment; filename="labour_report.xlsx"'
        workbook.save(response)
        return response

    if export == 'csv':
        import csv as _csv
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="labour_report.csv"'
        writer = _csv.writer(response)
        writer.writerow(['Labour', 'Driver', 'Mobile', 'Trip Entries (Month)', 'Outstanding (Rs.)'])
        for c in cards:
            l = c['obj']
            writer.writerow([
                l.name,
                'Yes' if l.is_driver else 'No',
                l.mobile or '',
                c.get('month_trip_groups', 0),
                c['old_balance'],
            ])
        return response

    context = {
        'categories': categories,
        'categories_meta': categories_meta,
        'labour_count': sum(c['count'] for c in categories),
        'driver_count': driver_count_total,
    }
    return render(request, 'labour/labour_list.html', context)


@login_required(login_url='/login/')
def labour_category_detail(request, category_code):
    """Show all labour belonging to a single category."""
    valid = dict(Labour.CATEGORY_CHOICES)
    if category_code not in valid:
        messages.info(request, 'Invalid category.')
        return redirect('labour:list')

    labours_qs = Labour.objects.filter(is_active=True, category=category_code).exclude(is_vendor=True).exclude(is_one_day=True).order_by('name')
    ob_map = person_service.old_balance_map(labours_qs)
    today = timezone.localdate()
    month_start = today.replace(day=1)

    cards = []
    for l in labours_qs:
        cards.append({
            'obj': l,
            'old_balance': ob_map.get(l.id, Decimal('0')),
            'also_in': person_service.also_in_labels(l),
            'month_trip_groups': l.trip_groups.filter(date__gte=month_start).count(),
        })

    # Quick-switch tabs metadata
    all_labours = Labour.objects.filter(is_active=True).exclude(is_vendor=True).exclude(is_one_day=True)
    categories_meta = [
        {
            'code': code,
            'label': label,
            'count': all_labours.filter(category=code).count(),
        }
        for code, label in Labour.CATEGORY_CHOICES
    ]

    add_url = None
    add_label = ''
    add_query = ''
    if category_code == 'TRACTOR':
        add_url = 'labour:trip_add'
        add_label = 'Add Trip'
        add_query = 'category=TRACTOR'
    elif category_code == 'HYVA_DRIVER':
        add_url = 'labour:hyva_trip_add'
        add_label = 'Add Hyva Trip'
    elif category_code == 'JCB_OPERATOR':
        add_url = 'labour:jcb_trip_add'
        add_label = 'Add JCB Loading'
        add_query = ''
    elif category_code == 'MISTRI':
        add_url = 'labour:rozi_multi'
        add_label = 'Add Mistri Rozi'
        add_query = 'category=MISTRI'

    category_meta_map = {
        'TRACTOR': {'icon': '🚜', 'bg': '#ecfdf5'},
        'HYVA_DRIVER': {'icon': '🚛', 'bg': '#eff6ff'},
        'JCB_OPERATOR': {'icon': '🏗️', 'bg': '#fef3c7'},
        'MISTRI': {'icon': '👷', 'bg': '#fdf2f8'},
    }
    meta = category_meta_map.get(category_code, {'icon': '👷', 'bg': '#eef7f5'})

    return render(request, 'labour/labour_category_detail.html', {
        'cards': cards,
        'category_label': valid[category_code],
        'category_code': category_code,
        'labour_count': len(cards),
        'categories_meta': categories_meta,
        'add_url': add_url,
        'add_label': add_label,
        'add_query': add_query,
        'cat_bg': meta['bg'],
        'cat_icon': meta['icon'],
    })


@login_required(login_url='/login/')
def labour_create(request):
    preselect = request.GET.get('category', '')
    if preselect not in dict(Labour.CATEGORY_CHOICES):
        preselect = ''

    if request.method == 'POST':
        form = LabourForm(request.POST)
        if form.is_valid():
            obj = form.save()
            messages.success(request, f'Labour "{obj.name}" added.')
            return redirect('labour:list')
    else:
        form = LabourForm(initial={'category': preselect} if preselect else None)

    button_label = dict(Labour.CATEGORY_CHOICES).get(preselect, 'Labour') if preselect else 'Labour'
    if preselect:
        create_back_url = reverse('labour:category_detail', args=[preselect])
    else:
        create_back_url = reverse('labour:list')
    return render(request, 'labour/labour_form.html', {
        'form': form,
        'page_title': f'Add {button_label}',
        'preselect_category': preselect,
        'back_url': create_back_url,
    })


@login_required(login_url='/login/')
def labour_edit(request, labour_id):
    labour = get_object_or_404(Labour, pk=labour_id)
    detail_url = reverse('labour:detail', args=[labour.id])
    # Edit jis detail se khula, save ke baad wahi context barkarar rahe.
    from_param = _safe_back_url(request, '')
    if request.method == 'POST':
        form = LabourForm(request.POST, instance=labour)
        if form.is_valid():
            obj = form.save()
            messages.success(request, f'Labour "{obj.name}" updated.')
            redirect_url = reverse('labour:detail', args=[obj.id])
            if from_param:
                redirect_url = f'{redirect_url}?from={from_param}'
            return redirect(redirect_url)
    else:
        form = LabourForm(instance=labour)

    return render(request, 'labour/labour_form.html', {
        'form': form,
        'page_title': f'Edit {labour.name}',
        # Form ka Back/Cancel detail par (jahan se Edit khula), list par nahi.
        'back_url': detail_url,
    })


# ----------------------------------------------------------------------------
# Detail
# ----------------------------------------------------------------------------

@login_required(login_url='/login/')
@require_POST
def labour_deactivate(request, labour_id):
    """Soft-delete: hide labour from list/details by setting is_active=False.
    Historical records (trips, advances, settlements) stay safe in the DB."""
    labour = get_object_or_404(Labour, pk=labour_id)
    if labour.user_id:
        messages.error(request, f'"{labour.name}" ka operator login linked hai — pehle login hatao, tabhi remove hoga.')
        return redirect('labour:detail', labour_id=labour.id)
    labour.is_active = False
    labour.status = 'INACTIVE'
    labour.save(update_fields=['is_active', 'status', 'updated_at'])
    messages.success(request, f'"{labour.name}" has been removed. Historical data is preserved.')
    return redirect('labour:list')


@login_required(login_url='/login/')
def labour_detail(request, labour_id):
    labour = get_object_or_404(Labour, pk=labour_id)
    ob = _ensure_old_balance(labour)

    # Date range filter (default: current month)
    today = timezone.localdate()
    default_start = today.replace(day=1)
    period_start = _parse_date(request.GET.get('from_date'), default_start)
    period_end = _parse_date(request.GET.get('to_date'), today)

    rows = _day_aggregates_for_labour(labour, period_start, period_end)

    # Summary block — linked person ke liye saare sections ka combined total.
    # Day-wise rows section-specific rehte hain (card par clear label lagta hai).
    linked_now = person_service.is_linked(labour)
    if linked_now:
        combined = person_service.salary_totals(labour, period_start, period_end)
        trip_total = combined['trip_total']
        trip_payable = combined['trip_payable']
        bhatta_total = combined['bhatta_total']
        minimum_adjustment = combined['minimum_adjustment']
        extra_total = combined['extra_total'] + combined['rozi_total']
        advance_total = combined['advance_total']
    else:
        combined = None
        trip_total = sum((r['trips_amount'] for r in rows), Decimal('0'))
        trip_payable = sum((r['trip_payable'] for r in rows), Decimal('0'))
        bhatta_total = sum((r['bhatta_amount'] for r in rows), Decimal('0'))
        minimum_adjustment = sum(
            (r['minimum_adjustment'] for r in rows), Decimal('0')
        )
        extra_total = sum((r['extra_amount'] for r in rows), Decimal('0'))
        advance_total = sum((r['advance_amount'] for r in rows), Decimal('0'))

    is_minimum_rule_role = any(
        member.category in person_service.MINIMUM_RULE_CATEGORIES
        for member in person_service.person_members(labour)
    )

    # Month-wise grouping for Daily Activity (each month collapsible under its name)
    rows_by_month = []
    _month_order = {}
    for r in rows:
        key = (r['date'].year, r['date'].month)
        if key not in _month_order:
            _month_order[key] = len(rows_by_month)
            rows_by_month.append({
                'key': key,
                'label': r['date'].strftime('%B %Y'),
                'rows': [],
                'trip_total': Decimal('0'),
                'payable_total': Decimal('0'),
                'minimum_adjustment': Decimal('0'),
            })
        bucket = rows_by_month[_month_order[key]]
        bucket['rows'].append(r)
        bucket['trip_total'] += r['trips_amount']
        bucket['payable_total'] += r['payable_amount']
        bucket['minimum_adjustment'] += r['minimum_adjustment']

    # Driver payment for the period (overlapping ranges) — linked person ke saare records
    driver_qs = LabourDriverPayment.objects.filter(
        labour_id__in=person_service.scope_ids(labour)
    ).filter(
        period_start__lte=period_end, period_end__gte=period_start
    )
    driver_total = driver_qs.aggregate(t=Sum('amount'))['t'] or Decimal('0')

    # This labour's individual trip entries in the period (per-trip breakdown)
    trip_groups = list(
        LabourTripGroup.objects.filter(
            labourers=labour, date__gte=period_start, date__lte=period_end
        ).prefetch_related('labourers').order_by('-date', '-id')
    )

    # Extras in the period
    extras_list = list(LabourExtraPayment.objects.filter(
        labour=labour, date__gte=period_start, date__lte=period_end
    ).order_by('-date', '-id'))

    # Rozi (daily wages) also acts as an extra payment, must be visible to edit/delete
    rozi_list = list(LabourRozi.objects.filter(
        labour=labour, date__gte=period_start, date__lte=period_end
    ).order_by('-date', '-id'))

    for rz in rozi_list:
        rz.is_rozi = True
        if not hasattr(rz, 'note'):
            rz.note = rz.get_day_type_display()
        elif rz.note:
            rz.note = f"{rz.get_day_type_display()} - {rz.note}"
        else:
            rz.note = rz.get_day_type_display()
        extras_list.append(rz)
    
    # Re-sort extras_list by date descending after appending rozis
    extras_list.sort(key=lambda e: getattr(e, 'date'), reverse=True)

    # Advances in the period — linked person ka combined list, source tag ke saath
    advances_list = list(person_service.advance_qs(labour, period_start, period_end))
    for adv in advances_list:
        adv.source_label = person_service.role_label(adv.labour)

    # Holidays in the period (record only — no pay impact)
    holidays_list = list(LabourHoliday.objects.filter(
        labour=labour, date__gte=period_start, date__lte=period_end
    ).order_by('-date', '-id'))
    holiday_count = len(holidays_list)

    # Group trips, extras, advances and holidays by date (each date shows all its load lines + extras + advances + holidays + day total)
    trip_groups_by_date = []
    _day_order = {}

    def _get_bucket(d):
        if d not in _day_order:
            _day_order[d] = len(trip_groups_by_date)
            trip_groups_by_date.append({
                'date': d,
                'groups': [],
                'extras': [],
                'advances': [],
                'holidays': [],
                'trip_total': Decimal('0'),
                'trip_count': 0,
                'below_minimum': False,
                'minimum_adjustment': Decimal('0'),
                'bhatta_total': Decimal('0'),
            })
        return trip_groups_by_date[_day_order[d]]

    for g in trip_groups:
        g.my_share = g.amount_for(labour)
        bucket = _get_bucket(g.date)
        bucket['groups'].append(g)
        bucket['trip_total'] += g.my_share
        bucket['trip_count'] += g.trip_count

    for e in extras_list:
        bucket = _get_bucket(e.date)
        bucket['extras'].append(e)

    for a in advances_list:
        bucket = _get_bucket(a.date)
        bucket['advances'].append(a)

    for hd in holidays_list:
        bucket = _get_bucket(hd.date)
        bucket['holidays'].append(hd)

    # Minimum-rule badge/metadata per date (raw trip amount stays visible).
    rule_by_date = {r['date']: r for r in rows}
    rule_items = {
        item['group_id']: item
        for rule in rule_by_date.values()
        for item in rule['trip_items']
    }
    for g in trip_groups:
        g.below_minimum = rule_items.get(g.pk, {}).get('below_minimum', False)
    for bucket in trip_groups_by_date:
        rule = rule_by_date.get(bucket['date'])
        if rule:
            bucket['below_minimum'] = rule['below_minimum']
            bucket['minimum_adjustment'] = rule['minimum_adjustment']
            bucket['bhatta_total'] = rule['bhatta_amount']

    trip_groups_by_date.sort(key=lambda x: x['date'], reverse=True)

    salary_before_minimum = trip_total + extra_total + driver_total
    total_salary = trip_payable + extra_total + driver_total
    payment = total_salary - advance_total
    # Excel formula: Final Amount = Payment − Old Balance
    final_amount = payment - ob.amount

    # Settlements — linked person ki ek hi combined chain
    settlements = person_service.settlements_qs(labour).filter(
        settlement_date__gte=period_start, settlement_date__lte=period_end
    )

    pending_settlements = person_service.settlements_qs(labour).order_by(
        '-settlement_date'
    )[:5]

    latest_settlement = person_service.latest_settlement(labour)

    # Same-person linking (owner-confirmed, never name auto-merge)
    can_link_people = (
        not getattr(request, 'is_operator', False)
        and not getattr(request, 'is_viewer', False)
    )
    linked_records = []
    same_person_candidates = []
    if can_link_people:
        for member in person_service.person_members(labour):
            if member.pk == labour.pk:
                continue
            member.also_label = person_service.role_label(member)
            linked_records.append(member)
        for candidate in person_service.same_name_candidates(labour):
            candidate.also_label = person_service.role_label(candidate)
            same_person_candidates.append(candidate)

    # Category-aware quick action (trip entry link differs per category)
    cat_icon = {
        'TRACTOR': '🚜', 'HYVA_DRIVER': '🚛',
        'JCB_OPERATOR': '🏗️', 'MISTRI': '👷',
    }.get(labour.category, '🚜')
    if labour.category == 'HYVA_DRIVER':
        trip_action = {'url': 'labour:hyva_trip_add', 'label': 'Add Hyva Trip', 'icon': '🚛',
                       'query': f'labour_id={labour.id}'}
    elif labour.category == 'JCB_OPERATOR':
        trip_action = {'url': 'labour:jcb_trip_add', 'label': 'Add JCB Loading', 'icon': cat_icon,
                       'query': f'labour_id={labour.id}'}
    elif labour.category == 'MISTRI':
        trip_action = {'url': 'labour:rozi_multi', 'label': 'Add Mistri Rozi', 'icon': '👷', 'rozi': True}
    else:
        trip_action = {'url': 'labour:trip_add', 'label': 'Quick Add Trip', 'icon': cat_icon,
                       'query': f'category={labour.category}'}

    context = {
        'labour': labour,
        'old_balance': ob,
        'rows': rows,
        'period_start': period_start,
        'period_end': period_end,
        'trip_total': trip_total,
        'trip_payable': trip_payable,
        'bhatta_total': bhatta_total,
        'minimum_adjustment': minimum_adjustment,
        'extra_total': extra_total,
        'driver_total': driver_total,
        'advance_total': advance_total,
        'total_salary': total_salary,
        'payable_amount': total_salary,
        'salary_before_minimum': salary_before_minimum,
        'is_minimum_rule_role': is_minimum_rule_role,
        'payment': payment,
        'latest_settlement_id': latest_settlement.id if latest_settlement else None,
        'final_amount': final_amount,
        'final_amount_abs': abs(final_amount),
        'settlements': settlements,
        'pending_settlements': pending_settlements,
        'driver_payments': driver_qs,
        'cat_icon': cat_icon,
        'trip_action': trip_action,
        'trip_groups': trip_groups,
        'trip_groups_by_date': trip_groups_by_date,
        'rows_by_month': rows_by_month,
        'holiday_count': holiday_count,
        'today': today,
        'person_linked': linked_now,
        'person_combined_label': person_service.combined_label(labour),
        'also_in': person_service.also_in_labels(labour),
        'linked_records': linked_records,
        'same_person_candidates': same_person_candidates,
        'can_link_people': can_link_people,
        # Category-aware Back: jis parent list se detail khula (?from=) wahi,
        # warna apni category list. Kabhi hardcoded main list nahi.
        'back_url': _safe_back_url(
            request,
            reverse('labour:category_detail', args=[labour.category]),
        ),
        'back_label': labour.get_category_display(),
    }
    return render(request, 'labour/labour_detail.html', context)


# ----------------------------------------------------------------------------
# Trip Group
# ----------------------------------------------------------------------------

def _parse_labourers(val):
    """Comma-separated labourer IDs from URL query param -> list of ints."""
    if not val:
        return ()
    ids = []
    for part in val.split(','):
        part = part.strip()
        if part.isdigit():
            ids.append(int(part))
    return tuple(ids)


@never_cache
@login_required(login_url='/login/')
def trip_group_create(request):
    """Create a new trip-group entry. Supports 'add_another' flow."""
    category = request.GET.get('category') or request.POST.get('category') or ''
    if category not in dict(Labour.CATEGORY_CHOICES):
        category = 'TRACTOR'

    form_kwargs = {'category': category}

    if request.method == 'POST':
        form = LabourTripGroupForm(request.POST, **form_kwargs)
        if form.is_valid():
            obj = form.save()
            obj.recalc_total()
            messages.success(
                request,
                f'Trip entry saved · {obj.trip_count} trips · {format_inr(obj.total_amount)}.',
            )
            # Save & Add Another → same page, pre-filled with last date + category
            add_another = request.POST.get('add_another') == '1' or request.POST.get('add_another_flag') == '1'
            if add_another:
                return redirect(
                    f"{reverse('labour:trip_add')}?next=add_another"
                    f"&date={obj.date.isoformat()}"
                    f"{'&category=' + category if category else ''}"
                    f"&labourers={','.join(str(l.id) for l in obj.labourers.all())}"
                )
            return redirect('labour:list')
    else:
        initial_date = _parse_date(request.GET.get('date'), timezone.localdate())
        form_kwargs['keep_labourers'] = _parse_labourers(request.GET.get('labourers'))
        form = LabourTripGroupForm(initial={'date': initial_date}, **form_kwargs)

    context = {
        'form': form,
        'page_title': 'Add Trip Entry',
        'show_add_another': True,
    }
    return render(request, 'labour/trip_group_form.html', context)


# ----------------------------------------------------------------------------
# Hyva Driver trip entry — load type auto-sets the per-trip rate, optional
# daily bhatta (Rs.200) recorded per selected labourer as an extra payment.
# ----------------------------------------------------------------------------

@login_required(login_url='/login/')
def hyva_trip_create(request):
    """Hyva Driver trip entry — supports multiple load types on one day.

    The form lets the user add several rows; each row is a (load type, trip
    count) line. On save we create ONE LabourTripGroup per line (all sharing
    the same date and workers). An optional bhatta (Rs.200/day) is recorded as
    a single extra payment per selected labourer.
    """
    load_choices = [c for c, _ in LabourTripGroup.HYVA_LOAD_CHOICES if c]
    load_rates = LabourTripGroup.HYVA_LOAD_RATES
    rates = {code: load_rates[code] for code in load_choices}

    if request.method == 'POST':
        form = LabourHyvaTripForm(request.POST)
        rows = []
        i = 0
        while True:
            lt_code = request.POST.get(f'load_type_{i}')
            trip_raw = request.POST.get(f'trip_count_{i}')
            if lt_code is None:
                break
            try:
                trips = int(trip_raw or 0)
            except (TypeError, ValueError):
                trips = 0
            if lt_code in rates and trips and trips > 0:
                rows.append({'load_type': lt_code, 'trip_count': trips})
            i += 1

        if form.is_valid() and (rows or form.cleaned_data.get('bhatta')):
            date = form.cleaned_data['date']
            labourers = list(form.cleaned_data['labourers'])
            bhatta = form.cleaned_data.get('bhatta')
            note = form.cleaned_data.get('note', '')

            groups = []
            total = 0
            for row in rows:
                grp = LabourTripGroup.objects.create(
                    date=date,
                    trip_count=row['trip_count'],
                    rate_per_trip=Decimal(load_rates[row['load_type']]),
                    load_type=row['load_type'],
                    fill_type='HAND',
                    total_amount=Decimal(row['trip_count']) * Decimal(load_rates[row['load_type']]),
                    note=note,
                )
                grp.labourers.set(labourers)
                groups.append(grp)
                total += grp.total_amount

            if bhatta:
                for lab in labourers:
                    LabourExtraPayment.objects.create(
                        labour=lab,
                        date=date,
                        amount=Decimal(LabourHyvaTripForm.BHATTA_AMOUNT),
                        note='Bhatta',
                    )

            total_trips = sum(g.trip_count for g in groups)
            if rows:
                messages.success(
                    request,
                    f'Hyva trip saved · {len(groups)} load line(s) · '
                    f'{total_trips} trips · {format_inr(total)}'
                    + (f' (+ bhatta {format_inr(LabourHyvaTripForm.BHATTA_AMOUNT)}/labour)' if bhatta else '')
                    + '.',
                )
            else:
                messages.success(
                    request,
                    f'Bhatta saved · {format_inr(LabourHyvaTripForm.BHATTA_AMOUNT)}/labour.',
                )
            redirect_labour = None
            pre_lab_id = request.GET.get('labour_id')
            if pre_lab_id:
                redirect_labour = Labour.objects.filter(
                    pk=pre_lab_id, category='HYVA_DRIVER', is_active=True
                ).first()
            if not redirect_labour and labourers:
                redirect_labour = labourers[0]
            if redirect_labour:
                return redirect('labour:detail', labour_id=redirect_labour.id)
            return redirect('labour:list')

        context = {
            'form': form,
            'page_title': 'Add Hyva Trip',
            'load_options': [
                {'code': code, 'label': label, 'rate': rates[code]}
                for code, label in LabourTripGroup.HYVA_LOAD_CHOICES
                if code
            ],
            'rate_map': rates,
        }
        pre_lab_id = request.GET.get('labour_id')
        if pre_lab_id:
            context['preselected_ids'] = {int(pre_lab_id)}
        if not rows and not request.POST.get('bhatta'):
            context['row_error'] = 'Kam se kam ek load line mein trips count dalo (load type select karke).'
        return render(request, 'labour/hyva_trip_form.html', context)

    form = LabourHyvaTripForm(initial={'date': timezone.localdate()})
    labour_id = request.GET.get('labour_id')
    preselected_ids = set()
    if labour_id:
        pre = Labour.objects.filter(pk=labour_id, category='HYVA_DRIVER', is_active=True).first()
        if pre:
            form.fields['labourers'].initial = [pre.id]
            preselected_ids = {pre.id}
    return render(request, 'labour/hyva_trip_form.html', {
        'form': form,
        'page_title': 'Add Hyva Trip',
        'load_options': [
            {'code': code, 'label': label, 'rate': rates[code]}
            for code, label in LabourTripGroup.HYVA_LOAD_CHOICES
            if code
        ],
        'rate_map': rates,
        'preselected_ids': preselected_ids,
    })


@login_required(login_url='/login/')
def hyva_trip_edit(request, group_id):
    """Edit a Hyva Driver's full day entry — load lines AND bhatta together.

    Clicking "Edit" on one trip group opens this page which shows all the
    load lines saved for that day (same workers + date), lets the user fix
    trips / load types / labourers, and toggle the daily bhatta (Rs.200/worker).
    Saves by updating/creating/deleting the day's LabourTripGroup rows and
    creating/removing the matching bhatta LabourExtraPayment(s).
    """
    try:
        group = LabourTripGroup.objects.get(pk=group_id)
    except LabourTripGroup.DoesNotExist:
        messages.info(request, 'Ye entry pehle se change/delete ho chuki hai — page fresh karo.')
        return redirect('labour:list')

    date = group.date
    lab_ids = set(group.labourers.values_list('id', flat=True))
    siblings = [
        g for g in LabourTripGroup.objects.filter(date=date).order_by('id')
        if set(g.labourers.values_list('id', flat=True)) == lab_ids
    ]
    if not siblings:
        siblings = [group]

    load_choices = [c for c, _ in LabourTripGroup.HYVA_LOAD_CHOICES if c]
    load_rates = LabourTripGroup.HYVA_LOAD_RATES
    rates = {code: load_rates[code] for code in load_choices}

    bhatta_count = LabourExtraPayment.objects.filter(
        labour__in=lab_ids, date=date, note='Bhatta'
    ).count()

    if request.method == 'POST':
        form = LabourHyvaTripForm(request.POST)
        rows = []
        i = 0
        while True:
            lt_code = request.POST.get(f'load_type_{i}')
            trip_raw = request.POST.get(f'trip_count_{i}')
            if lt_code is None:
                break
            try:
                trips = int(trip_raw or 0)
            except (TypeError, ValueError):
                trips = 0
            if lt_code in rates and trips and trips > 0:
                rows.append({'load_type': lt_code, 'trip_count': trips})
            i += 1

        if form.is_valid() and (rows or form.cleaned_data.get('bhatta')):
            labourers = list(form.cleaned_data['labourers'])
            bhatta = form.cleaned_data.get('bhatta')
            note = form.cleaned_data.get('note', '')
            # Form me date field dikhta hai — submitted date se save karo
            # (pehle group ki purani date se save hota tha, date change lost).
            new_date = form.cleaned_data.get('date') or date

            # Update / extend the day's groups to match the submitted rows
            for idx, row in enumerate(rows):
                if idx < len(siblings):
                    g = siblings[idx]
                    g.date = new_date
                    g.trip_count = row['trip_count']
                    g.load_type = row['load_type']
                    g.fill_type = 'HAND'
                    g.note = note
                    g.save()
                    g.labourers.set(labourers)
                else:
                    g = LabourTripGroup.objects.create(
                        date=new_date,
                        trip_count=row['trip_count'],
                        rate_per_trip=Decimal(load_rates[row['load_type']]),
                        load_type=row['load_type'],
                        fill_type='HAND',
                        total_amount=Decimal(row['trip_count']) * Decimal(load_rates[row['load_type']]),
                        note=note,
                    )
                    g.labourers.set(labourers)

            # Remove extra leftover groups if fewer load lines now
            for g in siblings[len(rows):]:
                g.delete()

            # Toggle bhatta for the day
            labourer_ids = [l.id for l in labourers]
            bhatta_scope = LabourExtraPayment.objects.filter(
                labour__in=lab_ids | set(labourer_ids),
                date=new_date, note='Bhatta',
            )
            if bhatta:
                existing = set(bhatta_scope.values_list('labour_id', flat=True))
                for l in labourers:
                    if l.id not in existing:
                        LabourExtraPayment.objects.create(
                            labour=l, date=new_date,
                            amount=Decimal(LabourHyvaTripForm.BHATTA_AMOUNT),
                            note='Bhatta',
                        )
                bhatta_scope.exclude(labour_id__in=labourer_ids).delete()
            else:
                bhatta_scope.delete()
            if new_date != date:
                # Entry dusre din move hui: purani date ki Bhatta rows un
                # workers ki hatao jinka purani date par koi kaam nahi bacha
                # (dusri entry ka Bhatta galti se na ude).
                still_there = set(
                    LabourTripGroup.objects.filter(date=date).values_list(
                        'labourers__id', flat=True
                    )
                )
                LabourExtraPayment.objects.filter(
                    labour__in=(lab_ids | set(labourer_ids)) - still_there,
                    date=date, note='Bhatta',
                ).delete()

            total_trips = sum(r['trip_count'] for r in rows)
            total = sum(
                Decimal(r['trip_count']) * Decimal(load_rates[r['load_type']])
                for r in rows
            )
            if rows:
                messages.success(
                    request,
                    f'Hyva entry updated · {len(rows)} load line(s) · '
                    f'{total_trips} trips · {format_inr(total)}'
                    + (f' (+ bhatta {format_inr(LabourHyvaTripForm.BHATTA_AMOUNT)}/labour)' if bhatta else '')
                    + '.',
                )
            else:
                messages.success(
                    request,
                    f'Bhatta updated · {format_inr(LabourHyvaTripForm.BHATTA_AMOUNT)}/labour.',
                )
            target_labour = group.labourers.first() or (labourers[0] if labourers else None)
            qs = '?saved=1'
            qs += f'&lines={len(rows)}'
            qs += f'&trips={total_trips}'
            qs += f'&total={total}'
            qs += f'&bhatta=1' if bhatta else '&bhatta=0'
            qs += f'&labourers={len(labourer_ids)}' if labourer_ids else ''
            return redirect(f"{reverse('labour:detail', args=[target_labour.id if target_labour else 1])}{qs}")

        context = {
            'form': form,
            'page_title': 'Edit Hyva Trip',
            'editing': True,
            'editing_date': form.cleaned_data.get('date') or date,
            'existing_rows': rows,
            'lab_ids': lab_ids,
            'bhatta_on': bool(request.POST.get('bhatta')),
            'load_options': [
                {'code': code, 'label': label, 'rate': rates[code]}
                for code, label in LabourTripGroup.HYVA_LOAD_CHOICES
                if code
            ],
            'rate_map': rates,
        }
        if not rows and not request.POST.get('bhatta'):
            context['row_error'] = 'Kam se kam ek load line mein trips count dalo (load type select karke).'
        return render(request, 'labour/hyva_trip_edit.html', context)

    form = LabourHyvaTripForm(initial={
        'date': date,
        'bhatta': bool(bhatta_count),
    })
    form.fields['labourers'].initial = list(lab_ids)
    return render(request, 'labour/hyva_trip_edit.html', {
        'form': form,
        'page_title': 'Edit Hyva Trip',
        'editing': True,
        'editing_date': date,
        'existing_rows': [
            {'load_type': g.load_type, 'trip_count': g.trip_count, 'load_label': g.load_label}
            for g in siblings
        ],
        'lab_ids': lab_ids,
        'bhatta_on': bool(bhatta_count),
        'load_options': [
            {'code': code, 'label': label, 'rate': rates[code]}
            for code, label in LabourTripGroup.HYVA_LOAD_CHOICES
            if code
        ],
        'rate_map': rates,
    })


# ----------------------------------------------------------------------------
# JCB Operator loading entry — same multi-load-line flow as Hyva, but with
# JCB loading rates (White Sand 200, Fly Ash 50, Bharran Hyva 50, Halfton 0)
# plus optional daily bhatta (Rs.200) per selected operator.
# ----------------------------------------------------------------------------

JCB_DISCOUNT_NAME_KEYWORDS = ('guddu', 'anshu')
JCB_MAX_RATE = Decimal('99999999.99')


def _has_jcb_white_hyva_discount(labourers):
    """Guddu Bhaiya / Anshu Mishra jaise operators ko White Hyva Rs.100."""
    return any(
        any(k in (l.name or '').lower() for k in JCB_DISCOUNT_NAME_KEYWORDS)
        for l in labourers
    )


def _parse_jcb_rows(post, load_rates):
    """Parse JCB load lines — optional per-line rate override ke saath."""
    rows = []
    row_error = ''
    i = 0
    while True:
        lt_code = post.get(f'load_type_{i}')
        trip_raw = post.get(f'trip_count_{i}')
        if lt_code is None:
            break
        try:
            trips = int(trip_raw or 0)
        except (TypeError, ValueError):
            trips = 0
        if lt_code in load_rates and trips and trips > 0:
            rate_raw = (post.get(f'rate_{i}') or '').strip()
            rate_override = None
            if rate_raw:
                try:
                    rate_override = Decimal(rate_raw)
                except InvalidOperation:
                    row_error = f'Line {i + 1}: rate sahi number me dalo.'
                    break
                if not rate_override.is_finite() or rate_override < 0:
                    row_error = f'Line {i + 1}: rate 0 ya usse zyada hona chahiye.'
                    break
                if rate_override > JCB_MAX_RATE:
                    row_error = f'Line {i + 1}: rate bahut zyada hai.'
                    break
            rows.append({
                'load_type': lt_code,
                'trip_count': trips,
                'rate_override': rate_override,
            })
        i += 1
    return rows, row_error


def _jcb_row_rate(row, load_rates, labourers):
    """Manual rate override ko priority; warna operator/load ka default."""
    override = row.get('rate_override')
    if override is not None:
        return override
    rate = Decimal(load_rates[row['load_type']])
    if row['load_type'] == 'WHITE_HYVA' and _has_jcb_white_hyva_discount(labourers):
        return Decimal('100')
    return rate


def _jcb_rows_for_template(rows):
    """Posted rows ko template ke existing_rows format me badlo."""
    return [
        {
            'load_type': row['load_type'],
            'trip_count': row['trip_count'],
            'rate_per_trip': (
                str(row['rate_override'])
                if row.get('rate_override') is not None
                else ''
            ),
        }
        for row in rows
    ]


@login_required(login_url='/login/')
def jcb_trip_create(request):
    """JCB Operator loading entry — multiple load lines on one day.

    Each (load type, trip count) row becomes ONE LabourTripGroup (all sharing
    the same date and operators). An optional bhatta (Rs.200/day) is recorded as
    a single extra payment per selected operator.
    """
    load_choices = [c for c, _ in LabourTripGroup.HYVA_LOAD_CHOICES if c]
    load_rates = LabourJcbTripForm.JCB_LOAD_RATES
    rates = {code: load_rates[code] for code in load_choices}

    if request.method == 'POST':
        form = LabourJcbTripForm(request.POST)
        op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
        if op_lab is not None:
            form.fields['labourers'].queryset = Labour.objects.filter(pk=op_lab.pk)
        rows, row_error = _parse_jcb_rows(request.POST, load_rates)

        if form.is_valid() and not row_error and (rows or form.cleaned_data.get('bhatta') or (form.cleaned_data.get('advance') or 0)):
            date = form.cleaned_data['date']
            labourers = list(form.cleaned_data['labourers'])
            bhatta = form.cleaned_data.get('bhatta')
            advance_amount = form.cleaned_data.get('advance') or Decimal('0')
            if op_lab is not None:
                labourers = [op_lab]
            note = form.cleaned_data.get('note', '')

            groups = []
            total = 0
            for row in rows:
                _rate = _jcb_row_rate(row, load_rates, labourers)
                grp = LabourTripGroup(
                    date=date,
                    trip_count=row['trip_count'],
                    rate_per_trip=_rate,
                    load_type=row['load_type'],
                    fill_type='JCB',
                    total_amount=Decimal(row['trip_count']) * _rate,
                    note=note,
                )
                grp._keep_manual_rate = True
                grp.save()
                grp.labourers.set(labourers)
                groups.append(grp)
                total += grp.total_amount

            if bhatta:
                for lab in labourers:
                    LabourExtraPayment.objects.create(
                        labour=lab,
                        date=date,
                        amount=Decimal(LabourJcbTripForm.BHATTA_AMOUNT),
                        note='Bhatta',
                    )

            adv_saved = []
            if advance_amount and advance_amount > 0:
                for lab in labourers:
                    # Same-date advance ADD hota hai — purani entry overwrite nahi.
                    person_service.add_advance(
                        lab, date, advance_amount, 'Advance (JCB loading)'
                    )
                    adv_saved.append(lab.name)

            total_trips = sum(g.trip_count for g in groups)
            adv_skip_msg = ''
            if rows:
                messages.success(
                    request,
                    f'JCB loading saved · {len(groups)} load line(s) · '
                    f'{total_trips} trips · {format_inr(total)}'
                    + (f' (+ bhatta {format_inr(LabourJcbTripForm.BHATTA_AMOUNT)}/operator)' if bhatta else '')
                    + (f' (+ advance {format_inr(advance_amount)}/operator)' if adv_saved else '')
                    + adv_skip_msg
                    + '.',
                )
            else:
                bits = []
                if bhatta:
                    bits.append(f'Bhatta {format_inr(LabourJcbTripForm.BHATTA_AMOUNT)}/operator')
                if adv_saved:
                    bits.append(f'Advance {format_inr(advance_amount)}/operator')
                messages.success(
                    request,
                    ' + '.join(bits) + ' saved.' + adv_skip_msg,
                )
            redirect_labour = None
            pre_lab_id = request.GET.get('labour_id')
            if pre_lab_id:
                redirect_labour = Labour.objects.filter(
                    pk=pre_lab_id, category='JCB_OPERATOR', is_active=True
                ).first()
            if not redirect_labour and labourers:
                redirect_labour = labourers[0]
            if redirect_labour:
                return redirect('labour:detail', labour_id=redirect_labour.id)
            return redirect('labour:list')

        context = {
            'form': form,
            'page_title': 'Add JCB Loading',
            'existing_rows': _jcb_rows_for_template(rows),
            'load_options': [
                {'code': code, 'label': label, 'rate': rates[code]}
                for code, label in LabourTripGroup.HYVA_LOAD_CHOICES
                if code
            ],
            'rate_map': rates,
        }
        pre_lab_id = request.GET.get('labour_id')
        if pre_lab_id:
            context['preselected_ids'] = {int(pre_lab_id)}
        elif request.POST.getlist('labourers'):
            posted_ids = set()
            for raw_id in request.POST.getlist('labourers'):
                try:
                    posted_ids.add(int(raw_id))
                except (TypeError, ValueError):
                    pass
            if posted_ids:
                context['preselected_ids'] = posted_ids
        if row_error:
            context['row_error'] = row_error
        elif not rows and not request.POST.get('bhatta') and not request.POST.get('advance'):
            context['row_error'] = 'Kam se kam ek load line mein loading count dalo (load type select karke).'
        return render(request, 'labour/jcb_trip_form.html', context)

    form = LabourJcbTripForm(initial={'date': timezone.localdate()})
    labour_id = request.GET.get('labour_id')
    preselected_ids = set()
    if labour_id:
        pre = Labour.objects.filter(pk=labour_id, category='JCB_OPERATOR', is_active=True).first()
        if pre:
            form.fields['labourers'].initial = [pre.id]
            preselected_ids = {pre.id}
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None:
        form.fields['labourers'].queryset = Labour.objects.filter(pk=op_lab.pk)
        form.fields['labourers'].initial = [op_lab.id]
        preselected_ids = {op_lab.id}
    return render(request, 'labour/jcb_trip_form.html', {
        'form': form,
        'page_title': 'Add JCB Loading',
        'existing_rows': [],
        'load_options': [
            {'code': code, 'label': label, 'rate': rates[code]}
            for code, label in LabourTripGroup.HYVA_LOAD_CHOICES
            if code
        ],
        'rate_map': rates,
        'preselected_ids': preselected_ids,
    })


@login_required(login_url='/login/')
def jcb_trip_edit(request, group_id):
    """Edit a JCB Operator's full day entry — load lines AND bhatta together."""
    try:
        group = LabourTripGroup.objects.get(pk=group_id)
    except LabourTripGroup.DoesNotExist:
        messages.info(request, 'Ye entry pehle se change/delete ho chuki hai — page fresh karo.')
        return redirect('labour:list')

    date = group.date
    lab_ids = set(group.labourers.values_list('id', flat=True))
    siblings = [
        g for g in LabourTripGroup.objects.filter(date=date).order_by('id')
        if set(g.labourers.values_list('id', flat=True)) == lab_ids
    ]
    if not siblings:
        siblings = [group]

    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None:
        day_lab_ids = set()
        for g in siblings:
            day_lab_ids.update(g.labourers.values_list('id', flat=True))
        if day_lab_ids != {op_lab.id}:
            messages.info(request, 'Sirf apni entry edit kar sakte ho.')
            return redirect(f'/labour/{op_lab.id}/')

    load_choices = [c for c, _ in LabourTripGroup.HYVA_LOAD_CHOICES if c]
    load_rates = LabourJcbTripForm.JCB_LOAD_RATES
    rates = {code: load_rates[code] for code in load_choices}

    bhatta_count = LabourExtraPayment.objects.filter(
        labour__in=lab_ids, date=date, note='Bhatta'
    ).count()

    if request.method == 'POST':
        form = LabourJcbTripForm(request.POST)
        if op_lab is not None:
            form.fields['labourers'].queryset = Labour.objects.filter(pk=op_lab.pk)
        rows, row_error = _parse_jcb_rows(request.POST, rates)

        if form.is_valid() and not row_error and (rows or form.cleaned_data.get('bhatta') or (form.cleaned_data.get('advance') or 0)):
            labourers = list(form.cleaned_data['labourers'])
            bhatta = form.cleaned_data.get('bhatta')
            advance_amount = form.cleaned_data.get('advance') or Decimal('0')
            if op_lab is not None:
                labourers = [op_lab]
            note = form.cleaned_data.get('note', '')
            # Form me date field dikhta hai — submitted date se save karo
            # (pehle group ki purani date se save hota tha, date change lost).
            new_date = form.cleaned_data.get('date') or date

            for idx, row in enumerate(rows):
                _rate = _jcb_row_rate(row, rates, labourers)
                if idx < len(siblings):
                    g = siblings[idx]
                    g.date = new_date
                    g.trip_count = row['trip_count']
                    g.load_type = row['load_type']
                    g.fill_type = 'JCB'
                    g.rate_per_trip = _rate
                    g.total_amount = Decimal(row['trip_count']) * _rate
                    g.note = note
                    g._keep_manual_rate = True
                    g.save()
                    g.labourers.set(labourers)
                else:
                    g = LabourTripGroup(
                        date=new_date,
                        trip_count=row['trip_count'],
                        rate_per_trip=_rate,
                        load_type=row['load_type'],
                        fill_type='JCB',
                        total_amount=Decimal(row['trip_count']) * _rate,
                        note=note,
                    )
                    g._keep_manual_rate = True
                    g.save()
                    g.labourers.set(labourers)

            for g in siblings[len(rows):]:
                g.delete()

            labourer_ids = [l.id for l in labourers]
            bhatta_scope = LabourExtraPayment.objects.filter(
                labour__in=lab_ids | set(labourer_ids),
                date=new_date, note='Bhatta',
            )
            if bhatta:
                existing = set(bhatta_scope.values_list('labour_id', flat=True))
                for l in labourers:
                    if l.id not in existing:
                        LabourExtraPayment.objects.create(
                            labour=l, date=new_date,
                            amount=Decimal(LabourJcbTripForm.BHATTA_AMOUNT),
                            note='Bhatta',
                        )
                bhatta_scope.exclude(labour_id__in=labourer_ids).delete()
            else:
                bhatta_scope.delete()
            if new_date != date:
                # Entry dusre din move hui: purani date ki Bhatta rows un
                # workers ki hatao jinka purani date par koi kaam nahi bacha
                # (dusri entry ka Bhatta galti se na ude).
                still_there = set(
                    LabourTripGroup.objects.filter(date=date).values_list(
                        'labourers__id', flat=True
                    )
                )
                LabourExtraPayment.objects.filter(
                    labour__in=(lab_ids | set(labourer_ids)) - still_there,
                    date=date, note='Bhatta',
                ).delete()

            # Advance: typed value sets/updates the day's advance per operator.
            # Blank chhoda to existing advance ko haath nahi lagate.
            adv_set = []
            if advance_amount and advance_amount > 0:
                for l in labourers:
                    LabourAdvance.objects.update_or_create(
                        labour=l, date=new_date,
                        defaults={'amount': advance_amount, 'note': 'Advance (JCB loading)'},
                    )
                    adv_set.append(l.name)
                if new_date != date:
                    still_there = set(
                        LabourTripGroup.objects.filter(date=date).values_list(
                            'labourers__id', flat=True
                        )
                    )
                    LabourAdvance.objects.filter(
                        labour__in=set(labourer_ids) - still_there,
                        date=date, note='Advance (JCB loading)',
                    ).delete()

            total_trips = sum(r['trip_count'] for r in rows)
            total = sum(
                Decimal(r['trip_count']) * _jcb_row_rate(r, rates, labourers)
                for r in rows
            )
            if rows:
                messages.success(
                    request,
                    f'JCB entry updated · {len(rows)} load line(s) · '
                    f'{total_trips} trips · {format_inr(total)}'
                    + (f' (+ bhatta {format_inr(LabourJcbTripForm.BHATTA_AMOUNT)}/operator)' if bhatta else '')
                    + (f' (+ advance {format_inr(advance_amount)}/operator)' if adv_set else '')
                    + '.',
                )
            else:
                bits = []
                if bhatta:
                    bits.append(f'Bhatta {format_inr(LabourJcbTripForm.BHATTA_AMOUNT)}/operator')
                if adv_set:
                    bits.append(f'Advance {format_inr(advance_amount)}/operator')
                messages.success(
                    request,
                    ' + '.join(bits) + ' updated.',
                )
            target_labour = group.labourers.first() or (labourers[0] if labourers else None)
            qs = '?saved=1'
            qs += f'&lines={len(rows)}'
            qs += f'&trips={total_trips}'
            qs += f'&total={total}'
            qs += f'&bhatta=1' if bhatta else '&bhatta=0'
            qs += f'&labourers={len(labourer_ids)}' if labourer_ids else ''
            return redirect(f"{reverse('labour:detail', args=[target_labour.id if target_labour else 1])}{qs}")

        context = {
            'form': form,
            'page_title': 'Edit JCB Loading',
            'editing': True,
            'editing_date': form.cleaned_data.get('date') or date,
            'existing_rows': _jcb_rows_for_template(rows),
            'lab_ids': lab_ids,
            'bhatta_on': bool(request.POST.get('bhatta')),
            'load_options': [
                {'code': code, 'label': label, 'rate': rates[code]}
                for code, label in LabourTripGroup.HYVA_LOAD_CHOICES
                if code
            ],
            'rate_map': rates,
        }
        if row_error:
            context['row_error'] = row_error
        elif not rows and not request.POST.get('bhatta') and not request.POST.get('advance'):
            context['row_error'] = 'Kam se kam ek load line mein loading count dalo (load type select karke).'
        return render(request, 'labour/jcb_trip_edit.html', context)

    adv_amounts = set(
        LabourAdvance.objects.filter(labour__in=lab_ids, date=date).values_list('amount', flat=True)
    )
    adv_initial = adv_amounts.pop() if len(adv_amounts) == 1 else None
    form = LabourJcbTripForm(initial={
        'date': date,
        'bhatta': bool(bhatta_count),
        'advance': adv_initial,
    })
    form.fields['labourers'].initial = list(lab_ids)
    if op_lab is not None:
        form.fields['labourers'].queryset = Labour.objects.filter(pk=op_lab.pk)
        form.fields['labourers'].initial = [op_lab.id]
        lab_ids = {op_lab.id}
    return render(request, 'labour/jcb_trip_edit.html', {
        'form': form,
        'page_title': 'Edit JCB Loading',
        'editing': True,
        'editing_date': date,
        'existing_rows': [
            {
                'load_type': g.load_type,
                'trip_count': g.trip_count,
                'rate_per_trip': str(g.rate_per_trip),
                'load_label': g.load_label,
            }
            for g in siblings
        ],
        'lab_ids': lab_ids,
        'bhatta_on': bool(bhatta_count),
        'load_options': [
            {'code': code, 'label': label, 'rate': rates[code]}
            for code, label in LabourTripGroup.HYVA_LOAD_CHOICES
            if code
        ],
        'rate_map': rates,
    })


# ----------------------------------------------------------------------------
# Trip entry edit / delete / list — fix a wrong entry, shares recalculate
# automatically (total = trips × rate, split across the group).
# ----------------------------------------------------------------------------

@never_cache
@login_required(login_url='/login/')
def trip_group_edit(request, group_id):
    try:
        group = LabourTripGroup.objects.get(pk=group_id)
    except LabourTripGroup.DoesNotExist:
        messages.info(request, 'Entry already changed/deleted — page fresh kar ke dekho.')
        return redirect('labour:trips')

    existing_ids = set(group.labourers.values_list('id', flat=True))
    existing_labourers = list(group.labourers.all()[:1])
    category = existing_labourers[0].category if existing_labourers else ''

    if request.method == 'POST':
        form = LabourTripGroupForm(request.POST, instance=group,
                                   category=category, keep_labourers=existing_ids)
        if form.is_valid():
            obj = form.save()
            obj.recalc_total()
            messages.success(
                request,
                f'Trip entry updated · {obj.trip_count} trips · {format_inr(obj.total_amount)}.',
            )
            first_labour = obj.labourers.order_by('id').first()
            qs = (f'?saved=1&lines=1&trips={obj.trip_count}'
                  f'&total={obj.total_amount}&bhatta=0&labourers={obj.labourers.count()}')
            target = first_labour.id if first_labour else 1
            return redirect(f"{reverse('labour:detail', args=[target])}{qs}")
    else:
        form = LabourTripGroupForm(instance=group,
                                   category=category, keep_labourers=existing_ids)

    return render(request, 'labour/trip_group_form.html', {
        'form': form,
        'page_title': 'Edit Trip Entry',
        'show_add_another': False,
        'editing_group': group,
        'selected_labourer_ids': existing_ids,
    })


@login_required(login_url='/login/')
@require_POST
def trip_group_delete(request, group_id):
    try:
        group = LabourTripGroup.objects.get(pk=group_id)
    except LabourTripGroup.DoesNotExist:
        messages.info(request, 'Ye entry pehle se delete ho chuki hai.')
        return redirect('labour:list')
    first_labour = group.labourers.order_by('id').first()
    messages.warning(request, f"Trip entry deleted · {group.date:%d-%b-%Y} · {format_inr(group.total_amount)} (entry paise ab split nahi honge).")
    group.delete()
    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('labour:trips')


@login_required(login_url='/login/')
def trip_group_list(request):
    category = request.GET.get('category', '')
    qs = LabourTripGroup.objects.prefetch_related('labourers').order_by('-date', '-id')
    
    if category:
        qs = qs.filter(labourers__category=category).distinct()
        
    groups = qs[:100]
    years = []
    current_year = None
    current_month = None
    current_day = None
    
    for g in groups:
        labourers = list(g.labourers.order_by('name'))
        row = {
            'group': g,
            'labourers': labourers,
            'shares': [(l, g.amount_for(l)) for l in labourers],
            'mixed_rates': g.mixed_trip_rates,
            'per_head': g.per_labour_share if labourers else Decimal('0'),
        }
        
        year_str = str(g.date.year)
        month_str = g.date.strftime('%B')
        
        if not current_year or current_year['name'] != year_str:
            if current_day:
                current_month['days'].append(current_day)
                current_day = None
            if current_month:
                current_year['months'].append(current_month)
                current_month = None
            if current_year:
                years.append(current_year)
                
            current_year = {
                'name': year_str,
                'months': [],
                'total_trips': 0,
                'total_amount': Decimal('0')
            }
            
        if not current_month or current_month['name'] != month_str:
            if current_day:
                current_month['days'].append(current_day)
                current_day = None
            if current_month:
                current_year['months'].append(current_month)
                
            current_month = {
                'name': month_str,
                'days': [],
                'total_trips': 0,
                'total_amount': Decimal('0'),
                'load_breakdown': {},
            }
        
        if not current_day or current_day['date'] != g.date:
            if current_day:
                current_month['days'].append(current_day)
            current_day = {
                'date': g.date,
                'entries': [],
                'total_trips': 0,
                'total_amount': Decimal('0'),
                'load_breakdown': {},
            }
            
        current_day['entries'].append(row)
        current_day['total_trips'] += g.trip_count
        current_day['total_amount'] += g.total_amount
        
        current_month['total_trips'] += g.trip_count
        current_month['total_amount'] += g.total_amount
        
        current_year['total_trips'] += g.trip_count
        current_year['total_amount'] += g.total_amount
        
        if g.load_type:
            label = g.load_label
            current_day['load_breakdown'][label] = current_day['load_breakdown'].get(label, 0) + g.trip_count
            current_month['load_breakdown'][label] = current_month['load_breakdown'].get(label, 0) + g.trip_count
        elif g.fill_type:
            label = g.fill_type
            current_day['load_breakdown'][label] = current_day['load_breakdown'].get(label, 0) + g.trip_count
            current_month['load_breakdown'][label] = current_month['load_breakdown'].get(label, 0) + g.trip_count
        
    if current_day:
        current_month['days'].append(current_day)
    if current_month:
        current_year['months'].append(current_month)
    if current_year:
        years.append(current_year)

    if category == 'HYVA_DRIVER':
        add_url = 'labour:hyva_trip_add'
        add_label = '＋ Add Hyva Trip'
        page_title = 'Hyva Trip Entries'
    elif category == 'JCB_OPERATOR':
        add_url = 'labour:jcb_trip_add'
        add_label = '＋ Add JCB Loading'
        page_title = 'JCB Loading Entries'
    else:
        add_url = 'labour:trip_add'
        add_label = '＋ Add Trip'
        page_title = 'Tractor Trip Entries' if category == 'TRACTOR' else 'Trip Entries'

    today = timezone.localdate()
    return render(request, 'labour/trip_group_list.html', {
        'years': years,
        'page_title': page_title,
        'category': category,
        'add_url': add_url,
        'add_label': add_label,
        'export_default_month': today.strftime('%Y-%m'),
        'export_default_from': today.replace(day=1).isoformat(),
        'export_default_to': today.isoformat(),
    })


def _tractor_trip_export_summary(groups):
    months = []
    month_by_key = {}
    label_totals = defaultdict(int)
    grand_total = 0

    for group in groups:
        month_key = (group.date.year, group.date.month)
        month = month_by_key.get(month_key)
        if month is None:
            month = {
                'label': group.date.strftime('%B %Y'),
                'days': [],
                'day_by_date': {},
                'total': 0,
                'loads': defaultdict(int),
            }
            month_by_key[month_key] = month
            months.append(month)

        day = month['day_by_date'].get(group.date)
        if day is None:
            day = {
                'date': group.date,
                'label': group.date.strftime('%d-%b-%Y'),
                'total': 0,
                'loads': defaultdict(int),
            }
            month['day_by_date'][group.date] = day
            month['days'].append(day)

        label = group.load_label if group.load_type else group.fill_type
        day['total'] += group.trip_count
        month['total'] += group.trip_count
        grand_total += group.trip_count

        if label:
            day['loads'][label] += group.trip_count
            month['loads'][label] += group.trip_count
            label_totals[label] += group.trip_count

    labels = [label for label in ('JCB', 'HAND') if label in label_totals]
    labels.extend(
        sorted(label for label in label_totals if label not in ('JCB', 'HAND'))
    )

    for month in months:
        month['days'].sort(key=lambda day: day['date'])

    return {
        'months': months,
        'labels': labels,
        'grand_total': grand_total,
        'label_totals': [label_totals.get(label, 0) for label in labels],
        'day_count': sum(len(month['days']) for month in months),
    }


def _tractor_trip_csv_response(summary, filename):
    import csv as _csv

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    writer = _csv.writer(response)
    writer.writerow(['Month', 'Date', 'Total Trips', *summary['labels']])

    if not summary['months']:
        writer.writerow(['', 'No trips found', 0, *([0] * len(summary['labels']))])
        return response

    for month in summary['months']:
        for day in month['days']:
            writer.writerow([
                month['label'],
                day['label'],
                day['total'],
                *[day['loads'].get(label, 0) for label in summary['labels']],
            ])
        writer.writerow([
            month['label'],
            'Month Total',
            month['total'],
            *[month['loads'].get(label, 0) for label in summary['labels']],
        ])

    if len(summary['months']) > 1:
        writer.writerow([
            'All Months',
            'Grand Total',
            summary['grand_total'],
            *summary['label_totals'],
        ])

    return response


def _tractor_trip_excel_response(summary, filename):
    from openpyxl.styles import Alignment, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = 'Tractor Trips'
    headers = ['Month', 'Date', 'Total Trips', *summary['labels']]
    worksheet.append(headers)

    if not summary['months']:
        worksheet.append(['', 'No trips found', 0, *([0] * len(summary['labels']))])
    else:
        for month in summary['months']:
            for day in month['days']:
                worksheet.append([
                    month['label'],
                    day['label'],
                    day['total'],
                    *[day['loads'].get(label, 0) for label in summary['labels']],
                ])
            worksheet.append([
                month['label'],
                'Month Total',
                month['total'],
                *[month['loads'].get(label, 0) for label in summary['labels']],
            ])

        if len(summary['months']) > 1:
            worksheet.append([
                'All Months',
                'Grand Total',
                summary['grand_total'],
                *summary['label_totals'],
            ])

    header_fill = PatternFill('solid', fgColor='16665A')
    total_fill = PatternFill('solid', fgColor='EEF7F5')

    for cell in worksheet[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal='center', vertical='center')

    for row in worksheet.iter_rows(min_row=2, max_col=len(headers)):
        for cell in row:
            cell.alignment = Alignment(
                horizontal='left' if cell.column <= 2 else 'center',
                vertical='center',
            )
        if row[1].value == 'Month Total' or row[0].value == 'All Months':
            for cell in row:
                cell.font = Font(bold=True, color='0D423A')
                cell.fill = total_fill

    worksheet.column_dimensions['A'].width = 20
    worksheet.column_dimensions['B'].width = 16
    worksheet.column_dimensions['C'].width = 14
    for index in range(4, len(headers) + 1):
        worksheet.column_dimensions[get_column_letter(index)].width = 12
    worksheet.freeze_panes = 'A2'

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    workbook.save(response)
    return response


def _tractor_trip_pdf_response(summary, period_label, filename):
    from core.pdf_utils import (
        apply_data_table_style,
        build_pdf_header_elements,
        build_summary_cards,
        finish_document,
        get_indian_current_time_str,
        get_pdf_styles,
        get_registered_font,
    )
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

    font_name = get_registered_font()
    styles = get_pdf_styles(font_name)
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=18 * mm,
    )

    elements = build_pdf_header_elements(
        font_name=font_name,
        report_title='Tractor Trip Summary',
        report_subtitle=period_label,
        extra_meta=f'Generated on: {get_indian_current_time_str()}',
    )

    cards = [
        {'label': 'Total Trips', 'value': summary['grand_total']},
        {'label': 'Days', 'value': summary['day_count']},
    ]
    for index, label in enumerate(summary['labels']):
        cards.append({
            'label': label,
            'value': summary['label_totals'][index],
            'color': '#d97706' if label == 'JCB' else '#16665a',
        })
    elements.append(build_summary_cards(cards, font_name, columns=len(cards)))
    elements.append(Spacer(1, 12))

    if not summary['months']:
        elements.append(Paragraph(
            'No trips found for selected period.',
            styles['body'],
        ))
    else:
        available_width = 174 * mm
        date_width = 52 * mm
        total_width = 34 * mm
        label_width = (
            (available_width - date_width - total_width)
            / max(len(summary['labels']), 1)
        )

        for month in summary['months']:
            elements.append(Paragraph(f"<b>{month['label']}</b>", styles['body']))
            elements.append(Spacer(1, 4))
            data = [[
                Paragraph('<b>Date</b>', styles['header']),
                Paragraph('<b>Total Trips</b>', styles['header_c']),
            ]]
            data[0].extend(
                Paragraph(f'<b>{label}</b>', styles['header_c'])
                for label in summary['labels']
            )

            for day in month['days']:
                row = [
                    Paragraph(day['label'], styles['body']),
                    Paragraph(str(day['total']), styles['body_c']),
                ]
                row.extend(
                    Paragraph(str(day['loads'].get(label, 0)), styles['body_c'])
                    for label in summary['labels']
                )
                data.append(row)

            total_row = [
                Paragraph('<b>Month Total</b>', styles['total']),
                Paragraph(f"<b>{month['total']}</b>", styles['total_c']),
            ]
            total_row.extend(
                Paragraph(
                    f"<b>{month['loads'].get(label, 0)}</b>",
                    styles['total_c'],
                )
                for label in summary['labels']
            )
            data.append(total_row)

            widths = [date_width, total_width] + [label_width] * len(summary['labels'])
            table = Table(data, colWidths=widths, repeatRows=1)
            apply_data_table_style(table, total_row=True)
            elements.append(table)
            elements.append(Spacer(1, 12))

    finish_document(document, elements, font_name=font_name)
    buffer.seek(0)
    response = HttpResponse(buffer, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required(login_url='/login/')
def trip_group_export(request):
    import calendar

    today = timezone.localdate()
    mode = request.GET.get('mode', 'month')

    if mode == 'range':
        period_start = _parse_date(
            request.GET.get('from_date'),
            today.replace(day=1),
        )
        period_end = _parse_date(request.GET.get('to_date'), today)
        if period_start > period_end:
            period_start, period_end = period_end, period_start
        period_label = (
            f'{period_start:%d-%b-%Y} to {period_end:%d-%b-%Y}'
        )
        filename_slug = (
            f'{period_start:%d-%b-%Y}-to-{period_end:%d-%b-%Y}'
        )
    else:
        raw_month = request.GET.get('month') or today.strftime('%Y-%m')
        try:
            year_str, month_str = raw_month.split('-', 1)
            year = int(year_str)
            month = int(month_str)
            if not 1 <= month <= 12:
                raise ValueError
            period_start = date(year, month, 1)
            period_end = date(year, month, calendar.monthrange(year, month)[1])
        except (TypeError, ValueError):
            period_start = today.replace(day=1)
            period_end = today
        period_label = period_start.strftime('%B %Y')
        filename_slug = period_start.strftime('%B-%Y')

    groups = LabourTripGroup.objects.filter(
        date__gte=period_start,
        date__lte=period_end,
        labourers__category='TRACTOR',
    ).distinct().order_by('date', 'id')
    summary = _tractor_trip_export_summary(groups)
    filename_base = f'tractor-trips-{filename_slug}'
    export = request.GET.get('export', 'csv')

    if export == 'excel':
        return _tractor_trip_excel_response(summary, f'{filename_base}.xlsx')
    if export == 'pdf':
        return _tractor_trip_pdf_response(
            summary,
            period_label,
            f'{filename_base}.pdf',
        )
    return _tractor_trip_csv_response(summary, f'{filename_base}.csv')


# ----------------------------------------------------------------------------
# Extra payment
# ----------------------------------------------------------------------------

@login_required(login_url='/login/')
def extra_create(request, labour_id=None):
    labour = None
    if labour_id:
        labour = get_object_or_404(Labour, pk=labour_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None:
        labour = op_lab

    if request.method == 'POST':
        form = LabourExtraPaymentForm(request.POST, labour=labour)
        if op_lab is not None:
            form.fields.pop('labour', None)
        if form.is_valid():
            obj = form.save(commit=False)
            if labour is not None:
                obj.labour = labour
            obj.save()
            messages.success(request, f'Extra payment of {format_inr(obj.amount)} saved.')
            if labour is not None:
                return redirect('labour:detail', labour_id=labour.id)
            return redirect('labour:list')
    else:
        form = LabourExtraPaymentForm(labour=labour)
        if op_lab is not None:
            form.fields.pop('labour', None)

    return render(request, 'labour/extra_form.html', {
        'form': form,
        'page_title': 'Add Extra Payment',
        'labour': labour,
    })

@login_required(login_url='/login/')
@require_POST
def extra_delete(request, extra_id):
    extra = get_object_or_404(LabourExtraPayment, pk=extra_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None and extra.labour_id != op_lab.id:
        messages.info(request, 'Sirf apni entry edit kar sakte ho.')
        return redirect(f'/labour/{op_lab.id}/')
    labour_id = extra.labour.id
    amt = extra.amount
    extra.delete()
    messages.success(request, f'Extra payment of {format_inr(amt)} deleted.')
    return redirect('labour:detail', labour_id=labour_id)

@login_required(login_url='/login/')
def extra_edit(request, extra_id):
    extra = get_object_or_404(LabourExtraPayment, pk=extra_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None and extra.labour_id != op_lab.id:
        messages.info(request, 'Sirf apni entry edit kar sakte ho.')
        return redirect(f'/labour/{op_lab.id}/')
    if request.method == 'POST':
        form = LabourExtraPaymentForm(request.POST, instance=extra, labour=extra.labour)
        if form.is_valid():
            form.save()
            messages.success(request, f'Extra payment updated to {format_inr(extra.amount)}.')
            return redirect('labour:detail', labour_id=extra.labour.id)
    else:
        form = LabourExtraPaymentForm(instance=extra, labour=extra.labour)

    return render(request, 'labour/extra_form.html', {
        'form': form,
        'page_title': 'Edit Extra Payment',
        'labour': extra.labour,
    })


# ----------------------------------------------------------------------------
# Advance
# ----------------------------------------------------------------------------

@login_required(login_url='/login/')
def advance_create(request, labour_id=None):
    """Single-labour advance form."""
    labour = None
    if labour_id:
        labour = get_object_or_404(Labour, pk=labour_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None:
        labour = op_lab

    if request.method == 'POST':
        form = LabourAdvanceForm(
            request.POST, labour=labour, allow_duplicate_date=True,
        )
        if op_lab is not None:
            form.fields.pop('labour', None)
        if form.is_valid():
            obj = form.save(commit=False)
            if labour is not None:
                obj.labour = labour
            # Same-date advance ADD hota hai — purani entry overwrite nahi.
            row, created, previous = person_service.add_advance(
                obj.labour, obj.date, obj.amount, obj.note,
            )
            if created:
                messages.success(request, f'Advance {format_inr(obj.amount)} saved.')
            else:
                messages.success(
                    request,
                    f'Advance {format_inr(obj.amount)} added — same date total ab {format_inr(row.amount)} '
                    f'(pehle {format_inr(previous)}).',
                )
            if labour is not None:
                return redirect('labour:detail', labour_id=labour.id)
            return redirect('labour:list')
    else:
        form = LabourAdvanceForm(labour=labour)
        if op_lab is not None:
            form.fields.pop('labour', None)

    today = timezone.localdate()
    return render(request, 'labour/advance_form.html', {
        'form': form,
        'page_title': 'Add Advance',
        'labour': labour,
        'person_linked': person_service.is_linked(labour) if labour else False,
        'advance_today_total': (
            person_service.advance_total_for_date(labour, today) if labour else Decimal('0')
        ),
        'today': today,
    })

@login_required(login_url='/login/')
@require_POST
def advance_delete(request, advance_id):
    advance = get_object_or_404(LabourAdvance, pk=advance_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None and advance.labour_id != op_lab.id:
        messages.info(request, 'Sirf apni entry edit kar sakte ho.')
        return redirect(f'/labour/{op_lab.id}/')
    labour_id = advance.labour.id
    amt = advance.amount
    advance.delete()
    messages.success(request, f'Advance of {format_inr(amt)} deleted.')
    return redirect('labour:detail', labour_id=labour_id)

@login_required(login_url='/login/')
def advance_edit(request, advance_id):
    adv = get_object_or_404(LabourAdvance, pk=advance_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None and adv.labour_id != op_lab.id:
        messages.info(request, 'Sirf apni entry edit kar sakte ho.')
        return redirect(f'/labour/{op_lab.id}/')
    if request.method == 'POST':
        form = LabourAdvanceForm(request.POST, instance=adv, labour=adv.labour)
        if form.is_valid():
            form.save()
            messages.success(request, f'Advance updated to {format_inr(adv.amount)}.')
            return redirect('labour:detail', labour_id=adv.labour.id)
    else:
        form = LabourAdvanceForm(instance=adv, labour=adv.labour)

    return render(request, 'labour/advance_form.html', {
        'form': form,
        'page_title': 'Edit Advance',
        'labour': adv.labour,
        'person_linked': person_service.is_linked(adv.labour),
        'advance_today_total': person_service.advance_total_for_date(
            adv.labour, adv.date
        ),
        'today': adv.date,
        'editing_advance': adv,
    })


# ----------------------------------------------------------------------------
# Holiday — marked leave day, record only (Rs 0, no pay impact).
# Operator can mark/unmark only his own days; admin any labour.
# ----------------------------------------------------------------------------

@login_required(login_url='/login/')
def holiday_create(request, labour_id):
    labour = get_object_or_404(Labour, pk=labour_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None:
        labour = op_lab
    if request.method == 'POST':
        day = _parse_date(request.POST.get('date'), timezone.localdate())
        note = (request.POST.get('note') or '').strip()[:255]
        obj, created = LabourHoliday.objects.get_or_create(
            labour=labour, date=day, defaults={'note': note},
        )
        if created:
            messages.success(request, f'Holiday marked · {day:%d-%b-%Y}.')
        else:
            messages.info(request, f'{day:%d-%b-%Y} pehle se holiday hai.')
    return redirect('labour:detail', labour_id=labour.id)


@login_required(login_url='/login/')
@require_POST
def holiday_delete(request, holiday_id):
    hol = get_object_or_404(LabourHoliday, pk=holiday_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None and hol.labour_id != op_lab.id:
        messages.info(request, 'Sirf apni entry edit kar sakte ho.')
        return redirect(f'/labour/{op_lab.id}/')
    labour_id = hol.labour_id
    hol_date = hol.date
    hol.delete()
    messages.success(request, f'Holiday {hol_date:%d-%b-%Y} hataya.')
    return redirect('labour:detail', labour_id=labour_id)


@login_required(login_url='/login/')
def rozi_create(request, labour_id=None):
    """
    Add daily rozi (wages) for a labourer. Amount is auto-computed from the
    labourer's base_daily_rate based on Full / One & Half / Half day.
    """
    labour = None
    if labour_id is not None:
        labour = get_object_or_404(Labour, pk=labour_id)

    if request.method == 'POST':
        form = LabourRoziForm(request.POST, labour=labour)
        if form.is_valid():
            obj = form.save(commit=False)
            if labour is not None:
                obj.labour = labour
            obj.save()
            messages.success(
                request,
                f"Rozi {format_inr(obj.amount)} saved for {obj.labour.name} "
                f"({obj.get_day_type_display()}).",
            )
            if labour is not None:
                return redirect('labour:detail', labour_id=labour.id)
            return redirect('labour:list')
    else:
        form = LabourRoziForm(labour=labour)

    return render(request, 'labour/rozi_form.html', {
        'form': form,
        'page_title': 'Add Rozi',
        'labour': labour,
    })

@login_required(login_url='/login/')
@require_POST
def rozi_delete(request, rozi_id):
    rozi = get_object_or_404(LabourRozi, pk=rozi_id)
    labour_id = rozi.labour.id
    amt = rozi.amount
    rozi.delete()
    messages.success(request, f'Rozi entry of {format_inr(amt)} deleted.')
    return redirect('labour:detail', labour_id=labour_id)

@login_required(login_url='/login/')
def rozi_edit(request, rozi_id):
    rozi = get_object_or_404(LabourRozi, pk=rozi_id)
    if request.method == 'POST':
        form = LabourRoziForm(request.POST, instance=rozi, labour=rozi.labour)
        if form.is_valid():
            form.save()
            messages.success(request, f'Rozi entry updated to {format_inr(rozi.amount)}.')
            return redirect('labour:detail', labour_id=rozi.labour.id)
    else:
        form = LabourRoziForm(instance=rozi, labour=rozi.labour)

    return render(request, 'labour/rozi_form.html', {
        'form': form,
        'page_title': 'Edit Rozi',
        'labour': rozi.labour,
    })


def _norm_name(name):
    return (name or '').strip().lower()


def _role_badge(labour):
    """Short disambiguation label for same-name records."""
    if labour.category == 'MISTRI':
        return 'Mistri Helper' if labour.sub_category == 'HELPER' else 'Mistri'
    return labour.get_category_display()


def _attach_dup_badges(labours):
    """Same (normalized) naam 2+ records me — badge lagao.

    Returns display names (original spelling) for warning boxes.
    Python-side matching taaki space/case farak ho tab bhi pakdo
    (DB collation par bharosa nahi).
    """
    _groups = defaultdict(list)
    for l in labours:
        _groups[_norm_name(l.name)].append(l)
    _dup_keys = {k for k, g in _groups.items() if k and len(g) > 1}
    for l in labours:
        l.show_badge = _norm_name(l.name) in _dup_keys
        l.role_badge = _role_badge(l) if l.show_badge else ''
    return sorted({_groups[k][0].name.strip() for k in _dup_keys})


def _split_names_for_date(day):
    """Is din Rozi/Advance/Extra 2+ same-naam records me — display names.

    Entry pages par warning sirf problem wale din dikhao (roz nahi).
    """
    _ids = set()
    for _m in (LabourRozi, LabourAdvance, LabourExtraPayment):
        _ids.update(
            _m.objects.filter(date=day).values_list('labour_id', flat=True)
        )
    if not _ids:
        return []
    _names = dict(
        Labour.objects.filter(id__in=_ids).values_list('id', 'name')
    )
    _by_name = defaultdict(set)
    _spell = {}
    for _lid in _ids:
        _k = _norm_name(_names.get(_lid, ''))
        if not _k:
            continue
        _by_name[_k].add(_lid)
        _spell.setdefault(_k, (_names.get(_lid, '') or '').strip())
    return sorted(_spell[k] for k, v in _by_name.items() if len(v) > 1)


@login_required(login_url='/login/')
def rozi_multi(request):
    """
    Quick rozi entry: pick a date, then choose Full / One&Half / Half for
    each labourer. Only those with a day_type selected are saved.

    Default shows Mistri category unless an explicit ?category= is passed.
    Same-naam wale dusri category ke records bhi saath dikhte hain
    (badge ke saath) taaki sahi role par entry ho.
    """
    today = timezone.localdate()
    selected_date = _parse_date(request.POST.get('date') or request.GET.get('date'), today)

    category_filter = request.POST.get('category') or request.GET.get('category') or 'MISTRI'
    _base_labours = Labour.objects.filter(is_active=True).exclude(is_vendor=True).exclude(is_one_day=True)
    if category_filter:
        labours = list(_base_labours.filter(category=category_filter).order_by('name'))
        # Same-naam wale dusri category ke records bhi dikhao taaki sahi
        # role par entry ho (Mamaji Tractor + Mistri Helper: filter ne sahi
        # record chhupaya to Rozi galat role par save hoti thi).
        _shown_keys = {_norm_name(l.name) for l in labours}
        _seen_ids = {l.id for l in labours}
        labours += [
            l for l in _base_labours.exclude(category=category_filter).order_by('name')
            if _norm_name(l.name) in _shown_keys and l.id not in _seen_ids
        ]
        # Same-naam rows paas-paas dikho (stable sort — list order same rehti hai).
        labours = sorted(labours, key=lambda l: _norm_name(l.name))
    else:
        labours = list(_base_labours.order_by('name'))
    dup_names = _attach_dup_badges(labours)

    existing = {
        rz.labour_id: rz
        for rz in LabourRozi.objects.filter(date=selected_date)
    }

    reset = request.GET.get('reset') == '1'
    labour_rows = [
        (l,
         None if reset else (existing[l.id].day_type if l.id in existing else None),
         l.id in existing)
        for l in labours
    ]

    if request.method == 'POST':
        saved = 0
        for l in labours:
            day_type = request.POST.get(f'day_type_{l.id}', '').strip()
            if not day_type or day_type not in LabourRozi.DAY_MULTIPLIER:
                continue
            if l.category == 'MISTRI' and l.sub_category == 'MISTRI':
                amount = LabourRozi.MISTRI_RATES[day_type]
            else:
                amount = l.base_daily_rate * LabourRozi.DAY_MULTIPLIER[day_type]
            note = request.POST.get(f'note_{l.id}', '').strip()
            if l.id in existing:
                rz = existing[l.id]
                rz.day_type = day_type
                rz.amount = amount
                rz.note = note
                rz.save()
            else:
                LabourRozi.objects.create(
                    labour=l, date=selected_date, day_type=day_type, note=note,
                )
            saved += 1
        if saved:
            messages.success(request, f'{saved} rozi entry(ies) saved for {selected_date}.')
        else:
            messages.info(request, 'No day type selected.')
        base = reverse('labour:list')
        qs = []
        if category_filter:
            qs.append(f'category={category_filter}')
        url = f"{base}?{'&'.join(qs)}" if qs else base
        return redirect(url)

    context = {
        'page_title': 'Quick Rozi',
        'selected_date': selected_date,
        'labours': labours,
        'existing': existing,
        'labour_rows': labour_rows,
        'DAY_TYPE_CHOICES': LabourRozi.DAY_TYPE_CHOICES,
        'DAY_MULTIPLIER': LabourRozi.DAY_MULTIPLIER,
        'MISTRI_RATES': LabourRozi.MISTRI_RATES,
        'category_filter': category_filter,
        'dup_names': dup_names,
        'split_names': _split_names_for_date(selected_date),
    }
    return render(request, 'labour/rozi_multi.html', context)


@login_required(login_url='/login/')
def advance_multi(request):
    """
    Day-view quick entry: pick a date, then enter amount for whichever
    labourers took advance. Only those with a value > 0 are saved.
    """
    today = timezone.localdate()
    selected_date = _parse_date(request.POST.get('date') or request.GET.get('date'), today)

    category_filter = request.POST.get('category') or request.GET.get('category') or ''
    labour_filters = {'is_active': True}
    if category_filter:
        labour_filters['category'] = category_filter
    # Recent advance lene wale upar, purane/kabhi-na-lene wale neeche.
    labours = list(
        Labour.objects.filter(**labour_filters).exclude(is_vendor=True).exclude(is_one_day=True).annotate(
            last_advance=Max('advances__date')
        ).order_by(F('last_advance').desc(nulls_last=True), 'name')
    )
    if category_filter:
        # Same-naam wale dusri category ke records bhi dikhao (rozi_multi
        # jaisi galti yahan na ho — sahi role par advance jaye).
        _shown_keys = {_norm_name(l.name) for l in labours}
        _seen_ids = {l.id for l in labours}
        labours = labours + [
            l for l in Labour.objects.filter(is_active=True).exclude(is_vendor=True).exclude(is_one_day=True).exclude(
                category=category_filter
            ).annotate(
                last_advance=Max('advances__date')
            ).order_by('name')
            if _norm_name(l.name) in _shown_keys and l.id not in _seen_ids
        ]
    # Linked person ke ek hi row — current section ka record prefer karo.
    # Pehle poora group collect karo, warna category pick pehle mile member
    # par atak sakta hai (baad wala filtered record skip ho jata).
    members_by_person = defaultdict(list)
    for l in labours:
        if l.person_id:
            members_by_person[l.person_id].append(l)
    pick_by_person = {}
    for person_id, members in members_by_person.items():
        if category_filter:
            pick_by_person[person_id] = next(
                (m for m in members if m.category == category_filter), members[0]
            )
        else:
            pick_by_person[person_id] = min(members, key=lambda m: m.pk)
    deduped = []
    seen_persons = set()
    for l in labours:
        if not l.person_id:
            deduped.append(l)
        elif l.person_id not in seen_persons:
            seen_persons.add(l.person_id)
            deduped.append(pick_by_person[l.person_id])
    labours = deduped
    for l in labours:
        l.also_in = person_service.also_in_labels(l)

    dup_names = _attach_dup_badges(labours)
    # Existing advances for selected_date — linked person ka COMBINED total.
    combined_amounts = {
        l.id: person_service.advance_total_for_date(l, selected_date)
        for l in labours
    }
    existing = {
        l.id: combined_amounts[l.id]
        for l in labours if combined_amounts[l.id]
    }
    # Input hamesha khali — kyunki save par amount ADD hota hai. Existing
    # combined amount sirf label me dikhta hai (warna Save dobara double kar deta).
    # Tuple: (labour, input_value, existing_combined_amount_or_None)
    labour_rows = [
        (l, None, combined_amounts[l.id] or None)
        for l in labours
    ]

    if request.method == 'POST':
        saved = 0
        for l in labours:
            raw = request.POST.get(f'amount_{l.id}', '').strip()
            if not raw:
                continue
            try:
                amount = Decimal(raw)
            except Exception:
                continue
            if amount <= 0:
                continue
            # Same-date entry ADD hoti hai — kisi dusre section ki advance overwrite nahi.
            person_service.add_advance(
                l, selected_date, amount,
                request.POST.get(f'note_{l.id}', '').strip(),
            )
            saved += 1
        if not saved:
            messages.info(request, 'No advance amounts entered.')
        # Save hogaye → labour home (list) par bhejo, advance_multi page par nahi.
        return redirect('labour:list')

    context = {
        'page_title': 'Quick Advances',
        'selected_date': selected_date,
        'labours': labours,
        'existing': existing,
        'labour_rows': labour_rows,
        'category_filter': category_filter,
        'dup_names': dup_names,
        'split_names': _split_names_for_date(selected_date),
        'has_linked_rows': any(l.also_in for l in labours),
    }
    return render(request, 'labour/advance_multi.html', context)


# ----------------------------------------------------------------------------
# Driver payment
# ----------------------------------------------------------------------------

@login_required(login_url='/login/')
def driver_payment_create(request, labour_id=None):
    labour = None
    if labour_id:
        labour = get_object_or_404(Labour, pk=labour_id)
        if not labour.is_driver:
            messages.warning(request, f'{labour.name} is not marked as driver.')

    if request.method == 'POST':
        form = LabourDriverPaymentForm(request.POST, labour=labour)
        if form.is_valid():
            obj = form.save()
            messages.success(request, f'Driver payment {format_inr(obj.amount)} saved for {obj.labour.name}.')
            if labour is not None:
                return redirect('labour:detail', labour_id=labour.id)
            return redirect('labour:list')
    else:
        form = LabourDriverPaymentForm(labour=labour)

    return render(request, 'labour/driver_payment_form.html', {
        'form': form,
        'page_title': 'Add Driver Payment',
        'labour': labour,
    })


@login_required(login_url='/login/')
def driver_payment_edit(request, payment_id):
    pay = get_object_or_404(LabourDriverPayment, pk=payment_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None and pay.labour_id != op_lab.id:
        messages.info(request, 'Sirf apni entry edit kar sakte ho.')
        return redirect(f'/labour/{op_lab.id}/')
    if request.method == 'POST':
        form = LabourDriverPaymentForm(request.POST, instance=pay, labour=pay.labour)
        if form.is_valid():
            form.save()
            messages.success(request, f'Driver payment updated to {format_inr(pay.amount)}.')
            return redirect('labour:detail', labour_id=pay.labour.id)
    else:
        form = LabourDriverPaymentForm(instance=pay, labour=pay.labour)

    return render(request, 'labour/driver_payment_form.html', {
        'form': form,
        'page_title': 'Edit Driver Payment',
        'labour': pay.labour,
    })


@login_required(login_url='/login/')
@require_POST
def driver_payment_delete(request, payment_id):
    pay = get_object_or_404(LabourDriverPayment, pk=payment_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None and pay.labour_id != op_lab.id:
        messages.info(request, 'Sirf apni entry edit kar sakte ho.')
        return redirect(f'/labour/{op_lab.id}/')
    labour_id = pay.labour.id
    amt = pay.amount
    pay.delete()
    messages.success(request, f'Driver payment of {format_inr(amt)} deleted.')
    return redirect('labour:detail', labour_id=labour_id)


# ----------------------------------------------------------------------------
# Settlement
# ----------------------------------------------------------------------------

@login_required(login_url='/login/')
@require_POST
def labour_set_outstanding(request, labour_id):
    """Running old balance (outstanding) manage karo for a labour.
    Positive amount = labour owes owner. Use for prior dues / manual adjust.
    mode=add → amount upar jod do; warna absolute set (purana overwrite)."""
    labour = get_object_or_404(Labour, pk=labour_id)
    op_lab = getattr(request, 'operator_labour', None) if getattr(request, 'is_operator', False) else None
    if op_lab is not None:
        labour = op_lab
    ob = _ensure_old_balance(labour)
    raw = request.POST.get('outstanding_amount', '').strip()
    try:
        new_amount = Decimal(raw or '0')
    except Exception:
        messages.error(request, 'Please enter a valid amount.')
        return redirect('labour:detail', labour_id=labour.id)
    if new_amount < 0:
        messages.error(request, 'Amount cannot be negative. Use 0 to clear dues.')
        return redirect('labour:detail', labour_id=labour.id)
    if request.POST.get('mode') == 'add':
        ob.amount += new_amount
        ob.save()
        messages.success(request, f'{format_inr(new_amount, 2)} added. Outstanding for {labour.name} is now {format_inr(ob.amount, 2)}.')
    else:
        ob.amount = new_amount
        ob.save()
        messages.success(request, f'Outstanding for {labour.name} set to {format_inr(new_amount, 2)}.')
    return redirect('labour:detail', labour_id=labour.id)


@login_required(login_url='/login/')
@require_POST
def person_link(request, labour_id, other_id):
    """Do section records ko ek real person ke roop me link karo (owner confirm)."""
    labour = get_object_or_404(Labour, pk=labour_id)
    other = get_object_or_404(Labour, pk=other_id)
    if getattr(request, 'is_operator', False) or getattr(request, 'is_viewer', False):
        messages.info(request, 'Person link sirf owner kar sakta hai.')
        return redirect('labour:detail', labour_id=labour.id)
    try:
        person_service.link_labours(labour, other)
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f'{labour.name} ({person_service.role_label(labour)}) ab '
            f'{other.name} ({person_service.role_label(other)}) ke saath linked hai — '
            f'advance aur outstanding combined rahenge.',
        )
    return redirect('labour:detail', labour_id=labour.id)


@login_required(login_url='/login/')
@require_POST
def person_unlink(request, labour_id):
    """Linked record ko alag karo. Shared outstanding baaki person ke paas rehta hai."""
    labour = get_object_or_404(Labour, pk=labour_id)
    if getattr(request, 'is_operator', False) or getattr(request, 'is_viewer', False):
        messages.info(request, 'Person unlink sirf owner kar sakta hai.')
        return redirect('labour:detail', labour_id=labour.id)
    if person_service.unlink_labour(labour):
        messages.warning(
            request,
            f'{labour.name} ({person_service.role_label(labour)}) alag ho gaya. '
            f'Shared outstanding baaki linked record ke paas rehta hai; '
            f'is record ka outstanding Rs.0 se shuru hoga.',
        )
    else:
        messages.info(request, 'Ye record kisi person se linked nahi hai.')
    return redirect('labour:detail', labour_id=labour.id)


@login_required(login_url='/login/')
@transaction.atomic
def settlement_create(request, labour_id):
    labour = get_object_or_404(Labour, pk=labour_id)
    ob = _ensure_old_balance(labour)
    today = timezone.localdate()

    # GET: compute live preview based on GET params or default period
    period_start = _parse_date(
        request.GET.get('period_start') or request.POST.get('period_start'),
        today.replace(day=1),
    )
    period_end = _parse_date(
        request.GET.get('period_end') or request.POST.get('period_end'),
        today,
    )

    if request.method == 'POST':
        form = LabourSettlementForm(request.POST)
        if form.is_valid():
            # Linked person ke liye ek hi combined settlement chain — naya
            # settlement purani (linked) settlement period se overlap na kare.
            # Legacy/unlinked behaviour pe pehle jaisa hi rehta hai.
            overlaps = (
                person_service.is_linked(labour)
                and person_service.has_overlapping_settlement(
                    labour,
                    form.cleaned_data['period_start'],
                    form.cleaned_data['period_end'],
                )
            )
            if overlaps:
                messages.error(
                    request,
                    'Is period ka settlement pehle se hai. Pehle overlap hatao '
                    'ya alag period chuno — warna salary double count hogi.',
                )
                period_start = form.cleaned_data['period_start']
                period_end = form.cleaned_data['period_end']
            else:
                settlement = form.save(commit=False)
                settlement.labour = labour
                settlement.old_balance_before = ob.amount
                settlement.recalculate()
                settlement.save()
                # Update person's shared old balance
                ob.amount = settlement.final_old_balance
                ob.save()
                messages.success(
                    request,
                    f'Settlement saved for {labour.name}. New old balance: {format_inr(ob.amount)}.',
                )
                return redirect('labour:detail', labour_id=labour.id)
    else:
        # Preview wala period hi form me bhi dikhe — warna Save purani
        # default dates bhej deta hai aur galat hisaab save hota hai.
        form = LabourSettlementForm(initial={
            'period_start': period_start,
            'period_end': period_end,
        })

    # Recompute a preview object (not saved)
    preview = LabourSettlement(
        labour=labour,
        period_start=period_start,
        period_end=period_end,
        old_balance_before=ob.amount,
    )
    preview.recalculate()

    context = {
        'form': form,
        'page_title': 'Settle Payment',
        'labour': labour,
        'old_balance': ob,
        'preview': preview,
        'person_linked': person_service.is_linked(labour),
        'person_combined_label': person_service.combined_label(labour),
    }
    return render(request, 'labour/settlement_form.html', context)


# ----------------------------------------------------------------------------
# Settlement edit / revert — sirf sabse recent settlement pe, taaki old-balance
# chain sahi rahe. Revert: record delete + old balance (before) restore.
# ----------------------------------------------------------------------------

def _latest_settlement(labour):
    """Linked person ki combined chain ka latest settlement."""
    return person_service.latest_settlement(labour)


@login_required(login_url='/login/')
@transaction.atomic
def settlement_edit(request, settlement_id):
    settlement = get_object_or_404(LabourSettlement, pk=settlement_id)
    latest = _latest_settlement(settlement.labour)
    if latest is None or settlement.pk != latest.pk:
        messages.info(request, 'Sirf sabse recent settlement edit ho sakti hai — pahle baad waali revert karo.')
        return redirect('labour:detail', labour_id=settlement.labour_id)

    if request.method == 'POST':
        form = LabourSettlementForm(request.POST, instance=settlement)
        # Edit form me period static text hai (input nahi) — isliye POST me
        # period fields aate hi nahi. Unhe validation se hatao, warna har
        # edit "This field is required" par atak jayega.
        form.fields.pop('period_start', None)
        form.fields.pop('period_end', None)
        if form.is_valid():
            s = form.save(commit=False)
            # Period + old_balance_before locked — sirf amount/date/note badlo
            s.period_start = settlement.period_start
            s.period_end = settlement.period_end
            s.old_balance_before = settlement.old_balance_before
            # Saved settlement ka salary/advance snapshot kabhi recalculate
            # nahi karna — minimum rule sirf naye settlements par lagti hai.
            s.total_salary = settlement.total_salary
            s.total_advance = settlement.total_advance
            s.net_payable = settlement.net_payable
            s.final_old_balance = (
                s.old_balance_before - s.net_payable
                - s.old_balance_deducted + s.cash_paid
            )
            s.save()
            ob = _ensure_old_balance(settlement.labour)
            ob.amount = s.final_old_balance
            ob.save()
            messages.success(
                request,
                f'Settlement updated for {settlement.labour.name}. New old balance: {format_inr(ob.amount)}.',
            )
            return redirect('labour:detail', labour_id=settlement.labour_id)
    else:
        form = LabourSettlementForm(instance=settlement)

    return render(request, 'labour/settlement_form.html', {
        'form': form,
        'page_title': 'Edit Settlement',
        'labour': settlement.labour,
        'old_balance': {'amount': settlement.old_balance_before},
        'preview': settlement,
        'editing': True,
        'settlement': settlement,
        'person_linked': person_service.is_linked(settlement.labour),
        'person_combined_label': person_service.combined_label(settlement.labour),
    })


@login_required(login_url='/login/')
@require_POST
def settlement_revert(request, settlement_id):
    settlement = get_object_or_404(LabourSettlement, pk=settlement_id)
    latest = _latest_settlement(settlement.labour)
    if latest is None or settlement.pk != latest.pk:
        messages.info(request, 'Sirf sabse recent settlement revert ho sakti hai.')
        return redirect('labour:detail', labour_id=settlement.labour_id)

    ob = _ensure_old_balance(settlement.labour)
    ob.amount = settlement.old_balance_before
    ob.save()
    messages.warning(
        request,
        f'Settlement {settlement.settlement_date:%d-%b-%Y} revert kar diya. '
        f'Old balance restore: {format_inr(ob.amount)}.',
    )
    settlement.delete()
    return redirect('labour:detail', labour_id=settlement.labour_id)


# ----------------------------------------------------------------------------
# Labour Book — saare labour ke period statements ek hi PDF/Excel me
# ----------------------------------------------------------------------------

def _labour_statement_for_period(labour, period_start, period_end):
    """Full statement data for one person in a period (mirrors labour_detail)."""
    ob = person_service.ensure_old_balance(labour)
    ids = person_service.scope_ids(labour)

    rows = _day_aggregates_for_labour(
        labour, period_start, period_end, combined=True
    )

    combined = person_service.salary_totals(labour, period_start, period_end)
    trip_total = combined['trip_total']
    trip_payable = combined['trip_payable']
    bhatta_total = combined['bhatta_total']
    minimum_adjustment = combined['minimum_adjustment']
    extra_total = combined['extra_total'] + combined['rozi_total']
    advance_total = combined['advance_total']

    driver_qs = LabourDriverPayment.objects.filter(labour_id__in=ids).filter(
        period_start__lte=period_end, period_end__gte=period_start
    )
    driver_total = combined['driver_total']

    trip_groups = list(
        LabourTripGroup.objects.filter(
            labourers__id__in=ids, date__gte=period_start, date__lte=period_end
        ).prefetch_related('labourers').distinct().order_by('-date', '-id')
    )
    rule_items = {
        item['group_id']: item
        for row in rows
        for item in row['trip_items']
    }
    for group in trip_groups:
        group.below_minimum = rule_items.get(
            group.pk, {},
        ).get('below_minimum', False)

    total_salary = combined['total_salary']
    payment = total_salary - advance_total
    final_amount = payment - ob.amount

    # Present days = trip ya bhatta/extra wala din (advance-only din nahi).
    present_days = len({
        r['date'] for r in rows if r['trips_amount'] or r['extra_amount']
    })

    settlements = list(person_service.settlements_qs(labour).filter(
        settlement_date__gte=period_start,
        settlement_date__lte=period_end,
    ))

    holidays = list(LabourHoliday.objects.filter(
        labour_id__in=ids,
        date__gte=period_start,
        date__lte=period_end,
    ).order_by('date', 'id'))

    # Rozi day-wise breakdown (Mistri statements show Full Day / Overtime /
    # Half Day with rate instead of a generic "Extra" line).
    rozi_by_date = {}
    rozi_total = Decimal('0')
    # Day-type wise rozi counts (Labour Summary box: Half/Full/One&Half)
    rozi_day_counts = {'HALF': 0, 'FULL': 0, 'ONE_HALF': 0}
    for rz in LabourRozi.objects.filter(
        labour_id__in=ids, date__gte=period_start, date__lte=period_end
    ).select_related('labour').order_by('-date', '-id'):
        rozi_by_date.setdefault(rz.date, {
            'day_type': rz.day_type,
            'day_label': ROZI_DAY_LABELS.get(
                rz.day_type, rz.get_day_type_display()
            ),
            'rate': _rozi_rate_for(rz.labour, rz.day_type),
            'amount': rz.amount,
        })
        rozi_total += rz.amount
        if rz.day_type in rozi_day_counts:
            rozi_day_counts[rz.day_type] += 1

    return {
        'labour': labour,
        'old_balance': ob.amount,
        'rows': rows,
        'rozi_by_date': rozi_by_date,
        'rozi_total': rozi_total,
        'rozi_day_counts': rozi_day_counts,
        'trip_total': trip_total,
        'trip_payable': trip_payable,
        'bhatta_total': bhatta_total,
        'minimum_adjustment': minimum_adjustment,
        'extra_total': extra_total,
        'driver_total': driver_total,
        'advance_total': advance_total,
        'total_salary': total_salary,
        'payable_amount': total_salary,
        'salary_before_minimum': total_salary + minimum_adjustment,
        'payment': payment,
        'final_amount': final_amount,
        'present_days': present_days,
        'settlements': settlements,
        'holidays': holidays,
        'holiday_count': len(holidays),
        'driver_payments': list(driver_qs),
        'trip_groups': trip_groups,
        'minimum_breakdown': _minimum_breakdown_rows(rows),
    }


@login_required(login_url='/login/')
def labour_book(request):
    today = timezone.localdate()
    period_start = _parse_date(request.GET.get('from_date'), today.replace(day=1))
    period_end = _parse_date(request.GET.get('to_date'), today)
    if period_start and period_end and period_start > period_end:
        period_start, period_end = period_end, period_start

    export = request.GET.get('export')

    labours = person_service.unique_person_labours(
        Labour.objects.filter(is_active=True).exclude(is_vendor=True).exclude(is_one_day=True).order_by('name')
    )
    statements = [
        _labour_statement_for_period(labour, period_start, period_end)
        for labour in labours
    ]

    if export == 'excel':
        return _labour_book_excel(statements, period_start, period_end)

    return _labour_book_pdf(statements, period_start, period_end)


# ----------------------------------------------------------------------------
# Labour Summary — category-wise (Tractor / Hyva / Mistri / JCB) earnings,
# advances aur over-view for a date range. Excel + PDF + web page.
# ----------------------------------------------------------------------------

def _labour_summary_data(period_start, period_end):
    """Aggregate summary data per category and per labour in the period."""
    period_start = period_start or timezone.localdate().replace(day=1)
    period_end = period_end or timezone.localdate()

    labours = person_service.unique_person_labours(
        Labour.objects.filter(is_active=True).exclude(is_vendor=True).exclude(is_one_day=True).order_by('name')
    )

    # Aggregate per labour using the same statement builder as detail/book
    per_labour = []
    cat_totals = {}
    for l in labours:
        st = _labour_statement_for_period(l, period_start, period_end)
        item = {
            'labour': l,
            'category': l.category,
            'trip_total': st['trip_total'],
            'trip_payable': st['trip_payable'],
            'bhatta_total': st['bhatta_total'],
            'minimum_adjustment': st['minimum_adjustment'],
            'extra_total': st['extra_total'],
            'driver_total': st['driver_total'],
            'advance_total': st['advance_total'],
            'total_salary': st['total_salary'],
            'final_amount': st['final_amount'],
            'minimum_breakdown': st['minimum_breakdown'],
        }
        per_labour.append(item)
        cat = cat_totals.setdefault(l.category, {
            'workers': 0,
            'trip_total': Decimal('0'),
            'trip_payable': Decimal('0'),
            'bhatta_total': Decimal('0'),
            'minimum_adjustment': Decimal('0'),
            'extra_total': Decimal('0'),
            'driver_total': Decimal('0'),
            'advance_total': Decimal('0'),
            'total_salary': Decimal('0'),
            'final_amount': Decimal('0'),
        })
        cat['workers'] += 1
        cat['trip_total'] += st['trip_total']
        cat['trip_payable'] += st['trip_payable']
        cat['bhatta_total'] += st['bhatta_total']
        cat['minimum_adjustment'] += st['minimum_adjustment']
        cat['extra_total'] += st['extra_total']
        cat['driver_total'] += st['driver_total']
        cat['advance_total'] += st['advance_total']
        cat['total_salary'] += st['total_salary']
        cat['final_amount'] += st['final_amount']

    # Order categories: Tractor, Hyva Driver, JCB Operator, Mistri, then others
    order = ['TRACTOR', 'HYVA_DRIVER', 'JCB_OPERATOR', 'MISTRI']
    cat_rows = []
    for code in order:
        if code in cat_totals:
            cat_rows.append({'code': code, 'label': dict(Labour.CATEGORY_CHOICES).get(code, code), **cat_totals[code]})
    for code in sorted(k for k in cat_totals if k not in order):
        cat_rows.append({'code': code, 'label': code, **cat_totals[code]})

    grand = {
        'workers': sum(c['workers'] for c in cat_rows),
        'trip_total': sum(c['trip_total'] for c in cat_rows),
        'trip_payable': sum(c['trip_payable'] for c in cat_rows),
        'bhatta_total': sum(c['bhatta_total'] for c in cat_rows),
        'minimum_adjustment': sum(c['minimum_adjustment'] for c in cat_rows),
        'extra_total': sum(c['extra_total'] for c in cat_rows),
        'driver_total': sum(c['driver_total'] for c in cat_rows),
        'advance_total': sum(c['advance_total'] for c in cat_rows),
        'total_salary': sum(c['total_salary'] for c in cat_rows),
        'final_amount': sum(c['final_amount'] for c in cat_rows),
    }

    return {
        'period_start': period_start,
        'period_end': period_end,
        'per_labour': per_labour,
        'cat_rows': cat_rows,
        'grand': grand,
        'period_label': _period_label(period_start, period_end),
    }


@login_required(login_url='/login/')
def labour_summary(request):
    today = timezone.localdate()
    period_start, period_end = _resolve_period(request, today)

    data = _labour_summary_data(period_start, period_end)

    export = request.GET.get('export')
    if export == 'excel':
        return _labour_summary_excel(data)
    if export == 'pdf':
        return _labour_summary_pdf(data)

    category_label = request.GET.get('category', '')

    return render(request, 'labour/labour_summary.html', {
        'data': data,
        'from_date': period_start,
        'to_date': period_end,
        'page_title': 'Labour Summary',
        'months': ['January', 'February', 'March', 'April', 'May', 'June', 'July',
                   'August', 'September', 'October', 'November', 'December'],
    })


def _labour_summary_excel(data):
    from openpyxl.styles import PatternFill as _PF, Font as _F, Alignment as _A

    workbook = Workbook()
    ws = workbook.active
    ws.title = 'Summary'

    header_fill = _PF(start_color='16665A', end_color='16665A', fill_type='solid')
    header_font = _F(color='FFFFFF', bold=True)
    total_fill = _PF(start_color='EEF7F5', end_color='EEF7F5', fill_type='solid')

    period_label = data['period_label']

    # Title
    ws.cell(row=1, column=1, value='Labour Summary').font = _F(bold=True, size=14)
    ws.cell(row=2, column=1, value=period_label).font = _F(size=10, color='64748B')
    ws.cell(row=3, column=1, value='Generated via Business Insights System').font = _F(size=9, color='94A3B8')

    # ---- Category summary table ----
    headers = ['Category', 'Workers', 'Trip Rs.', 'Not Counted Rs.', 'Extra Rs.', 'Driver Rs.', 'Advance Rs.', 'Payable Rs.', 'Final Rs.']
    hr = 5
    for col, h in enumerate(headers, start=1):
        cell = ws.cell(row=hr, column=col, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = _A(horizontal='center', vertical='center')

    r = hr + 1
    for cat in data['cat_rows']:
        ws.cell(row=r, column=1, value=cat['label'])
        ws.cell(row=r, column=2, value=cat['workers'])
        for col, key in [(3, 'trip_total'), (4, 'minimum_adjustment'), (5, 'extra_total'),
                         (6, 'driver_total'), (7, 'advance_total'), (8, 'total_salary'),
                         (9, 'final_amount')]:
            cell = ws.cell(row=r, column=col, value=float(cat[key]))
            cell.number_format = '#,##0.00'
        r += 1

    # Grand total
    g = data['grand']
    ws.cell(row=r, column=1, value='TOTAL')
    ws.cell(row=r, column=2, value=g['workers'])
    for col, key in [(3, 'trip_total'), (4, 'minimum_adjustment'), (5, 'extra_total'),
                     (6, 'driver_total'), (7, 'advance_total'), (8, 'total_salary'),
                     (9, 'final_amount')]:
        cell = ws.cell(row=r, column=col, value=float(g[key]))
        cell.number_format = '#,##0.00'
    for col in range(1, 10):
        ws.cell(row=r, column=col).fill = total_fill
        ws.cell(row=r, column=col).font = _F(bold=True)
    r += 2

    # ---- Per-labour detail per category ----
    for cat in data['cat_rows']:
        cat_people = [p for p in data['per_labour'] if p['category'] == cat['code']]
        if not cat_people:
            continue
        ws.cell(row=r, column=1, value=f"{cat['label']} — Labour Detail").font = _F(bold=True, size=12)
        r += 1
        for col, h in enumerate(['Labour', 'Trip Rs.', 'Not Counted Rs.', 'Extra Rs.', 'Driver Rs.', 'Advance Rs.', 'Payable Rs.', 'Final Rs.'], start=1):
            cell = ws.cell(row=r, column=col, value=h)
            cell.fill = header_fill
            cell.font = header_font
        r += 1
        for p in cat_people:
            ws.cell(row=r, column=1, value=p['labour'].name)
            for col, key in [(2, 'trip_total'), (3, 'minimum_adjustment'),
                             (4, 'extra_total'), (5, 'driver_total'),
                             (6, 'advance_total'), (7, 'total_salary'),
                             (8, 'final_amount')]:
                cell = ws.cell(row=r, column=col, value=float(p[key]))
                cell.number_format = '#,##0.00'
            r += 1
        for p in cat_people:
            if not p['minimum_breakdown']:
                continue
            r = _write_minimum_breakdown_excel(
                ws, r + 1, p['minimum_breakdown'], header_fill,
                header_font, total_fill, _F(bold=True), _F, _A,
                title=f"Not Counted - Day-wise Breakdown - {p['labour'].name}",
            )
        r += 1

    for col, width in [(1, 26), (2, 10), (3, 12), (4, 14), (5, 12), (6, 12), (7, 12), (8, 15), (9, 12)]:
        ws.column_dimensions[chr(64 + col)].width = width

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="labour_summary.xlsx"'
    workbook.save(response)
    return response


def _labour_summary_pdf(data):
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors
    from reportlab.lib.units import mm

    from core.pdf_utils import (
        get_registered_font,
        build_pdf_header_elements,
        get_indian_current_time_str,
        build_summary_cards,
        apply_data_table_style,
        finish_document,
        build_thankyou_note,
        get_pdf_styles,
        BRAND_DARK,
    )
    font_name = get_registered_font()

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4,
        rightMargin=10 * mm, leftMargin=10 * mm,
        topMargin=12 * mm, bottomMargin=12 * mm,
    )
    styles = get_pdf_styles(font_name)

    def _wrapped_style(name, **kw):
        return ParagraphStyle(name, parent=getSampleStyleSheet()['Normal'],
                              fontName=font_name, **kw)

    elements = build_pdf_header_elements(
        font_name=font_name,
        report_title="Labour Summary",
        report_subtitle=(
            f"{data['period_label']} · "
            f"Generated on {get_indian_current_time_str()}"
        ),
    )

    # ---- KPI cards ----
    cards = [
        {'label': 'Workers', 'value': data['grand']['workers']},
        {'label': 'Payable Amount', 'value': f"{format_inr(data['grand']['total_salary'], 0)}"},
        {'label': 'Advance', 'value': f"{format_inr(data['grand']['advance_total'], 0)}"},
        {'label': 'Final', 'value': f"{format_inr(data['grand']['final_amount'], 0)}"},
    ]
    elements.append(build_summary_cards(cards, font_name=font_name))
    elements.append(Spacer(1, 6 * mm))

    # ---- Category table ----
    cell_lbl = _wrapped_style('CellLbl', fontSize=8, leading=10, textColor=colors.HexColor('#0f172a'))
    cell_r = _wrapped_style('CellR', fontSize=8, leading=10, textColor=colors.HexColor('#0f172a'), alignment=2)
    head_cell = _wrapped_style('HeadCell', fontSize=8, leading=10, textColor=colors.white)

    cat_headers = ['Category', 'Workers', 'Trip Rs.', 'Not Counted Rs.', 'Extra Rs.', 'Driver Rs.', 'Advance Rs.', 'Payable Rs.', 'Final Rs.']
    tdata = [[Paragraph(h, head_cell) for h in cat_headers]]
    for cat in data['cat_rows']:
        tdata.append([
            Paragraph(f"<b>{cat['label']}</b>", cell_lbl),
            Paragraph(str(cat['workers']), cell_r),
            Paragraph(f"{cat['trip_total']:,.0f}", cell_r),
            Paragraph(f"{cat['minimum_adjustment']:,.0f}", cell_r),
            Paragraph(f"{cat['extra_total']:,.0f}", cell_r),
            Paragraph(f"{cat['driver_total']:,.0f}", cell_r),
            Paragraph(f"{cat['advance_total']:,.0f}", cell_r),
            Paragraph(f"{cat['total_salary']:,.0f}", cell_r),
            Paragraph(f"{cat['final_amount']:,.0f}", cell_r),
        ])
    g = data['grand']
    tdata.append([
        Paragraph('<b>TOTAL</b>', cell_lbl),
        Paragraph(str(g['workers']), cell_r),
        Paragraph(f"<b>{g['trip_total']:,.0f}</b>", cell_r),
        Paragraph(f"<b>{g['minimum_adjustment']:,.0f}</b>", cell_r),
        Paragraph(f"<b>{g['extra_total']:,.0f}</b>", cell_r),
        Paragraph(f"<b>{g['driver_total']:,.0f}</b>", cell_r),
        Paragraph(f"<b>{g['advance_total']:,.0f}</b>", cell_r),
        Paragraph(f"<b>{g['total_salary']:,.0f}</b>", cell_r),
        Paragraph(f"<b>{g['final_amount']:,.0f}</b>", cell_r),
    ])
    cat_table = Table(tdata, colWidths=[28 * mm, 15 * mm, 20 * mm, 20 * mm, 20 * mm, 20 * mm, 20 * mm, 22 * mm, 21 * mm])
    apply_data_table_style(cat_table, total_row=True)
    elements.append(cat_table)
    elements.append(Spacer(1, 8 * mm))

    # ---- Per-labour detail per category ----
    for cat in data['cat_rows']:
        cat_people = [p for p in data['per_labour'] if p['category'] == cat['code']]
        if not cat_people:
            continue
        sec_title = _wrapped_style('SecTitle', fontSize=10.5, leading=14, textColor=BRAND_DARK)
        elements.append(Paragraph(f"{cat['label']} — Labour Detail", sec_title))
        elements.append(Spacer(1, 2 * mm))
        p_headers = ['Labour', 'Trip Rs.', 'Not Counted Rs.', 'Extra Rs.', 'Driver Rs.', 'Advance Rs.', 'Payable Rs.', 'Final Rs.']
        pdata = [[Paragraph(h, head_cell) for h in p_headers]]
        for p in cat_people:
            pdata.append([
                Paragraph(p['labour'].name, cell_lbl),
                Paragraph(f"{p['trip_total']:,.0f}", cell_r),
                Paragraph(f"{p['minimum_adjustment']:,.0f}", cell_r),
                Paragraph(f"{p['extra_total']:,.0f}", cell_r),
                Paragraph(f"{p['driver_total']:,.0f}", cell_r),
                Paragraph(f"{p['advance_total']:,.0f}", cell_r),
                Paragraph(f"{p['total_salary']:,.0f}", cell_r),
                Paragraph(f"{p['final_amount']:,.0f}", cell_r),
            ])
        p_table = Table(pdata, colWidths=[30 * mm, 20 * mm, 20 * mm, 20 * mm, 20 * mm, 20 * mm, 22 * mm, 20 * mm])
        apply_data_table_style(p_table)
        elements.append(KeepTogether([p_table]))
        for p in cat_people:
            if not p['minimum_breakdown']:
                continue
            elements.append(Spacer(1, 3 * mm))
            elements.append(Paragraph(
                f"Not Counted - Day-wise Breakdown - {p['labour'].name}",
                _wrapped_style(
                    'MinBreakHead', fontSize=8.5, leading=11,
                    textColor=colors.HexColor('#92400e'),
                ),
            ))
            elements.append(Spacer(1, 1.5 * mm))
            elements.append(KeepTogether([_minimum_breakdown_pdf_table(
                p['minimum_breakdown'], styles, font_name,
            )]))
        elements.append(Spacer(1, 5 * mm))

    elements += build_thankyou_note(font_name=font_name)

    finish_document(document, elements, font_name=font_name)
    response = HttpResponse(content_type='application/pdf')
    name = re.sub(r'[^A-Za-z0-9]+', '_', data['period_label']).strip('_')
    response['Content-Disposition'] = f'attachment; filename="labour_summary_{name}.pdf"'
    response.write(buffer.getvalue())
    return response


# ----------------------------------------------------------------------------
# Daily Activity — ek date range (ya month) ki saari daily transactions ek
# jagah: trips (per load type), extras, advances, driver payments aur
# settlements. Page pe summary + Excel/CSV export.
# ----------------------------------------------------------------------------

def _daily_activity_data(period_start, period_end):
    """Aggregate all daily transactions in [period_start, period_end]."""
    if period_start is None and period_end is None:
        trips = list(LabourTripGroup.objects.prefetch_related('labourers').all())
        extras = list(LabourExtraPayment.objects.all())
        rozis = list(LabourRozi.objects.all())
        advances = list(LabourAdvance.objects.all())
        driver_pmts = list(LabourDriverPayment.objects.all())
        settlements = list(LabourSettlement.objects.all())
    else:
        trips = list(LabourTripGroup.objects.prefetch_related('labourers').filter(date__range=(period_start, period_end)))
        extras = list(LabourExtraPayment.objects.filter(date__range=(period_start, period_end)))
        rozis = list(LabourRozi.objects.filter(date__range=(period_start, period_end)))
        advances = list(LabourAdvance.objects.filter(date__range=(period_start, period_end)))
        driver_pmts = list(
            LabourDriverPayment.objects.filter(
                period_start__lte=period_end, period_end__gte=period_start
            )
        )
        settlements = list(
            LabourSettlement.objects.filter(settlement_date__range=(period_start, period_end))
        )
    
    # Merge rozis into extras for UI/Export since they act exactly like extra payments (Bhatta/Rozi)
    for rz in rozis:
        # Duck-typing to match LabourExtraPayment expectations in UI
        if not hasattr(rz, 'note'):
            rz.note = rz.get_day_type_display()
        elif rz.note:
            rz.note = f"{rz.get_day_type_display()} - {rz.note}"
        else:
            rz.note = rz.get_day_type_display()
        extras.append(rz)

    # Trips grouped by load type (with totals)
    trip_by_type = defaultdict(lambda: {'count': 0, 'amount': Decimal('0')})
    trip_total = Decimal('0')
    for g in trips:
        key = g.load_label or 'Tractor Trip'
        trip_by_type[key]['count'] += g.trip_count
        trip_by_type[key]['amount'] += g.total_amount
        trip_total += g.total_amount

    extra_total = sum((e.amount for e in extras), Decimal('0'))
    advance_total = sum((a.amount for a in advances), Decimal('0'))
    driver_total = sum((d.amount for d in driver_pmts), Decimal('0'))
    settle_cash = sum((s.cash_paid for s in settlements), Decimal('0'))
    settle_deduct = sum((s.old_balance_deducted for s in settlements), Decimal('0'))

    # Per-day rollup across all types (except driver payments which span periods)
    day_rollup = defaultdict(lambda: {'trips': Decimal('0'), 'extra': Decimal('0'),
                                      'advance': Decimal('0')})
    for g in trips:
        day_rollup[g.date]['trips'] += g.total_amount
    for e in extras:
        day_rollup[e.date]['extra'] += e.amount
    for a in advances:
        day_rollup[a.date]['advance'] += a.amount

    days = sorted(day_rollup.keys())
    grand_trips = sum((d['trips'] for d in day_rollup.values()), Decimal('0'))
    grand_extra = sum((d['extra'] for d in day_rollup.values()), Decimal('0'))
    grand_advance = sum((d['advance'] for d in day_rollup.values()), Decimal('0'))

    # Per-day grouped detail entries (for drill-down, avoids dumping everything)
    trips_by_day = defaultdict(lambda: defaultdict(lambda: {'count': 0, 'amount': Decimal('0')}))
    for g in trips:
        lbl = g.load_label or g.fill_type or 'Tractor Trip'
        trips_by_day[g.date][lbl]['count'] += g.trip_count
        trips_by_day[g.date][lbl]['amount'] += g.total_amount

    extras_by_day = defaultdict(list)
    for e in extras:
        extras_by_day[e.date].append(e)
    advances_by_day = defaultdict(list)
    for a in advances:
        advances_by_day[a.date].append(a)
    settles_by_day = defaultdict(list)
    for s in settlements:
        settles_by_day[s.settlement_date].append(s)

    day_list = [
        {
            'date': d,
            'trips': day_rollup[d]['trips'],
            'extra': day_rollup[d]['extra'],
            'advance': day_rollup[d]['advance'],
            'day_trips': [
                {'label': k, 'count': v['count'], 'amount': v['amount']}
                for k, v in trips_by_day.get(d, {}).items()
            ],
            'day_extras': extras_by_day.get(d, []),
            'day_advances': advances_by_day.get(d, []),
            'day_settlements': settles_by_day.get(d, []),
        }
        for d in days
    ]

    result = {
        'period_start': period_start,
        'period_end': period_end,
        'trips': trips,
        'extras': extras,
        'advances': advances,
        'driver_pmts': driver_pmts,
        'settlements': settlements,
        'trip_by_type': dict(trip_by_type),
        'trip_count_total': sum(t['count'] for t in trip_by_type.values()),
        'trip_total': trip_total,
        'extra_total': extra_total,
        'advance_total': advance_total,
        'driver_total': driver_total,
        'settle_cash': settle_cash,
        'settle_deduct': settle_deduct,
        'days': days,
        'day_list': day_list,
        'day_rollup': dict(day_rollup),
        'grand_trips': grand_trips,
        'grand_extra': grand_extra,
        'grand_advance': grand_advance,
        'period_label': (
            _period_label(period_start, period_end)
        ),
    }
    _attach_daily_detail_sections(result, trips, period_start, period_end)
    return result


# Daily Activity ke Rozi tables me regular/permanent naam pehle, phir
# priority, phir kam priority — baaki naam uske baad A-Z.
ROZI_REGULAR_NAMES = [
    'Ankush Bhau', 'Kishan Bhau', 'Shubham Bhau', 'Hari Bhau', 'Mamaji', 'Ravi',
]
ROZI_PRIORITY_NAMES = [
    'Omkar', 'Nagen', 'Yogesh', 'Manoj ( CH )', 'Sandeep',
    'Rameshwar', 'Bimlesh',
]
ROZI_LESS_PRIORITY_NAMES = [
    'Durgesh', 'Lelaram', 'Shekar', 'Tameshwar', 'Tukaram', 'Manish', 'Tilak',
]
ROZI_PRIORITY_LIST = (
    ROZI_REGULAR_NAMES + ROZI_PRIORITY_NAMES + ROZI_LESS_PRIORITY_NAMES
)
ROZI_REGULAR_COUNT = len(ROZI_REGULAR_NAMES)
ROZI_PRIORITY_END = len(ROZI_REGULAR_NAMES) + len(ROZI_PRIORITY_NAMES)


def _rozi_name_norm(name):
    return re.sub(r'[^a-z0-9]+', '', (name or '').lower())


ROZI_PRIORITY_RANK = {
    _rozi_name_norm(n): i for i, n in enumerate(ROZI_PRIORITY_LIST)
}
ROZI_PRIORITY_RANK.setdefault(
    _rozi_name_norm('Lelagram'), ROZI_PRIORITY_RANK[_rozi_name_norm('Lelaram')]
)


def _rozi_priority_group(name):
    rank = ROZI_PRIORITY_RANK.get(_rozi_name_norm(name))
    if rank is None:
        return 4
    if rank < ROZI_REGULAR_COUNT:
        return 1
    if rank < ROZI_PRIORITY_END:
        return 2
    return 3


def _attach_daily_detail_sections(data, labour_groups, period_start, period_end):
    """Per-day Loading / Trips / Tractor / Rozi-table sections jod do.

    - Loading: LabourTripGroup entries (operator + load label + count).
    - Trips: Trips-module records, same date (cancelled excluded),
      material + destination se grouped, driver counts combined.
    - Tractor: HAND/JCB aggregate fill lines (count only). Destination/
      customer sirf verified per-Trip record lines par — aggregate line par
      never, kyunki uska kisi ek order se koi link nahi hota.
    - Rozi tables: Mistri / Tractor Labour / Hyva+JCB groups me
      Sr No | Name | Rozi | Advance.
    Totals/math bilkul nahi badalte — sirf presentation ke liye naye keys.
    """
    from trips.models import Trip

    # Apni internal jagah (order nahi): wahan "Stock", driver nahi.
    INTERNAL_PLACES = {'stock', 'kosara'}
    # Vehicle shabd (Hyva/Halfton/...) material ka naam nahi badalte:
    # "Halfton White" aur "White Sand" ek hi maal hai. Canonical key se
    # group/merge karo taaki same maal do blocks me na bate.
    VEHICLE_WORDS = {'hyva', 'halfton', 'halftone', 'halftonwhite',
                     'tractor', 'jcb', 'half', 'ton', 'halfton'}

    def _canon_material(name):
        tokens = re.findall(r'[a-z]+', (name or '').lower())
        kept = [t for t in tokens if t not in VEHICLE_WORDS]
        return ''.join(kept) or ''.join(tokens)

    if period_start is None and period_end is None:
        trip_qs = Trip.objects.all()
    else:
        trip_qs = Trip.objects.filter(trip_date__range=(period_start, period_end))
    trip_qs = (
        trip_qs.exclude(trip_status='CANCELLED')
        # Stock transfer (internal) trips ka Daily Activity me koi matlab
        # nahi — customer trips hi dikhao.
        .exclude(transaction_type='INTERNAL_STOCK')
        # Vendor supply (inward maal) nahi — sirf vendor se lene ke baad
        # ki outward entries rakho.
        .exclude(transaction_type='VENDOR_SUPPLY')
        .select_related('material', 'vehicle__vehicle_type', 'customer')
        .prefetch_related('drivers')
        .order_by('trip_date', 'id')
    )
    day_trips_map = defaultdict(list)
    for t in trip_qs:
        day_trips_map[t.trip_date].append(t)
    day_list = data['day_list']
    data['has_trip_records'] = bool(day_trips_map)
    holidays_qs = (
        LabourHoliday.objects
        .filter(labour__category__in=('HYVA_DRIVER', 'JCB_OPERATOR'))
        .select_related('labour')
        .order_by('date', 'labour__name', 'id')
    )
    if period_start is not None and period_end is not None:
        holidays_qs = holidays_qs.filter(date__range=(period_start, period_end))
    holidays_by_day = defaultdict(list)
    for holiday in holidays_qs:
        holidays_by_day[holiday.date].append(holiday)
    data['has_holidays'] = bool(holidays_by_day)
    have = {row['date'] for row in day_list}
    for d in sorted(set(day_trips_map) | set(holidays_by_day)):
        if d not in have:
            day_list.append({
                'date': d, 'trips': Decimal('0'), 'extra': Decimal('0'),
                'advance': Decimal('0'), 'day_trips': [], 'day_extras': [],
                'day_advances': [], 'day_settlements': [],
            })
    day_list.sort(key=lambda r: r['date'])

    # driver_trip_counts me driver ids hoti hain — naam ek query me lao.
    wanted_ids = set()
    for tlist in day_trips_map.values():
        for t in tlist:
            for k in (t.driver_trip_counts or {}).keys():
                try:
                    wanted_ids.add(int(k))
                except (TypeError, ValueError):
                    pass
    driver_names = {}
    if wanted_ids:
        driver_names = dict(
            Labour.objects.filter(id__in=wanted_ids).values_list('id', 'name')
        )

    # Rozi/advance ke liye labour category ek query me. Trip-group members
    # bhi lo (prefetched — extra query nahi) taaki sirf-trip wale ki
    # category bhi pata chale (section + merge rule ke liye).
    labour_ids = set()
    for row in day_list:
        for e in list(row.get('day_extras', [])) + list(row.get('day_advances', [])):
            if getattr(e, 'labour_id', None):
                labour_ids.add(e.labour_id)
    for g in labour_groups:
        for lab in g.labourers.all():
            labour_ids.add(lab.id)
    labour_cats = {}
    if labour_ids:
        labour_cats = dict(
            Labour.objects.filter(id__in=labour_ids).values_list('id', 'category')
        )

    def _vehicle_label(t):
        vt = getattr(getattr(t, 'vehicle', None), 'vehicle_type', None)
        return (getattr(vt, 'name', '') or '').strip()

    def _driver_parts(counts):
        """{driver_id: count} -> [(name, count)] (count None = naam only)."""
        parts = []
        for did, cnt in counts.items():
            name = driver_names.get(did, f'#{did}')
            parts.append((name, cnt))
        return parts

    for row in day_list:
        d = row['date']
        groups = [g for g in labour_groups if g.date == d]
        recs = day_trips_map.get(d, [])
        row['day_holidays'] = holidays_by_day.get(d, [])

        # ---- LOADING (sirf JCB operator) + HYVA (hyva drivers) ----
        # Pure tractor groups (load khaali) yahan nahi — wo tractor me.
        loadings = defaultdict(lambda: {'count': 0})
        hyva_loadings = defaultdict(lambda: {'count': 0})

        def _bucket_for(members, has_load):
            cats = {getattr(m, 'category', '') for m in members}
            if not has_load:
                return None
            if 'JCB_OPERATOR' in cats:
                return loadings
            if 'HYVA_DRIVER' in cats:
                return hyva_loadings
            return loadings

        for g in groups:
            label = g.load_label or f"Tractor ({g.fill_type})"
            members = list(g.labourers.all())
            bucket = _bucket_for(members, bool(g.load_type))
            if bucket is None:
                continue
            for lab in members:
                key = (lab.id, label)
                bucket[key]['count'] += g.trip_count
                bucket[key]['worker'] = lab.name
                bucket[key]['label'] = label
                bucket[key]['start_reading'] = None
                bucket[key]['end_reading'] = None
                bucket[key]['total_hours'] = None
                # JCB loading: find matching Trip record for readings
                if 'JCB_OPERATOR' in {getattr(m, 'category', '') for m in members}:
                    from trips.models import Trip
                    matching_trips = Trip.objects.filter(
                        trip_date=g.date,
                        vehicle__vehicle_type__name__icontains='JCB',
                    ).filter(drivers=lab)
                    for mt in matching_trips:
                        if mt.start_reading is not None:
                            bucket[key]['start_reading'] = mt.start_reading
                        if mt.end_reading is not None:
                            bucket[key]['end_reading'] = mt.end_reading
                        if mt.total_hours is not None:
                            bucket[key]['total_hours'] = mt.total_hours

        def _sorted(bucket):
            return sorted(
                ({'worker': v['worker'], 'label': v['label'], 'count': v['count'],
                  'start_reading': v.get('start_reading'),
                  'end_reading': v.get('end_reading'),
                  'total_hours': v.get('total_hours')}
                 for v in bucket.values()),
                key=lambda x: (x['worker'], x['label']),
            )

        row['loadings'] = _sorted(loadings)
        row['hyva_loadings'] = _sorted(hyva_loadings)

        # ---- TRIPS (material > driver > lines) ----
        # Har material me sirf usi ke trips; har driver ka pura hisaab
        # ek saath (pehle Driver1 ki saari lines, phir Driver2 ki) taaki
        # confusion na ho. Driver bina count ke = 1 trip mana jata hai.
        # RULE: tractor-vehicle trips yahan NAHI — unka detail sirf
        # TRACTOR TRIPS me rehta hai. Customer (completed samet) trips
        # yahin rehte hain.
        mat_groups = defaultdict(list)
        mat_names = defaultdict(set)
        for t in recs:
            if 'tractor' in _vehicle_label(t).lower():
                continue
            mat = (getattr(t.material, 'name', '') or '').strip() or '—'
            key = _canon_material(mat)
            # Same maal, alag naam ("Halfton White" vs "White Sand"):
            # canonical ek dusre me samaye to ek hi group.
            if key != '—':
                for existing in list(mat_groups):
                    if existing == '—':
                        continue
                    if key in existing or existing in key:
                        key = existing
                        break
            mat_groups[key].append(t)
            mat_names[key].add(mat)
        trip_materials = []
        for key in sorted(mat_groups):
            names = mat_names[key]

            def _name_rank(n):
                toks = re.findall(r'[a-z]+', n.lower())
                dirty = sum(1 for t in toks if t in VEHICLE_WORDS)
                return (dirty, -len(n), n)

            mat = sorted(names, key=_name_rank)[0]
            per_driver = defaultdict(list)
            unassigned = []
            for t in mat_groups[key]:
                counts = t.driver_trip_counts or {}
                if counts:
                    for k, v in counts.items():
                        try:
                            did, cnt = int(k), int(v or 0)
                        except (TypeError, ValueError):
                            continue
                        if cnt > 0:
                            per_driver[did].append((t, cnt))
                else:
                    drs = list(t.drivers.all())
                    if drs:
                        for dr in drs:
                            per_driver[dr.id].append((t, None))
                    else:
                        unassigned.append(t)
            drivers = []
            for did, items in per_driver.items():
                lines = []
                for t, cnt in items:
                    lines.append({
                        'count': cnt or 1,
                        'vehicle': _vehicle_label(t),
                        'destination': (t.destination or '').strip(),
                        'customer': (getattr(t.customer, 'name', '') or '').strip(),
                        'start_reading': t.start_reading,
                        'end_reading': t.end_reading,
                        'total_hours': t.total_hours,
                    })
                lines.sort(key=lambda l: (l['destination'], l['customer']))
                total = sum(l['count'] for l in lines)
                drivers.append({
                    'name': driver_names.get(did, f'#{did}'),
                    'total': total, 'lines': lines,
                })
            drivers.sort(key=lambda x: (-x['total'], x['name']))
            un_lines = [{
                'count': 1,
                'vehicle': _vehicle_label(t),
                'destination': (t.destination or '').strip(),
                'customer': (getattr(t.customer, 'name', '') or '').strip(),
                'start_reading': t.start_reading,
                'end_reading': t.end_reading,
                'total_hours': t.total_hours,
            } for t in unassigned]
            # Header me records nahi, actual trips (lines ka total) —
            # warna "(1 trip)" ke neeche 3-trips wali lines dikhti hain.
            tm_total = sum(d['total'] for d in drivers) + sum(
                l['count'] for l in un_lines
            )
            trip_materials.append({
                'material': mat, 'total': tm_total,
                'drivers': drivers, 'unassigned': un_lines,
            })
        row['trip_materials'] = trip_materials
        # Hyva group line tabhi dikhao jab wahi kaam Trip records me na ho —
        # warna same kaam do jagah dikhega (Oct 9: Gaju ki 2 White Sand
        # Hyva records me bhi, Hyva line me bhi). Match: same worker +
        # material naam label me ho. Material '—' (unknown) par match nahi.
        drivers_by_mat = {}
        for tm in trip_materials:
            if tm['material'] == '—':
                continue
            drivers_by_mat.setdefault(
                _canon_material(tm['material']), set()).update(
                d['name'].strip().lower() for d in tm['drivers']
            )
        kept = []
        for ld in row['hyva_loadings']:
            w = ld['worker'].strip().lower()
            lab = _canon_material(ld['label'])
            dup = any(
                mat and (mat in lab or lab in mat) and w in names
                for mat, names in drivers_by_mat.items()
            )
            if not dup:
                kept.append(ld)
        row['hyva_loadings'] = kept
        # Hyva lines bhi material-wise group (Trips jaisa): har material me
        # sirf usi ke trips, har driver ka pura hissa ek saath.
        by_label = defaultdict(list)
        for ld in kept:
            by_label[ld['label']].append(ld)
        hyva_materials = []
        for label in sorted(by_label):
            drivers = sorted(
                ({'name': ld['worker'], 'total': ld['count']}
                 for ld in by_label[label]),
                key=lambda x: (-x['total'], x['name']),
            )
            hyva_materials.append({
                'label': label,
                'total': sum(d['total'] for d in drivers),
                'drivers': drivers,
            })
        row['hyva_materials'] = hyva_materials

        # ---- TRACTOR (HAND/JCB aggregate fill lines + per-Trip records) ----
        # Aggregate fill line ka kisi specific order se verified link nahi
        # hota. Isliye uspar destination/customer kabhi mat lagao — warna
        # (22-Oct) JCB stock line par din ke customer order ka destination
        # chadh jata tha. Destination/customer sirf neeche wale verified
        # per-Trip records me dikhte hain.
        # JCB trips bhi tractor_records me dikhao (reading calculation ke liye)
        trac = [t for t in recs
                if 'tractor' in _vehicle_label(t).lower()]
        pool = trac
        # Tractor-vehicle records khud bhi Tractor section me lines-by-lines
        # dikhenge (Trips-materials jaisa format), taaki koi tractor trip
        # chhute nahi.
        trac_lines = []
        tbuckets = {}
        for t in trac:
            mat = (getattr(t.material, 'name', '') or '').strip() or '—'
            dest = (t.destination or '').strip()
            cust = (getattr(t.customer, 'name', '') or '').strip()
            key = (mat, dest, cust)
            is_jcb = 'jcb' in _vehicle_label(t).lower()
            b = tbuckets.setdefault(key, {
                'material': mat, 'destination': dest, 'customer': cust,
                'vehicle': _vehicle_label(t), 'trips': 0,
                'driver_counts': Counter(), 'plain_drivers': [],
                'start_reading': t.start_reading if is_jcb else None,
                'end_reading': t.end_reading if is_jcb else None,
                'total_hours': t.total_hours if is_jcb else None,
            })
            # Record ginne ki jagah actual trips gino (15-Oct bug: 1 row
            # me 2 trips par record line "1" dikhti thi) — driver counts
            # ka total, warna drivers, warna 1.
            counts = t.driver_trip_counts or {}
            rec_total = 0
            for v in counts.values():
                try:
                    rec_total += int(v or 0)
                except (TypeError, ValueError):
                    pass
            if not rec_total:
                rec_total = len(list(t.drivers.all())) or 1
            b['trips'] += rec_total
            if counts:
                for k, v in counts.items():
                    try:
                        b['driver_counts'][int(k)] += int(v or 0)
                    except (TypeError, ValueError):
                        pass
            else:
                for dr in t.drivers.all():
                    if dr.name not in b['plain_drivers']:
                        b['plain_drivers'].append(dr.name)
        for (mat, dest, cust), b in sorted(tbuckets.items()):
            # Customer link hi verified order/delivery hai. Bina customer wala
            # Trip stock hai — uska asli destination nahi dikhana (warna
            # stock trip par customer ka destination leak jaisa lagta hai).
            # "Stock"/bina-customer Kosara internal label ke roop me dikhte hain.
            dl = dest.strip().lower()
            is_stock_line = (
                not cust or dl == 'stock' or (dl == 'kosara' and not cust)
            )
            # Include JCB reading fields for display
            is_jcb = 'jcb' in b['vehicle'].lower()
            # JCB reading fields: use the last matching trip's readings
            # (bucket may aggregate multiple records; readings from first JCB trip)
            jcb_start = None
            jcb_end = None
            jcb_hours = None
            if is_jcb:
                for _t in trac:
                    if _t in tbuckets and tbuckets[_t if False else key] is b:
                        pass
                # Find JCB trip in this bucket
                for _t in trac:
                    _mat = (getattr(_t.material, 'name', '') or '').strip() or '—'
                    _dest = (_t.destination or '').strip()
                    _cust = (getattr(_t.customer, 'name', '') or '').strip()
                    if (_mat, _dest, _cust) == (mat, dest, cust):
                        if _t.start_reading is not None:
                            jcb_start = _t.start_reading
                        if _t.end_reading is not None:
                            jcb_end = _t.end_reading
                        if _t.total_hours is not None:
                            jcb_hours = _t.total_hours
                        break
            trac_lines.append({
                'material': mat,
                'destination': 'Stock' if is_stock_line else dest,
                'customer': cust,
                'vehicle': b['vehicle'], 'trips': b['trips'],
                'drivers': [] if is_stock_line else _driver_parts(b['driver_counts']),
                'plain_drivers': [] if is_stock_line else b['plain_drivers'],
                'start_reading': jcb_start,
                'end_reading': jcb_end,
                'total_hours': jcb_hours,
            })
        # Kosara/Stock: customer ke saath real place, bina customer internal.
        # Internal par "Stock" likho, driver naam mat dikhao.
        loc_counter = Counter(
            t.destination.strip() for t in pool if (t.destination or '').strip()
        )
        raw_location = loc_counter.most_common(1)[0][0] if loc_counter else ''
        raw_low = raw_location.strip().lower()
        rel_all = [t for t in pool if (t.destination or '').strip() == raw_location]
        has_customer = any(
            (getattr(t.customer, 'name', '') or '').strip() for t in rel_all
        )

        def _pool_trip_total(trips):
            # Tractor records ke driver-trip counts ka total.
            total = 0
            for t in trips:
                counts = t.driver_trip_counts or {}
                if counts:
                    for v in counts.values():
                        try:
                            total += int(v or 0)
                        except (TypeError, ValueError):
                            pass
                else:
                    total += len(list(t.drivers.all())) or 1
            return total

        pool_total = _pool_trip_total(pool)
        # Stock hamesha internal; Kosara sirf bina-customer internal.
        # Customer ke saath Kosara real place hai (6-Oct bug:
        # Chauhan→Kosara par "Stock" dikh raha tha).
        if raw_low == 'stock' or (raw_low == 'kosara' and not has_customer):
            location, tdrivers, is_stock = 'Stock', [], True
        else:
            location = raw_location
            is_stock = False
        rel = [t for t in pool if (t.destination or '').strip() == location] if location and not is_stock else []
        dcounts = Counter()
        for t in rel:
            for k, v in (t.driver_trip_counts or {}).items():
                try:
                    dcounts[int(k)] += int(v or 0)
                except (TypeError, ValueError):
                    pass
        tdrivers = _driver_parts(dcounts)
        if not tdrivers:
            seen = []
            for t in rel:
                for dr in t.drivers.all():
                    if dr.name not in seen:
                        seen.append(dr.name)
            tdrivers = [(n, None) for n in seen]
        fill_counts = Counter()
        for g in groups:
            # Sirf pure tractor trips: load_type wale groups LOADING hain,
            # wo upar loadings me dikhte hain — yahan dobara ginna
            # double-counting hogi.
            if g.fill_type in ('HAND', 'JCB') and not g.load_type:
                fill_counts[g.fill_type] += g.trip_count
        # Customer-order trips fill kaam ka hissa hain (12-Oct bug: fill
        # 39 JCB + 5 HAND me se 2 customer trips neeche records me bhi
        # dikhe — screen par 39+5+1+1 = 46 lagta tha, actual 44).
        # Unhe fill me se net karo — HAND pehle, bacha JCB me se — taaki
        # fill + records ka total actual trips se mile.
        cust_total = _pool_trip_total([
            t for t in pool
            if (getattr(t.customer, 'name', '') or '').strip()
        ])
        net_counts = {}
        _remaining = cust_total
        for f in ('HAND', 'JCB'):
            _take = min(fill_counts[f], _remaining)
            net_counts[f] = fill_counts[f] - _take
            _remaining -= _take
        row['tractor_lines'] = []
        for f in ('JCB', 'HAND'):
            if not fill_counts[f]:
                continue
            # Count cross-check (Oct 8 bug): records ka trip total fill line
            # ke count se exact mile tabhi location/drivers — warna blank.
            # Galat attribution se khaali behtar hai.
            if not is_stock and pool_total != fill_counts[f]:
                # Subset case: customer trips net karke dikhao (place blank —
                # bacha kaam stock/internal hai, uski jagah pata nahi).
                # Zero net wali line chhupao.
                if net_counts[f] <= 0:
                    continue
                row['tractor_lines'].append(
                    {'fill': f, 'count': net_counts[f],
                     'location': '', 'drivers': [], 'is_stock': False}
                )
            else:
                row['tractor_lines'].append(
                    {'fill': f, 'count': fill_counts[f],
                     # Aggregate fill line ka kisi ek Trip se verified link
                     # nahi hota — destination/customer kabhi mat lagao.
                     # Verified destination/customer sirf tractor_records
                     # (actual Trip) me dikhta hai. "Stock" label internal
                     # jagah ke liye allowed hai.
                     'location': location if is_stock else '',
                     'drivers': [] if is_stock else tdrivers,
                     'is_stock': is_stock}
                )
        row['tractor_records'] = trac_lines

        # ---- ROZI TABLES (category groups) ----
        # Rozi column = rozi/extra records + us din ki trip-group kamai ka
        # hissa (Hyva/Tractor ki kamai trips se aati hai). Trip wala labour
        # (jaise Gaju) rozi record na hone par bhi dikhna chahiye.
        trip_earn = defaultdict(lambda: Decimal('0'))
        worked_ids = set()
        for g in groups:
            members = list(g.labourers.all())
            for lab in members:
                trip_earn[lab.id] += g.amount_for(lab)
                worked_ids.add(lab.id)
        per_labour = {}
        for e in row.get('day_extras', []):
            lid = getattr(e, 'labour_id', None)
            if lid:
                per_labour.setdefault(
                    lid,
                    {'rozi': Decimal('0'), 'advance': Decimal('0'),
                     'rozi_pay': Decimal('0')},
                )
                per_labour[lid]['rozi'] += e.amount or Decimal('0')
                if isinstance(e, LabourRozi):
                    per_labour[lid]['rozi_pay'] += e.amount or Decimal('0')
        for a in row.get('day_advances', []):
            lid = getattr(a, 'labour_id', None)
            if lid:
                per_labour.setdefault(
                    lid,
                    {'rozi': Decimal('0'), 'advance': Decimal('0'),
                     'rozi_pay': Decimal('0')},
                )
                per_labour[lid]['advance'] += a.amount or Decimal('0')
        for lid, share in trip_earn.items():
            per_labour.setdefault(
                lid,
                {'rozi': Decimal('0'), 'advance': Decimal('0'),
                 'rozi_pay': Decimal('0')},
            )
            per_labour[lid]['rozi'] += share
        names = {}
        if per_labour:
            names = dict(
                Labour.objects.filter(id__in=per_labour.keys()).values_list('id', 'name')
            )
        # Same-naam IDs: jiss din sirf EK role me trip kaam hua, us worker
        # ko grouped/merged dikhao. Rozi amount source category me hi rahega;
        # target row me sirf merged metadata jayega.
        _nonzero = [
            lid for lid, vals in per_labour.items()
            if vals['rozi'] or vals['advance']
        ]
        _by_name = defaultdict(list)
        for lid in _nonzero:
            _by_name[_norm_name(names.get(lid, ''))].append(lid)
        _fold_rozi = {}
        for _key, _ids in _by_name.items():
            if _key and len(_ids) > 1:
                _wcats = {
                    labour_cats.get(i, '') for i in _ids if i in worked_ids
                }
                if len(_wcats) == 1:
                    _wcat = next(iter(_wcats))
                    _cands = sorted(
                        i for i in _ids if labour_cats.get(i, '') == _wcat
                    )
                    _target = _cands[0] if _cands else sorted(_ids)[0]
                    for i in _ids:
                        if (
                            i != _target
                            and labour_cats.get(i, '') != _wcat
                            and per_labour.get(i, {}).get('rozi_pay')
                        ):
                            _fold_rozi[i] = _target
        tables = {'mistri': [], 'tractor': [], 'hyva_jcb': []}
        _agg = {}
        for lid in sorted(per_labour, key=lambda i: names.get(i, '')):
            vals = per_labour[lid]
            if not vals['rozi'] and not vals['advance']:
                continue
            if lid in _fold_rozi:
                # Grouping/merged metadata target par; amounts yahin rakho.
                _t = _fold_rozi[lid]
                _r = _agg.setdefault(
                    _t,
                    {'rozi': Decimal('0'), 'advance': Decimal('0'), 'ids': []},
                )
                _r['ids'].extend([_t, lid] if _t not in _r['ids'] else [lid])
            _r = _agg.setdefault(
                lid,
                {'rozi': Decimal('0'), 'advance': Decimal('0'), 'ids': []},
            )
            _r['rozi'] += vals['rozi']
            _r['advance'] += vals['advance']
            if lid not in _r['ids']:
                _r['ids'].append(lid)
        def _rozi_row_key(lid):
            nm = names.get(lid, '')
            rank = ROZI_PRIORITY_RANK.get(_rozi_name_norm(nm))
            if rank is not None:
                return (0, rank, '')
            return (1, 0, nm.lower())

        for _t in sorted(_agg, key=_rozi_row_key):
            _r = _agg[_t]
            cat = labour_cats.get(_t, '')
            if cat == 'MISTRI':
                bucket = tables['mistri']
            elif cat == 'TRACTOR':
                bucket = tables['tractor']
            else:
                bucket = tables['hyva_jcb']
            _nm = names.get(_t, f'#{_t}')
            bucket.append({
                'sr': len(bucket) + 1,
                'name': _nm,
                'rozi': _r['rozi'],
                'advance': _r['advance'],
                'merged': len(_r['ids']) if len(_r['ids']) > 1 else 0,
                'group': _rozi_priority_group(_nm),
            })
        for bucket in tables.values():
            prev_group = None
            for _row in bucket:
                _row['gap_before'] = prev_group is not None and _row['group'] != prev_group
                prev_group = _row['group']
        row['rozi_tables'] = tables


def _period_label(start, end):
    if start and end:
        if start == end:
            return f"{start:%d-%b-%Y}"
        return f"{start:%d-%b-%Y} to {end:%d-%b-%Y}"
    return 'All Transactions'


def _daily_activity_excel(data, filename='daily_activity.xlsx'):
    from openpyxl.styles import PatternFill as _PF, Font as _F, Alignment as _A

    wb = Workbook()
    ws = wb.active
    ws.title = 'Daily Activity'

    header_fill = _PF(start_color='16665A', end_color='16665A', fill_type='solid')
    header_font = _F(color='FFFFFF', bold=True)
    bold = _F(bold=True)
    total_fill = _PF(start_color='EEF7F5', end_color='EEF7F5', fill_type='solid')

    ws.cell(row=1, column=1, value='DAILY ACTIVITY').font = _F(bold=True, size=13)
    ws.cell(row=2, column=1, value='Period').font = bold
    ws.cell(row=2, column=2, value=data['period_label'])

    # --- Summary block ---
    ws.cell(row=4, column=1, value='SUMMARY').font = _F(bold=True, color='2563EB')
    summary = [
        ('Trip Trips Count', data['trip_count_total']),
        ('Trip Amount', data['trip_total']),
        ('Extra Amount', data['extra_total']),
        ('Advance Amount', data['advance_total']),
        ('Driver Payment', data['driver_total']),
        ('Settlement Cash Paid', data['settle_cash']),
        ('Settlement Old-Balance Deducted', data['settle_deduct']),
    ]
    for i, (label, value) in enumerate(summary):
        r = 5 + i
        ws.cell(row=r, column=1, value=label).font = bold
        val = value if isinstance(value, int) else f"{format_inr(value, 2)}"
        ws.cell(row=r, column=2, value=val)

    # --- Trips by load type ---
    r = 5 + len(summary) + 1
    ws.cell(row=r, column=1, value='TRIPS BY LOAD TYPE').font = _F(bold=True, color='2563EB')
    r += 1
    hdr_r = r
    for col, h in enumerate(['Load Type', 'Trips', 'Amount'], start=1):
        c = ws.cell(row=hdr_r, column=col, value=h)
        c.fill = header_fill
        c.font = header_font
    r += 1
    for label, info in data['trip_by_type'].items():
        ws.cell(row=r, column=1, value=label)
        ws.cell(row=r, column=2, value=info['count'])
        ws.cell(row=r, column=3, value=float(info['amount']))
        r += 1
    ws.cell(row=r, column=1, value='TOTAL').font = bold
    ws.cell(row=r, column=2, value=data['trip_count_total']).font = bold
    ws.cell(row=r, column=3, value=float(data['trip_total'])).font = bold

    # --- Day-wise rollup ---
    r += 2
    ws.cell(row=r, column=1, value='DAY-WISE ROLLUP').font = _F(bold=True, color='2563EB')
    r += 1
    hdr_r = r
    for col, h in enumerate(['Date', 'Trips', 'Extra', 'Advance'], start=1):
        c = ws.cell(row=hdr_r, column=col, value=h)
        c.fill = header_fill
        c.font = header_font
    r += 1
    for d in data['days']:
        row = data['day_rollup'][d]
        ws.cell(row=r, column=1, value=d.strftime('%d-%b-%Y'))
        ws.cell(row=r, column=2, value=float(row['trips']))
        ws.cell(row=r, column=3, value=float(row['extra']))
        ws.cell(row=r, column=4, value=float(row['advance']))
        r += 1
    ws.cell(row=r, column=1, value='TOTAL').font = bold
    for col, val in [(2, data['grand_trips']), (3, data['grand_extra']), (4, data['grand_advance'])]:
        ws.cell(row=r, column=col, value=float(val)).font = bold

    # --- Day detail: Loading / Trips / Tractor / Rozi tables ---
    def _drivers_text(drivers, plain):
        parts = []
        for name, cnt in drivers:
            parts.append(f"{cnt} {name}" if cnt else name)
        parts.extend(plain)
        return ', '.join(parts)

    for row in data['day_list']:
        r += 2
        ws.cell(row=r, column=1,
                value=f"DAY {row['date'].strftime('%d-%b-%Y')}").font = _F(bold=True, color='2563EB')
        if row.get('day_holidays'):
            r += 1
            ws.cell(row=r, column=1, value='Holidays').font = bold
            for holiday in row['day_holidays']:
                r += 1
                ws.cell(row=r, column=1, value='Holiday')
                ws.cell(row=r, column=2, value=holiday.labour.name)
                ws.cell(row=r, column=3, value=holiday.labour.get_category_display())
                ws.cell(row=r, column=4, value=holiday.note)
        if row.get('loadings'):
            r += 1
            ws.cell(row=r, column=1, value='Loading').font = bold
            for ld in row['loadings']:
                r += 1
                ws.cell(row=r, column=1, value=ld['count'])
                ws.cell(row=r, column=2, value=ld['label'])
                ws.cell(row=r, column=3, value=ld['worker'])
        if row.get('trip_materials') or row.get('hyva_loadings'):
            r += 1
            ws.cell(row=r, column=1, value='Trips').font = bold
            for tm in row.get('trip_materials', []):
                r += 1
                ws.cell(row=r, column=1,
                         value=f"{tm['material']} ({tm['total']})").font = bold
                for dr in tm['drivers']:
                    r += 1
                    ws.cell(row=r, column=1, value=f"{dr['name']} ({dr['total']})").font = bold
                    for ln in dr['lines']:
                        r += 1
                        ws.cell(row=r, column=1, value=ln['count'])
                        ws.cell(row=r, column=2, value=tm['material'])
                        ws.cell(row=r, column=3, value=ln['vehicle'])
                        ws.cell(row=r, column=4, value=ln['destination'])
                        ws.cell(row=r, column=5, value=ln['customer'])
                for ln in tm.get('unassigned', []):
                    r += 1
                    ws.cell(row=r, column=1, value=ln['count'])
                    ws.cell(row=r, column=2, value=tm['material'])
                    ws.cell(row=r, column=3, value=ln['vehicle'])
                    ws.cell(row=r, column=4, value=ln['destination'])
                    ws.cell(row=r, column=5, value=ln['customer'])
            for ld in row.get('hyva_loadings', []):
                r += 1
                ws.cell(row=r, column=1, value=ld['count'])
                ws.cell(row=r, column=2, value=ld['label'])
                ws.cell(row=r, column=4, value=ld['worker'])
        if row.get('tractor_lines') or row.get('tractor_records'):
            r += 1
            ws.cell(row=r, column=1, value='Tractor Trips').font = bold
            for tr in row.get('tractor_lines', []):
                r += 1
                ws.cell(row=r, column=1, value=tr['count'])
                ws.cell(row=r, column=2, value=f"Trips {tr['fill']}")
                ws.cell(row=r, column=3, value=tr['location'])
                if tr['location']:
                    ws.cell(row=r, column=4,
                             value=_drivers_text(tr['drivers'], []))
            for tl in row.get('tractor_records', []):
                r += 1
                ws.cell(row=r, column=1, value=tl['trips'])
                ws.cell(row=r, column=2, value=tl['material'])
                ws.cell(row=r, column=3, value=tl['destination'])
                ws.cell(row=r, column=4, value=tl['customer'])
                ws.cell(row=r, column=5,
                         value=_drivers_text(tl['drivers'], tl['plain_drivers']))
        for title, trows in (('Rozi — Mistri', row['rozi_tables']['mistri']),
                             ('Rozi — Tractor Labour', row['rozi_tables']['tractor']),
                             ('Rozi — Hyva & JCB', row['rozi_tables']['hyva_jcb'])):
            if trows:
                r += 1
                ws.cell(row=r, column=1, value=title).font = bold
                for t in trows:
                    if t.get('gap_before'):
                        r += 1
                    r += 1
                    ws.cell(row=r, column=1, value=t['sr'])
                    ws.cell(row=r, column=2, value=t['name'])
                    ws.cell(row=r, column=3, value=float(t['rozi']))
                    ws.cell(row=r, column=4, value=float(t['advance']))

    # --- Transactions detail ---
    def detail(table, headers, rows):
        nonlocal r
        r += 2
        ws.cell(row=r, column=1, value=table).font = _F(bold=True, color='2563EB')
        r += 1
        hdr_r = r
        for col, h in enumerate(headers, start=1):
            c = ws.cell(row=hdr_r, column=col, value=h)
            c.fill = header_fill
            c.font = header_font
        r += 1
        for row in rows:
            for col, val in enumerate(row, start=1):
                cell = ws.cell(row=r, column=col, value=val)
                if isinstance(val, (int, float)):
                    cell.number_format = '#,##0.00'
            r += 1

    trip_rows = []
    for g in data['trips']:
        names = ', '.join(g.labourers.values_list('name', flat=True))
        trip_rows.append([
            g.date.strftime('%d-%b-%Y'), g.load_label or 'Tractor Trip',
            g.trip_count, float(g.rate_per_trip), float(g.total_amount),
            names, g.note,
        ])
    detail('TRIPS DETAIL',
           ['Date', 'Load Type', 'Trips', 'Rate', 'Amount', 'Workers', 'Note'],
           trip_rows)

    detail('EXTRAS DETAIL',
           ['Date', 'Worker', 'Amount', 'Note'],
           [[e.date.strftime('%d-%b-%Y'), e.labour.name, float(e.amount), e.note] for e in data['extras']])

    detail('ADVANCES DETAIL',
           ['Date', 'Worker', 'Amount', 'Note'],
           [[a.date.strftime('%d-%b-%Y'), a.labour.name, float(a.amount), a.note] for a in data['advances']])

    detail('DRIVER PAYMENTS DETAIL',
           ['Worker', 'Period', 'Amount', 'Note'],
           [[d.labour.name, f"{d.period_start:%d-%b}→{d.period_end:%d-%b}", float(d.amount), d.note] for d in data['driver_pmts']])

    detail('SETTLEMENTS DETAIL',
           ['Date', 'Worker', 'Period', 'Salary', 'Advance', 'Old-Deduct', 'Cash Paid'],
           [[s.settlement_date.strftime('%d-%b-%Y'), s.labour.name,
             f"{s.period_start:%d-%b}→{s.period_end:%d-%b}",
             float(s.total_salary), float(s.total_advance),
             float(s.old_balance_deducted), float(s.cash_paid)]
            for s in data['settlements']])

    # Column widths
    for col, w in {'A': 16, 'B': 24, 'C': 14, 'D': 14, 'E': 14, 'F': 26, 'G': 20}.items():
        ws.column_dimensions[col].width = w

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response


def _daily_activity_csv(data, filename='daily_activity.csv'):
    import csv as _csv
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    writer = _csv.writer(response)
    writer.writerow(['DAILY ACTIVITY', data['period_label']])
    writer.writerow([])
    writer.writerow(['SUMMARY'])
    for label, value in [
        ('Trip Trips Count', data['trip_count_total']),
        ('Trip Amount', float(data['trip_total'])),
        ('Extra Amount', float(data['extra_total'])),
        ('Advance Amount', float(data['advance_total'])),
        ('Driver Payment', float(data['driver_total'])),
        ('Settlement Cash Paid', float(data['settle_cash'])),
        ('Settlement Old-Balance Deducted', float(data['settle_deduct'])),
    ]:
        writer.writerow([label, value])
    writer.writerow([])
    writer.writerow(['TRIPS BY LOAD TYPE'])
    writer.writerow(['Load Type', 'Trips', 'Amount'])
    for label, info in data['trip_by_type'].items():
        writer.writerow([label, info['count'], float(info['amount'])])
    writer.writerow(['TOTAL', data['trip_count_total'], float(data['trip_total'])])
    writer.writerow([])
    writer.writerow(['DAY-WISE ROLLUP'])
    writer.writerow(['Date', 'Trips', 'Extra', 'Advance'])
    for d in data['days']:
        row = data['day_rollup'][d]
        writer.writerow([d.strftime('%d-%b-%Y'), float(row['trips']), float(row['extra']), float(row['advance'])])
    writer.writerow(['TOTAL', float(data['grand_trips']), float(data['grand_extra']), float(data['grand_advance'])])
    writer.writerow([])
    writer.writerow(['DAY DETAIL (Loading / Trips / Tractor / Rozi)'])
    for row in data['day_list']:
        writer.writerow([row['date'].strftime('%d-%b-%Y')])
        for holiday in row.get('day_holidays', []):
            writer.writerow(['Holiday', holiday.labour.name,
                             holiday.labour.get_category_display(),
                             holiday.note])
        for ld in row.get('loadings', []):
            writer.writerow(['Loading', ld['count'], ld['label'], ld['worker']])
        for tm in row.get('trip_materials', []):
            writer.writerow(['Material', tm['material'], tm['total']])
            for dr in tm['drivers']:
                writer.writerow(['Driver', dr['name'], dr['total']])
                for ln in dr['lines']:
                    writer.writerow(['Trip', ln['count'], tm['material'],
                                     ln['vehicle'], ln['destination'],
                                     ln['customer']])
            for ln in tm.get('unassigned', []):
                writer.writerow(['Trip', ln['count'], tm['material'],
                                 ln['vehicle'], ln['destination'],
                                 ln['customer']])
        for ld in row.get('hyva_loadings', []):
            writer.writerow(['Trip', ld['count'], ld['label'], '', '', ld['worker'], ''])
        for tr in row.get('tractor_lines', []):
            parts = [f"{c} {n}" if c else n for n, c in tr['drivers']]
            writer.writerow([f"Tractor {tr['fill']}", tr['count'], tr['location'],
                             ', '.join(parts) if tr['location'] else ''])
        for tl in row.get('tractor_records', []):
            parts = [f"{c} {n}" if c else n for n, c in tl['drivers']]
            parts.extend(tl['plain_drivers'])
            writer.writerow(['Tractor Trip', tl['trips'], tl['material'],
                             tl['destination'], tl['customer'], ', '.join(parts)])
        for title, key in (('Rozi-Mistri', 'mistri'),
                           ('Rozi-Tractor', 'tractor'),
                           ('Rozi-HyvaJCB', 'hyva_jcb')):
            for t in row['rozi_tables'][key]:
                writer.writerow([title, t['sr'], t['name'],
                                 float(t['rozi']), float(t['advance'])])
        writer.writerow([])
    writer.writerow(['TRIPS DETAIL'])
    writer.writerow(['Date', 'Load Type', 'Trips', 'Rate', 'Amount', 'Workers', 'Note'])
    for g in data['trips']:
        names = ', '.join(g.labourers.values_list('name', flat=True))
        writer.writerow([g.date.strftime('%d-%b-%Y'), g.load_label or 'Tractor Trip',
                         g.trip_count, float(g.rate_per_trip), float(g.total_amount), names, g.note])
    writer.writerow([])
    writer.writerow(['EXTRAS DETAIL'])
    writer.writerow(['Date', 'Worker', 'Amount', 'Note'])
    for e in data['extras']:
        writer.writerow([e.date.strftime('%d-%b-%Y'), e.labour.name, float(e.amount), e.note])
    writer.writerow([])
    writer.writerow(['ADVANCES DETAIL'])
    writer.writerow(['Date', 'Worker', 'Amount', 'Note'])
    for a in data['advances']:
        writer.writerow([a.date.strftime('%d-%b-%Y'), a.labour.name, float(a.amount), a.note])
    writer.writerow([])
    writer.writerow(['DRIVER PAYMENTS DETAIL'])
    writer.writerow(['Worker', 'Period', 'Amount', 'Note'])
    for d in data['driver_pmts']:
        writer.writerow([d.labour.name, f"{d.period_start:%d-%b}→{d.period_end:%d-%b}", float(d.amount), d.note])
    writer.writerow([])
    writer.writerow(['SETTLEMENTS DETAIL'])
    writer.writerow(['Date', 'Worker', 'Period', 'Salary', 'Advance', 'Old-Deduct', 'Cash Paid'])
    for s in data['settlements']:
        writer.writerow([s.settlement_date.strftime('%d-%b-%Y'), s.labour.name,
                         f"{s.period_start:%d-%b}→{s.period_end:%d-%b}",
                         float(s.total_salary), float(s.total_advance),
                         float(s.old_balance_deducted), float(s.cash_paid)])
    return response


@login_required(login_url='/login/')
def _resolve_period(request, today):
    """Resolve from_date/to_date from query params, honouring a month_preset shortcut."""
    mp = request.GET.get('month_preset')
    if mp:
        try:
            m = int(mp)
            if 1 <= m <= 12:
                import calendar
                last = calendar.monthrange(today.year, m)[1]
                return today.replace(month=m, day=1), today.replace(month=m, day=last)
        except (ValueError, TypeError):
            pass
    default_start = today.replace(day=1)
    period_start = _parse_date(request.GET.get('from_date'), default_start)
    period_end = _parse_date(request.GET.get('to_date'), today)
    if period_start and period_end and period_start > period_end:
        period_start, period_end = period_end, period_start
    return period_start, period_end


@login_required(login_url='/login/')
def daily_activity(request):
    """Daily Activity page + Excel/CSV exports (month-wise or date range)."""
    today = timezone.localdate()
    period_start, period_end = _resolve_period(request, today)

    data = _daily_activity_data(period_start, period_end)

    export = request.GET.get('export')
    if export == 'excel':
        return _daily_activity_excel(data)
    if export == 'csv':
        return _daily_activity_csv(data)

    return render(request, 'labour/daily_activity.html', {
        'data': data,
        'from_date': period_start,
        'to_date': period_end,
        'page_title': 'Daily Activity',
        'months': ['January', 'February', 'March', 'April', 'May', 'June', 'July',
                   'August', 'September', 'October', 'November', 'December'],
    })


@login_required(login_url='/login/')
def labour_statement_export(request, labour_id):
    """Ek single labour ka statement PDF/Excel — detail page se."""
    labour = get_object_or_404(Labour, pk=labour_id)
    today = timezone.localdate()
    period_start = _parse_date(request.GET.get('from_date'), today.replace(day=1))
    period_end = _parse_date(request.GET.get('to_date'), today)
    if period_start and period_end and period_start > period_end:
        period_start, period_end = period_end, period_start

    export = request.GET.get('export', 'pdf')
    st = _labour_statement_for_period(labour, period_start, period_end)

    safe_name = re.sub(r'[^A-Za-z0-9_-]+', '_', (labour.name or 'labour')).strip('_')

    from core.pdf_utils import get_indian_current_time_str
    period_label = (
        f"{period_start:%d-%b-%Y} to {period_end:%d-%b-%Y}"
        if period_start and period_end else 'All Transactions'
    )

    if export == 'excel':
        return _labour_book_excel(
            [st], period_start, period_end,
            filename=f'labour_statement_{safe_name}.xlsx',
        )

    return _labour_book_pdf(
        [st], period_start, period_end,
        filename=f'labour_statement_{safe_name}.pdf',
        report_title="Labour Account Statement",
        report_subtitle=(
            f"{labour.name} · {period_label} · "
            f"Generated on {get_indian_current_time_str()}"
        ),
        include_grand_summary=False,
    )


def _write_minimum_breakdown_excel(
    ws, start_row, breakdown, header_fill, header_font, total_fill,
    total_font, font_cls, align_cls, title='Not Counted - Day-wise Breakdown',
):
    """Write the itemized minimum-rule breakdown and return the next row."""
    rr = start_row
    ws.cell(row=rr, column=1, value=title).font = font_cls(bold=True, size=11)
    rr += 1
    headers = [
        'Date', 'Trip / Material', 'Trips', 'Amount Rs.',
        'Day Total Rs.', 'Min Rs.', 'Bhatta Rs.', 'Not Counted Rs.',
    ]
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(row=rr, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = align_cls(horizontal='center', vertical='center')
    rr += 1

    for day in breakdown:
        thresholds = ' / '.join(
            f"{format_inr(amount, 0)}" for amount in day['thresholds']
        ) or '—'
        for index, item in enumerate(day['items']):
            ws.cell(row=rr, column=1, value=day['date'].strftime('%d-%b-%Y'))
            ws.cell(row=rr, column=2, value=item['label'])
            ws.cell(row=rr, column=3, value=item['trip_count'])
            ws.cell(row=rr, column=4, value=float(item['amount'])).number_format = '#,##0.00'
            if index == 0:
                ws.cell(row=rr, column=5, value=float(day['trip_total'])).number_format = '#,##0.00'
                ws.cell(row=rr, column=6, value=thresholds)
                ws.cell(row=rr, column=7, value=float(day['bhatta_total'])).number_format = '#,##0.00'
                ws.cell(row=rr, column=8, value=float(day['not_counted'])).number_format = '#,##0.00'
            rr += 1

    total = sum((day['not_counted'] for day in breakdown), Decimal('0'))
    ws.cell(row=rr, column=1, value='TOTAL').font = total_font
    ws.cell(row=rr, column=8, value=float(total)).number_format = '#,##0.00'
    ws.cell(row=rr, column=8).font = total_font
    for col in range(1, 9):
        ws.cell(row=rr, column=col).fill = total_fill
    return rr + 2


def _labour_book_excel(statements, period_start, period_end, filename='labour_book.xlsx'):
    from openpyxl.styles import PatternFill as _PF, Font as _F, Alignment as _A

    workbook = Workbook()
    workbook.remove(workbook.active)

    header_fill = _PF(start_color='16665A', end_color='16665A', fill_type='solid')
    header_font = _F(color='FFFFFF', bold=True)
    total_font = _F(bold=True)
    total_fill = _PF(start_color='EEF7F5', end_color='EEF7F5', fill_type='solid')

    if not statements:
        ws = workbook.create_sheet(title='No Data')
        ws.cell(row=1, column=1, value='No active labour found.').font = _F(bold=True)
        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        workbook.save(response)
        return response

    period_label = (
        f"{period_start:%d-%b-%Y} to {period_end:%d-%b-%Y}"
        if period_start and period_end else 'All Transactions'
    )

    for st in statements:
        labour = st['labour']
        sheet_name = ''.join(
            c for c in labour.name if c not in r'[]:*?/\\'
        )[:31] or 'Labour'

        ws = workbook.create_sheet(title=sheet_name)

        # ---- Title bar ----
        ws.cell(row=1, column=1, value=f"{labour.name} — Statement").font = _F(bold=True, size=13)

        # ---- Info (simple A|B) ----
        info = [
            ('Labour', labour.name or '—'),
            ('Type', _labour_type_label(labour)),
            ('Mobile', labour.mobile or '—'),
            ('Period', period_label),
        ]
        r = 3
        for label, val in info:
            ws.cell(row=r, column=1, value=label).font = _F(bold=True)
            ws.cell(row=r, column=2, value=val)
            r += 1

        # ---- SUMMARY (vertical, clean) ----
        summary_start = r + 1
        is_mistri_sheet = labour.category == 'MISTRI'
        is_tractor_sheet = labour.category == 'TRACTOR'
        is_rozi_sheet = is_mistri_sheet or is_tractor_sheet
        rozi_total = st.get('rozi_total', Decimal('0'))
        if is_mistri_sheet:
            summary_items = [
                ('Trip Wages', st['trip_total'], False),
                ('Rozi', rozi_total, False),
                ('Extra', st['extra_total'] - rozi_total, False),
                ('Driver Payment', st['driver_total'], False),
                ('Total Salary', st['total_salary'], False),
                ('Advance', st['advance_total'], False),
                ('Payment', st['payment'], False),
                ('Old Balance', st['old_balance'], False),
                ('FINAL AMOUNT', st['final_amount'], True),
            ]
        elif labour.category in ('HYVA_DRIVER', 'JCB_OPERATOR'):
            summary_items = [
                ('Trip Wages', st['trip_total'], False),
                ('Bhatta / Extra', st['extra_total'], False),
                ('Driver Payment', st['driver_total'], False),
            ]
            if st['minimum_adjustment']:
                summary_items.append((
                    'Less: Not Counted (below minimum)',
                    -st['minimum_adjustment'], False,
                ))
            summary_items.extend([
                ('Payable Amount', st['total_salary'], False),
                ('Advance', st['advance_total'], False),
                ('Payment', st['payment'], False),
                ('Old Balance', st['old_balance'], False),
                ('FINAL AMOUNT', st['final_amount'], True),
            ])
        else:
            summary_items = [
                ('Trip Wages', st['trip_total'], False),
                ('Extra', st['extra_total'], False),
                ('Driver Payment', st['driver_total'], False),
                ('Total Salary', st['total_salary'], False),
                ('Advance', st['advance_total'], False),
                ('Payment', st['payment'], False),
                ('Old Balance', st['old_balance'], False),
                ('FINAL AMOUNT', st['final_amount'], True),
            ]
        ws.cell(row=summary_start, column=1, value='SUMMARY').font = _F(bold=True, size=11)
        rr = summary_start + 1
        for label, value, bold in summary_items:
            ws.cell(row=rr, column=1, value=label).font = _F(bold=True)
            vcell = ws.cell(row=rr, column=2, value=float(value))
            vcell.number_format = '#,##0.00'
            if bold:
                vcell.font = _F(bold=True, size=11, color='16665A')
                ws.cell(row=rr, column=1).font = _F(bold=True, size=11, color='16665A')
                for cc in (1, 2):
                    ws.cell(row=rr, column=cc).fill = total_fill
            rr += 1

        # ---- ENTRIES (single list: trips + extra + advance) ----
        extra_by_date = {row['date']: row['extra_amount'] for row in st['rows']}
        advance_by_date = {row['date']: row['advance_amount'] for row in st['rows']}

        entries_start = rr + 1
        ws.cell(row=entries_start, column=1, value='ENTRIES').font = _F(bold=True, size=11)
        head_row = entries_start + 1

        if is_rozi_sheet:
            # Rozi layout: Mistri → Date | Day Type | Rozi | Extra | Advance | Total.
            # Tractor → Date | Rozi | Extra | Advance | Total (trip columns nahi).
            # Rate ek baar upar. Total net: Rozi + Extra - Advance.
            rozi_by_date = st.get('rozi_by_date', {})
            if is_tractor_sheet:
                ws.cell(row=head_row, column=1, value=_tractor_rate_info(st)).font = _F(bold=True)
                headers = ['Date', 'Rozi Rs.', 'Extra Rs.', 'Advance Rs.', 'Total Rs.']
            else:
                ws.cell(row=head_row, column=1, value=_mistri_rate_info(labour)).font = _F(bold=True)
                headers = ['Date', 'Day Type', 'Rozi Rs.', 'Extra Rs.', 'Advance Rs.', 'Total Rs.']
            for col, h in enumerate(headers, start=1):
                cell = ws.cell(row=head_row + 1, column=col, value=h)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = _A(horizontal='center', vertical='center')

            rr = head_row + 2
            trips_by_date = {row['date']: row['trips_amount'] for row in st['rows']}
            col = 3 if is_mistri_sheet else 2
            for row in reversed(st['rows']):
                d = row['date']
                rz = rozi_by_date.get(d)
                rozi_amt = rz['amount'] if rz else Decimal('0')
                earning = (trips_by_date.get(d, Decimal('0')) if is_tractor_sheet else Decimal('0')) + rozi_amt
                genuine_extra = row['extra_amount'] - rozi_amt
                if not (earning or genuine_extra or row['advance_amount']):
                    continue
                ws.cell(row=rr, column=1, value=d.strftime('%d-%b-%Y'))
                col = 2
                if is_mistri_sheet:
                    ws.cell(row=rr, column=col, value=rz['day_label'] if rz else 'Extra')
                    col += 1
                ws.cell(row=rr, column=col, value=float(earning)).number_format = '#,##0'
                ws.cell(row=rr, column=col + 1, value=float(genuine_extra)).number_format = '#,##0'
                ws.cell(row=rr, column=col + 2, value=float(row['advance_amount'])).number_format = '#,##0'
                ws.cell(row=rr, column=col + 3, value=float(earning + genuine_extra - row['advance_amount'])).font = _F(bold=True)
                ws.cell(row=rr, column=col + 3).number_format = '#,##0'
                rr += 1

            earning_total = st['trip_total'] + rozi_total if is_tractor_sheet else rozi_total
            ws.cell(row=rr, column=1, value='TOTAL').font = total_font
            ws.cell(row=rr, column=col, value=float(earning_total)).font = total_font
            ws.cell(row=rr, column=col).number_format = '#,##0'
            ws.cell(row=rr, column=col + 1, value=float(st['extra_total'] - rozi_total)).font = total_font
            ws.cell(row=rr, column=col + 1).number_format = '#,##0'
            ws.cell(row=rr, column=col + 2, value=float(st['advance_total'])).font = total_font
            ws.cell(row=rr, column=col + 2).number_format = '#,##0'
            ws.cell(row=rr, column=col + 3, value=float(earning_total + (st['extra_total'] - rozi_total) - st['advance_total'])).font = total_font
            ws.cell(row=rr, column=col + 3).number_format = '#,##0'
            for cc in range(1, col + 4):
                ws.cell(row=rr, column=cc).fill = total_fill
        else:
            if labour.category == 'HYVA_DRIVER':
                hyva_rates = _hyva_rate_info(st)
                if hyva_rates:
                    ws.cell(row=head_row, column=1, value=hyva_rates).font = _F(bold=True)
                    head_row += 1
            headers = ['Date', 'Description', 'Trips', 'Rate', 'Trip Rs.', 'Extra Rs.', 'Advance Rs.', 'Total Rs.']
            if labour.category in ('HYVA_DRIVER', 'JCB_OPERATOR'):
                headers[5] = 'Bhatta Rs.'
            for col, h in enumerate(headers, start=1):
                cell = ws.cell(row=head_row, column=col, value=h)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = _A(horizontal='center', vertical='center')

            rr = head_row + 1
            trip_total = Decimal('0')
            folded_days = set()
            for kind, item in _ordered_day_entries(st):
                if kind == 'group':
                    g = item
                    d = g.date
                    first_of_day = d not in folded_days
                    folded_days.add(d)
                    extra = extra_by_date.get(d, Decimal('0')) if first_of_day else Decimal('0')
                    advance = advance_by_date.get(d, Decimal('0')) if first_of_day else Decimal('0')
                    desc = _trip_group_desc(labour, g)
                    if getattr(g, 'below_minimum', False):
                        desc += ' · Not counted'
                    # Is labour ke share ka amount dikhao (group ka full amount NAHI).
                    share = g.amount_for(labour)
                    rate_shown = g.trip_rate_for(labour)
                    grand = share + extra - advance
                    ws.cell(row=rr, column=1, value=d.strftime('%d-%b-%Y'))
                    ws.cell(row=rr, column=2, value=desc)
                    ws.cell(row=rr, column=3, value=g.trip_count)
                    ws.cell(row=rr, column=4, value=float(rate_shown)).number_format = '#,##0'
                    ws.cell(row=rr, column=5, value=float(share)).number_format = '#,##0'
                    ws.cell(row=rr, column=6, value=float(extra)).number_format = '#,##0'
                    ws.cell(row=rr, column=7, value=float(advance)).number_format = '#,##0'
                    ws.cell(row=rr, column=8, value=float(grand)).font = _F(bold=True)
                    ws.cell(row=rr, column=8).number_format = '#,##0'
                    trip_total += share
                    rr += 1
                elif kind == 'extra':
                    row = item
                    d = row['date']
                    grand = row['extra_amount'] - row['advance_amount']
                    ws.cell(row=rr, column=1, value=d.strftime('%d-%b-%Y'))
                    ws.cell(row=rr, column=2, value='Bhatta' if labour.category in ('HYVA_DRIVER', 'JCB_OPERATOR') else 'Extra / Advance')
                    ws.cell(row=rr, column=6, value=float(row['extra_amount'])).number_format = '#,##0'
                    ws.cell(row=rr, column=7, value=float(row['advance_amount'])).number_format = '#,##0'
                    ws.cell(row=rr, column=8, value=float(grand)).font = _F(bold=True)
                    ws.cell(row=rr, column=8).number_format = '#,##0'
                    rr += 1
                elif kind == 'holiday':
                    hd = item
                    ws.cell(row=rr, column=1, value=hd.date.strftime('%d-%b-%Y'))
                    ws.cell(row=rr, column=2, value='Holiday' + (f' · {hd.note}' if hd.note else ''))
                    ws.cell(row=rr, column=8, value=0).font = _F(bold=True)
                    ws.cell(row=rr, column=8).number_format = '#,##0'
                    rr += 1

            # WORK SUMMARY + PAYMENT SUMMARY, stacked boxes (neeche).
            # Tractor ke liye Work Summary nahi — sirf Payment Summary.
            has_work = bool(st.get('trip_groups')) and labour.category != 'TRACTOR'
            if has_work:
                rr += 1
                ws.cell(row=rr, column=1, value='WORK SUMMARY').font = _F(bold=True, size=11)
                rr += 1
                for col, h in enumerate(['Category', 'Total Trips', 'Total Amount'], start=1):
                    cell = ws.cell(row=rr, column=col, value=h)
                    cell.fill = header_fill
                    cell.font = header_font
                rr += 1
                cat_rows, grand_trips, grand_amount = _category_summary(st)
                for label, trips, amount in cat_rows:
                    ws.cell(row=rr, column=1, value=label)
                    ws.cell(row=rr, column=2, value=trips)
                    ws.cell(row=rr, column=3, value=float(amount)).number_format = '#,##0'
                    rr += 1
                ws.cell(row=rr, column=1, value='Grand Total').font = total_font
                ws.cell(row=rr, column=2, value=grand_trips).font = total_font
                ws.cell(row=rr, column=3, value=float(grand_amount)).font = total_font
                ws.cell(row=rr, column=3).number_format = '#,##0'
                for col in range(1, 4):
                    ws.cell(row=rr, column=col).fill = total_fill
                rr += 1

            rr += 1
            ws.cell(row=rr, column=1, value='PAYMENT SUMMARY').font = _F(bold=True, size=11)
            rr += 1
            for col, h in enumerate(['Description', 'Amount'], start=1):
                cell = ws.cell(row=rr, column=col, value=h)
                cell.fill = header_fill
                cell.font = header_font
            rr += 1
            extra_label = 'Total Bhatta' if labour.category in ('HYVA_DRIVER', 'JCB_OPERATOR') else 'Total Extra'
            for label, value in _payment_summary_rows(st, extra_label):
                if label is None:
                    ws.cell(row=rr, column=1).fill = total_fill
                    ws.cell(row=rr, column=2).fill = total_fill
                    rr += 1
                    continue
                if label is None:
                    rr += 1
                    continue
                is_final = label == 'Final Payment'
                is_advanced = label == 'Total Advanced'
                ws.cell(row=rr, column=1, value=label).font = _F(bold=is_final)
                ws.cell(row=rr, column=2, value=float(value)).number_format = '#,##0'
                if is_final:
                    ws.cell(row=rr, column=2).font = _F(bold=True)
                elif is_advanced:
                    ws.cell(row=rr, column=2).font = _F(color='DC2626')
                rr += 1

            if st.get('minimum_breakdown'):
                rr = _write_minimum_breakdown_excel(
                    ws, rr, st['minimum_breakdown'], header_fill,
                    header_font, total_fill, total_font, _F, _A,
                )

        # ---- SETTLEMENTS (simple, optional) ----
        if st['settlements']:
            ss = rr + 2
            ws.cell(row=ss, column=1, value='SETTLEMENTS').font = _F(bold=True, size=11)
            head = ss + 1
            for col, h in enumerate(['Date', 'Cash Paid'], start=1):
                cell = ws.cell(row=head, column=col, value=h)
                cell.fill = header_fill
                cell.font = header_font
            rr = head + 1
            for s in st['settlements']:
                ws.cell(row=rr, column=1, value=s.settlement_date.strftime('%d-%b-%Y'))
                ws.cell(row=rr, column=2, value=float(s.cash_paid)).number_format = '#,##0'
                rr += 1

        for col, width in {'A': 14, 'B': 22, 'C': 10, 'D': 10, 'E': 12, 'F': 12, 'G': 12, 'H': 12}.items():
            ws.column_dimensions[col].width = width

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    workbook.save(response)
    return response


def _mistri_rate_info(labour):
    return 'Rate — ' + ' · '.join(
        f"{label}: {format_inr(rate, 0)}" for label, rate in _mistri_rate_pairs(labour)
    )


def _mistri_rate_pairs(labour):
    """[(label, rate)] — Full Day / Half Day / Overtime."""
    if labour.category == 'MISTRI' and labour.sub_category == 'MISTRI':
        full = LabourRozi.MISTRI_RATES['FULL']
        half = LabourRozi.MISTRI_RATES['HALF']
        overtime = LabourRozi.MISTRI_RATES['ONE_HALF']
    else:
        base = labour.base_daily_rate or Decimal('0')
        full = base
        half = base * Decimal('0.5')
        overtime = base * Decimal('1.5')
    return [('Full Day', full), ('Half Day', half), ('Overtime', overtime)]


def _hyva_rate_pairs(st):
    """Distinct load-type (label, rate), first-appearance order."""
    pairs = []
    for g in st.get('trip_groups') or []:
        pair = (g.load_label or 'Tractor Trip', g.rate_per_trip)
        if pair not in pairs:
            pairs.append(pair)
    pairs.reverse()
    return pairs


def _hyva_rate_info(st):
    parts = [f"{label}: {format_inr(rate, 0)}" for label, rate in _hyva_rate_pairs(st)]
    return 'Rate — ' + ' · '.join(parts) if parts else ''


def _tractor_rate_info(st):
    """Tractor statement rate line — per-person rate (Dec+) + old rates."""
    labour = st.get('labour')
    groups = list(st.get('trip_groups') or [])
    parts = []
    has_new_hand = any(
        g.has_new_rate_rule and not g.load_type for g in groups
    )
    if (
        has_new_hand
        and labour is not None
        and getattr(labour, 'trip_rate', None) is not None
    ):
        parts.append(f"Trip Rate: {format_inr(labour.trip_rate, 0)}")
    fill_labels = {'HAND': 'Hand Trip', 'JCB': 'JCB Loading'}
    seen = []
    for g in groups:
        if g.has_new_rate_rule and not g.load_type and g.fill_type == 'HAND':
            continue
        key = (
            fill_labels.get(g.fill_type, g.get_fill_type_display()),
            g.trip_rate_for(labour),
        )
        if key not in seen:
            seen.append(key)
    parts.extend(f"{label}: {format_inr(rate, 0)}" for label, rate in seen)
    if not parts:
        return ''
    return 'Rate — ' + ' · '.join(parts)


def _rate_box_rows(pairs, columns=2):
    """Rate pairs ko neat 2-column rows me baanto."""
    return [pairs[i:i + columns] for i in range(0, len(pairs), columns)]


def _rate_info_box(pairs, font_name):
    """Rate card box: 2-column neat grid (label upar, amount neeche)."""
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    base = getSampleStyleSheet()['Normal']
    lbl = ParagraphStyle(
        'RateBoxLbl', parent=base, fontName=font_name,
        fontSize=7, leading=9, textColor=colors.HexColor('#64748b'),
    )
    val = ParagraphStyle(
        'RateBoxVal', parent=base, fontName=font_name,
        fontSize=9.5, leading=12, textColor=colors.HexColor('#0f172a'),
    )
    body_rows = []
    for chunk in _rate_box_rows(pairs):
        row = []
        for label, rate in chunk:
            row.append([
                Paragraph(label.upper(), lbl),
                Spacer(1, 1),
                Paragraph(f"<b>{format_inr(rate, 0)}</b>", val),
            ])
        while len(row) < 2:
            row.append('')
        body_rows.append(row)
    table = Table(body_rows, colWidths=[95 * mm, 95 * mm])
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#fbfcfd')),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#e2e8f0')),
        ('INNERGRID', (0, 0), (-1, -1), 0.6, colors.HexColor('#eef1f6')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 10),
        ('RIGHTPADDING', (0, 0), (-1, -1), 10),
    ]))
    return table


def _trip_group_desc(labour, group):
    """Entries table wali work description (Hyva prefix ke saath)."""
    desc = group.load_label or 'Tractor Trip'
    if labour.category == 'HYVA_DRIVER':
        desc = 'Hyva' + (f' ({group.load_label})' if group.load_label else '')
    return desc


def _ordered_day_entries(st):
    """Date-ascending interleaved entries: ('group', group) / ('extra', row) / ('holiday', holiday).

    Trip rows aur extra/advance-only rows apni date-position par aate hain
    (Bhatta rows sabse end me nahi). Holiday-only days bhi apni date par.
    """
    groups_by_date = defaultdict(list)
    for g in sorted(st.get('trip_groups') or [], key=lambda g: (g.date, g.id)):
        groups_by_date[g.date].append(g)
    extra_rows = {
        row['date']: row for row in st['rows']
        if (row['extra_amount'] or row['advance_amount'])
        and row['date'] not in groups_by_date
    }
    holidays_by_date = defaultdict(list)
    for h in st.get('holidays') or []:
        holidays_by_date[h.date].append(h)
    entries = []
    for d in sorted(set(groups_by_date) | set(extra_rows) | set(holidays_by_date)):
        entries.extend(('group', g) for g in groups_by_date.get(d, []))
        if d in extra_rows:
            entries.append(('extra', extra_rows[d]))
        entries.extend(('holiday', h) for h in holidays_by_date.get(d, []))
    return entries


def _category_summary(st):
    """Load-type wise (Category | Trips | Amount) + grand trips/amount."""
    labour = st['labour']
    summary = []
    seen = set()
    grand_trips = 0
    grand_amount = Decimal('0')
    for g in st.get('trip_groups') or []:
        share = g.amount_for(labour)
        grand_trips += g.trip_count
        grand_amount += share
        desc = _trip_group_desc(labour, g)
        for i, (label, trips, amount) in enumerate(summary):
            if label == desc:
                summary[i] = (label, trips + g.trip_count, amount + share)
                break
        else:
            summary.append((desc, g.trip_count, share))
    return summary, grand_trips, grand_amount


def _payment_summary_rows(st, extra_label='Total Extra'):
    """Payment summary lines: Month Payment alag, Total Income Earned alag.

    Total Income Earned = Trips amount + Bhatta/Extra + Month Payment.
    (label, value) tuples; (None, None) ek khaali spacer line hai taaki
    Income Earned aur Advanced thoda hatke dikhen.
    """
    rows = [
        ('Total Earning', st['trip_total']),
        (extra_label, st['extra_total']),
    ]
    if st['driver_total']:
        rows.append(('Month Payment', st['driver_total']))
    adjustment = st.get('minimum_adjustment', Decimal('0'))
    if adjustment:
        rows.append((
            'Less: Not Counted (below minimum)',
            -adjustment,
        ))
    rows.append((None, None))
    if adjustment:
        rows.append(('Payable Amount', st['total_salary']))
    else:
        rows.append((
            'Total Income Earned',
            st['trip_total'] + st['extra_total'] + st['driver_total'],
        ))
    rows.append((None, None))
    rows.extend([
        ('Total Advanced', st['advance_total']),
        ('Old Balance', st['old_balance']),
        ('Final Payment', st['final_amount']),
    ])
    return rows


def _minimum_breakdown_pdf_table(breakdown, styles, font_name):
    """Day-wise minimum-rule items for statements/book PDFs."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Table

    from core.pdf_utils import apply_data_table_style

    widths = [22 * mm, 68 * mm, 24 * mm, 20 * mm, 22 * mm, 26 * mm]
    data = [[
        Paragraph('<b>Date</b>', styles['header']),
        Paragraph('<b>Trip / Material</b>', styles['header']),
        Paragraph('<b>Day Total Rs.</b>', styles['header_r']),
        Paragraph('<b>Min Rs.</b>', styles['header_r']),
        Paragraph('<b>Bhatta Rs.</b>', styles['header_r']),
        Paragraph('<b>Not Counted Rs.</b>', styles['header_r']),
    ]]
    for day in breakdown:
        thresholds = ' / '.join(
            f"{format_inr(amount, 0)}" for amount in day['thresholds']
        ) or '—'
        for index, item in enumerate(day['items']):
            label = (
                f"{item['label']} x{item['trip_count']} = "
                f"{format_inr(item['amount'], 2)}"
            )
            if item['below_minimum']:
                label += ' (not counted)'
            if index == 0:
                day_total = f"{format_inr(day['trip_total'], 2)}"
                bhatta = f"{format_inr(day['bhatta_total'], 2)}"
                not_counted = f"{format_inr(day['not_counted'], 2)}"
            else:
                day_total = bhatta = not_counted = ''
            data.append([
                Paragraph(day['date'].strftime('%d-%b-%Y'), styles['body']),
                Paragraph(label, styles['body']),
                Paragraph(day_total, styles['body_r']),
                Paragraph(thresholds if index == 0 else '', styles['body_r']),
                Paragraph(bhatta, styles['body_r']),
                Paragraph(not_counted, styles['body_r']),
            ])
    total = sum((day['not_counted'] for day in breakdown), Decimal('0'))
    data.append([
        Paragraph('<b>TOTAL</b>', styles['body']),
        Paragraph('', styles['body']),
        Paragraph('', styles['body_r']),
        Paragraph('', styles['body_r']),
        Paragraph('', styles['body_r']),
        Paragraph(f"<b>{format_inr(total, 2)}</b>", styles['body_r']),
    ])
    table = Table(data, repeatRows=1, colWidths=widths)
    apply_data_table_style(table, total_row=True)
    return table


def _summary_flowables(st, labour, styles, font_name):
    """WORK + PAYMENT SUMMARY blocks — page-split se protected.

    Har section KeepTogether me: jagah na ho to poora section next page
    par shift hoga, beech me katke nahi.
    """
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

    from core.pdf_utils import apply_data_table_style, BRAND_DARK

    summary_head = ParagraphStyle(
        'SumHead', parent=getSampleStyleSheet()['Normal'],
        fontName=font_name, fontSize=9.5, leading=12,
        textColor=BRAND_DARK, alignment=1,
    )
    blocks = []

    def _compact(table):
        table.setStyle(TableStyle([
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]))
        return table

    a_data = [
        [
            Paragraph('<b>Description</b>', styles['header']),
            Paragraph('<b>Days</b>', styles['header_r']),
        ],
        [
            Paragraph('Present Days', styles['body']),
            Paragraph(f"<b>{st.get('present_days', 0)}</b>", styles['body_r']),
        ],
        [
            Paragraph('Holiday Days', styles['body']),
            Paragraph(f"<b>{len(st.get('holidays') or [])}</b>", styles['body_r']),
        ],
    ]
    a_table = Table(a_data, repeatRows=1, colWidths=[80 * mm, 50 * mm], hAlign='CENTER')
    apply_data_table_style(a_table, total_row=False)
    _compact(a_table)
    # Summaries hamesha naye page se — tables same width/first-col.
    blocks.append(PageBreak())
    blocks.append(KeepTogether([
        Spacer(1, 12),
        Paragraph('<b>ATTENDANCE SUMMARY</b>', summary_head),
        a_table,
    ]))

    # Tractor ke liye Work Summary nahi — sirf Payment Summary.
    if st.get('trip_groups') and labour.category != 'TRACTOR':
        cat_rows, grand_trips, grand_amount = _category_summary(st)
        w_data = [
            [
                Paragraph('<b>Description</b>', styles['header']),
                Paragraph('<b>Amount</b>', styles['header_r']),
            ]
        ]
        for label, trips, amount in cat_rows:
            w_data.append([
                Paragraph(f"{label} · {trips} trips", styles['body']),
                Paragraph(f"{format_inr(amount, 2)}", styles['body_r']),
            ])
        w_data.append([
            Paragraph(f"<b>Grand Total · {grand_trips} trips</b>", styles['body']),
            Paragraph(f"<b>{format_inr(grand_amount, 2)}</b>", styles['body_r']),
        ])
        w_table = Table(w_data, repeatRows=1, colWidths=[80 * mm, 50 * mm], hAlign='CENTER')
        apply_data_table_style(w_table, total_row=True)
        _compact(w_table)
        blocks.append(KeepTogether([
            Spacer(1, 12),
            Paragraph('<b>WORK SUMMARY</b>', summary_head),
            w_table,
        ]))

    extra_label = 'Total Bhatta' if labour.category in ('HYVA_DRIVER', 'JCB_OPERATOR') else 'Total Extra'
    p_data = [
        [
            Paragraph('<b>Description</b>', styles['header']),
            Paragraph('<b>Amount</b>', styles['header_r']),
        ]
    ]
    for label, value in _payment_summary_rows(st, extra_label):
        if label is None:
            p_data.append([
                Paragraph('', styles['body']),
                Paragraph('', styles['body_r']),
            ])
        elif label == 'Final Payment':
            p_data.append([
                Paragraph(f"<b>{label}</b>", styles['body']),
                Paragraph(f"<b>{format_inr(value, 2)}</b>", styles['body_r']),
            ])
        elif label == 'Total Advanced':
            p_data.append([
                Paragraph(label, styles['body']),
                Paragraph(f'<font color="#dc2626">{format_inr(value, 2)}</font>', styles['body_r']),
            ])
        elif label == 'Less: Not Counted (below minimum)':
            p_data.append([
                Paragraph(label, styles['body']),
                Paragraph(f'<font color="#b45309">{format_inr(value, 2)}</font>', styles['body_r']),
            ])
        elif label == 'Payable Amount':
            p_data.append([
                Paragraph(f"<b>{label}</b>", styles['body']),
                Paragraph(f"<b>{format_inr(value, 2)}</b>", styles['body_r']),
            ])
        else:
            p_data.append([
                Paragraph(label, styles['body']),
                Paragraph(f"{format_inr(value, 2)}", styles['body_r']),
            ])
    p_table = Table(p_data, repeatRows=1, colWidths=[80 * mm, 50 * mm], hAlign='CENTER')
    apply_data_table_style(p_table, total_row=False)
    _compact(p_table)
    # Payment table flows across pages (header repeats) taaki aadha page
    # khaali na rahe — chhote Work/Attendance boxes upar KeepTogether me.
    blocks.append(Spacer(1, 12))
    blocks.append(Paragraph('<b>PAYMENT SUMMARY</b>', summary_head))
    blocks.append(p_table)
    if st.get('minimum_breakdown'):
        blocks.append(Spacer(1, 12))
        blocks.append(Paragraph(
            '<b>Not Counted - Day-wise Breakdown</b>', summary_head,
        ))
        blocks.append(_minimum_breakdown_pdf_table(
            st['minimum_breakdown'], styles, font_name,
        ))
    return blocks


def _rozi_entries_data(st, styles, show_day_type=True):
    """Rozi-style statement rows with net totals (Rozi + Extra - Advance).

    show_day_type=True (Mistri): Date | Day Type | Rozi | Extra | Advance | Total.
    show_day_type=False (Tractor): Date | Rozi | Extra | Advance | Total —
    din ki kamai (trip share + rozi) ek Rozi column me, trip columns nahi.
    Rate har line me nahi — table ke upar ek rate-info line me.
    """
    from reportlab.platypus import Paragraph

    labour = st['labour']
    rozi_by_date = st.get('rozi_by_date', {})
    extra_by_date = {row['date']: row['extra_amount'] for row in st['rows']}
    advance_by_date = {row['date']: row['advance_amount'] for row in st['rows']}
    trips_by_date = {row['date']: row['trips_amount'] for row in st['rows']}
    if show_day_type:
        data = [
            [
                Paragraph('<b>Date</b>', styles['header']),
                Paragraph('<b>Day Type</b>', styles['header']),
                Paragraph('<b>Rozi (Rs.)</b>', styles['header_r']),
                Paragraph('<b>Extra (Rs.)</b>', styles['header_r']),
                Paragraph('<b>Advance Rs.</b>', styles['header_r']),
                Paragraph('<b>Total Rs.</b>', styles['header_r']),
            ]
        ]
    else:
        data = [
            [
                Paragraph('<b>Date</b>', styles['header']),
                Paragraph('<b>Rozi (Rs.)</b>', styles['header_r']),
                Paragraph('<b>Extra (Rs.)</b>', styles['header_r']),
                Paragraph('<b>Advance Rs.</b>', styles['header_r']),
                Paragraph('<b>Total Rs.</b>', styles['header_r']),
            ]
        ]

    group_dates = {g.date for g in (st.get('trip_groups') or [])}

    if show_day_type:
        # Rare: trip-group rows first, date-ascending (same folding as generic).
        extras_done = set()
        if st.get('trip_groups'):
            for g in reversed(st['trip_groups']):
                d = g.date
                first_of_day = d not in extras_done
                extras_done.add(d)
                rz = rozi_by_date.get(d, {})
                rozi_amt = rz.get('amount', Decimal('0'))
                extra = extra_by_date.get(d, Decimal('0')) if first_of_day else Decimal('0')
                genuine_extra = extra - rozi_amt
                advance = advance_by_date.get(d, Decimal('0')) if first_of_day else Decimal('0')
                share = g.amount_for(labour)
                data.append([
                    Paragraph(d.strftime('%d-%b-%Y'), styles['body']),
                    Paragraph(g.load_label or 'Tractor Trip', styles['body']),
                    Paragraph(f"{format_inr(rozi_amt, 2)}", styles['body_r']),
                    Paragraph(f"{format_inr(genuine_extra, 2)}", styles['body_r']),
                    Paragraph(f"{format_inr(advance, 2)}", styles['body_r']),
                    Paragraph(f"<b>{format_inr(share + rozi_amt + genuine_extra - advance, 2)}</b>", styles['body_r']),
                ])

    # Rozi / extra / advance days — date-ascending (purani date pehle).
    for row in reversed(st['rows']):
        d = row['date']
        if show_day_type and d in group_dates:
            continue
        rz = rozi_by_date.get(d)
        rozi_amt = rz['amount'] if rz else Decimal('0')
        earning = rozi_amt + (trips_by_date.get(d, Decimal('0')) if not show_day_type else Decimal('0'))
        genuine_extra = row['extra_amount'] - rozi_amt
        advance = row['advance_amount']
        if not (earning or genuine_extra or advance):
            continue
        day_cell = Paragraph(rz['day_label'] if rz else 'Extra', styles['body']) if show_day_type else None
        cells = [
            Paragraph(d.strftime('%d-%b-%Y'), styles['body']),
        ]
        if show_day_type:
            cells.append(day_cell)
        cells.extend([
            Paragraph(f"{format_inr(earning, 2)}", styles['body_r']),
            Paragraph(f"{format_inr(genuine_extra, 2)}", styles['body_r']),
            Paragraph(f"{format_inr(advance, 2)}", styles['body_r']),
            Paragraph(f"<b>{format_inr(earning + genuine_extra - advance, 2)}</b>", styles['body_r']),
        ])
        data.append(cells)

    genuine_extra_total = st['extra_total'] - st.get('rozi_total', Decimal('0'))
    earning_total = st.get('rozi_total', Decimal('0')) + (st['trip_total'] if not show_day_type else Decimal('0'))
    net_total = earning_total + genuine_extra_total - st['advance_total']
    total_row = [
        Paragraph('<b>TOTAL</b>', styles['body']),
    ]
    if show_day_type:
        total_row.append(Paragraph('', styles['body']))
    total_row.extend([
        Paragraph(f"<b>{format_inr(earning_total, 2)}</b>", styles['body_r']),
        Paragraph(f"<b>{format_inr(genuine_extra_total, 2)}</b>", styles['body_r']),
        Paragraph(f"<b>{format_inr(st['advance_total'], 2)}</b>", styles['body_r']),
        Paragraph(f"<b>{format_inr(net_total, 2)}</b>", styles['body_r']),
    ])
    data.append(total_row)
    return data


def _labour_book_pdf(statements, period_start, period_end, filename='labour_book.pdf', report_title='Labour Statements Book', report_subtitle=None, include_grand_summary=True):
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors
    from reportlab.lib.units import mm

    from core.pdf_utils import (
        get_registered_font,
        build_pdf_header_elements,
        get_indian_current_time_str,
        build_summary_cards,
        apply_data_table_style,
        finish_document,
        build_thankyou_note,
        get_pdf_styles,
        BRAND_DARK,
    )
    font_name = get_registered_font()

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=9 * mm,
        leftMargin=9 * mm,
        topMargin=11 * mm,
        bottomMargin=11 * mm,
    )

    styles = get_pdf_styles(font_name)

    def _wrapped_style(name, **kw):
        return ParagraphStyle(
            name, parent=getSampleStyleSheet()['Normal'],
            fontName=font_name, **kw,
        )

    if period_start and period_end:
        book_period = f"{period_start:%d-%b-%Y} to {period_end:%d-%b-%Y}"
    else:
        book_period = 'All Transactions'

    elements = build_pdf_header_elements(
        font_name=font_name,
        report_title=report_title,
        report_subtitle=(
            report_subtitle
            if report_subtitle is not None
            else (
                f"All labour · {book_period} · "
                f"Generated on {get_indian_current_time_str()}"
            )
        ),
    )

    total_salary = Decimal('0')
    total_advance = Decimal('0')
    total_opening = Decimal('0')
    total_final = Decimal('0')

    for i, st in enumerate(statements):
        labour = st['labour']

        # ---------- 1. IDENTITY BAND (clean, boxed, professional) ----------
        name_style = _wrapped_style('LName', fontSize=13, leading=17, textColor=BRAND_DARK)
        field_lbl = _wrapped_style('LFieldLbl', fontSize=6.5, leading=8.5, textColor=colors.HexColor('#94a3b8'))
        field_val = _wrapped_style('LFieldVal', fontSize=9, leading=12, textColor=colors.HexColor('#0f172a'))

        field_rows = []
        for lbl, val in [
            ('Type', _labour_type_label(labour)),
            ('Mobile', labour.mobile or '—'),
            ('Period', book_period),
        ]:
            field_rows.append([
                Paragraph(lbl.upper(), field_lbl),
                Paragraph(f'<b>{val}</b>', field_val),
            ])
        fields = Table(field_rows, colWidths=[22 * mm, 48 * mm])
        fields.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
            ('LEFTPADDING', (0, 0), (-1, -1), 2),
            ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ]))

        identity = Table(
            [[Paragraph(f'<b>{labour.name}</b>', name_style), fields]],
            colWidths=['58%', '42%'],
        )
        identity.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#fbfcfd')),
            ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#e2e8f0')),
            ('LINEAFTER', (0, 0), (0, 0), 0.8, colors.HexColor('#e2e8f0')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (0, 0), 16),
            ('RIGHTPADDING', (1, 0), (1, 0), 12),
            ('TOPPADDING', (0, 0), (-1, -1), 10),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
        ]))

        head_block = [identity, Spacer(1, 10)]

        # NOTE: top KPI cards hata diye — saari summary neeche
        # WORK SUMMARY + PAYMENT SUMMARY boxes me hai.
        is_mistri = labour.category == 'MISTRI'
        is_tractor = labour.category == 'TRACTOR'

        elements.append(KeepTogether(head_block))

        # ---------- 3. ENTRIES ----------
        if is_mistri:
            # Mistri: Day Type / Rozi / Extra / Advance / net Total.
            # Rate ek neat 2-column box me (top par, ek baar).
            mistri_pairs = _mistri_rate_pairs(labour)
            if mistri_pairs:
                elements.append(_rate_info_box(mistri_pairs, font_name))
                elements.append(Spacer(1, 4))
            entries_data = _rozi_entries_data(st, styles)
            entries_widths = [30 * mm, 34 * mm, 26 * mm, 26 * mm, 26 * mm, 30 * mm]
        elif is_tractor:
            # Tractor: Date | Rozi | Extra | Advance | net Total (trip columns nahi).
            # Rate ek baar top par.
            tractor_rate = _tractor_rate_info(st)
            if tractor_rate:
                elements.append(Paragraph(
                    f"<b>{tractor_rate}</b>",
                    _wrapped_style('TractorRate', fontSize=9, leading=12, textColor=BRAND_DARK),
                ))
                elements.append(Spacer(1, 4))
            entries_data = _rozi_entries_data(st, styles, show_day_type=False)
            entries_widths = [34 * mm, 38 * mm, 34 * mm, 34 * mm, 38 * mm]
        else:
            # Single table: trips + extra/bhatta + advance — date-ascending,
            # trip aur extra rows apni date-position par (interleaved).
            extra_col_label = 'Bhatta (Rs.)' if labour.category in ('HYVA_DRIVER', 'JCB_OPERATOR') else 'Extra (Rs.)'
            extra_by_date = {row['date']: row['extra_amount'] for row in st['rows']}
            advance_by_date = {row['date']: row['advance_amount'] for row in st['rows']}

            entries_data = [
                [
                    Paragraph('<b>Date</b>', styles['header']),
                    Paragraph('<b>Work Done</b>', styles['header']),
                    Paragraph('<b>Trips</b>', styles['header_r']),
                    Paragraph('<b>Rate (Rs.)</b>', styles['header_r']),
                    Paragraph('<b>Trip Rs.</b>', styles['header_r']),
                    Paragraph(f'<b>{extra_col_label}</b>', styles['header_r']),
                    Paragraph('<b>Advance Rs.</b>', styles['header_r']),
                    Paragraph('<b>Total Rs.</b>', styles['header_r']),
                ]
            ]

            folded_days = set()
            for kind, item in _ordered_day_entries(st):
                if kind == 'group':
                    g = item
                    d = g.date
                    first_of_day = d not in folded_days
                    folded_days.add(d)
                    extra = extra_by_date.get(d, Decimal('0')) if first_of_day else Decimal('0')
                    advance = advance_by_date.get(d, Decimal('0')) if first_of_day else Decimal('0')
                    desc = _trip_group_desc(labour, g)
                    if getattr(g, 'below_minimum', False):
                        desc += ' · Not counted'
                    # Is labour ke share ka amount dikhao (group ka full amount NAHI).
                    share = g.amount_for(labour)
                    rate_shown = g.trip_rate_for(labour)
                    grand = share + extra - advance
                    entries_data.append([
                        Paragraph(d.strftime('%d-%b-%Y'), styles['body']),
                        Paragraph(desc, styles['body']),
                        Paragraph(str(g.trip_count), styles['body_r']),
                        Paragraph(f"{format_inr(rate_shown, 2)}", styles['body_r']),
                        Paragraph(f"{format_inr(share, 2)}", styles['body_r']),
                        Paragraph(f"{format_inr(extra, 2)}", styles['body_r']),
                        Paragraph(f"{format_inr(advance, 2)}", styles['body_r']),
                        Paragraph(f"<b>{format_inr(grand, 2)}</b>", styles['body_r']),
                    ])
                elif kind == 'extra':
                    row = item
                    d = row['date']
                    desc = 'Bhatta' if labour.category in ('HYVA_DRIVER', 'JCB_OPERATOR') else 'Extra'
                    grand = row['extra_amount'] - row['advance_amount']
                    entries_data.append([
                        Paragraph(d.strftime('%d-%b-%Y'), styles['body']),
                        Paragraph(desc, styles['body']),
                        Paragraph('', styles['body_r']),
                        Paragraph('', styles['body_r']),
                        Paragraph('', styles['body_r']),
                        Paragraph(f"{format_inr(row['extra_amount'], 2)}", styles['body_r']),
                        Paragraph(f"{format_inr(row['advance_amount'], 2)}", styles['body_r']),
                        Paragraph(f"<b>{format_inr(grand, 2)}</b>", styles['body_r']),
                    ])
                elif kind == 'holiday':
                    hd = item
                    desc = 'Holiday' + (f" · {hd.note}" if hd.note else '')
                    entries_data.append([
                        Paragraph(hd.date.strftime('%d-%b-%Y'), styles['body']),
                        Paragraph(desc, styles['body']),
                        Paragraph('', styles['body_r']),
                        Paragraph('', styles['body_r']),
                        Paragraph('', styles['body_r']),
                        Paragraph('', styles['body_r']),
                        Paragraph('', styles['body_r']),
                        Paragraph('<b>Rs.0.00</b>', styles['body_r']),
                    ])
            entries_widths = [24 * mm, 28 * mm, 12 * mm, 22 * mm, 24 * mm, 24 * mm, 24 * mm, 24 * mm]

        entries_table = Table(
            entries_data,
            repeatRows=1,
            colWidths=entries_widths,
        )
        apply_data_table_style(entries_table, total_row=True)
        if not is_mistri and labour.category in ('HYVA_DRIVER', 'JCB_OPERATOR'):
            rate_pairs = _hyva_rate_pairs(st)
            if rate_pairs:
                elements.append(_rate_info_box(rate_pairs, font_name))
                elements.append(Spacer(1, 4))
        elements.append(entries_table)

        # ---------- 3a. LABOUR SUMMARY (Mistri ONLY — Tractor/Hyva/JCB me nahi) ----------
        if is_mistri:
            _ls_head = ParagraphStyle(
                'SumHeadLS', parent=getSampleStyleSheet()['Normal'],
                fontName=font_name, fontSize=9.5, leading=12,
                textColor=BRAND_DARK, alignment=1,
            )
            _ls_counts = st.get('rozi_day_counts') or {}
            _ls_data = [
                [
                    Paragraph('<b>Work Type</b>', styles['header']),
                    Paragraph('<b>Total</b>', styles['header_r']),
                ]
            ]
            for _lbl, _code in (('Half Day', 'HALF'), ('Full Day', 'FULL'), ('One & Half Day', 'ONE_HALF')):
                _ls_data.append([
                    Paragraph(_lbl, styles['body']),
                    Paragraph(f"<b>{_ls_counts.get(_code, 0)} Days</b>", styles['body_r']),
                ])
            _ls_table = Table(_ls_data, repeatRows=1, colWidths=[80 * mm, 50 * mm], hAlign='CENTER')
            apply_data_table_style(_ls_table, total_row=False)
            _ls_table.setStyle(TableStyle([
                ('TOPPADDING', (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                ('LEFTPADDING', (0, 0), (-1, -1), 4),
                ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ]))
            elements.append(KeepTogether([
                Spacer(1, 12),
                Paragraph('<b>LABOUR SUMMARY</b>', _ls_head),
                _ls_table,
            ]))

        # ---------- 3b. WORK + PAYMENT SUMMARY: stacked, split-proof ----------
        if not is_mistri:
            elements.extend(_summary_flowables(st, labour, styles, font_name))

        # ---------- 4. SETTLEMENTS IN RANGE ----------
        if st['settlements']:
            elements.append(Spacer(1, 10))
            elements.append(Paragraph('<b>Settlements in this period</b>', _wrapped_style('SettleHead', fontSize=9.5, leading=12, textColor=BRAND_DARK)))
            s_data = [
                [
                    Paragraph('<b>Date</b>', styles['header']),
                    Paragraph('<b>Period</b>', styles['header']),
                    Paragraph('<b>Cash Paid (Rs.)</b>', styles['header_r']),
                    Paragraph('<b>New Old Balance (Rs.)</b>', styles['header_r']),
                ]
            ]
            for s in st['settlements']:
                s_data.append([
                    Paragraph(s.settlement_date.strftime('%d-%b-%Y'), styles['body']),
                    Paragraph(f"{s.period_start:%d-%b} to {s.period_end:%d-%b}", styles['body']),
                    Paragraph(f"{format_inr(s.cash_paid, 2)}", styles['body_r']),
                    Paragraph(f"{format_inr(s.final_old_balance, 2)}", styles['body_r']),
                ])
            s_table = Table(s_data, repeatRows=1, colWidths=[34 * mm, 44 * mm, 56 * mm, 58 * mm])
            apply_data_table_style(s_table, total_row=False)
            elements.append(s_table)

        total_salary += st['total_salary']
        total_advance += st['advance_total']
        total_opening += st['old_balance']
        total_final += st['final_amount']

        if i < len(statements) - 1:
            elements.append(Spacer(1, 22))
            elements.append(PageBreak())

    if include_grand_summary:
        grand_cards = build_summary_cards(
            [
                {'label': 'Total Salary', 'value': f"{format_inr(total_salary, 2)}", 'color': '#0f766e'},
                {'label': 'Total Advance', 'value': f"{format_inr(total_advance, 2)}", 'color': '#dc2626'},
                {'label': 'Total Old Balance', 'value': f"{format_inr(total_opening, 2)}", 'color': '#b45309'},
                {
                    'label': 'Total Final Amount',
                    'value': (
                        f"{format_inr(total_final, 2)}"
                        if total_final >= 0 else f"Outstanding {format_inr(abs(total_final), 2)}"
                    ),
                    'color': '#dc2626' if total_final < 0 else '#059669',
                },
            ],
            font_name=font_name,
        )
        elements.append(Spacer(1, 10))
        elements.append(Paragraph('<b>GRAND SUMMARY — All Labour</b>', _wrapped_style('GrandHead', fontSize=9.5, leading=12, textColor=BRAND_DARK)))
        elements.append(grand_cards)

    elements.extend(build_thankyou_note(
        "Books prepared from the labour ledger. For any query, contact us.",
        font_name=font_name,
    ))

    finish_document(document, elements, font_name=font_name)
    buffer.seek(0)

    response = HttpResponse(buffer, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
