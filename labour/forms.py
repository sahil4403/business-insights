from decimal import Decimal
from core.money import format_inr, EXCEL_INR_FORMAT_2, EXCEL_INR_FORMAT_0, EXCEL_NUMBER_FORMAT_2, EXCEL_NUMBER_FORMAT_0

from django import forms
from django.utils import timezone

from .models import (
    Labour,
    LabourTripGroup,
    LabourExtraPayment,
    LabourAdvance,
    LabourDriverPayment,
    LabourSettlement,
    LabourRozi,
)


class DateInput(forms.DateInput):
    input_type = 'date'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.attrs.setdefault('class', 'input')


class LabourForm(forms.ModelForm):
    class Meta:
        model = Labour
        fields = ['name', 'category', 'sub_category', 'base_daily_rate',
                  'trip_rate', 'is_driver']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'input',
                'placeholder': 'Labour full name',
            }),
            'category': forms.Select(attrs={
                'class': 'input',
                'id': 'id_category',
            }),
            'sub_category': forms.Select(attrs={
                'class': 'input',
                'id': 'id_sub_category',
            }),
            'base_daily_rate': forms.NumberInput(attrs={
                'class': 'input',
                'min': 0,
                'step': '0.01',
                'placeholder': 'Full day rate (Rs.)',
            }),
            'trip_rate': forms.NumberInput(attrs={
                'class': 'input',
                'min': 0,
                'step': '0.01',
                'placeholder': 'Per trip rate (Rs.)',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # sub_category stays hidden unless category is MISTRI (toggled by JS)
        self.fields['sub_category'].required = False
        self.fields['base_daily_rate'].required = False
        self.fields['trip_rate'].required = False
        if self.instance and self.instance.pk and self.instance.category != 'MISTRI':
            self.fields['sub_category'].widget.attrs['disabled'] = True

    def clean_trip_rate(self):
        value = self.cleaned_data.get('trip_rate')
        if value is not None:
            return value
        if self.instance and self.instance.pk:
            return self.instance.trip_rate
        return Decimal('500')

    def save(self, commit=True):
        instance = super().save(commit=False)
        if instance.base_daily_rate is None:
            instance.base_daily_rate = instance._meta.get_field('base_daily_rate').default
        if instance.category == 'HYVA_DRIVER':
            instance.is_driver = True
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class LabourTripGroupForm(forms.ModelForm):
    """Form for adding a new trip-group entry."""

    RATE_CHOICES = [100, 400, 450, 500]

    rate_preset = forms.ChoiceField(
        choices=[('', 'Custom')] + [(str(r), f'{format_inr(r)}') for r in RATE_CHOICES],
        required=False,
        widget=forms.Select(attrs={
            'class': 'input',
            'id': 'rate-preset',
        }),
    )

    class Meta:
        model = LabourTripGroup
        fields = ['date', 'trip_count', 'rate_per_trip', 'fill_type', 'labourers', 'note']
        widgets = {
            'date': DateInput(),
            'trip_count': forms.NumberInput(attrs={
                'class': 'input',
                'min': 1,
                'placeholder': 'No. of trips',
            }),
            'rate_per_trip': forms.NumberInput(attrs={
                'class': 'input',
                'min': 0,
                'step': '0.01',
                'id': 'rate-input',
            }),
            'fill_type': forms.Select(attrs={'class': 'input'}),
            'note': forms.Textarea(attrs={
                'class': 'input',
                'rows': 2,
                'placeholder': 'Optional note (e.g. material, location)',
            }),
        }
        labels = {
            'trip_count': 'Trip Count',
            'rate_per_trip': 'Rate per Trip (Rs.)',
            'trip_rate': 'Trip Rate (Rs./trip)',
        }

    def __init__(self, *args, category=None, keep_labourers=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['date'].initial = timezone.localdate()
        # Tractor entries ab per-person `Labour.trip_rate` se calculate hote
        # hain — group ka single rate form se nahi aata.
        self.fields['rate_per_trip'].required = False
        self.fields['labourers'].widget.attrs.update({
            'class': 'labour-multiselect',
            'size': 6,
        })
        qs = Labour.objects.filter(is_active=True).exclude(is_vendor=True).exclude(is_one_day=True)
        if category:
            qs = qs.filter(category=category)
        if keep_labourers:
            qs = qs | Labour.objects.filter(pk__in=keep_labourers)
        self.fields['labourers'].queryset = qs.distinct().order_by('name')
        # ensure labourers checkbox list has class
        self.fields['labourers'].widget.attrs.setdefault('data-searchable', '1')

    def clean_rate_per_trip(self):
        from decimal import Decimal
        if 'rate_per_trip' in self.data:
            return self.cleaned_data.get('rate_per_trip') or Decimal('500')
        if self.instance and self.instance.pk:
            return self.instance.rate_per_trip
        if self.cleaned_data.get('fill_type') == 'JCB':
            return Decimal('150')
        return Decimal('500')


class LabourHyvaTripForm(forms.Form):
    """Hyva Driver trip entry.

    Supports MULTIPLE load types on one day — the user adds rows, each row
    being a (load type, trip count) line. Each line becomes its own
    LabourTripGroup on save (one group per load type, shared date+workers),
    plus an optional daily bhatta (Rs.200) per selected labourer.

    The repeating rows are parsed in the view; this form validates the
    shared fields (date, labourers, bhatta, note).
    """

    BHATTA_AMOUNT = 200

    date = forms.DateField(
        widget=DateInput(),
        label='Date',
    )
    labourers = forms.ModelMultipleChoiceField(
        queryset=Labour.objects.none(),
        label='Hyva Drivers',
    )
    bhatta = forms.BooleanField(
        required=False,
        label=f'Bhatta ({format_inr(BHATTA_AMOUNT)}/day per labour)',
        help_text='Daily allowance — chaahithe ek behatta lagana ho toh check karo',
    )
    note = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'input',
            'rows': 2,
            'placeholder': 'Optional note (material, location)',
        }),
        label='Note (optional)',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['date'].initial = timezone.localdate()
        self.fields['labourers'].queryset = Labour.objects.filter(
            category='HYVA_DRIVER', is_active=True
        ).exclude(is_vendor=True).exclude(is_one_day=True).order_by('name')


class LabourJcbTripForm(forms.Form):
    """JCB Operator loading entry.

    Same multi-load-line flow as Hyva (each line becomes its own
    LabourTripGroup sharing date+workers), but with JCB loading rates
    and an optional daily bhatta (Rs.200) per selected operator.
    """

    BHATTA_AMOUNT = 200

    JCB_LOAD_RATES = LabourTripGroup.JCB_LOAD_RATES

    date = forms.DateField(
        widget=DateInput(),
        label='Date',
    )
    labourers = forms.ModelMultipleChoiceField(
        queryset=Labour.objects.none(),
        label='JCB Operators',
    )
    bhatta = forms.BooleanField(
        required=False,
        label=f'Bhatta ({format_inr(BHATTA_AMOUNT)}/day per operator)',
        help_text='Daily allowance — chaahithe ek behatta lagana ho toh check karo',
    )
    advance = forms.DecimalField(
        required=False,
        min_value=0,
        max_digits=12,
        decimal_places=2,
        label='Advance (Rs. per operator, optional)',
        help_text='Ussi din ka advance — har selected operator ko itna advance save hoga',
        widget=forms.NumberInput(attrs={
            'class': 'input',
            'min': 0,
            'step': '0.01',
            'placeholder': 'Advance Rs. (optional)',
        }),
    )
    note = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'input',
            'rows': 2,
            'placeholder': 'Optional note (site, location)',
        }),
        label='Note (optional)',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['date'].initial = timezone.localdate()
        self.fields['labourers'].queryset = Labour.objects.filter(
            category='JCB_OPERATOR', is_active=True
        ).exclude(is_vendor=True).exclude(is_one_day=True).order_by('name')


