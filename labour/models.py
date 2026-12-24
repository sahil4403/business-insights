from datetime import date
from decimal import Decimal
from core.money import format_inr, EXCEL_INR_FORMAT_2, EXCEL_INR_FORMAT_0, EXCEL_NUMBER_FORMAT_2, EXCEL_NUMBER_FORMAT_0

from django.conf import settings
from django.db import models
from master_data.models import LabourType


# Per-person / JCB Rs.150 rate rule sirf is date se lagu.
# Isse pehle ke groups ka amount recorded total se hi split hota hai.
TRIP_RATE_CHANGE_DATE = date(2026, 12, 1)


class LabourPerson(models.Model):
    """One real person, shared by section-specific Labour records.

    A person may have a Tractor record and a Mistri Helper record (same human).
    Linked records share one advance pool, one outstanding balance and one
    settlement chain. Linking is always confirmed by the owner — never
    auto-merged by name.
    """
    name = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.name or f'Person #{self.pk}'


class Labour(models.Model):
    STATUS_CHOICES = [
        ('ACTIVE', 'Active'),
        ('INACTIVE', 'Inactive'),
    ]

    CATEGORY_CHOICES = [
        ('TRACTOR', 'Tractor'),
        ('HYVA_DRIVER', 'Hyva Driver'),
        ('JCB_OPERATOR', 'JCB Operator'),
        ('MISTRI', 'Mistri'),
    ]

    # Sub-category for MISTRI — distinguishes the Mistri himself (fixed Rs.800)
    # from his Helper/Labour (variable base daily rate).
    MISTRI_SUB_CATEGORY_CHOICES = [
        ('MISTRI', 'Mistri'),
        ('HELPER', 'Mistri Helper (Labour)'),
    ]

    category = models.CharField(
        max_length=30,
        choices=CATEGORY_CHOICES,
        default='TRACTOR',
        help_text="Worker category — Tractor (driver+labour), Hyva Driver, JCB Operator or Mistri (incl. labour)"
    )

    sub_category = models.CharField(
        max_length=20,
        choices=MISTRI_SUB_CATEGORY_CHOICES,
        blank=True,
        default='',
        help_text="For Mistri category — Mistri (fixed Rs.800/day) or Mistri Helper/Labour (variable base rate)"
    )

    name = models.CharField(
        max_length=200
    )

    mobile = models.CharField(
        max_length=15,
        blank=True
    )

    joining_date = models.DateField(
        null=True,
        blank=True
    )

    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default='ACTIVE'
    )

    description = models.TextField(
        blank=True
    )

    is_active = models.BooleanField(
        default=True
    )

    is_driver = models.BooleanField(
        default=False,
        help_text="Mark if this labour also gets Driver Payment"
    )

    is_vendor = models.BooleanField(
        default=False,
        help_text="Auto-created placeholder for a vendor's own driver "
                  "(<Customer> Driver). Hidden from daily labour lists so "
                  "no advances/payments are tracked for it."
    )

    is_one_day = models.BooleanField(
        default=False,
        help_text="One-day driver via Trips quick-add. Hidden from Labour "
                  "section (lists, counts, pickers); lives only in Trips."
    )

    person = models.ForeignKey(
        LabourPerson,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='labours',
        help_text="Same real person ka doosra section record (link group). "
                  "Linked records share advance, outstanding aur settlement.",
    )

    base_daily_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('500'),
        help_text="Base daily rate (Rozi full day). One & Half = 1.5x, Half = 0.5x"
    )

    trip_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('500'),
        help_text="Per-trip earning rate (Tractor trips). Har banda apne rate se kamata hai"
    )

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='operator_labour',
        help_text="Linked login for restricted operator mode — operator sees only his own page"
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def current_old_balance(self):
        from . import person_service
        return person_service.old_balance_amount(self)


