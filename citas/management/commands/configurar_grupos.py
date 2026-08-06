from django.conf import settings
from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group


class Command(BaseCommand):
    help = 'Crea los grupos de permisos "Administradores" y "Recepcionistas" si no existen.'

    def handle(self, *args, **options):
        for nombre_grupo in [settings.GRUPO_ADMINISTRADORES, settings.GRUPO_RECEPCIONISTAS]:
            grupo, creado = Group.objects.get_or_create(name=nombre_grupo)
            if creado:
                self.stdout.write(self.style.SUCCESS(f'Grupo "{nombre_grupo}" creado.'))
            else:
                self.stdout.write(f'Grupo "{nombre_grupo}" ya existía.')
