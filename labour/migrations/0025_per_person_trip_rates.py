from decimal import Decimal

from django.db import migrations


TRIP_RATE_450_NAMES = ('sammer', 'sameer', 'mehpal')


def apply_per_person_rates(apps, schema_editor):
    Labour = apps.get_model('labour', 'Labour')
    LabourTripGroup = apps.get_model('labour', 'LabourTripGroup')

    # Sammer / Mehpal — fixed ₹450 per trip.
    for needle in TRIP_RATE_450_NAMES:
        Labour.objects.filter(name__icontains=needle).update(
            trip_rate=Decimal('450')
        )

    # Purane tractor groups (load_type blank, sirf TRACTOR members) ka
    # stored total recompute — per-person share = trips × rate ÷ crew,
    # total = unique people ke shares ka sum.
    groups = LabourTripGroup.objects.filter(load_type='').prefetch_related(
        'labourers'
    )
    for group in groups:
        members = list(group.labourers.all())
        if not members or any(m.category != 'TRACTOR' for m in members):
            continue
        crew = {}
        for member in members:
            key = member.person_id or ('l', member.pk)
            crew.setdefault(key, member)
        crew_size = len(crew)
        total = sum(
            (
                (group.trip_count * member.trip_rate) / crew_size
                for member in crew.values()
            ),
            Decimal('0'),
        )
        total = total.quantize(Decimal('0.01'))
        if total != group.total_amount:
            LabourTripGroup.objects.filter(pk=group.pk).update(
                total_amount=total
            )


def reverse_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('labour', '0024_labour_trip_rate'),
    ]

    operations = [
        migrations.RunPython(apply_per_person_rates, reverse_noop),
    ]
