import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from django.apps import apps
from django.contrib.auth import get_user_model
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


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


def valor_excel(valor):
    if isinstance(valor, datetime) and timezone.is_aware(valor):
        return timezone.localtime(valor).replace(tzinfo=None)
    if isinstance(valor, Decimal):
        return float(valor)
    return valor


def celda_excel(hoja, valor, encabezado=False):
    celda = WriteOnlyCell(hoja, value=valor_excel(valor))
    if isinstance(valor, str) and valor.startswith(('=', '+', '-', '@')):
        celda.data_type = 's'
    if encabezado:
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor='17324D')
        celda.alignment = Alignment(vertical='center')
    return celda


def ancho_columna_excel(campo, encabezado):
    if campo is None:
        return min(max(len(encabezado) + 2, 14), 36)
    if campo.get_internal_type() in {'DateTimeField', 'DateField'}:
        return 22
    if campo.get_internal_type() == 'TimeField':
        return 12
    if campo.get_internal_type() in {'DecimalField', 'FloatField'}:
        return 16
    if campo.get_internal_type() == 'TextField':
        return 36
    return min(max(len(encabezado) + 2, 14), 36)


def etiqueta_relacion(campo, relacionado):
    if relacionado is None:
        return ''
    if campo.name == 'paciente' and hasattr(relacionado, 'nombres_apellidos'):
        return relacionado.nombres_apellidos
    if campo.name == 'especialista' and hasattr(relacionado, 'nombres'):
        return f'{relacionado.nombres} {relacionado.apellidos}'.strip()
    if campo.name == 'paquete':
        return f'Paquete #{relacionado.pk}'
    if campo.name in {'creado_por', 'cancelada_por', 'registrado_por', 'profesional', 'actor'}:
        nombre = relacionado.get_full_name().strip()
        return nombre or relacionado.get_username()
    return str(relacionado)


def nombre_hoja(modelo, usados):
    nombre = ''.join(
        caracter for caracter in str(modelo._meta.verbose_name_plural).title()
        if caracter not in '[]:*?/\\'
    ).strip()[:31] or 'Datos'
    base = nombre
    sufijo = 2
    while nombre.casefold() in usados:
        marca = f' {sufijo}'
        nombre = f'{base[:31 - len(marca)]}{marca}'
        sufijo += 1
    usados.add(nombre.casefold())
    return nombre


