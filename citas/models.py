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

    departamento = models.CharField('Departamento', max_length=100, blank=True) 
    provincia = models.CharField('Provincia', max_length=100, blank=True) 
    distrito = models.CharField('Distrito', max_length=100, blank=True)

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
        ('REPROGRAMADA', 'Reprogramada'),
        ('ATENDIDA', 'Atendida'),
        ('CANCELADA', 'Cancelada'),
        ('NO_ASISTIO', 'No asistió'),
    ]

    ESTADO_PAGO_CHOICES = [
        ('PAGADO', 'Pagado'),
        ('PARCIAL', 'Pago parcial'),
        ('NO_PAGO', 'No pagó'),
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

    monto_total = models.DecimalField(
        'Monto total', max_digits=8, decimal_places=2, default=0
    )
    monto_pagado = models.DecimalField(
        'Monto pagado', max_digits=8, decimal_places=2, default=0
    )
    estado_pago = models.CharField(
        'Estado de pago', max_length=10, choices=ESTADO_PAGO_CHOICES, default='NO_PAGO'
    )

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
    motivo_cancelacion = models.TextField('Motivo de cancelación', blank=True)
    cancelada_en = models.DateTimeField('Cancelada el', null=True, blank=True)
    cancelada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='Cancelada por',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='citas_canceladas',
    )
    reprogramada_desde = models.ForeignKey(
        'self',
        verbose_name='Reprogramada desde',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='cita_reprogramada',
    )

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

            # 2) Que ESE especialista puntual no supere SU propio cupo simultáneo
            #    (ej. un fisioterapeuta puede atender hasta 3 pacientes a la vez;
            #    para especialidades sin cupo configurado, el límite es 1 = no se puede solapar).
            traslape_especialista = Cita.objects.filter(
                especialista=self.especialista,
                fecha=self.fecha,
                hora_inicio__lt=self.hora_fin,
                hora_fin__gt=self.hora_inicio,
            ).exclude(estado='CANCELADA')
            if self.pk:
                traslape_especialista = traslape_especialista.exclude(pk=self.pk)

            if traslape_especialista.count() >= capacidad:
                errores['especialista'] = (
                    f'{self.especialista} ya alcanzó su cupo máximo de {capacidad} '
                    f'paciente(s) simultáneos en ese horario.'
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

        if self.monto_pagado and self.monto_total and self.monto_pagado > self.monto_total:
            errores['monto_pagado'] = 'El monto pagado no puede ser mayor al monto total.'

        if errores:
            raise ValidationError(errores)

    def save(self, *args, **kwargs):
        if self.monto_total and self.monto_pagado >= self.monto_total:
            self.estado_pago = 'PAGADO'
        elif self.monto_pagado > 0:
            self.estado_pago = 'PARCIAL'
        else:
            self.estado_pago = 'NO_PAGO'
        super().save(*args, **kwargs)


# ---------------------------------------------------------------------------
# PAQUETE DE SESIONES
# ---------------------------------------------------------------------------

class PaqueteSesiones(models.Model):
    """Bloque de sesiones prepagadas para un paciente."""

    ESTADO_CHOICES = [
        ('ACTIVO',     'Activo'),
        ('COMPLETADO', 'Completado'),
        ('CANCELADO',  'Cancelado'),
    ]

    paciente = models.ForeignKey(
        Paciente,
        verbose_name='Paciente',
        on_delete=models.PROTECT,
        related_name='paquetes',
    )
    especialista = models.ForeignKey(
        Especialista,
        verbose_name='Especialista',
        on_delete=models.PROTECT,
        related_name='paquetes',
        null=True,
        blank=True,
        help_text='Opcional. Si el paquete es para un especialista específico.',
    )
    servicio = models.CharField(
        'Servicio',
        max_length=30,
        choices=MOTIVO_CHOICES,
        blank=True,
    )
    sesiones_total = models.PositiveSmallIntegerField(
        'Sesiones contratadas',
        default=10,
    )
    sesiones_usadas = models.PositiveSmallIntegerField(
        'Sesiones usadas',
        default=0,
    )
    precio_paquete = models.DecimalField(
        'Precio del paquete (S/)',
        max_digits=8,
        decimal_places=2,
        default=0,
    )
    monto_pagado = models.DecimalField(
        'Monto pagado (S/)',
        max_digits=8,
        decimal_places=2,
        default=0,
    )
    estado = models.CharField(
        'Estado',
        max_length=12,
        choices=ESTADO_CHOICES,
        default='ACTIVO',
    )
    observaciones = models.TextField('Observaciones', blank=True)
    fecha_inicio = models.DateField('Fecha de inicio', default=date.today)
    fecha_vencimiento = models.DateField(
        'Fecha de vencimiento',
        null=True,
        blank=True,
        help_text='Opcional. Fecha límite para usar las sesiones.',
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='Registrado por',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='paquetes_registrados',
    )
    creado_en = models.DateTimeField('Creado el', auto_now_add=True)
    actualizado_en = models.DateTimeField('Actualizado el', auto_now=True)

    class Meta:
        verbose_name = 'Paquete de Sesiones'
        verbose_name_plural = 'Paquetes de Sesiones'
        ordering = ['-creado_en']

    def __str__(self):
        return f'Paquete #{self.pk} – {self.paciente} ({self.sesiones_usadas}/{self.sesiones_total})'

    # ---- propiedades calculadas ----

    @property
    def sesiones_restantes(self):
        return max(self.sesiones_total - self.sesiones_usadas, 0)

    @property
    def porcentaje_uso(self):
        if self.sesiones_total == 0:
            return 0
        return int((self.sesiones_usadas / self.sesiones_total) * 100)

    @property
    def saldo_pendiente(self):
        return max(self.precio_paquete - self.monto_pagado, 0)

    @property
    def estado_pago(self):
        if self.monto_pagado >= self.precio_paquete and self.precio_paquete > 0:
            return 'PAGADO'
        elif self.monto_pagado > 0:
            return 'PARCIAL'
        return 'NO_PAGO'

    # ---- lógica de negocio ----

    def recalcular_contador(self):
        """Recalcula sesiones_usadas contando las sesiones con estado ATENDIDA.
        Llama a esto siempre que una SesionPaquete cambie de estado."""
        atendidas = self.sesiones.filter(estado='ATENDIDA').count()
        self.sesiones_usadas = atendidas
        if atendidas >= self.sesiones_total and self.estado == 'ACTIVO':
            self.estado = 'COMPLETADO'
        elif atendidas < self.sesiones_total and self.estado == 'COMPLETADO':
            self.estado = 'ACTIVO'
        self.save(update_fields=['sesiones_usadas', 'estado', 'actualizado_en'])

    def clean(self):
        errores = {}
        if self.sesiones_total is not None and self.sesiones_total < 1:
            errores['sesiones_total'] = 'El paquete debe tener al menos 1 sesión.'
        if self.sesiones_usadas is not None and self.sesiones_total is not None:
            if self.sesiones_usadas > self.sesiones_total:
                errores['sesiones_usadas'] = 'Las sesiones usadas no pueden superar el total.'
        if self.monto_pagado and self.precio_paquete:
            if self.monto_pagado > self.precio_paquete:
                errores['monto_pagado'] = 'El monto pagado no puede superar el precio del paquete.'
        if self.fecha_vencimiento and self.fecha_inicio:
            if self.fecha_vencimiento < self.fecha_inicio:
                errores['fecha_vencimiento'] = 'La fecha de vencimiento no puede ser anterior a la de inicio.'
        if errores:
            raise ValidationError(errores)


# ---------------------------------------------------------------------------
# SESIÓN INDIVIDUAL DENTRO DE UN PAQUETE
# ---------------------------------------------------------------------------

class SesionPaquete(models.Model):
    """Una sesión individual con fecha y hora dentro de un paquete prepagado."""

    ESTADO_CHOICES = [
        ('PROGRAMADA',  'Programada'),
        ('ATENDIDA',    'Atendida'),
        ('NO_ASISTIO',  'No asistió'),
        ('CANCELADA',   'Cancelada'),
    ]

    paquete = models.ForeignKey(
        PaqueteSesiones,
        verbose_name='Paquete',
        on_delete=models.CASCADE,
        related_name='sesiones',
    )
    fecha = models.DateField('Fecha')
    hora_inicio = models.TimeField('Hora de inicio', null=True, blank=True)
    hora_fin = models.TimeField('Hora de fin', null=True, blank=True)
    estado = models.CharField(
        'Estado',
        max_length=12,
        choices=ESTADO_CHOICES,
        default='PROGRAMADA',
    )
    observaciones = models.TextField('Observaciones / evolución', blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='Registrado por',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sesiones_registradas',
    )
    creado_en = models.DateTimeField('Creado el', auto_now_add=True)
    actualizado_en = models.DateTimeField('Actualizado el', auto_now=True)

    class Meta:
        verbose_name = 'Sesión de paquete'
        verbose_name_plural = 'Sesiones de paquete'
        ordering = ['fecha', 'hora_inicio', 'creado_en']

    def __str__(self):
        return f'Sesión {self.fecha} – {self.paquete}'

    def clean(self):
        errores = {}
        if self.hora_inicio and self.hora_fin and self.hora_fin <= self.hora_inicio:
            errores['hora_fin'] = 'La hora de fin debe ser posterior a la de inicio.'
        if errores:
            raise ValidationError(errores)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Mantiene el contador del paquete siempre sincronizado
        self.paquete.recalcular_contador()

    def delete(self, *args, **kwargs):
        paquete = self.paquete
        super().delete(*args, **kwargs)
        paquete.recalcular_contador()