from django.contrib import admin

from .models import Cita, Paciente, Especialista


@admin.register(Paciente)
class PacienteAdmin(admin.ModelAdmin):
    list_display = ('nombres_apellidos', 'historia_clinica', 'dni', 'celular', 'edad', 'sexo', 'fecha_registro')
    search_fields = ('nombres_apellidos', 'historia_clinica', 'dni')
    list_filter = ('sexo', 'estado_civil')


@admin.register(Especialista)
class EspecialistaAdmin(admin.ModelAdmin):
    list_display = ('nombres', 'apellidos', 'especialidad', 'activo')
    list_filter = ('activo',)
    search_fields = ('nombres', 'apellidos')


@admin.register(Cita)
class CitaAdmin(admin.ModelAdmin):
    list_display = ('paciente', 'especialista', 'fecha', 'hora_inicio', 'hora_fin', 'estado')
    list_filter = ('estado', 'especialista', 'fecha')
    search_fields = ('paciente__nombres_apellidos', 'paciente__dni')
    date_hierarchy = 'fecha'
    exclude = (
        'observaciones', 'motivo_cancelacion',
        'monto_total', 'monto_pagado', 'estado_pago',
    )
