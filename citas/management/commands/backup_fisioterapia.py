import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.utils import timezone


BACKUP_NAME = re.compile(r'^backup-\d{8}-\d{6}$')


def asegurar_permisos_privados(path):
    if os.name == 'nt':
        usuario = subprocess.run(
            ['whoami'], check=True, capture_output=True, text=True
        ).stdout.strip()
        subprocess.run(
            [
                'icacls', str(path), '/inheritance:r', '/grant:r',
                f'{usuario}:(OI)(CI)F',
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    else:
        os.chmod(path, 0o700)


class Command(BaseCommand):
    help = 'Crea un snapshot consistente de la base SQLite y copia el directorio de media.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--retention-days',
            type=int,
            default=settings.BACKUP_RETENTION_DAYS,
            help='Días de retención (0 desactiva la limpieza automática).',
        )

    def handle(self, *args, **options):
        retention_days = options['retention_days']
        if retention_days < 0:
            raise CommandError('--retention-days no puede ser negativo.')
        connection = connections['default']
        if connection.vendor != 'sqlite':
            raise CommandError('Este comando requiere SQLite para garantizar un snapshot consistente.')

        backup_root = Path(settings.BACKUP_DIR).expanduser().resolve()
        media_root = Path(settings.MEDIA_ROOT).expanduser().resolve()
        if (
            backup_root == media_root
            or media_root in backup_root.parents
            or backup_root in media_root.parents
        ):
            raise CommandError('El directorio de respaldos y MEDIA_ROOT no deben solaparse.')
        backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        asegurar_permisos_privados(backup_root)
        stamp = timezone.localtime().strftime('%Y%m%d-%H%M%S')
        final_dir = backup_root / f'backup-{stamp}'
        if final_dir.exists():
            raise CommandError(f'El destino del respaldo ya existe: {final_dir}')

        temp_dir = Path(tempfile.mkdtemp(prefix='.backup-tmp-', dir=backup_root))
        try:
            asegurar_permisos_privados(temp_dir)
            connection.ensure_connection()
            target = sqlite3.connect(str(temp_dir / 'database.sqlite3'))
            try:
                connection.connection.backup(target)
            finally:
                target.close()
            os.chmod(temp_dir / 'database.sqlite3', 0o600)

            if media_root.exists():
                shutil.copytree(media_root, temp_dir / 'media', symlinks=True)
            asegurar_permisos_privados(temp_dir)
            os.replace(str(temp_dir), str(final_dir))
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise

        if retention_days:
            try:
                self._prune(backup_root, timezone.localtime() - timedelta(days=retention_days))
            except OSError as error:
                raise CommandError(
                    f'El respaldo se creó, pero falló la limpieza por retención: {error}'
                ) from error
        self.stdout.write(self.style.SUCCESS(f'Respaldo creado: {final_dir}'))

    def _prune(self, root, cutoff):
        for candidate in root.iterdir():
            if candidate.is_symlink() or not candidate.is_dir() or not BACKUP_NAME.fullmatch(candidate.name):
                continue
            try:
                creado = datetime.strptime(candidate.name, 'backup-%Y%m%d-%H%M%S')
            except ValueError:
                continue
            if timezone.make_aware(creado, timezone.get_current_timezone()) < cutoff:
                shutil.rmtree(candidate)