class LabourTypeAssignment(models.Model):
    PAYMENT_BASIS_CHOICES = [
        ('DAILY', 'Daily'),
        ('MONTHLY', 'Monthly'),
    ]

    labour = models.ForeignKey(
        Labour,
        on_delete=models.PROTECT,
        related_name='type_assignments'
    )

    labour_type = models.ForeignKey(
        LabourType,
        on_delete=models.PROTECT,
        related_name='assignments'
    )

    payment_basis = models.CharField(
        max_length=10,
        choices=PAYMENT_BASIS_CHOICES
    )

    effective_from = models.DateField(
        null=True,
        blank=True
    )

    effective_to = models.DateField(
        null=True,
        blank=True
    )

    is_active = models.BooleanField(
        default=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    def clean(self):
        from django.core.exceptions import ValidationError

        # Effective date validation
        if (
                self.effective_from
                and self.effective_to
                and self.effective_to < self.effective_from
        ):
            raise ValidationError(
                "Effective To date cannot be earlier than Effective From date."
            )

        # Payment basis must match Labour Type master
        if self.labour_type:
            expected_basis = self.labour_type.payment_basis

            if expected_basis != self.payment_basis:
                raise ValidationError(
                    f"{self.labour_type.name} must use "
                    f"{expected_basis.lower().replace('_', ' ')} payment basis."
                )

        # Check overlapping active assignments
        if self.labour and self.labour_type:
            assignments = LabourTypeAssignment.objects.filter(
                labour=self.labour,
                labour_type=self.labour_type,
                is_active=True,
            ).exclude(pk=self.pk)

            for assignment in assignments:

                existing_start = assignment.effective_from
                existing_end = assignment.effective_to

                new_start = self.effective_from
                new_end = self.effective_to

                # If either assignment has no start date,
                # date overlap cannot be determined.
                if not existing_start or not new_start:
                    continue

                # Existing assignment has no end date (open-ended)
                if existing_end is None:

                    if new_end is None or new_end >= existing_start:
                        raise ValidationError(
                            "An active assignment for this labour and "
                            "labour type already exists."
                        )

                # Existing assignment has an end date
                else:

                    if new_end is None:

                        if new_start <= existing_end:
                            raise ValidationError(
                                "The assignment dates overlap with "
                                "an existing active assignment."
                            )

                    elif (
                            new_start <= existing_end
                            and new_end >= existing_start
                    ):
                        raise ValidationError(
                            "The assignment dates overlap with "
                            "an existing active assignment."
                        )

    class Meta:
        ordering = ['-effective_from']


    def __str__(self):
        return f"{self.labour.name} - {self.labour_type.name}"

class LabourEarning(models.Model):
    EARNING_TYPE_CHOICES = [
        ('DAILY_WAGE', 'Daily Wage'),
        ('MONTHLY_SALARY', 'Monthly Salary'),
    ]

    labour = models.ForeignKey(
        Labour,
        on_delete=models.PROTECT,
        related_name='earnings'
    )

    earning_type = models.CharField(
        max_length=20,
        choices=EARNING_TYPE_CHOICES
    )

    earning_date = models.DateField()

    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    description = models.TextField(
        blank=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    class Meta:
        ordering = ['-earning_date']

    def __str__(self):
        return f"{self.labour.name} - {self.earning_type} - {self.amount}"

class LabourPayment(models.Model):
    PAYMENT_TYPE_CHOICES = [
        ('ADVANCE', 'Advance'),
        ('SALARY', 'Salary / Settlement'),
    ]

    labour = models.ForeignKey(
        Labour,
        on_delete=models.PROTECT,
        related_name='payments'
    )

    payment_type = models.CharField(
        max_length=20,
        choices=PAYMENT_TYPE_CHOICES
    )

    payment_date = models.DateField()

    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    payment_method = models.ForeignKey(
        'master_data.PaymentMethod',
        on_delete=models.PROTECT,
        related_name='labour_payments'
    )

    reference_number = models.CharField(
        max_length=100,
        blank=True
    )

    description = models.TextField(
        blank=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.amount is not None and self.amount <= 0:
            raise ValidationError(
                "Payment amount must be greater than zero."
            )

        if not self.labour:
            raise ValidationError(
                "Labour is required."
            )

        if not self.payment_method:
            raise ValidationError(
                "Payment method is required."
            )

    class Meta:
        ordering = ['-payment_date']

    def __str__(self):
        return f"{self.labour.name} - {self.payment_type} - {self.amount}"

class LabourSalaryPeriod(models.Model):
    STATUS_CHOICES = [
        ('OPEN', 'Open'),
        ('SETTLED', 'Settled'),
    ]

    labour = models.ForeignKey(
        Labour,
        on_delete=models.PROTECT,
        related_name='salary_periods'
    )

    year = models.PositiveIntegerField()

    month = models.PositiveSmallIntegerField()

    salary_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default='OPEN'
    )

    settled_at = models.DateTimeField(
        null=True,
        blank=True
    )

    description = models.TextField(
        blank=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    @property
    def total_advance(self):
        from django.db.models import Sum
        from calendar import monthrange
        from datetime import date

        start_date = date(self.year, self.month, 1)
        end_date = date(
            self.year,
            self.month,
            monthrange(self.year, self.month)[1]
        )

        total = self.labour.payments.filter(
            payment_type='ADVANCE',
            payment_date__gte=start_date,
            payment_date__lte=end_date,
        ).aggregate(
            total=Sum('amount')
        )['total']

        return total or 0

    @property
    def net_payable(self):
        balance = self.salary_amount - self.total_advance

        return max(balance, 0)

    def __str__(self):
        return f"{self.labour.name} - {self.month}/{self.year}"

    class Meta:
        ordering = ['-year', '-month']
        constraints = [
            models.UniqueConstraint(
                fields=['labour', 'year', 'month'],
                name='unique_labour_salary_period'
            )
        ]


# =========================================================================
# NEW LABOUR FEATURE MODELS — flexible per-trip groups, advances,
# extras, driver payments, old balance & settlement.
# Existing Labour model above is shared (with added is_driver flag).
# =========================================================================


class LabourTripGroup(models.Model):
    """
    One row per "group" of labourers who worked a batch of trips together.
    A single day can have any number of these rows — owner creates a new
    row every time the worker group changes.
    """
    FILL_TYPE_CHOICES = [
        ('HAND', 'Hand'),
        ('JCB', 'JCB'),
    ]

    date = models.DateField()
    trip_count = models.PositiveIntegerField()
    rate_per_trip = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=450,
        help_text="Per-trip rate (default Rs.450)",
    )
    fill_type = models.CharField(
        max_length=10,
        choices=FILL_TYPE_CHOICES,
        default='HAND',
    )
    HYVA_LOAD_CHOICES = [
        ('', '— (Tractor trip)'),
        ('WHITE_HYVA', 'White Sand Hyva'),
        ('FLYASH_HYVA', 'Fly Ash Hyva'),
        ('HALFTON_WHITE', 'Halfton White'),
        ('HALFTON_FLYASH', 'Halfton Fly Ash'),
        ('CRUSHED_HALFTON', 'Crushed Stone Halfton'),
        ('BHARRAN_HYVA', 'Bharran Hyva'),
        ('BHARRAN_HALFTON', 'Bharran Halfton'),
    ]
    HYVA_LOAD_RATES = {
        'WHITE_HYVA': '200',
        'FLYASH_HYVA': '100',
        'HALFTON_WHITE': '100',
        'HALFTON_FLYASH': '100',
        'CRUSHED_HALFTON': '100',
        'BHARRAN_HYVA': '100',
        'BHARRAN_HALFTON': '100',
    }
    JCB_LOAD_RATES = {
        'WHITE_HYVA': '200',
        'FLYASH_HYVA': '50',
        'HALFTON_WHITE': '0',
        'HALFTON_FLYASH': '0',
        'CRUSHED_HALFTON': '0',
        'BHARRAN_HYVA': '50',
        'BHARRAN_HALFTON': '0',
    }
    load_type = models.CharField(
        max_length=20,
        choices=HYVA_LOAD_CHOICES,
        blank=True,
        default='',
        help_text="Hyva load type — sets the per-trip rate automatically",
    )
    total_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        editable=False,
    )
    labourers = models.ManyToManyField(
        Labour,
        related_name='trip_groups',
    )
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', '-id']
        indexes = [models.Index(fields=['date'])]

    def save(self, *args, **kwargs):
        if not getattr(self, '_keep_manual_rate', False):
            if self.fill_type == 'JCB' and self.load_type in self.JCB_LOAD_RATES:
                self.rate_per_trip = Decimal(self.JCB_LOAD_RATES[self.load_type])
            elif self.load_type in self.HYVA_LOAD_RATES:
                self.rate_per_trip = Decimal(self.HYVA_LOAD_RATES[self.load_type])
        self.total_amount = self.trip_count * self.rate_per_trip
        super().save(*args, **kwargs)

    def crew_members(self):
        """Unique real people in this group (linked records = ek hi person)."""
        people = {}
        for member in self.labourers.all():
            key = member.person_id or ('l', member.pk)
            if key not in people:
                people[key] = member
        return list(people.values())

    JCB_TRACTOR_TRIP_RATE = Decimal('150')

    @property
    def has_new_rate_rule(self):
        return self.date >= TRIP_RATE_CHANGE_DATE

    def trip_rate_for(self, labour):
        """Is group me ek labour ka per-trip rate (display/exports).

        - Dec 2026 se pehle — jo rate record hua tha (group ka).
        - Load-type groups (Hyva/JCB flow) — group ka rate.
        - JCB fill wale tractor trips — fixed Rs.150.
        - Hand tractor trips — labour ke profile ka trip_rate (500/450).
        """
        if not self.has_new_rate_rule or self.load_type:
            return self.rate_per_trip
        if self.fill_type == 'JCB':
            return self.JCB_TRACTOR_TRIP_RATE
        rate = getattr(labour, 'trip_rate', None)
        return rate if rate is not None else Decimal('0')

    def amount_for(self, labour):
        """Is group se ek labour ki kamai.

        Dec 2026 se:  trip_count × rate ÷ crew
        - Load-type groups (Hyva/JCB flow) — group rate barabar split.
        - Tractor trips — per-person rate (Hand 500/450, JCB fixed 150).
        Pehle ke groups — recorded total ÷ unique crew (history freeze).
        """
        if self.load_type:
            n = self.labourers.count()
            return (self.total_amount / n) if n else Decimal('0')
        if not self.has_new_rate_rule:
            crew = self.crew_members()
            if not crew:
                return Decimal('0')
            return (self.total_amount / len(crew)).quantize(Decimal('0.01'))
        if self.fill_type == 'JCB':
            crew = self.crew_members()
            if not crew:
                return Decimal('0')
            share = (self.trip_count * self.JCB_TRACTOR_TRIP_RATE) / len(crew)
            return share.quantize(Decimal('0.01'))
        if getattr(labour, 'category', '') != 'TRACTOR':
            n = self.labourers.count()
            return (self.total_amount / n) if n else Decimal('0')
        rate = getattr(labour, 'trip_rate', None)
        if rate is None:
            return Decimal('0')
        crew = self.crew_members()
        if not crew:
            return Decimal('0')
        share = (self.trip_count * rate) / len(crew)
        return share.quantize(Decimal('0.01'))

    def recalc_total(self, save=True):
        """Total = unique people ke individual shares ka sum."""
        if self.load_type:
            total = self.trip_count * self.rate_per_trip
        else:
            total = sum(
                (self.amount_for(l) for l in self.crew_members()),
                Decimal('0'),
            )
        self.total_amount = total
        if save and self.pk:
            super().save(update_fields=['total_amount'])
        return total

    def __str__(self):
        names = ', '.join(self.labourers.values_list('name', flat=True)[:3])
        return f"{self.date} · {self.trip_count} trips · {names}"

    @property
    def load_label(self):
        if not self.load_type:
            return ''
        return dict(self.HYVA_LOAD_CHOICES).get(self.load_type, '')

    @property
    def per_labour_share(self):
        n = self.labourers.count()
        if not n:
            return Decimal('0')
        return self.total_amount / n

    @property
    def mixed_trip_rates(self):
        """Tractor members ke trip rates alag-alag hain?"""
        if not self.has_new_rate_rule:
            return False
        if self.load_type or self.fill_type == 'JCB':
            return False
        rates = {
            l.trip_rate
            for l in self.labourers.all()
            if l.category == 'TRACTOR'
        }
        return len(rates) > 1


class LabourExtraPayment(models.Model):
    """Optional extra work payment (variable bonus)."""
    labour = models.ForeignKey(
        Labour,
        on_delete=models.CASCADE,
        related_name='extra_payments',
    )
    date = models.DateField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']
        indexes = [models.Index(fields=['labour', 'date'])]

    def __str__(self):
        return f"{self.labour.name} · {self.date} · {format_inr(self.amount)}"


class LabourMinimumEarning(models.Model):
    """Per-role minimum trip earning threshold for daily Bhatta rule.

    When Bhatta is ticked and the worker's total trip earning for that day is
    below this amount, only Bhatta is paid for that day. Defaults to Rs.200 for
    Hyva Driver and JCB Operator; editable only by the owner.
    """

    category = models.CharField(
        max_length=30,
        choices=Labour.CATEGORY_CHOICES,
        unique=True,
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('200'),
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['category']

    def __str__(self):
        return f"{self.get_category_display()} · {format_inr(self.amount)}"


class LabourAdvance(models.Model):
    """Daily cash advance (only created if advance was actually taken)."""
    labour = models.ForeignKey(
        Labour,
        on_delete=models.CASCADE,
        related_name='advances',
    )
    date = models.DateField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']
        indexes = [models.Index(fields=['labour', 'date'])]
        constraints = [
            models.UniqueConstraint(
                fields=['labour', 'date'],
                name='unique_advance_per_labour_per_day',
            )
        ]

    def __str__(self):
        return f"{self.labour.name} · {self.date} · {format_inr(self.amount)}"


class LabourHoliday(models.Model):
    """Marked holiday/leave day — record only (Rs 0, no pay impact)."""
    labour = models.ForeignKey(
        Labour,
        on_delete=models.CASCADE,
        related_name='holidays',
    )
    date = models.DateField()
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['labour', 'date'],
                name='unique_holiday_per_labour_per_day',
            )
        ]

    def __str__(self):
        return f"{self.labour.name} · {self.date} · Holiday"


