import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('citas', '0002_alter_cita_motivo'),
    ]

    operations = [
        migrations.RenameModel(
            old_name='Terapeuta',
            new_name='Especialista',
        ),
        migrations.RenameField(
            model_name='cita',
            old_name='terapeuta',
            new_name='especialista',
        ),
        migrations.AlterField(
            model_name='cita',
            name='especialista',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name='citas',
                to='citas.especialista',
                verbose_name='Especialista',
            ),
        ),
    ]