from django.db import migrations
from django.db.models import Q


def add_dust_material(apps, schema_editor):
    Material = apps.get_model('master_data', 'Material')
    mat = Material.objects.filter(Q(name__iexact='Dust') | Q(code='DUST')).first()
    if mat:
        if not mat.is_active:
            mat.is_active = True
            mat.save(update_fields=['is_active'])
        return
    Material.objects.create(
        code='DUST',
        name='Dust',
        unit='TRIP',
        is_active=True,
    )


def remove_dust_material(apps, schema_editor):
    Material = apps.get_model('master_data', 'Material')
    Material.objects.filter(code='DUST', name__iexact='Dust').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('master_data', '0008_material'),
    ]

    operations = [
        migrations.RunPython(add_dust_material, remove_dust_material),
    ]