class LabourRozi(models.Model):
    """Daily rozi (wages) for a labourer — full / one-and-half / half day.

    For Mistri category: FIXED rates Rs.800 / Rs.1200 / Rs.400.
    For other categories: base_daily_rate × multiplier.
    """

    DAY_TYPE_CHOICES = [
        ('FULL', 'Full Day'),
        ('ONE_HALF', 'One & Half Day'),
        ('HALF', 'Half Day'),
    ]
    DAY_MULTIPLIER = {
        'FULL': Decimal('1.0'),
        'ONE_HALF': Decimal('1.5'),
        'HALF': Decimal('0.5'),
    }

    # Mistri fixed rates (overrides base_daily_rate)
    MISTRI_RATES = {
        'FULL': Decimal('800'),
        'ONE_HALF': Decimal('1200'),
        'HALF': Decimal('400'),
    }

    labour = models.ForeignKey(
        Labour,
        on_delete=models.CASCADE,
        related_name='rozis',
    )
    date = models.DateField()
    day_type = models.CharField(
        max_length=10,
        choices=DAY_TYPE_CHOICES,
        default='FULL',
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']
        indexes = [models.Index(fields=['labour', 'date'])]

    def save(self, *args, **kwargs):
        if self.day_type in self.DAY_MULTIPLIER:
            if self.labour.category == 'MISTRI' and self.labour.sub_category == 'MISTRI':
                self.amount = self.MISTRI_RATES[self.day_type]
            else:
                self.amount = (
                    self.labour.base_daily_rate * self.DAY_MULTIPLIER[self.day_type]
                )
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.labour.name} · {self.date} · {format_inr(self.amount)}"