def exportar_datos_excel(ruta):
    libro = Workbook(write_only=True)
    usados = set()
    resumen = []
    modelos = list(apps.get_app_config('citas').get_models())

    for modelo in modelos:
        hoja = libro.create_sheet(title=nombre_hoja(modelo, usados))
        hoja.freeze_panes = 'A2'
        campos = list(modelo._meta.concrete_fields)
        muchos_a_muchos = list(modelo._meta.many_to_many)

        encabezados = []
        campos_encabezado = []
        for campo in campos:
            etiqueta = str(campo.verbose_name)
            if campo.many_to_one:
                encabezados.append(etiqueta)
                campos_encabezado.append(campo)
            elif campo.choices:
                encabezados.extend([f'{etiqueta} (código)', etiqueta])
                campos_encabezado.extend([campo, campo])
            else:
                encabezados.append(etiqueta)
                campos_encabezado.append(campo)
        encabezados.extend(str(campo.verbose_name) for campo in muchos_a_muchos)
        campos_encabezado.extend([None] * len(muchos_a_muchos))
        es_hoja_citas = modelo.__name__ == 'Cita'
        if es_hoja_citas:
            encabezados.append('Saldo pendiente')
            campos_encabezado.append(None)
        hoja.append([celda_excel(hoja, nombre, encabezado=True) for nombre in encabezados])

        queryset = modelo._default_manager.all()
        relaciones = [campo.name for campo in campos if campo.many_to_one]
        if relaciones:
            queryset = queryset.select_related(*relaciones)
        if muchos_a_muchos:
            queryset = queryset.prefetch_related(
                *(campo.name for campo in muchos_a_muchos)
            )

        total = 0
        for objeto in queryset.iterator(chunk_size=500):
            fila = []
            paquete = (
                objeto.paquete
                if es_hoja_citas and objeto.paquete_id
                else None
            )
            for campo in campos:
                valor = campo.value_from_object(objeto)
                if paquete is not None and campo.name == 'monto_total':
                    valor = paquete.precio_paquete
                elif paquete is not None and campo.name == 'monto_pagado':
                    valor = paquete.monto_pagado
                elif paquete is not None and campo.name == 'estado_pago':
                    valor = paquete.estado_pago

                if campo.many_to_one:
                    relacionado = getattr(objeto, campo.name)
                    fila.append(etiqueta_relacion(campo, relacionado))
                elif campo.choices:
                    if paquete is not None and campo.name == 'estado_pago':
                        etiqueta = dict(modelo.ESTADO_PAGO_CHOICES).get(valor, valor)
                    else:
                        etiqueta = objeto._get_FIELD_display(campo)
                    fila.extend([valor, etiqueta])
                else:
                    fila.append(valor)
            for campo in muchos_a_muchos:
                relacionados = getattr(objeto, campo.name).all()
                fila.append('; '.join(str(relacionado) for relacionado in relacionados))
            if es_hoja_citas:
                total_pago = (
                    paquete.precio_paquete
                    if paquete is not None
                    else objeto.monto_total
                )
                pagado = (
                    paquete.monto_pagado
                    if paquete is not None
                    else objeto.monto_pagado
                )
                fila.append(max(total_pago - pagado, 0))
            hoja.append([celda_excel(hoja, valor) for valor in fila])
            total += 1

        for indice, (encabezado, campo) in enumerate(
            zip(encabezados, campos_encabezado),
            start=1,
        ):
            hoja.column_dimensions[get_column_letter(indice)].width = (
                ancho_columna_excel(campo, encabezado)
            )
        hoja.auto_filter.ref = f'A1:{get_column_letter(len(encabezados))}{total + 1}'
        resumen.append((str(modelo._meta.verbose_name_plural), total))

    hoja_usuarios = libro.create_sheet(title='Usuarios')
    hoja_usuarios.freeze_panes = 'A2'
    encabezados_usuarios = [
        'ID', 'Usuario', 'Nombres', 'Apellidos', 'Correo electrónico',
        'Activo', 'Personal administrador', 'Superusuario', 'Grupos',
    ]
    hoja_usuarios.append([
        celda_excel(hoja_usuarios, nombre, encabezado=True)
        for nombre in encabezados_usuarios
    ])
    usuarios = get_user_model()._default_manager.prefetch_related('groups')
    total_usuarios = 0
    for usuario in usuarios.iterator(chunk_size=500):
        hoja_usuarios.append([
            celda_excel(hoja_usuarios, valor)
            for valor in (
                usuario.pk,
                usuario.get_username(),
                usuario.first_name,
                usuario.last_name,
                usuario.email,
                usuario.is_active,
                usuario.is_staff,
                usuario.is_superuser,
                '; '.join(grupo.name for grupo in usuario.groups.all()),
            )
        ])
        total_usuarios += 1
    for indice, encabezado in enumerate(encabezados_usuarios, start=1):
        hoja_usuarios.column_dimensions[get_column_letter(indice)].width = min(
            max(len(encabezado) + 2, 14), 36
        )
    hoja_usuarios.auto_filter.ref = (
        f'A1:{get_column_letter(len(encabezados_usuarios))}{total_usuarios + 1}'
    )
    resumen.append(('Usuarios (sin credenciales)', total_usuarios))

    informacion = libro.create_sheet(title='Información', index=0)
    informacion.append([celda_excel(informacion, 'Respaldo de información', encabezado=True)])
    informacion.append([celda_excel(informacion, 'Generado'), celda_excel(
        informacion, timezone.localtime().strftime('%d/%m/%Y %H:%M:%S %Z')
    )])
    informacion.append([celda_excel(informacion, 'Incluye'), celda_excel(
        informacion, 'Registros de la aplicación, incluidas las notas clínicas.'
    )])
    informacion.append([celda_excel(informacion, 'Uso recomendado'), celda_excel(
        informacion, 'Consulta en Excel. Para restaurar el sistema, use database.sqlite3.'
    )])
    informacion.append([])
    informacion.append([
        celda_excel(informacion, 'Tabla', encabezado=True),
        celda_excel(informacion, 'Registros', encabezado=True),
    ])
    for nombre, total in resumen:
        informacion.append([celda_excel(informacion, nombre), celda_excel(informacion, total)])
    informacion.column_dimensions['A'].width = 34
    informacion.column_dimensions['B'].width = 82
    libro.save(ruta)
    os.chmod(ruta, 0o600)


class Command(BaseCommand):
    help = (
        'Crea un snapshot SQLite, un Excel consultable de los datos y copia media.'
    )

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
            exportar_datos_excel(temp_dir / f'datos-{stamp}.xlsx')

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
