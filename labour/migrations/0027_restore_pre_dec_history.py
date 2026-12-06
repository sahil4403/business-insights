import datetime

from django.db import migrations


TRIP_RATE_CHANGE_DATE = datetime.date(2026, 12, 1)


def restore_history(apps, schema_editor):
    """Dec 2026 se pehle ke groups ka total wapas recorded rate par lao.

    0025 ne purane tractor groups ke totals per-person formula se
    recompute kar diye the. History freeze: total = trip_count × rate
    (jaisa save() hamesha karta tha).
    """
    LabourTripGroup = apps.get_model('labour', 'LabourTripGroup')
    groups = LabourTripGroup.objects.filter(
        load_type='', date__lt=TRIP_RATE_CHANGE_DATE,
    ).exclude(trip_count__isnull=True)
    for group in groups.iterator():
        total = group.trip_count * group.rate_per_trip
        if total != group.total_amount:
            LabourTripGroup.objects.filter(pk=group.pk).update(
                total_amount=total
            )


def reverse_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('labour', '0026_jcb_trip_rate'),
    ]

    operations = [
        migrations.RunPython(restore_history, reverse_noop),
    ]