class LabourDriverPayment(models.Model):
    """Manual driver payment for a settlement period (labour.is_driver=True)."""
    labour = models.ForeignKey(
        Labour,
        on_delete=models.CASCADE,
        related_name='driver_payments',
    )
    period_start = models.DateField()
    period_end = models.DateField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-period_end', '-id']
        indexes = [models.Index(fields=['labour', 'period_start'])]

    def __str__(self):
        return f"{self.labour.name} driver · {self.period_start}→{self.period_end} · {format_inr(self.amount)}"


class LabourOldBalance(models.Model):
    """
    Running outstanding balance owed BY the labour TO the owner.
    Positive = labour still owes owner.
    """
    labour = models.OneToOneField(
        Labour,
        on_delete=models.CASCADE,
        related_name='old_balance',
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
    )
    last_updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.labour.name} old balance {format_inr(self.amount)}"


class LabourSettlement(models.Model):
    """Settlement record. Snapshot of totals + owner-entered deductions."""
    labour = models.ForeignKey(
        Labour,
        on_delete=models.CASCADE,
        related_name='settlements',
    )
    settlement_date = models.DateField()
    period_start = models.DateField()
    period_end = models.DateField()

    # Calculated snapshots
    total_salary = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text="Trip shares + extras + driver payment",
    )
    total_advance = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
    )
    net_payable = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text="total_salary - total_advance",
    )
    old_balance_before = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
    )

    # Owner-entered
    old_balance_deducted = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
    )
    cash_paid = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
    )

    # Calculated: old_balance_before - net_payable - old_balance_deducted + cash_paid
    # (positive final = labour still owes owner; negative = owner owes labour).
    final_old_balance = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
    )

    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-settlement_date', '-id']
        indexes = [models.Index(fields=['labour', 'settlement_date'])]

    def __str__(self):
        return f"{self.labour.name} settle {self.settlement_date}"

    def recalculate(self):
        """Recompute all calculated fields (person-aware for linked records)."""
        from . import person_service

        totals = person_service.salary_totals(
            self.labour, self.period_start, self.period_end
        )
        self.total_salary = totals['total_salary']
        self.total_advance = totals['advance_total']
        self.net_payable = self.total_salary - self.total_advance
        # Period earning owner ko deni hai → old dues ghat-te hain;
        # cash owner ne diya → dues badhte hain.
        self.final_old_balance = (
            self.old_balance_before - self.net_payable
            - self.old_balance_deducted + self.cash_paid
        )
        return self

