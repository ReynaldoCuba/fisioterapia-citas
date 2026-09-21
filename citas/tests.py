from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase

from .forms import CitaForm
from .models import Especialista, Paciente


class CitaFormTest(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user(
            username='recepcionista',
            password='prueba-segura',
        )
        self.especialista = Especialista.objects.create(
            nombres='Ana',
            apellidos='Fisio',
            especialidad='FISIOTERAPIA',
        )
        self.paciente = Paciente.objects.create(
            nombres_apellidos='Paciente Prueba',
            dni='12345678',
            fecha_nacimiento=date(1990, 1, 1),
            sexo='F',
        )

    def test_selector_contexto_usa_objeto_json_y_conserva_especialista_inicial(self):
        self.client.force_login(self.usuario)

        respuesta = self.client.get(
            '/citas/nueva/',
            {'especialista': self.especialista.pk},
        )

        self.assertContains(
            respuesta,
            f'"{self.especialista.pk}": "FISIOTERAPIA"',
        )
        self.assertContains(
            respuesta,
            f'<option value="{self.especialista.pk}" selected>',
            html=False,
        )

    def test_formulario_rechaza_especialista_de_otro_servicio(self):
        formulario = CitaForm(
            data={
                'paciente': self.paciente.pk,
                'especialista': self.especialista.pk,
                'fecha': '2030-01-01',
                'hora_inicio': '09:00',
                'hora_fin': '10:00',
                'estado': 'PENDIENTE',
                'motivo': 'PSICOLOGIA',
                'observaciones': '',
                'monto_total': '',
                'monto_pagado': '',
            }
        )

        self.assertFalse(formulario.is_valid())
        self.assertIn('El especialista seleccionado no atiende el servicio elegido.', formulario.errors['especialista'])
