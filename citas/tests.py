import sqlite3
import tempfile
from importlib import import_module
from types import SimpleNamespace
from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission, User
from django.core.management.base import CommandError
from django.core.management import call_command
from django.apps import apps
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .forms import CambiarPasswordForm, CitaForm, PaqueteForm, RecepcionistaForm
from .models import (
    Cita, Especialista, NotaClinica, Paciente, PaqueteSesiones,
    TransaccionPago,
)
crear_saldos_heredados = import_module(
    'citas.migrations.0013_eventoauditoria_notaclinica_transaccionpago_and_more'
).crear_saldos_heredados


class AplicacionSeguraTests(TestCase):
    def setUp(self):
        self.admin_group, _ = Group.objects.get_or_create(name='Administradores')
        self.reception_group, _ = Group.objects.get_or_create(name='Recepcionistas')
        self.clinical_group, _ = Group.objects.get_or_create(name='Profesionales clínicos')
        self.admin = User.objects.create_user('admin-test', password='test-password')
        self.admin.groups.add(self.admin_group)
        self.receptionist = User.objects.create_user('recep-test', password='test-password')
        self.receptionist.groups.add(self.reception_group)
        self.professional = User.objects.create_user('clinico-test', password='test-password')
        permiso = Permission.objects.get(
            content_type__app_label='citas', codename='access_clinical_records'
        )
        self.clinical_group.permissions.add(permiso)
        self.professional.groups.add(self.clinical_group)

        self.patient = Paciente.objects.create(
            nombres_apellidos='Paciente Prueba',
            dni='12345678',
            fecha_nacimiento=date(1990, 1, 1),
            sexo='M',
        )
        self.specialist = Especialista.objects.create(
            nombres='Ana', apellidos='Fisio', especialidad='PSICOLOGIA'
        )
        self.appointment = Cita.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            fecha=date.today(),
            hora_inicio=time(10),
            hora_fin=time(11),
        )

    def test_cambio_estado_requiere_post_y_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.receptionist)
        url = reverse('cambiar_estado_cita', args=[self.appointment.pk, 'ATENDIDA'])
        self.assertEqual(client.get(url).status_code, 405)
        self.assertEqual(
            client.post(url).status_code,
            403,
        )
        csrf = client.get(reverse('lista_citas')).cookies['csrftoken'].value
        response = client.post(
            url,
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_REFERER='https://malicious.example/redirect',
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('lista_citas'))
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.estado, 'ATENDIDA')

    def test_alternar_especialista_y_recepcionista_requiere_post_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        especialista_url = reverse('alternar_activo_especialista', args=[self.specialist.pk])
        recepcionista_url = reverse(
            'alternar_activo_recepcionista', args=[self.receptionist.pk]
        )
        self.assertEqual(client.get(especialista_url).status_code, 405)
        self.assertEqual(client.get(recepcionista_url).status_code, 405)
        self.assertEqual(client.post(especialista_url).status_code, 403)
        csrf = client.get(reverse('lista_especialistas')).cookies['csrftoken'].value
        self.assertEqual(
            client.post(especialista_url, HTTP_X_CSRFTOKEN=csrf).status_code, 302
        )
        self.assertEqual(
            client.post(recepcionista_url, HTTP_X_CSRFTOKEN=csrf).status_code, 302
        )
        self.specialist.refresh_from_db()
        self.receptionist.refresh_from_db()
        self.assertFalse(self.specialist.activo)
        self.assertFalse(self.receptionist.is_active)

    def test_reprogramadas_no_bloquean_cupos_ni_paciente(self):
        Cita.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            fecha=date.today(),
            hora_inicio=time(12),
            hora_fin=time(13),
            estado='REPROGRAMADA',
        )
        nueva = Cita(
            paciente=self.patient,
            especialista=self.specialist,
            fecha=date.today(),
            hora_inicio=time(12),
            hora_fin=time(13),
        )
        nueva.full_clean()
        Cita.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            fecha=date.today(),
            hora_inicio=time(14),
            hora_fin=time(15),
        )
        conflicto = Cita(
            paciente=self.patient,
            especialista=self.specialist,
            fecha=date.today(),
            hora_inicio=time(14, 30),
            hora_fin=time(15, 30),
        )
        with self.assertRaisesMessage(Exception, 'ya tiene otra cita'):
            conflicto.full_clean()

    def test_reprogramar_cita_mueve_saldo_y_transacciones_sin_duplicarlos(self):
        from django.utils import timezone

        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=4,
            precio_paquete=Decimal('200.00'),
        )
        self.appointment.paquete = paquete
        self.appointment.monto_total = Decimal('100.00')
        self.appointment.monto_pagado = Decimal('40.00')
        self.appointment.save()
        TransaccionPago.objects.create(
            cita=self.appointment,
            monto=Decimal('40.00'),
            metodo='EFECTIVO',
            fecha_pago=timezone.now(),
            registrado_por=self.admin,
        )
        client = Client()
        client.force_login(self.receptionist)
        response = client.post(
            reverse('reprogramar_cita', args=[self.appointment.pk]),
            {
                'fecha': (date.today() + timedelta(days=1)).isoformat(),
                'hora_inicio': '11:00',
                'hora_fin': '12:00',
                'observaciones': '',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.appointment.refresh_from_db()
        nueva = Cita.objects.get(reprogramada_desde=self.appointment)
        self.assertEqual(self.appointment.estado, 'REPROGRAMADA')
        self.assertEqual(self.appointment.monto_pagado, Decimal('0.00'))
        self.assertEqual(nueva.monto_pagado, Decimal('40.00'))
        self.assertEqual(nueva.paquete_id, paquete.pk)
        self.assertFalse(self.appointment.transacciones_pago.exists())
        self.assertEqual(nueva.transacciones_pago.count(), 1)
        nueva.estado = 'ATENDIDA'
        nueva.save()
        paquete.sincronizar_progreso()
        self.assertEqual(paquete.sesiones_usadas, 1)

    def test_formularios_validan_relacion_especialidad_servicio_y_sesiones(self):
        datos_cita = {
            'paciente': self.patient.pk,
            'especialista': self.specialist.pk,
            'fecha': date.today().isoformat(),
            'hora_inicio': '12:00',
            'hora_fin': '13:00',
            'estado': 'PENDIENTE',
            'motivo': 'FISIOTERAPIA',
        }
        formulario_cita = CitaForm(data=datos_cita, user=self.receptionist)
        self.assertFalse(formulario_cita.is_valid())
        self.assertIn('especialista', formulario_cita.errors)

        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=2,
            precio_paquete=Decimal('100.00'),
        )
        Cita.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            fecha=date.today() + timedelta(days=2),
            hora_inicio=time(10),
            hora_fin=time(11),
            paquete=paquete,
        )
        datos_paquete = {
            'paciente': self.patient.pk,
            'especialista': self.specialist.pk,
            'servicio': 'PSICOLOGIA',
            'sesiones_total': '3',
            'precio_paquete': '100.00',
            'fecha_inicio': date.today().isoformat(),
            'pago_inicial': '0',
            'metodo_pago': '',
        }
        formulario_paquete = PaqueteForm(data=datos_paquete, instance=paquete)
        self.assertFalse(formulario_paquete.is_valid())
        self.assertIn('sesiones_total', formulario_paquete.errors)

    def test_formulario_paquete_filtra_especialistas_activos_y_requiere_servicio(self):
        especialista_activo = Especialista.objects.create(
            nombres='Luis', apellidos='Fisio', especialidad='FISIOTERAPIA'
        )
        especialista_inactivo = Especialista.objects.create(
            nombres='Eva', apellidos='Psicologa',
            especialidad='PSICOLOGIA', activo=False,
        )
        formulario = PaqueteForm()

        self.assertTrue(formulario.fields['servicio'].required)
        self.assertEqual(
            set(formulario.fields['especialista'].queryset.values_list('pk', flat=True)),
            {self.specialist.pk, especialista_activo.pk},
        )
        self.assertNotIn(
            especialista_inactivo.pk,
            formulario.fields['especialista'].queryset.values_list('pk', flat=True),
        )
        client = Client()
        client.force_login(self.admin)
        response = client.get(reverse('crear_paquete'))
        self.assertEqual(
            response.context['especialidad_por_especialista'],
            {
                str(self.specialist.pk): 'PSICOLOGIA',
                str(especialista_activo.pk): 'FISIOTERAPIA',
            },
        )

    def test_formulario_paquete_rechaza_especialista_de_otro_servicio(self):
        especialista_fisio = Especialista.objects.create(
            nombres='Luis', apellidos='Fisio', especialidad='FISIOTERAPIA'
        )
        formulario = PaqueteForm(data={
            'paciente': self.patient.pk,
            'servicio': 'PSICOLOGIA',
            'especialista': especialista_fisio.pk,
            'sesiones_total': '3',
            'precio_paquete': '100.00',
            'fecha_inicio': date.today().isoformat(),
            'pago_inicial': '0',
            'metodo_pago': '',
        })

        self.assertFalse(formulario.is_valid())
        self.assertIn('especialista', formulario.errors)
        datos_sin_servicio = {
            'paciente': self.patient.pk,
            'servicio': '',
            'especialista': self.specialist.pk,
            'sesiones_total': '3',
            'precio_paquete': '100.00',
            'fecha_inicio': date.today().isoformat(),
            'pago_inicial': '0',
            'metodo_pago': '',
        }
        formulario_sin_servicio = PaqueteForm(data=datos_sin_servicio)
        self.assertFalse(formulario_sin_servicio.is_valid())
        self.assertIn('servicio', formulario_sin_servicio.errors)

    def test_formulario_paquete_conserva_selecciones_tras_error_de_sesion(self):
        client = Client()
        client.force_login(self.admin)
        response = client.post(
            reverse('crear_paquete'),
            {
                'paciente': self.patient.pk,
                'servicio': 'PSICOLOGIA',
                'especialista': self.specialist.pk,
                'sesiones_total': '1',
                'precio_paquete': '100.00',
                'fecha_inicio': '',
                'fecha_vencimiento': '',
                'pago_inicial': '0',
                'metodo_pago': '',
                'observaciones': '',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['formulario']['servicio'].value(), 'PSICOLOGIA')
        self.assertEqual(
            str(response.context['formulario']['especialista'].value()),
            str(self.specialist.pk),
        )
        self.assertEqual(
            response.context['especialidad_por_especialista'][str(self.specialist.pk)],
            'PSICOLOGIA',
        )
        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            servicio='PSICOLOGIA',
            especialista=self.specialist,
            sesiones_total=2,
        )
        response_edicion = client.get(reverse('editar_paquete', args=[paquete.pk]))
        self.assertEqual(response_edicion.status_code, 200)
        self.assertEqual(
            response_edicion.context['formulario']['servicio'].value(),
            'PSICOLOGIA',
        )
        self.assertEqual(
            str(response_edicion.context['formulario']['especialista'].value()),
            str(self.specialist.pk),
        )

    def test_crear_paquete_con_sesion_invalida_muestra_error_y_revierte_todo(self):
        client = Client()
        client.force_login(self.admin)
        response = client.post(
            reverse('crear_paquete'),
            {
                'paciente': self.patient.pk,
                'especialista': self.specialist.pk,
                'servicio': 'PSICOLOGIA',
                'sesiones_total': '1',
                'precio_paquete': '100.00',
                'fecha_inicio': '',
                'fecha_vencimiento': '',
                'pago_inicial': '0',
                'metodo_pago': '',
                'observaciones': '',
                'sesion_fecha_0': (date.today() + timedelta(days=2)).isoformat(),
                'sesion_hora_inicio_0': '11:00',
                'sesion_hora_fin_0': '10:00',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Sesión 1')
        self.assertFalse(PaqueteSesiones.objects.exists())
        self.assertEqual(Cita.objects.count(), 1)

    def test_nuevo_pago_se_acumula_y_registra_metodo_fecha(self):
        client = Client()
        client.force_login(self.admin)
        url = reverse('actualizar_pago', args=[self.appointment.pk])
        data = {'monto_total': '100.00', 'monto': '25.00', 'metodo': 'EFECTIVO'}
        self.assertEqual(client.get(reverse('lista_citas')).status_code, 200)
        self.assertEqual(client.get(url).status_code, 405)
        response = client.post(url, data)
        self.assertEqual(response.status_code, 302)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.monto_pagado, Decimal('25.00'))
        pago = TransaccionPago.objects.get(cita=self.appointment)
        self.assertEqual(pago.metodo, 'EFECTIVO')
        self.assertIsNotNone(pago.fecha_pago)
        client.post(url, {'monto_total': '30.00', 'monto': '10.00', 'metodo': 'OTRO'})
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.monto_pagado, Decimal('25.00'))
        self.assertEqual(TransaccionPago.objects.filter(cita=self.appointment).count(), 1)

    def test_dashboard_de_recepcion_no_expone_montos(self):
        self.appointment.monto_total = Decimal('100.00')
        self.appointment.monto_pagado = Decimal('17.50')
        self.appointment.save()
        client = Client()
        client.force_login(self.receptionist)
        response = client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '17.50/100.00')
        self.assertNotContains(response, 'ESTADO DE PAGO')

    def test_recepcion_no_puede_modificar_total_de_cita(self):
        client = Client()
        client.force_login(self.receptionist)
        response = client.get(reverse('crear_cita'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'MONTO TOTAL')
        response = client.post(
            reverse('editar_cita', args=[self.appointment.pk]),
            {
                'paciente': self.patient.pk,
                'especialista': self.specialist.pk,
                'fecha': date.today().isoformat(),
                'hora_inicio': '10:00',
                'hora_fin': '11:00',
                'estado': 'PENDIENTE',
                'motivo': 'PSICOLOGIA',
                'monto_total': '999.00',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.monto_total, Decimal('0.00'))

    def test_paquetes_y_pagos_solo_administradores(self):
        client = Client()
        client.force_login(self.receptionist)
        self.assertEqual(client.get(reverse('lista_paquetes')).status_code, 403)
        self.assertEqual(
            client.post(reverse('accion_paquete', args=[1, 'cancelar'])).status_code, 403
        )
        client.force_login(self.admin)
        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient, sesiones_total=4, precio_paquete=Decimal('200.00')
        )
        paquete_url = reverse('detalle_paquete', args=[paquete.pk])
        self.assertEqual(client.get(paquete_url).status_code, 200)
        response = client.post(
            reverse('editar_paquete', args=[paquete.pk]),
            {
                'paciente': self.patient.pk,
                'especialista': self.specialist.pk,
                'servicio': 'PSICOLOGIA',
                'sesiones_total': '4',
                'precio_paquete': '200.00',
                'fecha_inicio': date.today().isoformat(),
                'fecha_vencimiento': '',
                'observaciones': '',
                'pago_inicial': '25.00',
                'metodo_pago': 'TRANSFERENCIA',
            },
        )
        self.assertEqual(response.status_code, 302)
        paquete.refresh_from_db()
        self.assertEqual(paquete.monto_pagado, Decimal('25.00'))
        self.assertEqual(
            paquete.transacciones_pago.get().metodo,
            'TRANSFERENCIA',
        )
        update_url = reverse('actualizar_pago', args=[self.appointment.pk])
        client.force_login(self.receptionist)
        self.assertEqual(
            client.post(update_url, {'monto_total': '100', 'monto': '1', 'metodo': 'OTRO'}).status_code,
            403,
        )

    def test_historia_clinica_restringida_y_fuera_de_vistas_generales(self):
        nota = NotaClinica.objects.create(
            paciente=self.patient,
            profesional=self.professional,
            tipo='EVOLUCION',
            contenido='Dato clínico confidencial 8129',
        )
        client = Client()
        client.force_login(self.receptionist)
        self.assertEqual(
            client.get(reverse('historia_clinica', args=[self.patient.pk])).status_code, 403
        )
        response = client.get(reverse('detalle_paciente', args=[self.patient.pk]))
        self.assertNotContains(response, nota.contenido)
        client.force_login(self.professional)
        url = reverse('historia_clinica', args=[self.patient.pk])
        response = client.get(url)
        self.assertContains(response, nota.contenido)
        response = client.post(url, {'tipo': 'TRATAMIENTO', 'contenido': 'Plan de ejercicios'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.patient.notas_clinicas.count(), 2)
        from .models import EventoAuditoria
        self.assertNotIn(
            nota.contenido,
            ' '.join(EventoAuditoria.objects.values_list('accion', flat=True)),
        )

    def test_saldos_existentes_se_conservan_como_heredados_sin_datos_inventados(self):
        self.appointment.monto_total = Decimal('80.00')
        self.appointment.monto_pagado = Decimal('30.00')
        self.appointment.save()
        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            sesiones_total=4,
            precio_paquete=Decimal('200.00'),
            monto_pagado=Decimal('75.00'),
        )
        crear_saldos_heredados(apps, SimpleNamespace(connection=connection))
        self.appointment.refresh_from_db()
        paquete.refresh_from_db()
        self.assertEqual(self.appointment.monto_pagado, Decimal('30.00'))
        self.assertEqual(paquete.monto_pagado, Decimal('75.00'))
        heredados = list(TransaccionPago.objects.filter(es_heredado=True))
        self.assertEqual(len(heredados), 2)
        self.assertTrue(all(pago.metodo == 'HEREDADO' for pago in heredados))
        self.assertTrue(all(pago.fecha_pago is None for pago in heredados))

    def test_contrasenas_nuevas_y_cambiadas_validan_politica_django(self):
        datos = {
            'username': 'nuevo-recep',
            'first_name': 'Ana',
            'last_name': 'Test',
            'password1': 'short',
            'password2': 'short',
        }
        self.assertFalse(RecepcionistaForm(data=datos).is_valid())
        self.assertFalse(CambiarPasswordForm(
            data={'password1': 'short', 'password2': 'short'},
            user=self.receptionist,
        ).is_valid())
        self.assertTrue(CambiarPasswordForm(
            data={
                'password1': 'A-very-long-uncommon-Passphrase-849!',
                'password2': 'A-very-long-uncommon-Passphrase-849!',
            },
            user=self.receptionist,
        ).is_valid())

    def test_configurar_grupos_asigna_permiso_clinico_explicito(self):
        call_command('configurar_grupos', verbosity=0)
        usuario = User.objects.get(pk=self.professional.pk)
        self.assertTrue(usuario.has_perm('citas.access_clinical_records'))


class BackupCommandTests(TestCase):
    def test_crea_snapshot_sqlite_consistente_copia_media_y_aplica_retencion(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            backups = root / 'backups'
            media = root / 'media'
            media.mkdir()
            (media / 'documento.txt').write_text('contenido de prueba', encoding='utf-8')
            old = backups / 'backup-20000101-000000'
            old.mkdir(parents=True)
            with override_settings(BACKUP_DIR=backups, MEDIA_ROOT=media):
                call_command('backup_fisioterapia', retention_days=1, verbosity=0)
            destinos = list(backups.glob('backup-????????-??????'))
            self.assertEqual(len(destinos), 1)
            self.assertTrue((destinos[0] / 'database.sqlite3').is_file())
            self.assertEqual(
                (destinos[0] / 'media' / 'documento.txt').read_text(encoding='utf-8'),
                'contenido de prueba',
            )
            snapshot = sqlite3.connect(destinos[0] / 'database.sqlite3')
            try:
                self.assertEqual(snapshot.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            finally:
                snapshot.close()
            self.assertFalse(old.exists())

    def test_restaurar_snapshot_requiere_confirmacion_y_restablece_sqlite_media(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            backup_root = root / 'backups'
            backup_dir = backup_root / 'backup-20260101-010101'
            backup_dir.mkdir(parents=True)
            (backup_dir / 'media').mkdir()
            (backup_dir / 'media' / 'archivo.txt').write_text('media guardada', encoding='utf-8')
            snapshot_path = backup_dir / 'database.sqlite3'
            snapshot = sqlite3.connect(snapshot_path)
            try:
                snapshot.execute('CREATE TABLE datos (valor TEXT)')
                snapshot.execute("INSERT INTO datos VALUES ('respaldo')")
                snapshot.commit()
            finally:
                snapshot.close()
            database_path = root / 'live.sqlite3'
            live = sqlite3.connect(database_path)
            try:
                live.execute('CREATE TABLE datos (valor TEXT)')
                live.execute("INSERT INTO datos VALUES ('actual')")
                live.commit()
            finally:
                live.close()
            media_destination = root / 'media-restaurada'
            with override_settings(BACKUP_DIR=backup_root):
                original_database_name = connection.settings_dict['NAME']
                connection.settings_dict['NAME'] = database_path
                with self.assertRaises(CommandError):
                    call_command(
                        'restaurar_fisioterapia',
                        'backup-20260101-010101',
                    )
                try:
                    call_command(
                        'restaurar_fisioterapia',
                        'backup-20260101-010101',
                        confirmar=True,
                        media_destination=str(media_destination),
                        verbosity=0,
                    )
                finally:
                    connection.settings_dict['NAME'] = original_database_name
                    connection.close()
            live = sqlite3.connect(database_path)
            try:
                self.assertEqual(live.execute('SELECT valor FROM datos').fetchone()[0], 'respaldo')
            finally:
                live.close()
            self.assertEqual(
                (media_destination / 'archivo.txt').read_text(encoding='utf-8'),
                'media guardada',
            )
class VistaMensualCitasTests(TestCase):
    def setUp(self):
        usuario = get_user_model().objects.create_user(
            username='agenda', password='prueba-segura'
        )
        self.client.force_login(usuario)
        self.especialista = Especialista.objects.create(
            nombres='Ana', apellidos='Terapeuta', especialidad='FISIOTERAPIA'
        )
        self.otro_especialista = Especialista.objects.create(
            nombres='Luis', apellidos='Clinico', especialidad='MEDICINA_GENERAL'
        )
        self.paciente = Paciente.objects.create(
            nombres_apellidos='Paciente de prueba',
            dni='12345678',
            fecha_nacimiento=date(1990, 1, 1),
            sexo='F',
        )

    def crear_cita(self, fecha, especialista=None, **datos):
        return Cita.objects.create(
            paciente=self.paciente,
            especialista=especialista or self.especialista,
            fecha=fecha,
            hora_inicio=time(9, 0),
            hora_fin=time(10, 0),
            motivo='FISIOTERAPIA',
            **datos,
        )

    def test_mes_filtra_citas_y_navega_entre_anios(self):
        self.crear_cita(date(2025, 12, 31), estado='CONFIRMADA')
        self.crear_cita(date(2026, 1, 1), especialista=self.otro_especialista)
        self.crear_cita(date(2026, 2, 1))

        response = self.client.get(
            reverse('lista_citas_mes'), {'mes': 12, 'anio': 2025}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['primer_dia_mes'], date(2025, 12, 1))
        self.assertEqual(response.context['ultimo_dia_mes'], date(2025, 12, 31))
        self.assertEqual(response.context['mes_siguiente'], date(2026, 1, 1))
        self.assertEqual(response.context['mes_anterior'], date(2025, 11, 1))
        enero = self.client.get(
            reverse('lista_citas_mes'), {'mes': 1, 'anio': 2026}
        )
        self.assertEqual(enero.context['mes_anterior'], date(2025, 12, 1))
        self.assertEqual(enero.context['mes_siguiente'], date(2026, 2, 1))
        citas = [
            cita
            for semana in response.context['semanas_mes']
            for dia in semana
            for cita in dia['citas']
        ]
        self.assertEqual(len(citas), 1)
        self.assertEqual(citas[0].fecha, date(2025, 12, 31))
        html = response.content.decode()
        self.assertIn('Paciente De Prueba', html)
        self.assertIn('Confirmada', html)

    def test_filtro_especialista_y_dias_fuera_del_mes(self):
        self.crear_cita(date(2024, 2, 29))
        self.crear_cita(date(2024, 2, 1), especialista=self.otro_especialista)

        response = self.client.get(
            reverse('lista_citas_mes'),
            {'mes': 2, 'anio': 2024, 'especialista': self.especialista.pk},
        )

        self.assertEqual(response.context['ultimo_dia_mes'], date(2024, 2, 29))
        self.assertEqual(len(response.context['semanas_mes']), 5)
        dias = [
            celda['fecha']
            for semana in response.context['semanas_mes']
            for celda in semana
        ]
        self.assertEqual(sum(dia is None for dia in dias), 6)
        citas = [
            cita
            for semana in response.context['semanas_mes']
            for celda in semana
            for cita in celda['citas']
        ]
        self.assertEqual(len(citas), 1)
        self.assertEqual(citas[0].especialista_id, self.especialista.pk)
        html = response.content.decode()
        self.assertIn('29', html)
        self.assertIn('09:00', html)
        self.assertIn('Fisioterapia', html)

    def test_limites_del_calendario_no_desbordan_el_anio(self):
        primero = self.client.get(
            reverse('lista_citas_mes'), {'mes': 1, 'anio': 1}
        )
        ultimo = self.client.get(
            reverse('lista_citas_mes'), {'mes': 12, 'anio': 9999}
        )

        self.assertIsNone(primero.context['mes_anterior'])
        self.assertEqual(primero.context['mes_siguiente'], date(1, 2, 1))
        self.assertEqual(ultimo.context['mes_anterior'], date(9999, 11, 1))
        self.assertIsNone(ultimo.context['mes_siguiente'])

    def test_vista_mensual_requiere_autenticacion(self):
        self.client.logout()
        response = self.client.get(reverse('lista_citas_mes'))

        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('lista_citas_mes')}",
        )
