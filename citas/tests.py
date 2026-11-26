import sqlite3
import tempfile
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch
from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission, User
from django.core.management.base import CommandError
from django.core.management import call_command
from django.apps import apps
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from .forms import (
    CambiarPasswordForm, CitaForm, PacienteForm, PagoCitaForm, PaqueteForm,
    RecepcionistaForm,
)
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

    def _datos_nuevo_paquete(self, **overrides):
        datos = {
            'paciente': self.patient.pk,
            'servicio': 'PSICOLOGIA',
            'especialista': self.specialist.pk,
            'sesiones_total': '1',
            'precio_paquete': '100.00',
            'fecha_inicio': '',
            'pago_inicial': '',
            'observaciones': '',
            'sesion_fecha_0': (date.today() + timedelta(days=10)).isoformat(),
            'sesion_hora_inicio_0': '12:00',
            'sesion_hora_fin_0': '13:00',
        }
        datos.update(overrides)
        return datos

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

    def test_crear_paquete_muestra_buscador_de_paciente_por_nombre_y_dni(self):
        client = Client()
        client.force_login(self.admin)

        response = client.get(
            reverse('crear_paquete'),
            {'paciente': self.patient.pk},
        )

        self.assertContains(response, 'id="paquete-paciente-busqueda"')
        self.assertContains(response, 'placeholder="Buscar por nombre o DNI..."')
        self.assertContains(response, 'Busca y selecciona un paciente de la lista.')
        self.assertContains(response, 'Paciente Prueba (DNI 12345678)')
        self.assertContains(
            response,
            f'<option value="{self.patient.pk}" selected>',
            html=False,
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
                'pago_inicial': '0',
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

    def test_crear_paquete_sin_abono_no_crea_transaccion(self):
        client = Client()
        client.force_login(self.admin)

        response = client.post(
            reverse('crear_paquete'), self._datos_nuevo_paquete(pago_inicial='0')
        )

        self.assertEqual(response.status_code, 302)
        paquete = PaqueteSesiones.objects.get()
        self.assertEqual(paquete.precio_paquete, Decimal('100.00'))
        self.assertEqual(paquete.monto_pagado, Decimal('0.00'))
        self.assertFalse(paquete.transacciones_pago.exists())

    def test_crear_paquete_con_abono_registra_fecha_y_usuario(self):
        client = Client()
        client.force_login(self.admin)

        response = client.post(
            reverse('crear_paquete'),
            self._datos_nuevo_paquete(pago_inicial='25.00'),
        )

        self.assertEqual(response.status_code, 302)
        paquete = PaqueteSesiones.objects.get()
        pago = paquete.transacciones_pago.get()
        self.assertEqual(paquete.monto_pagado, Decimal('25.00'))
        self.assertEqual(pago.monto, Decimal('25.00'))
        self.assertEqual(pago.metodo, 'OTRO')
        self.assertIsNotNone(pago.fecha_pago)
        self.assertEqual(pago.registrado_por, self.admin)
        detalle = client.get(reverse('detalle_paquete', args=[paquete.pk]))
        self.assertNotContains(detalle, 'OTRO')
        self.assertContains(detalle, 'Abono registrado')
        self.assertContains(detalle, 'Registrar abono')
        self.assertContains(
            detalle, reverse('registrar_abono_paquete', args=[paquete.pk])
        )

        response = client.post(
            reverse('registrar_abono_paquete', args=[paquete.pk]),
            {'monto': '20.00'},
        )
        self.assertRedirects(response, reverse('detalle_paquete', args=[paquete.pk]))
        paquete.refresh_from_db()
        self.assertEqual(paquete.monto_pagado, Decimal('45.00'))
        self.assertEqual(paquete.transacciones_pago.count(), 2)
        detalle = client.get(reverse('detalle_paquete', args=[paquete.pk]))
        self.assertContains(detalle, 'S/ 45.00')
        self.assertContains(detalle, 'S/ 55.00')
        self.assertContains(detalle, 'S/ 20.00')

        response = client.post(
            reverse('registrar_abono_paquete', args=[paquete.pk]),
            {'monto': '55.00'},
        )
        self.assertRedirects(response, reverse('detalle_paquete', args=[paquete.pk]))
        paquete.refresh_from_db()
        self.assertEqual(paquete.monto_pagado, Decimal('100.00'))
        self.assertEqual(paquete.transacciones_pago.count(), 3)
        detalle = client.get(reverse('detalle_paquete', args=[paquete.pk]))
        self.assertNotContains(detalle, 'Registrar abono')
        self.assertContains(detalle, 'Pagado')

    def test_registrar_abono_paquete_rechaza_monto_mayor_al_saldo(self):
        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=2,
            precio_paquete=Decimal('100.00'),
            monto_pagado=Decimal('40.00'),
        )
        client = Client()
        client.force_login(self.admin)

        response = client.post(
            reverse('registrar_abono_paquete', args=[paquete.pk]),
            {'monto': '60.01'},
        )

        self.assertRedirects(response, reverse('detalle_paquete', args=[paquete.pk]))
        paquete.refresh_from_db()
        self.assertEqual(paquete.monto_pagado, Decimal('40.00'))
        self.assertFalse(paquete.transacciones_pago.exists())

        client.post(
            reverse('registrar_abono_paquete', args=[paquete.pk]),
            {'monto': '0'},
        )
        paquete.refresh_from_db()
        self.assertEqual(paquete.monto_pagado, Decimal('40.00'))
        self.assertFalse(paquete.transacciones_pago.exists())

    def test_registrar_abono_paquete_restringido_a_administradores(self):
        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=2,
            precio_paquete=Decimal('100.00'),
        )
        client = Client()
        client.force_login(self.receptionist)

        response = client.post(
            reverse('registrar_abono_paquete', args=[paquete.pk]),
            {'monto': '10.00'},
        )

        self.assertEqual(response.status_code, 403)
        paquete.refresh_from_db()
        self.assertEqual(paquete.monto_pagado, Decimal('0.00'))
        self.assertFalse(paquete.transacciones_pago.exists())

    def test_editar_paquete_sin_abono_preserva_historial_y_suma_abono_nuevo(self):
        from django.utils import timezone

        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=2,
            precio_paquete=Decimal('100.00'),
            monto_pagado=Decimal('40.00'),
            fecha_vencimiento=date.today() + timedelta(days=30),
        )
        TransaccionPago.objects.create(
            paquete=paquete,
            monto=Decimal('40.00'),
            metodo='EFECTIVO',
            fecha_pago=timezone.now(),
            registrado_por=self.admin,
        )
        client = Client()
        client.force_login(self.admin)
        url = reverse('editar_paquete', args=[paquete.pk])
        datos_edicion = {
            'paciente': self.patient.pk,
            'servicio': 'PSICOLOGIA',
            'especialista': self.specialist.pk,
            'sesiones_total': '2',
            'precio_paquete': '100.00',
            'fecha_inicio': date.today().isoformat(),
            'pago_inicial': '',
            'observaciones': '',
        }

        response = client.post(url, datos_edicion)

        self.assertEqual(response.status_code, 302)
        paquete.refresh_from_db()
        self.assertEqual(paquete.monto_pagado, Decimal('40.00'))
        self.assertEqual(paquete.transacciones_pago.count(), 1)
        self.assertEqual(
            paquete.fecha_vencimiento, date.today() + timedelta(days=30)
        )

        datos_edicion.update(pago_inicial='15.00')
        response = client.post(url, datos_edicion)

        self.assertEqual(response.status_code, 302)
        paquete.refresh_from_db()
        self.assertEqual(paquete.monto_pagado, Decimal('55.00'))
        self.assertEqual(paquete.transacciones_pago.count(), 2)
        pago_nuevo = paquete.transacciones_pago.first()
        self.assertEqual(pago_nuevo.monto, Decimal('15.00'))
        self.assertEqual(pago_nuevo.metodo, 'OTRO')

        datos_edicion.update(pago_inicial='10.00')
        response = client.post(url, datos_edicion)

        self.assertEqual(response.status_code, 302)
        paquete.refresh_from_db()
        pagos = list(paquete.transacciones_pago.all())
        self.assertEqual(paquete.monto_pagado, Decimal('65.00'))
        self.assertEqual(len(pagos), 3)
        self.assertEqual(
            sum((pago.monto for pago in pagos), Decimal('0.00')),
            paquete.monto_pagado,
        )
        self.assertCountEqual(
            [pago.monto for pago in pagos],
            [Decimal('40.00'), Decimal('15.00'), Decimal('10.00')],
        )

        response = client.get(reverse('detalle_paquete', args=[paquete.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'S/ 35.00')
        for monto in ('40.00', '15.00', '10.00'):
            self.assertContains(response, f'S/ {monto}')

    def test_formulario_paquete_rechaza_abono_mayor_al_saldo_y_oculta_metodo_vencimiento(self):
        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=2,
            precio_paquete=Decimal('100.00'),
            monto_pagado=Decimal('40.00'),
        )
        datos = {
            'paciente': self.patient.pk,
            'servicio': 'PSICOLOGIA',
            'especialista': self.specialist.pk,
            'sesiones_total': '2',
            'precio_paquete': '50.00',
            'fecha_inicio': date.today().isoformat(),
            'pago_inicial': '11.00',
        }
        formulario_sobre_saldo = PaqueteForm(data=datos, instance=paquete)
        self.assertFalse(formulario_sobre_saldo.is_valid())
        self.assertIn('pago_inicial', formulario_sobre_saldo.errors)
        formulario = PaqueteForm()
        self.assertNotIn('metodo_pago', formulario.fields)
        self.assertNotIn('fecha_vencimiento', formulario.fields)
        client = Client()
        client.force_login(self.admin)
        response = client.get(reverse('crear_paquete'))
        self.assertNotContains(response, 'MÉTODO DE PAGO')
        self.assertNotContains(response, 'VENCIMIENTO')

        response = client.post(
            reverse('crear_paquete'),
            self._datos_nuevo_paquete(pago_inicial='101.00'),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['formulario']['pago_inicial'].value(),
            '101.00',
        )
        paquete.refresh_from_db()
        self.assertEqual(PaqueteSesiones.objects.count(), 1)
        self.assertEqual(paquete.monto_pagado, Decimal('40.00'))
        self.assertFalse(paquete.transacciones_pago.exists())

    def test_campos_monetarios_nuevos_inician_vacios(self):
        formulario_nuevo = PaqueteForm()
        self.assertIsNone(formulario_nuevo['precio_paquete'].value())
        self.assertIsNone(formulario_nuevo['pago_inicial'].value())

        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=2,
            precio_paquete=Decimal('100.00'),
        )
        formulario_edicion = PaqueteForm(instance=paquete)
        self.assertEqual(
            formulario_edicion['precio_paquete'].value(),
            Decimal('100.00'),
        )
        self.assertIsNone(formulario_edicion['pago_inicial'].value())

        client = Client()
        client.force_login(self.admin)
        respuesta_citas = client.get(reverse('lista_citas'))
        self.assertNotContains(
            respuesta_citas,
            'id="inputMontoPagado" class="form-control" placeholder="0.00" value="0"',
        )
        self.assertContains(respuesta_citas, "inputMontoPagado.value = ''")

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
                'pago_inicial': '0',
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

    def test_nuevo_pago_se_acumula_y_registra_fecha(self):
        client = Client()
        client.force_login(self.admin)
        url = reverse('actualizar_pago', args=[self.appointment.pk])
        data = {'monto_total': '100.00', 'monto': '25.00'}
        self.assertEqual(client.get(reverse('lista_citas')).status_code, 200)
        self.assertNotContains(client.get(reverse('lista_citas')), 'MÉTODO')
        self.assertEqual(client.get(url).status_code, 405)
        response = client.post(url, data)
        self.assertEqual(response.status_code, 302)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.monto_pagado, Decimal('25.00'))
        pago = TransaccionPago.objects.get(cita=self.appointment)
        self.assertEqual(pago.metodo, 'OTRO')
        self.assertIsNotNone(pago.fecha_pago)
        client.post(url, {'monto_total': '30.00', 'monto': '10.00'})
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.monto_pagado, Decimal('25.00'))
        self.assertEqual(TransaccionPago.objects.filter(cita=self.appointment).count(), 1)

    def test_crear_cita_admin_puede_registrar_abono_inicial(self):
        client = Client()
        client.force_login(self.admin)
        fecha = date.today() + timedelta(days=15)
        formulario_response = client.get(reverse('crear_cita'))
        self.assertContains(formulario_response, 'Abono inicial (S/)')
        datos = {
            'paciente': self.patient.pk,
            'especialista': self.specialist.pk,
            'fecha': fecha.isoformat(),
            'hora_inicio': '12:00',
            'hora_fin': '13:00',
            'estado': 'PENDIENTE',
            'motivo': 'PSICOLOGIA',
            'monto_total': '100.00',
            'pago_inicial': '25.00',
        }

        response = client.post(reverse('crear_cita'), datos)

        self.assertRedirects(response, reverse('lista_citas'))
        cita = Cita.objects.get(fecha=fecha)
        self.assertEqual(cita.monto_total, Decimal('100.00'))
        self.assertEqual(cita.monto_pagado, Decimal('25.00'))
        self.assertEqual(cita.estado_pago, 'PARCIAL')
        pago = TransaccionPago.objects.get(cita=cita)
        self.assertEqual(pago.monto, Decimal('25.00'))
        self.assertEqual(pago.metodo, 'OTRO')
        self.assertEqual(pago.registrado_por, self.admin)
        self.assertIsNotNone(pago.fecha_pago)

    def test_crear_cita_rechaza_abono_inicial_mayor_al_total(self):
        client = Client()
        client.force_login(self.admin)
        fecha = date.today() + timedelta(days=16)
        datos = {
            'paciente': self.patient.pk,
            'especialista': self.specialist.pk,
            'fecha': fecha.isoformat(),
            'hora_inicio': '12:00',
            'hora_fin': '13:00',
            'estado': 'PENDIENTE',
            'motivo': 'PSICOLOGIA',
            'monto_total': '100.00',
            'pago_inicial': '100.01',
        }

        response = client.post(reverse('crear_cita'), datos)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'El abono inicial no puede superar')
        self.assertFalse(Cita.objects.filter(fecha=fecha).exists())
        self.assertFalse(TransaccionPago.objects.exists())

    def test_crear_cita_sin_abono_inicial_deja_pago_pendiente(self):
        client = Client()
        client.force_login(self.admin)
        fecha = date.today() + timedelta(days=17)
        datos = {
            'paciente': self.patient.pk,
            'especialista': self.specialist.pk,
            'fecha': fecha.isoformat(),
            'hora_inicio': '12:00',
            'hora_fin': '13:00',
            'estado': 'PENDIENTE',
            'motivo': 'PSICOLOGIA',
            'monto_total': '100.00',
            'pago_inicial': '',
        }

        response = client.post(reverse('crear_cita'), datos)

        self.assertRedirects(response, reverse('lista_citas'))
        cita = Cita.objects.get(fecha=fecha)
        self.assertEqual(cita.monto_pagado, Decimal('0.00'))
        self.assertEqual(cita.estado_pago, 'NO_PAGO')
        self.assertFalse(cita.transacciones_pago.exists())

    def test_recepcionista_no_puede_registrar_abono_desde_formulario_de_cita(self):
        client = Client()
        client.force_login(self.receptionist)
        respuesta_formulario = client.get(reverse('crear_cita'))
        self.assertNotContains(respuesta_formulario, 'Abono inicial (S/)')
        fecha = date.today() + timedelta(days=18)
        response = client.post(
            reverse('crear_cita'),
            {
                'paciente': self.patient.pk,
                'especialista': self.specialist.pk,
                'fecha': fecha.isoformat(),
                'hora_inicio': '12:00',
                'hora_fin': '13:00',
                'estado': 'PENDIENTE',
                'motivo': 'PSICOLOGIA',
                'monto_total': '100.00',
                'pago_inicial': '25.00',
            },
        )

        self.assertRedirects(response, reverse('lista_citas'))
        cita = Cita.objects.get(fecha=fecha)
        self.assertEqual(cita.monto_total, Decimal('0.00'))
        self.assertEqual(cita.monto_pagado, Decimal('0.00'))
        self.assertFalse(cita.transacciones_pago.exists())

    def test_lista_citas_muestra_pago_del_paquete_y_no_pago_individual(self):
        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=3,
            precio_paquete=Decimal('90.00'),
            monto_pagado=Decimal('30.00'),
        )
        self.appointment.paquete = paquete
        self.appointment.save(update_fields=['paquete'])
        client = Client()
        client.force_login(self.admin)

        response = client.get(reverse('lista_citas'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Paquete #1')
        self.assertContains(response, 'Pagado')
        self.assertContains(response, 'S/ 90.00')
        self.assertContains(response, 'S/ 60.00')
        self.assertNotContains(response, 'Fecha de vencimiento')
        self.assertContains(response, 'Ver pagos del paquete')
        self.assertContains(response, 'citas-pago-metricas')
        self.assertContains(response, reverse('detalle_paquete', args=[paquete.pk]))
        self.assertNotContains(
            response, f'data-url="{reverse("actualizar_pago", args=[self.appointment.pk])}"'
        )
        self.assertNotContains(response, 'Sin transacciones')

    def test_lista_citas_muestra_pago_individual_en_tarjeta_de_resumen(self):
        self.appointment.monto_total = Decimal('90.00')
        self.appointment.monto_pagado = Decimal('30.00')
        self.appointment.save()
        client = Client()
        client.force_login(self.admin)

        response = client.get(reverse('lista_citas'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'citas-pago-panel')
        self.assertContains(response, 'S/ 30.00')
        self.assertContains(response, 'S/ 90.00')
        self.assertContains(response, 'S/ 60.00')
        self.assertContains(response, 'Historial (0)')
        self.assertContains(response, '+ Abonar')

    def test_no_se_puede_registrar_pago_individual_a_cita_de_paquete(self):
        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=3,
            precio_paquete=Decimal('90.00'),
            monto_pagado=Decimal('30.00'),
        )
        self.appointment.paquete = paquete
        self.appointment.save(update_fields=['paquete'])
        client = Client()
        client.force_login(self.admin)

        response = client.post(
            reverse('actualizar_pago', args=[self.appointment.pk]),
            {'monto_total': '90.00', 'monto': '10.00'},
        )

        self.assertEqual(response.status_code, 302)
        self.appointment.refresh_from_db()
        paquete.refresh_from_db()
        self.assertEqual(self.appointment.monto_pagado, Decimal('0.00'))
        self.assertEqual(self.appointment.monto_total, Decimal('0.00'))
        self.assertFalse(self.appointment.transacciones_pago.exists())
        self.assertEqual(paquete.monto_pagado, Decimal('30.00'))
        self.assertEqual(paquete.transacciones_pago.count(), 0)

    def test_actualizar_cita_con_monto_cero_no_registra_pago(self):
        client = Client()
        client.force_login(self.admin)
        url = reverse('actualizar_pago', args=[self.appointment.pk])
        formulario = PagoCitaForm(data={
            'monto_total': '100.00',
            'monto': '0',
        })
        self.assertTrue(formulario.is_valid(), formulario.errors)
        pantalla_citas = client.get(reverse('lista_citas'))
        self.assertNotContains(pantalla_citas, 'MÉTODO')

        response = client.post(url, {
            'monto_total': '100.00',
            'monto': '0',
        })

        self.assertEqual(response.status_code, 302)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.monto_total, Decimal('100.00'))
        self.assertEqual(self.appointment.monto_pagado, Decimal('0.00'))
        self.assertEqual(self.appointment.estado_pago, 'NO_PAGO')
        self.assertFalse(self.appointment.transacciones_pago.exists())

    def test_actualizar_cita_con_abono_positivo_no_solicita_metodo(self):
        formulario = PagoCitaForm(data={
            'monto_total': '100.00',
            'monto': '25.00',
        })

        self.assertTrue(formulario.is_valid(), formulario.errors)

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

    def test_detalle_cita_ofrece_impresion_y_descarga_pdf(self):
        client = Client()
        client.force_login(self.admin)

        respuesta_inicio = client.get(reverse('dashboard'))
        self.assertContains(
            respuesta_inicio,
            f'data-imprimir-url="{reverse("imprimir_cita", args=[self.appointment.pk])}"',
        )
        self.assertContains(
            respuesta_inicio,
            f'data-descargar-url="{reverse("descargar_cita_pdf", args=[self.appointment.pk])}"',
        )
        self.assertContains(respuesta_inicio, 'id="detalleCitaImprimir"')
        self.assertContains(respuesta_inicio, 'id="detalleCitaDescargar"')

        respuesta_impresion = client.get(
            reverse('imprimir_cita', args=[self.appointment.pk])
        )
        self.assertEqual(respuesta_impresion.status_code, 200)
        self.assertContains(respuesta_impresion, 'window.print()')
        self.assertContains(respuesta_impresion, self.patient.nombres_apellidos)
        self.assertContains(respuesta_impresion, 'Datos de la cita')
        self.assertContains(respuesta_impresion, 'Resumen de pago')
        self.assertContains(respuesta_impresion, 'class="numero-cita"')

        respuesta_pdf = client.get(
            reverse('descargar_cita_pdf', args=[self.appointment.pk])
        )
        self.assertEqual(respuesta_pdf.status_code, 200)
        self.assertEqual(respuesta_pdf['Content-Type'], 'application/pdf')
        self.assertIn(
            f'attachment; filename="cita-{self.appointment.pk}.pdf"',
            respuesta_pdf['Content-Disposition'],
        )
        self.assertTrue(respuesta_pdf.content.startswith(b'%PDF-'))

        client.force_login(self.professional)
        self.assertEqual(
            client.get(reverse('imprimir_cita', args=[self.appointment.pk])).status_code,
            403,
        )
        self.assertEqual(
            client.get(reverse('descargar_cita_pdf', args=[self.appointment.pk])).status_code,
            403,
        )

    def test_encabezado_semanal_muestra_septiembre(self):
        client = Client()
        client.force_login(self.admin)

        response = client.get(
            reverse('lista_citas_semana'),
            {'fecha': '2026-09-21'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'SEPTIEMBRE')
        self.assertNotContains(response, 'SETIEMBRE')

    def test_detalle_cita_muestra_pago_del_paquete_vinculado(self):
        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=3,
            precio_paquete=Decimal('90.00'),
            monto_pagado=Decimal('30.00'),
        )
        self.appointment.paquete = paquete
        self.appointment.save(update_fields=['paquete'])

        client = Client()
        client.force_login(self.admin)
        response = client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-pago-etiqueta="PAGO DEL PAQUETE"')
        self.assertContains(
            response,
            'data-pago="S/ 30.00 pagado de S/ 90.00 · saldo S/ 60.00"',
        )
        self.assertContains(response, 'data-pago-pagado="S/ 30.00"')
        self.assertContains(response, 'data-pago-total="S/ 90.00"')
        self.assertContains(response, 'data-pago-saldo="S/ 60.00"')
        self.assertContains(response, 'data-paquete="Paquete #1"')
        self.assertContains(response, 'data-paquete-url="/paquetes/1/"')
        self.assertContains(response, 'PAQUETE DE SESIONES')
        self.assertContains(response, 'CITA INCLUIDA')
        self.assertContains(response, 'id="detallePagoResumen"')
        self.assertContains(response, 'Saldo pendiente')
        self.assertNotContains(response, 'data-pago="0,00/0,00 (No pagó)"')

    def test_dashboard_muestra_resumen_visual_de_pago_en_cita_sin_paquete(self):
        self.appointment.monto_total = Decimal('90.00')
        self.appointment.monto_pagado = Decimal('30.00')
        self.appointment.save()
        client = Client()
        client.force_login(self.admin)

        response = client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-pago-etiqueta="PAGO DE LA CITA"')
        self.assertContains(response, 'data-pago-pagado="S/ 30.00"')
        self.assertContains(response, 'data-pago-total="S/ 90.00"')
        self.assertContains(response, 'data-pago-saldo="S/ 60.00"')
        self.assertContains(response, 'id="detallePagoResumen"')
        self.assertContains(response, 'Saldo pendiente')

    def test_dashboard_informa_paquete_a_recepcion_sin_exponer_montos(self):
        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=3,
            precio_paquete=Decimal('90.00'),
            monto_pagado=Decimal('30.00'),
        )
        self.appointment.paquete = paquete
        self.appointment.save(update_fields=['paquete'])

        client = Client()
        client.force_login(self.receptionist)
        response = client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-paquete="Paquete #1"')
        self.assertContains(response, 'PAQUETE DE SESIONES')
        self.assertNotContains(response, 'data-pago=')
        self.assertNotContains(response, '30,00 pagado')
        self.assertNotContains(response, 'saldo S/ 60.00')

    def test_dashboard_muestra_chips_para_cupos_ocupados_en_todas_las_especialidades(self):
        especialistas_fisio = [
            Especialista.objects.create(
                nombres=f'Fisio{i}', apellidos='Prueba', especialidad='FISIOTERAPIA'
            )
            for i in range(3)
        ]
        nombres = ['Ana Ocupada', 'Beto Ocupado', 'Celia Ocupada']
        for indice, especialista in enumerate(especialistas_fisio):
            paciente = Paciente.objects.create(
                nombres_apellidos=nombres[indice],
                dni=f'8765432{indice}',
                fecha_nacimiento=date(1990, 1, 1),
                sexo='F',
            )
            Cita.objects.create(
                paciente=paciente,
                especialista=especialista,
                fecha=date.today(),
                hora_inicio=time(10),
                hora_fin=time(11),
                motivo='FISIOTERAPIA',
            )

        client = Client()
        client.force_login(self.receptionist)
        response = client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.count(b'btn-ocupado-pill btn-ver-cita w-100'), 4)
        self.assertEqual(
            response.content.count(b'class="flex-fill p-1 inicio-cupo-ocupado"'), 4
        )
        self.assertEqual(response.content.count('🔒'.encode()), 4)
        for nombre in ('Paciente', 'Ana', 'Beto', 'Celia'):
            self.assertContains(response, f'<span class="nombre-truncado">{nombre}</span>', html=True)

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
        detalle_response = client.get(paquete_url)
        self.assertEqual(detalle_response.status_code, 200)
        self.assertContains(detalle_response, 'Descargar PDF')
        self.assertContains(detalle_response, 'Imprimir')
        print_response = client.get(
            reverse('imprimir_paquete', args=[paquete.pk])
        )
        self.assertEqual(print_response.status_code, 200)
        self.assertContains(print_response, f'INFORMACIÓN DEL PAQUETE Nº {paquete.pk}')
        self.assertContains(print_response, 'window.print()')
        self.assertContains(print_response, 'Historial de pagos')
        self.assertContains(print_response, 'Sesiones programadas')
        pdf_response = client.get(
            reverse('descargar_paquete_pdf', args=[paquete.pk])
        )
        self.assertEqual(pdf_response.status_code, 200)
        self.assertEqual(pdf_response['Content-Type'], 'application/pdf')
        self.assertIn(
            f'attachment; filename="paquete-{paquete.pk}.pdf"',
            pdf_response['Content-Disposition'],
        )
        self.assertTrue(pdf_response.content.startswith(b'%PDF-'))
        response = client.post(
            reverse('editar_paquete', args=[paquete.pk]),
            {
                'paciente': self.patient.pk,
                'especialista': self.specialist.pk,
                'servicio': 'PSICOLOGIA',
                'sesiones_total': '4',
                'precio_paquete': '200.00',
                'fecha_inicio': date.today().isoformat(),
                'observaciones': '',
                'pago_inicial': '25.00',
            },
        )
        self.assertEqual(response.status_code, 302)
        paquete.refresh_from_db()
        self.assertEqual(paquete.monto_pagado, Decimal('25.00'))
        self.assertEqual(
            paquete.transacciones_pago.get().metodo,
            'OTRO',
        )
        update_url = reverse('actualizar_pago', args=[self.appointment.pk])
        client.force_login(self.receptionist)
        self.assertEqual(
            client.get(reverse('descargar_paquete_pdf', args=[paquete.pk])).status_code,
            403,
        )
        self.assertEqual(
            client.get(reverse('imprimir_paquete', args=[paquete.pk])).status_code,
            403,
        )
        self.assertEqual(
            client.post(update_url, {'monto_total': '100', 'monto': '1'}).status_code,
            403,
        )

    def test_vencimiento_paquete_usa_ultima_cita_en_detalle_impresion_y_pdf(self):
        from reportlab.platypus import Table as ReportLabTable

        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=3,
            precio_paquete=Decimal('90.00'),
            fecha_vencimiento=date(2029, 1, 1),
        )
        citas = [
            (date(2030, 5, 2), 'PENDIENTE'),
            (date(2030, 5, 10), 'CONFIRMADA'),
            (date(2030, 5, 20), 'CANCELADA'),
        ]
        for fecha, estado in citas:
            Cita.objects.create(
                paciente=self.patient,
                especialista=self.specialist,
                fecha=fecha,
                hora_inicio=time(10),
                hora_fin=time(11),
                motivo='PSICOLOGIA',
                estado=estado,
                paquete=paquete,
            )

        client = Client()
        client.force_login(self.admin)
        detalle = client.get(reverse('detalle_paquete', args=[paquete.pk]))
        self.assertContains(detalle, '<dd>10/05/2030</dd>', html=True)
        impresion = client.get(reverse('imprimir_paquete', args=[paquete.pk]))
        self.assertContains(impresion, '<strong>10/05/2030</strong>', html=True)

        filas_pdf = []

        def capturar_tabla(data, *args, **kwargs):
            filas_pdf.extend([
                [
                    celda.getPlainText() if hasattr(celda, 'getPlainText') else str(celda)
                    for celda in fila
                ]
                for fila in data
            ])
            return ReportLabTable(data, *args, **kwargs)

        with patch('citas.views.Table', side_effect=capturar_tabla):
            pdf = client.get(reverse('descargar_paquete_pdf', args=[paquete.pk]))

        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b'%PDF-'))
        self.assertTrue(any(
            any('Vencimiento' in celda for celda in fila)
            and any('10/05/2030' in celda for celda in fila)
            for fila in filas_pdf
        ))

    def test_paquete_sin_citas_muestra_sin_vencimiento_en_detalle_y_pdf(self):
        from reportlab.platypus import Table as ReportLabTable

        paquete = PaqueteSesiones.objects.create(
            paciente=self.patient,
            especialista=self.specialist,
            servicio='PSICOLOGIA',
            sesiones_total=3,
            precio_paquete=Decimal('90.00'),
            fecha_vencimiento=date(2029, 1, 1),
        )
        client = Client()
        client.force_login(self.admin)

        detalle = client.get(reverse('detalle_paquete', args=[paquete.pk]))
        self.assertContains(detalle, '<dd>Sin vencimiento</dd>', html=True)
        impresion = client.get(reverse('imprimir_paquete', args=[paquete.pk]))
        self.assertContains(impresion, '<strong>Sin vencimiento</strong>', html=True)

        filas_pdf = []

        def capturar_tabla(data, *args, **kwargs):
            filas_pdf.extend([
                [
                    celda.getPlainText() if hasattr(celda, 'getPlainText') else str(celda)
                    for celda in fila
                ]
                for fila in data
            ])
            return ReportLabTable(data, *args, **kwargs)

        with patch('citas.views.Table', side_effect=capturar_tabla):
            pdf = client.get(reverse('descargar_paquete_pdf', args=[paquete.pk]))

        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b'%PDF-'))
        self.assertTrue(any(
            any('Vencimiento' in celda for celda in fila)
            and any('Sin vencimiento' in celda for celda in fila)
            for fila in filas_pdf
        ))

    def test_ficha_paciente_muestra_departamento_provincia_y_distrito(self):
        self.patient.departamento = 'Lima'
        self.patient.provincia = 'Lima'
        self.patient.distrito = 'Miraflores'
        self.patient.save(update_fields=['departamento', 'provincia', 'distrito'])
        client = Client()
        client.force_login(self.admin)

        response = client.get(reverse('detalle_paciente', args=[self.patient.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'DEPARTAMENTO')
        self.assertContains(response, 'Lima')
        self.assertContains(response, 'PROVINCIA')
        self.assertContains(response, 'DISTRITO')
        self.assertContains(response, 'Miraflores')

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
            self.assertEqual(len(list(destinos[0].glob('datos-*.xlsx'))), 1)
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
class BackupExcelTests(TransactionTestCase):
    def test_excel_incluye_datos_y_notas_clinicas_sin_exportar_credenciales(self):
        from openpyxl import load_workbook

        usuario = User.objects.create_user(
            username='backup-clinico', password='Clave-Privada-De-Prueba-123!'
        )
        grupo = Group.objects.create(name='Profesionales clínicos')
        usuario.groups.add(grupo)
        paciente = Paciente.objects.create(
            nombres_apellidos='Paciente Excel',
            dni='87654321',
        )
        paciente_con_texto_formula = Paciente.objects.create(
            nombres_apellidos='=1+1',
            dni='12344321',
        )
        NotaClinica.objects.create(
            paciente=paciente,
            profesional=usuario,
            tipo='NOTA',
            contenido='Contenido clínico de respaldo',
        )
        especialista = Especialista.objects.create(
            nombres='Ana',
            apellidos='Fisioterapeuta',
            especialidad='FISIOTERAPIA',
        )
        paquete = PaqueteSesiones.objects.create(
            paciente=paciente,
            servicio='FISIOTERAPIA',
            sesiones_total=10,
            precio_paquete=Decimal('300.00'),
            monto_pagado=Decimal('300.00'),
        )
        Cita.objects.create(
            paciente=paciente,
            especialista=especialista,
            fecha=date.today(),
            hora_inicio=time(9),
            hora_fin=time(10),
            paquete=paquete,
        )

        with tempfile.TemporaryDirectory() as temp:
            backup_root = Path(temp) / 'backups'
            with override_settings(BACKUP_DIR=backup_root):
                call_command('backup_fisioterapia', verbosity=0)

            backup_dir = next(backup_root.glob('backup-????????-??????'))
            libro = load_workbook(
                next(backup_dir.glob('datos-*.xlsx')),
                read_only=True,
                data_only=False,
            )
            try:
                self.assertIn('Pacientes', libro.sheetnames)
                hoja_pacientes = libro['Pacientes']
                filas_pacientes = list(hoja_pacientes.values)
                encabezados = filas_pacientes[0]
                fila_paciente = next(
                    fila for fila in filas_pacientes[1:]
                    if '87654321' == fila[encabezados.index('DNI')]
                )
                self.assertEqual(
                    fila_paciente[encabezados.index('Nombres y apellidos')],
                    'Paciente Excel',
                )
                self.assertEqual(fila_paciente[encabezados.index('DNI')], '87654321')
                fila_formula = next(
                    fila for fila in filas_pacientes[1:]
                    if '12344321' == fila[encabezados.index('DNI')]
                )
                celda_formula = hoja_pacientes.cell(
                    row=filas_pacientes.index(fila_formula) + 1,
                    column=encabezados.index('Nombres y apellidos') + 1,
                )
                self.assertEqual(celda_formula.data_type, 's')

                hoja_notas = next(
                    hoja for hoja in libro.worksheets
                    if hoja.title.casefold().startswith('nota')
                )
                self.assertIn(
                    'Contenido clínico de respaldo',
                    [valor for fila in hoja_notas.values for valor in fila],
                )
                hoja_citas = libro['Citas']
                filas_citas = list(hoja_citas.values)
                encabezados_citas = filas_citas[0]
                self.assertGreater(len(filas_citas), 1)
                fila_cita = filas_citas[1]
                self.assertEqual(
                    fila_cita[encabezados_citas.index('Paciente')],
                    'Paciente Excel',
                )
                self.assertEqual(
                    fila_cita[encabezados_citas.index('Especialista')],
                    'Ana Fisioterapeuta',
                )
                self.assertEqual(
                    fila_cita[encabezados_citas.index('Monto pagado')],
                    300,
                )
                self.assertEqual(
                    fila_cita[encabezados_citas.index('Monto total')],
                    300,
                )
                self.assertEqual(
                    fila_cita[encabezados_citas.index('Estado de pago (código)')],
                    'PAGADO',
                )
                self.assertEqual(
                    fila_cita[encabezados_citas.index('Estado de pago')],
                    'Pagado',
                )
                self.assertEqual(
                    fila_cita[encabezados_citas.index('Saldo pendiente')],
                    0,
                )
                self.assertIn('Usuarios', libro.sheetnames)
                valores_usuarios = [
                    valor
                    for fila in libro['Usuarios'].values
                    for valor in fila
                ]
                self.assertIn('backup-clinico', valores_usuarios)
                self.assertIn('Profesionales clínicos', valores_usuarios)
                self.assertNotIn('Clave-Privada-De-Prueba-123!', valores_usuarios)
                self.assertFalse(any(
                    encabezado and 'password' in str(encabezado).casefold()
                    for hoja in libro.worksheets
                    for fila in hoja.iter_rows(min_row=1, max_row=1, values_only=True)
                    for encabezado in fila
                ))
            finally:
                libro.close()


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
        self.assertIn('TERAPIA FÍSICA Y REHABILITACIÓN', html)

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


class PacienteFormHistoriaClinicaTests(TestCase):
    def paciente_data(self, historia_clinica):
        return {
            'nombres_apellidos': 'Paciente de prueba',
            'historia_clinica': historia_clinica,
            'dni': '12345678',
            'fecha_nacimiento': '1990-01-01',
            'sexo': 'F',
            'nacionalidad': 'Peruana',
        }

    def test_historia_clinica_es_editable_y_se_guarda(self):
        formulario = PacienteForm(data=self.paciente_data('H.C.L. 0744'))

        self.assertTrue(formulario.is_valid(), formulario.errors)
        paciente = formulario.save()
        self.assertEqual(paciente.historia_clinica, 'H.C.L. 0744')

        formulario_edicion = PacienteForm(
            data=self.paciente_data('H.C.L. 0991'),
            instance=paciente,
        )
        self.assertTrue(formulario_edicion.is_valid(), formulario_edicion.errors)
        self.assertEqual(
            formulario_edicion.save().historia_clinica,
            'H.C.L. 0991',
        )

    def test_historia_clinica_puede_dejarse_vacia(self):
        formulario = PacienteForm(data=self.paciente_data(''))

        self.assertTrue(formulario.is_valid(), formulario.errors)
        self.assertIsNone(formulario.save().historia_clinica)

    def test_historia_clinica_no_se_repite(self):
        Paciente.objects.create(
            nombres_apellidos='Paciente existente',
            historia_clinica='H.C.L. 0744',
            dni='87654321',
            fecha_nacimiento=date(1990, 1, 1),
            sexo='F',
        )
        formulario = PacienteForm(data=self.paciente_data('H.C.L. 0744'))

        self.assertFalse(formulario.is_valid())
        self.assertIn('historia_clinica', formulario.errors)


class PacienteHistoriaClinicaViewTests(TestCase):
    def setUp(self):
        usuario = User.objects.create_user(username='recepcion', password='test-pass')
        grupo_recepciones, _ = Group.objects.get_or_create(name='Recepcionistas')
        usuario.groups.add(grupo_recepciones)
        self.client.force_login(usuario)
        self.paciente = Paciente.objects.create(
            nombres_apellidos='Paciente de prueba',
            historia_clinica='H.C.L. 0744',
            dni='12345678',
            fecha_nacimiento=date(1990, 1, 1),
            sexo='F',
        )

    def test_formulario_muestra_campo_editable_de_historia_clinica(self):
        respuesta = self.client.get(reverse('crear_paciente'))

        self.assertContains(respuesta, 'name="historia_clinica"')
        self.assertContains(respuesta, 'placeholder="H.C.L. 0000"')

    def test_placeholder_no_reemplaza_historia_clinica_guardada(self):
        campo = str(PacienteForm(instance=self.paciente)['historia_clinica'])

        self.assertIn('placeholder="H.C.L. 0000"', campo)
        self.assertIn('value="H.C.L. 0744"', campo)

    def test_lista_permite_buscar_por_historia_clinica(self):
        respuesta = self.client.get(
            reverse('lista_pacientes'),
            {'q': 'H.C.L. 0744'},
        )

        self.assertContains(respuesta, self.paciente.historia_clinica)
        self.assertContains(respuesta, self.paciente.nombres_apellidos)

    def test_lista_muestra_alerta_solo_si_faltan_datos_personales_requeridos(self):
        incompletos = [
            {
                'nombres_apellidos': 'Falta celular',
                'celular': '',
                'fecha_nacimiento': date(1990, 1, 1),
                'sexo': 'F',
            },
            {
                'nombres_apellidos': 'Falta nacimiento',
                'celular': '999888777',
                'fecha_nacimiento': None,
                'sexo': 'F',
            },
            {
                'nombres_apellidos': 'Falta sexo',
                'celular': '999888777',
                'fecha_nacimiento': date(1990, 1, 1),
                'sexo': '',
            },
        ]
        for datos in incompletos:
            Paciente.objects.create(**datos)

        Paciente.objects.create(
            nombres_apellidos='Solo falta historia',
            celular='999888777',
            fecha_nacimiento=date(1990, 1, 1),
            sexo='F',
        )

        for datos in incompletos:
            with self.subTest(paciente=datos['nombres_apellidos']):
                respuesta = self.client.get(
                    reverse('lista_pacientes'),
                    {'q': datos['nombres_apellidos']},
                )
                self.assertContains(respuesta, 'Datos incompletos')

        respuesta = self.client.get(
            reverse('lista_pacientes'),
            {'q': 'Solo falta historia'},
        )
        self.assertNotContains(respuesta, 'Datos incompletos')


class CitaFormEspecialistaTests(TestCase):
    def setUp(self):
        self.especialista = Especialista.objects.create(
            nombres='Ana',
            apellidos='Fisio',
            especialidad='FISIOTERAPIA',
        )
        self.otro_especialista = Especialista.objects.create(
            nombres='Luis',
            apellidos='General',
            especialidad='MEDICINA_GENERAL',
        )
        self.paciente = Paciente.objects.create(
            nombres_apellidos='Paciente de prueba',
            dni='12345678',
            fecha_nacimiento=date(1990, 1, 1),
            sexo='F',
        )

    def datos(self, especialista):
        return {
            'paciente': self.paciente.pk,
            'especialista': especialista.pk,
            'motivo': 'FISIOTERAPIA',
            'fecha': '2030-01-02',
            'hora_inicio': '09:00',
            'hora_fin': '10:00',
            'estado': 'PENDIENTE',
            'monto_total': '',
            'monto_pagado': '',
        }

    def test_incluye_especialista_activo_del_servicio(self):
        formulario = CitaForm(data=self.datos(self.especialista))

        self.assertTrue(formulario.is_valid(), formulario.errors)

    def test_especialista_es_opcional_al_crear_una_cita(self):
        datos = self.datos(self.especialista)
        datos['especialista'] = ''
        formulario = CitaForm(data=datos)

        self.assertFalse(formulario.fields['especialista'].required)
        self.assertTrue(formulario.is_valid(), formulario.errors)
        cita = formulario.save(commit=False)
        cita.full_clean()
        cita.save()

        self.assertIsNone(cita.especialista_id)

    def test_rechaza_especialista_de_otro_servicio(self):
        formulario = CitaForm(data=self.datos(self.otro_especialista))

        self.assertFalse(formulario.is_valid())
        self.assertIn('especialista', formulario.errors)

    def test_normaliza_nombre_legacy_al_guardar(self):
        especialista = Especialista.objects.create(
            nombres='Rosa',
            apellidos='Terapeuta',
            especialidad='Fisioterapia',
        )

        self.assertEqual(especialista.especialidad, 'FISIOTERAPIA')

    def test_lista_especialistas_muestra_etiqueta_sin_cambiar_codigo(self):
        usuario = User.objects.create_superuser(
            username='admin-especialistas',
            email='admin-especialistas@example.com',
            password='test-password',
        )
        client = Client()
        client.force_login(usuario)

        respuesta = client.get(reverse('lista_especialistas'))

        self.assertContains(respuesta, 'TERAPIA FÍSICA Y REHABILITACIÓN')
        self.assertNotContains(respuesta, 'FISIOTERAPIA')
        self.assertEqual(self.especialista.especialidad, 'FISIOTERAPIA')


class CitaPacienteProvisionalTests(TestCase):
    def setUp(self):
        usuario = User.objects.create_user(username='recepcion-citas', password='test-pass')
        grupo, _ = Group.objects.get_or_create(name='Recepcionistas')
        usuario.groups.add(grupo)
        self.client.force_login(usuario)
        self.especialista = Especialista.objects.create(
            nombres='Ana',
            apellidos='Fisio',
            especialidad='FISIOTERAPIA',
        )

    def datos_cita(self, **cambios):
        datos = {
            'paciente_mode': 'nuevo',
            'nuevo_paciente_nombre': 'Paciente Nuevo',
            'nuevo_paciente_dni': '',
            'especialista': self.especialista.pk,
            'fecha': '2031-02-01',
            'hora_inicio': '09:00',
            'hora_fin': '10:00',
            'estado': 'PENDIENTE',
            'motivo': 'FISIOTERAPIA',
            'tipo_sesion': '',
        }
        datos.update(cambios)
        return datos

    def test_crea_cita_y_ficha_provisional_sin_dni_ni_datos_pendientes(self):
        respuesta = self.client.post(reverse('crear_cita'), self.datos_cita())

        self.assertRedirects(respuesta, reverse('lista_citas'))
        cita = Cita.objects.get()
        paciente = cita.paciente
        self.assertEqual(paciente.nombres_apellidos, 'Paciente Nuevo')
        self.assertIsNone(paciente.dni)
        self.assertIsNone(paciente.fecha_nacimiento)
        self.assertEqual(paciente.sexo, '')
        self.assertEqual(paciente.nacionalidad, '')
        self.assertEqual(paciente.celular, '')
        self.assertIsNone(paciente.historia_clinica)
        self.assertEqual(paciente.estado_civil, '')
        self.assertEqual(paciente.ocupacion, '')
        self.assertEqual(paciente.domicilio, '')
        self.assertEqual(paciente.departamento, '')
        self.assertEqual(paciente.provincia, '')
        self.assertEqual(paciente.distrito, '')

    def test_crea_cita_sin_especialista_y_dashboard_no_falla(self):
        respuesta = self.client.post(
            reverse('crear_cita'),
            self.datos_cita(especialista=''),
        )

        self.assertRedirects(respuesta, reverse('lista_citas'))
        cita = Cita.objects.get()
        self.assertIsNone(cita.especialista_id)
        self.especialista.activo = False
        self.especialista.save(update_fields=['activo'])
        inicio = self.client.get(
            reverse('dashboard'),
            {'fecha': '2031-02-01'},
        )
        self.assertEqual(inicio.status_code, 200)
        self.assertContains(inicio, 'Paciente Nuevo')
        self.assertContains(inicio, 'Sin asignar')

    def test_nombre_completo_es_obligatorio_para_paciente_nuevo(self):
        respuesta = self.client.post(
            reverse('crear_cita'),
            self.datos_cita(nuevo_paciente_nombre=''),
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Ingresa el nombre completo del paciente.')
        self.assertEqual(Paciente.objects.count(), 0)
        self.assertEqual(Cita.objects.count(), 0)

    def test_crea_ficha_provisional_con_dni_opcional(self):
        respuesta = self.client.post(
            reverse('crear_cita'),
            self.datos_cita(nuevo_paciente_dni='87654321'),
        )

        self.assertRedirects(respuesta, reverse('lista_citas'))
        self.assertEqual(Cita.objects.get().paciente.dni, '87654321')

    def test_reutiliza_el_flujo_de_paciente_existente(self):
        paciente = Paciente.objects.create(
            nombres_apellidos='Paciente Registrado',
            dni='12345678',
            fecha_nacimiento=date(1990, 1, 1),
            sexo='F',
        )
        respuesta = self.client.post(
            reverse('crear_cita'),
            self.datos_cita(paciente_mode='existente', paciente=paciente.pk),
        )

        self.assertRedirects(respuesta, reverse('lista_citas'))
        self.assertEqual(Cita.objects.get().paciente, paciente)
        self.assertEqual(Paciente.objects.count(), 1)

    def test_dni_duplicado_muestra_error_y_no_crea_cita(self):
        Paciente.objects.create(
            nombres_apellidos='Paciente Registrado',
            dni='12345678',
            fecha_nacimiento=date(1990, 1, 1),
            sexo='F',
        )
        respuesta = self.client.post(
            reverse('crear_cita'),
            self.datos_cita(nuevo_paciente_dni='12345678'),
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Este DNI ya está registrado.')
        self.assertEqual(Cita.objects.count(), 0)
        self.assertEqual(Paciente.objects.count(), 1)

    def test_dni_invalido_muestra_error_y_no_crea_cita(self):
        respuesta = self.client.post(
            reverse('crear_cita'),
            self.datos_cita(nuevo_paciente_dni='1234'),
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'El DNI debe tener 8 dígitos numéricos.')
        self.assertEqual(Cita.objects.count(), 0)
        self.assertEqual(Paciente.objects.count(), 0)

    def test_conflicto_de_cupo_no_guarda_la_ficha_provisional(self):
        for indice in range(3):
            paciente = Paciente.objects.create(
                nombres_apellidos=f'Paciente Agendado {indice}',
                dni=f'1234567{indice}',
                fecha_nacimiento=date(1990, 1, 1),
                sexo='F',
            )
            Cita.objects.create(
                paciente=paciente,
                especialista=self.especialista,
                fecha=date(2031, 2, 1),
                hora_inicio=time(9),
                hora_fin=time(10),
            )

        respuesta = self.client.post(reverse('crear_cita'), self.datos_cita())

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Ya se alcanzó el cupo máximo')
        self.assertEqual(Cita.objects.count(), 3)
        self.assertEqual(Paciente.objects.count(), 3)

    def test_paciente_provisional_puede_completarse_despues(self):
        paciente = Paciente.objects.create(
            nombres_apellidos='Paciente Pendiente',
            dni=None,
            fecha_nacimiento=None,
            sexo='',
            nacionalidad='',
        )
        respuesta = self.client.post(reverse('editar_paciente', args=[paciente.pk]), {
            'nombres_apellidos': 'Paciente Pendiente',
            'dni': '12345678',
            'historia_clinica': 'H.C.L. 0744',
            'celular': '999888777',
            'fecha_nacimiento': '1990-01-01',
            'sexo': 'F',
            'estado_civil': '',
            'nacionalidad': 'Peruana',
            'ocupacion': 'Terapeuta',
            'domicilio': 'Calle 1',
            'departamento': '',
            'provincia': '',
            'distrito': '',
        })

        self.assertRedirects(
            respuesta, reverse('detalle_paciente', args=[paciente.pk])
        )
        actualizado = Paciente.objects.get(pk=paciente.pk)
        self.assertEqual(actualizado.dni, '12345678')
        self.assertEqual(actualizado.historia_clinica, 'H.C.L. 0744')
        self.assertEqual(actualizado.fecha_nacimiento, date(1990, 1, 1))
        self.assertEqual(actualizado.sexo, 'F')

    def test_formulario_paciente_acepta_datos_opcionales_vacios(self):
        formulario = PacienteForm(data={
            'nombres_apellidos': 'Paciente sin datos',
            'dni': '',
            'historia_clinica': '',
            'celular': '',
            'fecha_nacimiento': '',
            'sexo': '',
            'estado_civil': '',
            'nacionalidad': '',
            'ocupacion': '',
            'domicilio': '',
            'departamento': '',
            'provincia': '',
            'distrito': '',
        })

        self.assertTrue(formulario.is_valid(), formulario.errors)
        paciente = formulario.save()
        self.assertIsNone(paciente.dni)
        self.assertIsNone(paciente.fecha_nacimiento)
        self.assertEqual(paciente.sexo, '')
        self.assertEqual(paciente.nacionalidad, '')
