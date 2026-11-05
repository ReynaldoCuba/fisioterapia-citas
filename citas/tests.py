from datetime import date, time

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .forms import CitaForm
from .forms import PacienteForm
from .models import Especialista, Paciente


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
        self.assertContains(respuesta, 'placeholder="H.C.L. 0744"')

    def test_lista_permite_buscar_por_historia_clinica(self):
        respuesta = self.client.get(
            reverse('lista_pacientes'),
            {'q': 'H.C.L. 0744'},
        )

        self.assertContains(respuesta, self.paciente.historia_clinica)
        self.assertContains(respuesta, self.paciente.nombres_apellidos)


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
