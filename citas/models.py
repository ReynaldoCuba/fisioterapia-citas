from datetime import date, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

ESPECIALIDAD_CHOICES = [
    ('FISIOTERAPIA', 'Fisioterapia'),
    ('PSICOLOGIA', 'Psicología'),
    ('MEDICINA_GENERAL', 'Medicina General'),
    ('NUTRICION', 'Nutrición'),
    ('NEUROLOGIA', 'Neurología'),
]
# Cuántos pacientes se pueden atender en simultáneo por cada especialidad.
# Si una especialidad no aparece aquí, se asume cupo de 1 (un paciente a la vez).
CAPACIDAD_POR_ESPECIALIDAD = {
    'FISIOTERAPIA': 3,
}
CAPACIDAD_POR_DEFECTO = 1

class Especialista(models.Model):
    """FisioEspecialista que atiende las sesiones (recurso a reservar)."""

    nombres = models.CharField('Nombres', max_length=100)
    apellidos = models.CharField('Apellidos', max_length=100)
    especialidad = models.CharField(
        'Especialidad', max_length=30, choices=ESPECIALIDAD_CHOICES, blank=True
    )
    celular = models.CharField('Celular', max_length=15, blank=True)
    activo = models.BooleanField('Activo', default=True)

    class Meta:
        verbose_name = 'Especialista'
        verbose_name_plural = 'Especialistas'
        ordering = ['apellidos', 'nombres']

    def __str__(self):
        return f'{self.nombres} {self.apellidos}'

    def save(self, *args, **kwargs):
        if self.nombres:
            self.nombres = self.nombres.strip().title()
        if self.apellidos:
            self.apellidos = self.apellidos.strip().title()
        super().save(*args, **kwargs)

class Paciente(models.Model):
    """Datos del paciente, tomados de la ficha física de admisión."""

    SEXO_CHOICES = [
        ('M', 'Masculino'),
        ('F', 'Femenino'),
    ]

    ESTADO_CIVIL_CHOICES = [
        ('SOLTERO', 'Soltero(a)'),
        ('CASADO', 'Casado(a)'),
        ('DIVORCIADO', 'Divorciado(a)'),
        ('VIUDO', 'Viudo(a)'),
        ('CONVIVIENTE', 'Conviviente'),
    ]

    nombres_apellidos = models.CharField('Nombres y apellidos', max_length=200)
    dni = models.CharField('DNI', max_length=8, unique=True)
    celular = models.CharField('Celular', max_length=15, blank=True)
    fecha_nacimiento = models.DateField('Fecha de nacimiento')
    sexo = models.CharField('Sexo', max_length=1, choices=SEXO_CHOICES)
    estado_civil = models.CharField(
        'Estado civil', max_length=20, choices=ESTADO_CIVIL_CHOICES, blank=True
    )
    nacionalidad = models.CharField('Nacionalidad', max_length=60, default='Peruana')
    ocupacion = models.CharField('Ocupación', max_length=100, blank=True)
    domicilio = models.CharField('Domicilio', max_length=255, blank=True)

    fecha_registro = models.DateField('Fecha de registro', auto_now_add=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='Registrado por',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pacientes_registrados',
    )

    class Meta:
        verbose_name = 'Paciente'
        verbose_name_plural = 'Pacientes'
        ordering = ['nombres_apellidos']

    def __str__(self):
        return f'{self.nombres_apellidos} (DNI {self.dni})'

    @property
    def edad(self):
        """Edad calculada a partir de la fecha de nacimiento."""
        if not self.fecha_nacimiento:
            return None
        hoy = date.today()
        anios = hoy.year - self.fecha_nacimiento.year
        if (hoy.month, hoy.day) < (self.fecha_nacimiento.month, self.fecha_nacimiento.day):
            anios -= 1
        return anios

    def save(self, *args, **kwargs):
        if self.nombres_apellidos:
            self.nombres_apellidos = self.nombres_apellidos.strip().title()
        super().save(*args, **kwargs)    

MOTIVO_CHOICES = [
    ('FISIOTERAPIA', 'Fisioterapia'),
    ('PSICOLOGIA', 'Psicología'),
    ('MEDICINA_GENERAL', 'Medicina General'),
    ('NUTRICION', 'Nutrición'),
    ('NEUROLOGIA', 'Neurología'),
]

