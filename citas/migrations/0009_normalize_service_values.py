from django.db import migrations


SERVICE_CODES = {
    'fisioterapia': 'FISIOTERAPIA',
    'psicología': 'PSICOLOGIA',
    'psicologia': 'PSICOLOGIA',
    'medicina general': 'MEDICINA_GENERAL',
    'nutrición': 'NUTRICION',
    'nutricion': 'NUTRICION',
    'neurología': 'NEUROLOGIA',
    'neurologia': 'NEUROLOGIA',
}


def normalize_service_values(apps, schema_editor):
    Especialista = apps.get_model('citas', 'Especialista')
    Cita = apps.get_model('citas', 'Cita')

    for especialista in Especialista.objects.exclude(especialidad=''):
        codigo = SERVICE_CODES.get(especialista.especialidad.strip().casefold())
        if codigo and especialista.especialidad != codigo:
            especialista.especialidad = codigo
            especialista.save(update_fields=['especialidad'])

    for cita in Cita.objects.exclude(motivo=''):
        codigo = SERVICE_CODES.get(cita.motivo.strip().casefold())
        if codigo and cita.motivo != codigo:
            cita.motivo = codigo
            cita.save(update_fields=['motivo'])


class Migration(migrations.Migration):

    dependencies = [
        ('citas', '0008_cita_cancelada_en_cita_cancelada_por_and_more'),
    ]

    operations = [
        migrations.RunPython(normalize_service_values, migrations.RunPython.noop),
    ]
