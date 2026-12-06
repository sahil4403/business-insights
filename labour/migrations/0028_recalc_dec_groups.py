import datetime
from decimal import Decimal

from django.db import migrations


TRIP_RATE_CHANGE_DATE = datetime.date(2026, 12, 1)
JCB_TRACTOR_TRIP_RATE = Decimal('150')


def recalc_new_rule_groups(apps, schema_editor):
    """Dec 2026+ ke non-load groups ka total naye per-person rule se set karo.

    Pehle ke groups history hain — unhe chhoda nahi jata.
    """
    LabourTripGroup = apps.get_model('labour', 'LabourTripGroup')
    groups = LabourTripGroup.objects.filter(
        load_type='', date__gte=TRIP_RATE_CHANGE_DATE,
    ).prefetch_related('labourers')
    for group in groups:
        members = list(group.labourers.all())
        if not members:
            continue
        crew = {}
        for member in members:
            crew.setdefault(member.person_id or ('l', member.pk), member)
        people = list(crew.values())
        n = len(people)
        if group.fill_type == 'JCB':
            total = group.trip_count * JCB_TRACTOR_TRIP_RATE
        elif all(member.category == 'TRACTOR' for member in people):
            total = sum(
                (
                    (group.trip_count * member.trip_rate) / n
                    for member in people
                ),
                Decimal('0'),
            )
        else:
            continue
        total = total.quantize(Decimal('0.01'))
        if total != group.total_amount:
            LabourTripGroup.objects.filter(pk=group.pk).update(
                total_amount=total
            )


def reverse_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('labour', '0027_restore_pre_dec_history'),
    ]

    operations = [
        migrations.RunPython(recalc_new_rule_groups, reverse_noop),
    ]