class LabourExtraPaymentForm(forms.ModelForm):
    class Meta:
        model = LabourExtraPayment
        fields = ['labour', 'date', 'amount', 'note']
        widgets = {
            'labour': forms.Select(attrs={'class': 'input'}),
            'date': DateInput(),
            'amount': forms.NumberInput(attrs={
                'class': 'input',
                'min': 0,
                'step': '0.01',
                'placeholder': 'Amount in Rs.',
            }),
            'note': forms.TextInput(attrs={
                'class': 'input',
                'placeholder': 'What was the extra work? (optional)',
            }),
        }

    def __init__(self, *args, labour=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['date'].initial = timezone.localdate()
        self.fields['labour'].queryset = Labour.objects.filter(is_active=True).exclude(is_vendor=True).exclude(is_one_day=True).order_by('name')
        if labour is not None:
            self.fields['labour'].initial = labour
            self.fields['labour'].disabled = True


class LabourAdvanceForm(forms.ModelForm):
    """Single-labour advance form."""
    class Meta:
        model = LabourAdvance
        fields = ['labour', 'date', 'amount', 'note']
        widgets = {
            'labour': forms.Select(attrs={'class': 'input'}),
            'date': DateInput(),
            'amount': forms.NumberInput(attrs={
                'class': 'input',
                'min': 0,
                'step': '0.01',
                'placeholder': 'Advance amount',
            }),
            'note': forms.TextInput(attrs={
                'class': 'input',
                'placeholder': 'Note (optional)',
            }),
        }

    def __init__(self, *args, labour=None, allow_duplicate_date=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.allow_duplicate_date = allow_duplicate_date
        self.fields['date'].initial = timezone.localdate()
        self.fields['labour'].queryset = Labour.objects.filter(is_active=True).exclude(is_vendor=True).exclude(is_one_day=True).order_by('name')
        if labour is not None:
            self.fields['labour'].initial = labour
            self.fields['labour'].disabled = True

    def clean(self):
        cleaned = super().clean()
        # Same-date advance view me ADD hota hai (person_service.add_advance),
        # isliye create form par unique-date/constraint check skip karo.
        if getattr(self, 'allow_duplicate_date', False):
            self._validate_unique = False
            self._validate_constraints = False
        return cleaned


class LabourAdvanceMultiForm(forms.Form):
    """
    Quick multi-entry form: one date, list of (labour, amount) rows.
    Handled as a formset of (labour_id, amount) pairs in the view.
    """
    date = forms.DateField(widget=DateInput())


class LabourDriverPaymentForm(forms.ModelForm):
    class Meta:
        model = LabourDriverPayment
        fields = ['labour', 'period_start', 'period_end', 'amount', 'note']
        widgets = {
            'labour': forms.Select(attrs={'class': 'input'}),
            'period_start': DateInput(),
            'period_end': DateInput(),
            'amount': forms.NumberInput(attrs={
                'class': 'input',
                'min': 0,
                'step': '0.01',
                'placeholder': 'Driver payment amount',
            }),
            'note': forms.TextInput(attrs={
                'class': 'input',
                'placeholder': 'Note (optional)',
            }),
        }

    def __init__(self, *args, labour=None, **kwargs):
        super().__init__(*args, **kwargs)
        today = timezone.localdate()
        self.fields['period_end'].initial = today
        # period start default = first of current month
        self.fields['period_start'].initial = today.replace(day=1)
        self.fields['labour'].queryset = Labour.objects.filter(is_driver=True, is_active=True).exclude(is_vendor=True).exclude(is_one_day=True).order_by('name')
        if labour is not None:
            self.fields['labour'].initial = labour


class LabourSettlementForm(forms.ModelForm):
    class Meta:
        model = LabourSettlement
        fields = [
            'settlement_date', 'period_start', 'period_end',
            'old_balance_deducted', 'cash_paid', 'note',
        ]
        widgets = {
            'settlement_date': DateInput(),
            'period_start': DateInput(),
            'period_end': DateInput(),
            'old_balance_deducted': forms.NumberInput(attrs={
                'class': 'input',
                'min': 0,
                'step': '0.01',
                'id': 'id_old_balance_deducted',
            }),
            'cash_paid': forms.NumberInput(attrs={
                'class': 'input',
                'min': 0,
                'step': '0.01',
                'id': 'id_cash_paid',
            }),
            'note': forms.Textarea(attrs={
                'class': 'input',
                'rows': 2,
                'placeholder': 'Settlement note (optional)',
            }),
        }

    def __init__(self, *args, labour=None, **kwargs):
        super().__init__(*args, **kwargs)
        today = timezone.localdate()
        given = kwargs.get('initial') or {}
        self.fields['settlement_date'].initial = today
        if 'period_start' not in given:
            self.fields['period_start'].initial = today.replace(day=1)
        if 'period_end' not in given:
            self.fields['period_end'].initial = today


class LabourRoziForm(forms.ModelForm):
    """Add daily rozi — full / one & half / half day.

    Amount is auto-computed from the labourer's base_daily_rate in the model.
    """

    class Meta:
        model = LabourRozi
        fields = ['labour', 'date', 'day_type', 'note']
        widgets = {
            'labour': forms.Select(attrs={'class': 'input'}),
            'date': DateInput(),
            'day_type': forms.Select(attrs={'class': 'input'}),
            'note': forms.TextInput(attrs={
                'class': 'input',
                'placeholder': 'Note (optional)',
            }),
        }
        labels = {
            'labour': 'Labourer',
            'day_type': 'Rozi (Day Type)',
        }

    def __init__(self, *args, labour=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['date'].initial = timezone.localdate()
        self.fields['labour'].queryset = Labour.objects.filter(is_active=True).exclude(is_vendor=True).exclude(is_one_day=True).order_by('name')
        if labour is not None:
            self.fields['labour'].initial = labour
            self.fields['labour'].disabled = True


class LabourMinimumEarningForm(forms.Form):
    hyva_amount = forms.DecimalField(
        label='Hyva Driver minimum trip earning (Rs.)',
        max_digits=12, decimal_places=2, min_value=0,
        widget=forms.NumberInput(attrs={'class': 'input', 'step': '0.01'}),
    )
    jcb_amount = forms.DecimalField(
        label='JCB Operator minimum trip earning (Rs.)',
        max_digits=12, decimal_places=2, min_value=0,
        widget=forms.NumberInput(attrs={'class': 'input', 'step': '0.01'}),
    )
