from django.conf import settings
from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType

from citas.models import NotaClinica


class Command(BaseCommand):
    help = 'Crea los grupos de permisos "Administradores" y "Recepcionistas" si no existen.'

    def handle(self, *args, **options):
        for nombre_grupo in [
            settings.GRUPO_ADMINISTRADORES,
            settings.GRUPO_RECEPCIONISTAS,
            settings.GRUPO_PROFESIONALES_CLINICOS,
        ]:
            grupo, creado = Group.objects.get_or_create(name=nombre_grupo)
            if creado:
                self.stdout.write(self.style.SUCCESS(f'Grupo "{nombre_grupo}" creado.'))
            else:
                self.stdout.write(f'Grupo "{nombre_grupo}" ya existía.')
        tipo_contenido = ContentType.objects.get_for_model(NotaClinica)
        permiso = Permission.objects.get(
            content_type=tipo_contenido, codename='access_clinical_records'
        )
        grupo_clinico = Group.objects.get(name=settings.GRUPO_PROFESIONALES_CLINICOS)
        grupo_clinico.permissions.add(permiso)
