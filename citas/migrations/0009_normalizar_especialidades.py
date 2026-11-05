from django.db import migrations
import unicodedata


def normalizar_especialidades(apps, schema_editor):
    Especialista = apps.get_model('citas', 'Especialista')
    equivalencias = {
        'FISIO': 'FISIOTERAPIA',
        'FISIOTERAPEUTA': 'FISIOTERAPIA',
        'FISIOTERAPIA': 'FISIOTERAPIA',
        'PSICOLOGIA': 'PSICOLOGIA',
        'PSICOLOGIA_CLINICA': 'PSICOLOGIA',
        'MEDICINA_GENERAL': 'MEDICINA_GENERAL',
        'NUTRICION': 'NUTRICION',
        'NEUROLOGIA': 'NEUROLOGIA',
    }
    for especialista in Especialista.objects.all().iterator():
        valor = unicodedata.normalize('NFKD', especialista.especialidad or '')
        valor = ''.join(
            caracter for caracter in valor
            if not unicodedata.combining(caracter)
        ).strip().upper().replace(' ', '_')
        especialidad = equivalencias.get(valor)
        if especialidad and especialista.especialidad != especialidad:
            Especialista.objects.filter(pk=especialista.pk).update(
                especialidad=especialidad
            )


class Migration(migrations.Migration):
    dependencies = [
        ('citas', '0008_cita_cancelada_en_cita_cancelada_por_and_more'),
    ]

    operations = [
        migrations.RunPython(normalizar_especialidades, migrations.RunPython.noop),
    ]
