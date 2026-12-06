import datetime
from decimal import Decimal

from django.db import migrations


JCB_TRACTOR_TRIP_RATE = Decimal('150')
TRIP_RATE_CHANGE_DATE = datetime.date(2026, 12, 1)


def apply_jcb_trip_rate(apps, schema_editor):
    """JCB fill wale tractor trips ka rate ₹150 — sirf Dec 2026 se.

    Dec se pehle ke records history hain — unka rate/amount nahi chhedna.
    """
    LabourTripGroup = apps.get_model('labour', 'LabourTripGroup')
    groups = LabourTripGroup.objects.filter(
        load_type='', fill_type='JCB', date__gte=TRIP_RATE_CHANGE_DATE,
    ).exclude(trip_count__isnull=True)
    for group in groups.iterator():
        total = group.trip_count * JCB_TRACTOR_TRIP_RATE
        LabourTripGroup.objects.filter(pk=group.pk).update(
            rate_per_trip=JCB_TRACTOR_TRIP_RATE,
            total_amount=total,
        )


def reverse_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('labour', '0025_per_person_trip_rates'),
    ]

    operations = [
        migrations.RunPython(apply_jcb_trip_rate, reverse_noop),
    ]