class Cita(models.Model):
    """Una reserva/cita entre un paciente y un Especialista."""

    ESTADO_CHOICES = [
        ('PENDIENTE', 'Pendiente'),
        ('CONFIRMADA', 'Confirmada'),
        ('ATENDIDA', 'Atendida'),
        ('CANCELADA', 'Cancelada'),
        ('NO_ASISTIO', 'No asistió'),
    ]

    paciente = models.ForeignKey(
        Paciente, verbose_name='Paciente', on_delete=models.PROTECT, related_name='citas'
    )
    especialista = models.ForeignKey(
        Especialista, verbose_name='Especialista', on_delete=models.PROTECT, related_name='citas'
    )
    fecha = models.DateField('Fecha')
    hora_inicio = models.TimeField('Hora de inicio')
    hora_fin = models.TimeField('Hora de fin')
    estado = models.CharField(
        'Estado', max_length=15, choices=ESTADO_CHOICES, default='PENDIENTE'
    )
    motivo = models.CharField(
        'Servicio', max_length=30, choices=MOTIVO_CHOICES, blank=True
    )
    observaciones = models.TextField('Observaciones', blank=True)

    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='Registrado por',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='citas_registradas',
    )
    creado_en = models.DateTimeField('Creado el', auto_now_add=True)
    actualizado_en = models.DateTimeField('Actualizado el', auto_now=True)

    class Meta:
        verbose_name = 'Cita'
        verbose_name_plural = 'Citas'
        ordering = ['fecha', 'hora_inicio']

    def __str__(self):
        return f'{self.paciente} - {self.fecha} {self.hora_inicio}'

    def clean(self):
        errores = {}

        if self.hora_inicio and self.hora_fin and self.hora_fin <= self.hora_inicio:
            errores['hora_fin'] = 'La hora de fin debe ser posterior a la hora de inicio.'

        if self.fecha:
            limite_pasado = date.today() - timedelta(days=730)  # 2 años atrás
            if self.fecha < limite_pasado:
                errores['fecha'] = (
                    'La fecha ingresada es demasiado antigua (más de 2 años atrás). '
                    'Verifica que no haya un error de tipeo.'
                )

        if self.fecha and self.hora_inicio and self.hora_fin and self.especialista_id:
            # 1) El cupo total de la especialidad (ej. Fisioterapia = 3 pacientes en simultáneo)
            capacidad = CAPACIDAD_POR_ESPECIALIDAD.get(
                self.especialista.especialidad, CAPACIDAD_POR_DEFECTO
            )
            traslape_especialidad = Cita.objects.filter(
                especialista__especialidad=self.especialista.especialidad,
                fecha=self.fecha,
                hora_inicio__lt=self.hora_fin,
                hora_fin__gt=self.hora_inicio,
            ).exclude(estado='CANCELADA')
            if self.pk:
                traslape_especialidad = traslape_especialidad.exclude(pk=self.pk)

            if traslape_especialidad.count() >= capacidad:
                errores['__all__'] = (
                    f'Ya se alcanzó el cupo máximo de {capacidad} paciente(s) simultáneos '
                    f'para {self.especialista.get_especialidad_display()} en ese horario.'
                )

            # 2) Que ESE especialista puntual no esté ya ocupado a esa hora
            #    (una misma persona no puede atender a 2 pacientes a la vez).
            traslape_especialista = Cita.objects.filter(
                especialista=self.especialista,
                fecha=self.fecha,
                hora_inicio__lt=self.hora_fin,
                hora_fin__gt=self.hora_inicio,
            ).exclude(estado='CANCELADA')
            if self.pk:
                traslape_especialista = traslape_especialista.exclude(pk=self.pk)

            if traslape_especialista.exists():
                errores['especialista'] = (
                    f'{self.especialista} ya tiene una cita en ese horario.'
                )

        # 3) Que ESE paciente puntual no tenga ya otra cita a esa hora
        #    (sin importar el especialista o el servicio).
        if self.fecha and self.hora_inicio and self.hora_fin and self.paciente_id:
            traslape_paciente = Cita.objects.filter(
                paciente=self.paciente,
                fecha=self.fecha,
                hora_inicio__lt=self.hora_fin,
                hora_fin__gt=self.hora_inicio,
            ).exclude(estado='CANCELADA')
            if self.pk:
                traslape_paciente = traslape_paciente.exclude(pk=self.pk)

            if traslape_paciente.exists():
                errores['paciente'] = (
                    f'{self.paciente} ya tiene otra cita registrada en ese horario.'
                )

        if errores:
            raise ValidationError(errores)

