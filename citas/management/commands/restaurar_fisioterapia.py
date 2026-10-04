import os
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections

from .backup_fisioterapia import asegurar_permisos_privados


BACKUP_NAME = re.compile(r'^backup-\d{8}-\d{6}$')


class Command(BaseCommand):
    help = (
        'Restaura un snapshot SQLite validado. Detenga primero todos los procesos '
        'de la aplicación.'
    )

    def add_arguments(self, parser):
        parser.add_argument('backup_name', help='Nombre de carpeta backup-AAAAMMDD-HHMMSS.')
        parser.add_argument(
            '--confirmar',
            action='store_true',
            help='Confirma la sustitución de la base de datos configurada.',
        )
        parser.add_argument(
            '--media-destination',
            help='Ruta nueva y vacía donde extraer media/ (nunca sobrescribe archivos).',
        )

    def handle(self, *args, **options):
        name = options['backup_name']
        if not BACKUP_NAME.fullmatch(name):
            raise CommandError('El nombre debe tener el formato backup-AAAAMMDD-HHMMSS.')
        if not options['confirmar']:
            raise CommandError(
                'La restauración sustituye la base de datos. Revise el respaldo y use --confirmar.'
            )

        backup_root = Path(settings.BACKUP_DIR).expanduser().resolve()
        backup_dir = backup_root / name
        if backup_dir.is_symlink() or not backup_dir.is_dir():
            raise CommandError('No se encontró el directorio de respaldo solicitado.')
        if backup_dir.parent != backup_root:
            raise CommandError('El respaldo debe ser un directorio directo de DJANGO_BACKUP_DIR.')

        source_path = backup_dir / 'database.sqlite3'
        if source_path.is_symlink() or not source_path.is_file():
            raise CommandError('El respaldo no contiene database.sqlite3 regular.')
        connection = connections['default']
        if connection.vendor != 'sqlite':
            raise CommandError('La restauración requiere SQLite.')
        database_path = Path(connection.settings_dict['NAME']).expanduser().resolve()
        if not database_path.is_file():
            raise CommandError(f'No existe la base de datos configurada: {database_path}')
        if database_path == source_path.resolve():
            raise CommandError('El respaldo no puede ser la base de datos activa.')

        media_destination = options.get('media_destination')
        if media_destination:
            source_media = backup_dir / 'media'
            if source_media.is_symlink() or not source_media.is_dir():
                raise CommandError('El respaldo no contiene un directorio media válido.')
            destination = Path(media_destination).expanduser().resolve()
            if destination.exists():
                raise CommandError(
                    'La ruta --media-destination ya existe; use una ruta nueva para evitar sobrescrituras.'
                )
            if (
                destination == backup_dir
                or backup_dir in destination.parents
                or destination in backup_dir.parents
                or destination == database_path
            ):
                raise CommandError(
                    'El destino de media no puede solaparse con el respaldo ni con la base de datos.'
                )
        else:
            destination = None

        database_path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary_name = tempfile.mkstemp(
            prefix='.restore-', suffix='.sqlite3', dir=database_path.parent
        )
        os.close(handle)
        temporary_path = Path(temporary_name)
        staged_media = None
        try:
            source = sqlite3.connect(f'{source_path.as_uri()}?mode=ro', uri=True)
            target = sqlite3.connect(str(temporary_path))
            try:
                source.backup(target)
                result = target.execute('PRAGMA integrity_check').fetchone()
                if not result or result[0] != 'ok':
                    raise CommandError('La copia SQLite no superó PRAGMA integrity_check.')
            finally:
                target.close()
                source.close()

            os.chmod(temporary_path, 0o600)
            if destination is not None:
                destination.parent.mkdir(parents=True, exist_ok=True)
                staged_media = Path(tempfile.mkdtemp(
                    prefix='.restore-media-', dir=destination.parent
                ))
                shutil.copytree(
                    source_media, staged_media, symlinks=True, dirs_exist_ok=True
                )
                asegurar_permisos_privados(staged_media)

            if connection.connection is not None:
                active_database = connection.connection.execute(
                    'PRAGMA database_list'
                ).fetchone()[2]
                if active_database and Path(active_database).resolve() == database_path:
                    connection.close()
            wal_path = Path(f'{database_path}-wal')
            if wal_path.exists() and wal_path.stat().st_size:
                raise CommandError(
                    'La base activa tiene un WAL no vacío. Detenga la aplicación y '
                    'ejecute un checkpoint antes de restaurar.'
                )
            os.replace(str(temporary_path), str(database_path))
            if destination is not None:
                os.replace(str(staged_media), str(destination))
                staged_media = None
        except Exception:
            if temporary_path.exists():
                temporary_path.unlink()
            if staged_media is not None and staged_media.exists():
                shutil.rmtree(staged_media)
            raise

        self.stdout.write(self.style.SUCCESS(f'Base restaurada desde {backup_dir}.'))
        if destination is not None:
            self.stdout.write(self.style.SUCCESS(f'Media restaurada en {destination}.'))
