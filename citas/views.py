import json
from datetime import date, datetime, time, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.cache import never_cache
from django.utils.decorators import method_decorator

from django.conf import settings
from django.contrib.auth.models import Group, User

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .decorators import es_administrador, solo_administrador, solo_gestion_especialistas
from .forms import (
    CambiarPasswordForm, CitaForm, PacienteForm, RecepcionistaForm,
    EspecialistaForm, ReprogramarCitaForm, PaqueteForm,
)
from .models import CAPACIDAD_POR_DEFECTO, CAPACIDAD_POR_ESPECIALIDAD, ESPECIALIDAD_CHOICES, Cita, Paciente, Especialista, PaqueteSesiones

import calendar


# Horario de atención de la clínica (ajusta estos valores según tu horario real)
HORA_INICIO_ATENCION = time(8, 0)
HORA_FIN_ATENCION = time(19, 0)
MESES_NOMBRE = (
    '', 'ENERO', 'FEBRERO', 'MARZO', 'ABRIL', 'MAYO', 'JUNIO',
    'JULIO', 'AGOSTO', 'SETIEMBRE', 'OCTUBRE', 'NOVIEMBRE', 'DICIEMBRE',
)


def generar_bloques_horarios(hora_inicio, hora_fin):
    """Genera una lista de horas en punto, cada una hora, entre inicio y fin."""
    bloques = []
    actual = datetime.combine(date.today(), hora_inicio)
    limite = datetime.combine(date.today(), hora_fin)
    while actual < limite:
        bloques.append(actual.time())
        actual += timedelta(hours=1)
    return bloques

def _generar_datos_calendario(mes_actual, anio_actual):
    """Función auxiliar reutilizable para calcular los datos del calendario."""
    cal = calendar.Calendar(firstweekday=0)
    semanas_mes = cal.monthdayscalendar(anio_actual, mes_actual)

    MESES_ES = {
        1: 'ENERO', 2: 'FEBRERO', 3: 'MARZO', 4: 'ABRIL',
        5: 'MAYO', 6: 'JUNIO', 7: 'JULIO', 8: 'AGOSTO',
        9: 'SEPTIEMBRE', 10: 'OCTUBRE', 11: 'NOVIEMBRE', 12: 'DICIEMBRE'
    }
    nombre_mes = MESES_ES[mes_actual]

    if mes_actual == 1:
        mes_anterior, anio_anterior = 12, anio_actual - 1
    else:
        mes_anterior, anio_anterior = mes_actual - 1, anio_actual

    if mes_actual == 12:
        mes_siguiente, anio_siguiente = 1, anio_actual + 1
    else:
        mes_siguiente, anio_siguiente = mes_actual + 1, anio_actual

    hoy = date.today()
    dia_hoy = hoy.day if (mes_actual == hoy.month and anio_actual == hoy.year) else None

    return {
        'semanas_mes': semanas_mes,
        'nombre_mes': nombre_mes,
        'anio_actual': anio_actual,
        'dia_hoy': dia_hoy,
        'mes_anterior': mes_anterior,
        'anio_anterior': anio_anterior,
        'mes_siguiente': mes_siguiente,
        'anio_siguiente': anio_siguiente,
    }

# ---------------------------------------------------------------------------
# DASHBOARD
# ---------------------------------------------------------------------------
@never_cache
@login_required
def dashboard(request):
    hoy = date.today()
    citas_hoy = (
        Cita.objects.filter(fecha=hoy)
        .exclude(estado__in=['CANCELADA', 'REPROGRAMADA'])
        .select_related('paciente', 'especialista')
        .order_by('hora_inicio')
    )

    datos_calendario = _generar_datos_calendario(hoy.month, hoy.year)

    # --- Disponibilidad del día (antes vivía en CITAS > Disponibilidad) ---
    fecha_str = request.GET.get('fecha')
    try:
        fecha = date.fromisoformat(fecha_str) if fecha_str else hoy
    except ValueError:
        fecha = hoy

    bloques = generar_bloques_horarios(HORA_INICIO_ATENCION, HORA_FIN_ATENCION)

    citas_del_dia = list(
        Cita.objects.filter(fecha=fecha)
        .exclude(estado__in=['CANCELADA', 'REPROGRAMADA'])
        .select_related('paciente', 'especialista')
    )

    especialistas_activos = list(Especialista.objects.filter(activo=True))

    tabla = []
    for hora in bloques:
        siguiente_hora = (datetime.combine(fecha, hora) + timedelta(hours=1)).time()
        fila = {'hora': hora, 'hora_fin': siguiente_hora, 'celdas': []}

        for codigo_especialidad, _nombre in ESPECIALIDAD_CHOICES:
            especialistas_de_esta_especialidad = [
                e for e in especialistas_activos if e.especialidad == codigo_especialidad
            ]
            hay_especialistas = len(especialistas_de_esta_especialidad) > 0
            capacidad = CAPACIDAD_POR_ESPECIALIDAD.get(codigo_especialidad, CAPACIDAD_POR_DEFECTO)

            citas_en_esta_hora = [
                c for c in citas_del_dia
                if c.especialista.especialidad == codigo_especialidad
                and c.hora_inicio <= hora < c.hora_fin
            ]
            especialistas_ocupados_ids = {c.especialista_id for c in citas_en_esta_hora}
            especialistas_libres = [
                e for e in especialistas_de_esta_especialidad
                if e.id not in especialistas_ocupados_ids
            ]

            especialista_libre = especialistas_libres[0] if especialistas_libres else None

            # Un "espacio" por cada cita real ocupada, y un "espacio" por cada
            # especialista realmente libre — nunca se repite a la misma persona
            # ni se inventan espacios de más allá de la gente real disponible.
            espacios = []
            if hay_especialistas and capacidad > 1:
                for cita_ocupante in citas_en_esta_hora[:capacidad]:
                    espacios.append({
                        'ocupado': True,
                        'paciente_nombre': cita_ocupante.paciente.nombres_apellidos.split()[0],
                        'cita': cita_ocupante,
                    })
                cupos_restantes = max(capacidad - len(espacios), 0)
                for especialista_disponible in especialistas_libres[:cupos_restantes]:
                    espacios.append({
                        'ocupado': False,
                        'especialista': especialista_disponible,
                    })

            fila['celdas'].append({
                'especialista_libre': especialista_libre,
                'hay_especialistas': hay_especialistas,
                'ocupadas': len(citas_en_esta_hora),
                'capacidad': capacidad,
                'espacios': espacios,
                'cita_ocupante': citas_en_esta_hora[0] if citas_en_esta_hora else None,
            })
        tabla.append(fila)

    contexto = {
        'hoy': hoy,
        'citas_hoy': citas_hoy,
        'total_pacientes': Paciente.objects.count(),
        'total_citas_pendientes': Cita.objects.filter(estado='PENDIENTE').count(),
        'es_admin': es_administrador(request.user),
        # Disponibilidad del día
        'fecha': fecha,
        'especialidades': [nombre for _codigo, nombre in ESPECIALIDAD_CHOICES],
        'tabla': tabla,
        'fecha_anterior': fecha - timedelta(days=1),
        'fecha_siguiente': fecha + timedelta(days=1),
        **datos_calendario,
    }
    return render(request, 'citas/dashboard.html', contexto)

@never_cache
@login_required
def calendario_parcial(request):
    """Endpoint AJAX: devuelve solo el HTML interno del calendario."""
    mes_actual = int(request.GET.get('mes', date.today().month))
    anio_actual = int(request.GET.get('anio', date.today().year))

    datos_calendario = _generar_datos_calendario(mes_actual, anio_actual)
    return render(request, 'citas/_calendario_parcial.html', datos_calendario)


# ---------------------------------------------------------------------------
# PACIENTES
# ---------------------------------------------------------------------------
@never_cache
@login_required
def lista_pacientes(request):
    consulta = request.GET.get('q', '').strip()
    pacientes = Paciente.objects.all()
    if consulta:
        pacientes = pacientes.filter(
            Q(nombres_apellidos__icontains=consulta) | Q(dni__icontains=consulta)
        )

    paginador = Paginator(pacientes, 15)
    pagina = paginador.get_page(request.GET.get('page'))

    return render(
        request, 'citas/paciente_list.html', {'pagina': pagina, 'consulta': consulta}
    )

@never_cache
@login_required
def crear_paciente(request):
    if request.method == 'POST':
        formulario = PacienteForm(request.POST)
        if formulario.is_valid():
            paciente = formulario.save(commit=False)
            paciente.creado_por = request.user
            paciente.save()
            messages.success(request, f'Paciente "{paciente.nombres_apellidos}" registrado correctamente.')
            return redirect('detalle_paciente', pk=paciente.pk)
    else:
        formulario = PacienteForm()

    return render(request, 'citas/paciente_form.html', {'formulario': formulario, 'modo': 'crear'})

@never_cache
@login_required
def editar_paciente(request, pk):
    paciente = get_object_or_404(Paciente, pk=pk)
    if request.method == 'POST':
        formulario = PacienteForm(request.POST, instance=paciente)
        if formulario.is_valid():
            formulario.save()
            messages.success(request, 'Datos del paciente actualizados.')
            return redirect('detalle_paciente', pk=paciente.pk)
    else:
        formulario = PacienteForm(instance=paciente)

    return render(
        request, 'citas/paciente_form.html',
        {'formulario': formulario, 'modo': 'editar', 'paciente': paciente},
    )

@never_cache
@login_required
def detalle_paciente(request, pk):
    paciente = get_object_or_404(Paciente, pk=pk)
    citas = list(paciente.citas.select_related('especialista').order_by('-fecha', '-hora_inicio'))

    total_citas = len(citas)
    for indice, cita in enumerate(citas):
        cita.numero = total_citas - indice

    return render(request, 'citas/paciente_detalle.html', {
        'paciente': paciente,
        'citas': citas,
        'total_atendidas': sum(1 for c in citas if c.estado == 'ATENDIDA'),
        'total_canceladas': sum(1 for c in citas if c.estado == 'CANCELADA'),
        'total_no_asistio': sum(1 for c in citas if c.estado == 'NO_ASISTIO'),
        'total_reprogramadas': sum(1 for c in citas if c.estado == 'REPROGRAMADA'),
    })

# ---------------------------------------------------------------------------
# CITAS
# ---------------------------------------------------------------------------
@never_cache
@login_required
def lista_citas(request):
    fecha_str = request.GET.get('fecha')
    try:
        fecha_filtro = date.fromisoformat(fecha_str) if fecha_str else date.today()
    except ValueError:
        fecha_filtro = date.today()

    citas = (
        Cita.objects.filter(fecha=fecha_filtro)
        .select_related('paciente', 'especialista')
        .order_by('hora_inicio')
    )

    contexto = {
        'citas': citas,
        'fecha_filtro': fecha_filtro,
        'fecha_anterior': fecha_filtro - timedelta(days=1),
        'fecha_siguiente': fecha_filtro + timedelta(days=1),
    }
    return render(request, 'citas/cita_list.html', contexto)

@never_cache
@login_required
def lista_citas_semana(request):
    fecha_str = request.GET.get('fecha')
    try:
        fecha_base = date.fromisoformat(fecha_str) if fecha_str else date.today()
    except ValueError:
        fecha_base = date.today()

    inicio_semana = fecha_base - timedelta(days=fecha_base.weekday())  # lunes
    fin_semana = inicio_semana + timedelta(days=6)  # domingo

    citas = (
        Cita.objects.filter(fecha__range=[inicio_semana, fin_semana])
        .exclude(estado__in=['CANCELADA', 'REPROGRAMADA'])
        .select_related('paciente', 'especialista')
        .order_by('fecha', 'hora_inicio')
    )

    especialista_id = request.GET.get('especialista')
    if especialista_id:
        citas = citas.filter(especialista_id=especialista_id)

    citas_semana = list(citas)  # una sola consulta, se agrupa en Python
    dias_semana = []
    for i in range(7):
        dia = inicio_semana + timedelta(days=i)
        dias_semana.append({
            'fecha': dia,
            'citas': [c for c in citas_semana if c.fecha == dia],
        })

    if inicio_semana.month == fin_semana.month:
        titulo_semana = (
            f'SEMANA del {inicio_semana.day} al {fin_semana.day} '
            f'{MESES_NOMBRE[inicio_semana.month]} DEL {inicio_semana.year}'
        )
    else:
        titulo_semana = (
            f'SEMANA del {inicio_semana.day} {MESES_NOMBRE[inicio_semana.month]} '
            f'DEL {inicio_semana.year} al {fin_semana.day} '
            f'{MESES_NOMBRE[fin_semana.month]} DEL {fin_semana.year}'
        )

    contexto = {
        'dias_semana': dias_semana,
        'inicio_semana': inicio_semana,
        'fin_semana': fin_semana,
        'titulo_semana': titulo_semana,
        'semana_anterior': inicio_semana - timedelta(days=7),
        'semana_siguiente': inicio_semana + timedelta(days=7),
        'especialistas': Especialista.objects.filter(activo=True),
        'especialista_seleccionado': int(especialista_id) if especialista_id else None,
    }
    return render(request, 'citas/cita_semana.html', contexto)

@never_cache
@login_required
def crear_cita(request):
    if request.method == 'POST':
        formulario = CitaForm(request.POST)
        if formulario.is_valid():
            cita = formulario.save(commit=False)
            cita.creado_por = request.user
            try:
                cita.full_clean()
            except ValidationError as error:
                for campo, lista_errores in error.message_dict.items():
                    for texto in lista_errores:
                        formulario.add_error(None if campo == '__all__' else campo, texto)
            else:
                cita.save()
                messages.success(request, 'Cita registrada correctamente.')
                return redirect('lista_citas')
    else:
        paciente_id = request.GET.get('paciente')
        especialista_id = request.GET.get('especialista')
        fecha_param = request.GET.get('fecha')
        hora_param = request.GET.get('hora')

        inicial = {'fecha': fecha_param or date.today()}
        if paciente_id:
            inicial['paciente'] = paciente_id
        if especialista_id:
            inicial['especialista'] = especialista_id
            especialista_obj = Especialista.objects.filter(pk=especialista_id).first()
            if especialista_obj and especialista_obj.especialidad:
                inicial['motivo'] = especialista_obj.especialidad
        if hora_param:
            inicial['hora_inicio'] = hora_param
            hora_inicio_obj = datetime.strptime(hora_param, '%H:%M').time()
            hora_fin_calculada = (
                datetime.combine(date.today(), hora_inicio_obj) + timedelta(hours=1)
            ).time()
            inicial['hora_fin'] = hora_fin_calculada.strftime('%H:%M')
        else:
            inicial['hora_inicio'] = '00:00'
            inicial['hora_fin'] = '00:00'
        formulario = CitaForm(initial=inicial)

    especialidad_por_especialista = {
        str(e.pk): e.especialidad for e in Especialista.objects.filter(activo=True)
    }
    return render(
        request, 'citas/cita_form.html',
        {
            'formulario': formulario, 'modo': 'crear',
            'especialidad_por_especialista': especialidad_por_especialista,
        },
    )


@never_cache
@login_required
def editar_cita(request, pk):
    cita = get_object_or_404(Cita, pk=pk)
    fecha_original = cita.fecha
    hora_inicio_original = cita.hora_inicio
    hora_fin_original = cita.hora_fin
    estado_original = cita.estado

    if request.method == 'POST':
        formulario = CitaForm(request.POST, instance=cita)
        if formulario.is_valid():
            cita_actualizada = formulario.save(commit=False)

            cambio_de_horario = (
                cita_actualizada.fecha != fecha_original
                or cita_actualizada.hora_inicio != hora_inicio_original
                or cita_actualizada.hora_fin != hora_fin_original
            )
            # Solo marcamos "Reprogramada" automáticamente si cambió fecha/hora
            # y la recepcionista no eligió a propósito otro estado distinto
            # (por ejemplo, si además la marcó como "Cancelada", respetamos eso).
            if cambio_de_horario and cita_actualizada.estado == estado_original:
                cita_actualizada.estado = 'REPROGRAMADA'

            try:
                cita_actualizada.full_clean()
            except ValidationError as error:
                for campo, lista_errores in error.message_dict.items():
                    for texto in lista_errores:
                        formulario.add_error(None if campo == '__all__' else campo, texto)
            else:
                cita_actualizada.save()
                messages.success(request, 'Cita actualizada correctamente.')
                return redirect('lista_citas')
    else:
        formulario = CitaForm(instance=cita)

    especialidad_por_especialista = {
        str(e.pk): e.especialidad for e in Especialista.objects.filter(activo=True)
    }
    return render(
        request, 'citas/cita_form.html',
        {
            'formulario': formulario, 'modo': 'editar', 'cita': cita,
            'especialidad_por_especialista': especialidad_por_especialista,
        },
    )


@never_cache
@login_required
def cambiar_estado_cita(request, pk, nuevo_estado):
    cita = get_object_or_404(Cita, pk=pk)
    estados_validos = dict(Cita.ESTADO_CHOICES)
    if request.method not in ('GET', 'POST'):
        messages.error(request, 'Método no permitido.')
    elif nuevo_estado not in estados_validos:
        messages.error(request, 'Estado no válido.')
    elif nuevo_estado == 'CANCELADA' and not request.POST.get('motivo_cancelacion', '').strip():
        messages.error(request, 'Indica el motivo de la cancelación.')
    elif nuevo_estado == 'REPROGRAMADA':
        messages.error(request, 'Usa el botón "Reprogramar" para cambiar la fecha de la cita.')
    else:
        cita.estado = nuevo_estado
        update_fields = ['estado', 'actualizado_en']
        if nuevo_estado == 'CANCELADA':
            cita.motivo_cancelacion = request.POST.get('motivo_cancelacion', '').strip()
            cita.cancelada_en = timezone.now()
            cita.cancelada_por = request.user
            update_fields += ['motivo_cancelacion', 'cancelada_en', 'cancelada_por']
        cita.save(update_fields=update_fields)
        messages.success(request, f'Cita marcada como "{estados_validos[nuevo_estado]}".')
    return redirect(request.META.get('HTTP_REFERER', 'lista_citas'))

@never_cache
@login_required
def reprogramar_cita(request, pk):
    cita = get_object_or_404(Cita, pk=pk)
    if cita.estado not in ('PENDIENTE', 'CONFIRMADA'):
        messages.error(request, 'Solo se pueden reprogramar citas pendientes o confirmadas.')
        return redirect(request.META.get('HTTP_REFERER', 'lista_citas'))

    if request.method == 'POST':
        formulario = ReprogramarCitaForm(request.POST)
        if formulario.is_valid():
            datos = formulario.cleaned_data
            nueva_cita = Cita(
                paciente=cita.paciente,
                especialista=cita.especialista,
                fecha=datos['fecha'],
                hora_inicio=datos['hora_inicio'],
                hora_fin=datos['hora_fin'],
                estado='PENDIENTE',
                motivo=cita.motivo,
                observaciones=datos['observaciones'] or cita.observaciones,
                monto_total=cita.monto_total,
                monto_pagado=cita.monto_pagado,
                creado_por=request.user,
                reprogramada_desde=cita,
            )
            try:
                with transaction.atomic():
                    nueva_cita.full_clean()
                    nueva_cita.save()
                    cita.estado = 'REPROGRAMADA'
                    cita.motivo_cancelacion = (
                        f'Reprogramada para {nueva_cita.fecha:%d/%m/%Y} '
                        f'a las {nueva_cita.hora_inicio:%H:%M}.'
                    )
                    cita.cancelada_en = timezone.now()
                    cita.cancelada_por = request.user
                    cita.save(update_fields=[
                        'estado', 'motivo_cancelacion', 'cancelada_en',
                        'cancelada_por', 'actualizado_en',
                    ])
            except ValidationError as error:
                for campo, lista_errores in error.message_dict.items():
                    for texto in lista_errores:
                        formulario.add_error(None if campo == '__all__' else campo, texto)
            else:
                messages.success(request, 'Cita reprogramada correctamente.')
                return redirect('lista_citas')
    else:
        formulario = ReprogramarCitaForm(initial={
            'fecha': cita.fecha,
            'hora_inicio': cita.hora_inicio,
            'hora_fin': cita.hora_fin,
        })

    return render(request, 'citas/reprogramar_cita.html', {
        'formulario': formulario,
        'cita': cita,
    })

@never_cache
@login_required
def actualizar_pago(request, pk):
    cita = get_object_or_404(Cita, pk=pk)
    if request.method == 'POST':
        cita.monto_total = request.POST.get('monto_total') or 0
        cita.monto_pagado = request.POST.get('monto_pagado') or 0
        try:
            cita.full_clean(validate_unique=False)
        except ValidationError as error:
            for lista_errores in error.message_dict.values():
                for texto in lista_errores:
                    messages.error(request, texto)
        else:
            cita.save()
            messages.success(request, 'Pago actualizado correctamente.')
    return redirect(request.META.get('HTTP_REFERER', 'lista_citas'))
# ---------------------------------------------------------------------------
# ESPECIALISTAS (administrador o recepcionista)
# ---------------------------------------------------------------------------

@solo_gestion_especialistas
def lista_especialistas(request):
    especialistas = Especialista.objects.all()
    return render(request, 'citas/especialista_list.html', {'especialistas': especialistas})

@solo_gestion_especialistas
def crear_especialista(request):
    if request.method == 'POST':
        formulario = EspecialistaForm(request.POST)
        if formulario.is_valid():
            formulario.save()
            messages.success(request, 'Especialista registrado correctamente.')
            return redirect('lista_especialistas')
    else:
        formulario = EspecialistaForm()
    return render(request, 'citas/especialista_form.html', {'formulario': formulario, 'modo': 'crear'})

@solo_gestion_especialistas
def editar_especialista(request, pk):
    especialista = get_object_or_404(Especialista, pk=pk)
    if request.method == 'POST':
        formulario = EspecialistaForm(request.POST, instance=especialista)
        if formulario.is_valid():
            formulario.save()
            messages.success(request, 'Datos del especialista actualizados.')
            return redirect('lista_especialistas')
    else:
        formulario = EspecialistaForm(instance=especialista)
    return render(
        request, 'citas/especialista_form.html',
        {'formulario': formulario, 'modo': 'editar', 'especialista': especialista},
    )


@solo_gestion_especialistas
def alternar_activo_especialista(request, pk):
    especialista = get_object_or_404(Especialista, pk=pk)
    especialista.activo = not especialista.activo
    especialista.save(update_fields=['activo'])
    estado = 'activado' if especialista.activo else 'desactivado'
    messages.success(request, f'Especialista "{especialista}" {estado}.')
    return redirect('lista_especialistas')


# ---------------------------------------------------------------------------
# RECEPCIONISTAS (solo administrador)
# ---------------------------------------------------------------------------
@solo_administrador
def lista_recepcionistas(request):
    grupo = Group.objects.get(name=settings.GRUPO_RECEPCIONISTAS)
    recepcionistas = grupo.user_set.all().order_by('username')
    return render(request, 'citas/recepcionista_list.html', {'recepcionistas': recepcionistas})


@solo_administrador
def crear_recepcionista(request):
    if request.method == 'POST':
        formulario = RecepcionistaForm(request.POST)
        if formulario.is_valid():
            usuario = formulario.save()
            grupo = Group.objects.get(name=settings.GRUPO_RECEPCIONISTAS)
            usuario.groups.add(grupo)
            messages.success(request, f'Recepcionista "{usuario.username}" creado correctamente.')
            return redirect('lista_recepcionistas')
    else:
        formulario = RecepcionistaForm()
    return render(request, 'citas/recepcionista_form.html', {'formulario': formulario, 'modo': 'crear'})


@solo_administrador
def cambiar_password_recepcionista(request, pk):
    usuario = get_object_or_404(User, pk=pk)
    if request.method == 'POST':
        formulario = CambiarPasswordForm(request.POST)
        if formulario.is_valid():
            usuario.set_password(formulario.cleaned_data['password1'])
            usuario.save()
            messages.success(request, f'Contraseña de "{usuario.username}" actualizada.')
            return redirect('lista_recepcionistas')
    else:
        formulario = CambiarPasswordForm()
    return render(
        request, 'citas/recepcionista_password.html',
        {'formulario': formulario, 'usuario_editado': usuario},
    )


@solo_administrador
def alternar_activo_recepcionista(request, pk):
    usuario = get_object_or_404(User, pk=pk)
    usuario.is_active = not usuario.is_active
    usuario.save(update_fields=['is_active'])
    estado = 'activado' if usuario.is_active else 'desactivado'
    messages.success(request, f'Usuario "{usuario.username}" {estado}.')
    return redirect('lista_recepcionistas')


# ---------------------------------------------------------------------------
# PAQUETES DE SESIONES
# ---------------------------------------------------------------------------

@never_cache
@login_required
def lista_paquetes(request):
    """Lista todos los paquetes con filtros por estado y búsqueda por paciente."""
    estado_filtro = request.GET.get('estado', '')
    consulta = request.GET.get('q', '').strip()

    paquetes = PaqueteSesiones.objects.select_related('paciente', 'especialista')

    if estado_filtro:
        paquetes = paquetes.filter(estado=estado_filtro)
    if consulta:
        paquetes = paquetes.filter(
            Q(paciente__nombres_apellidos__icontains=consulta) |
            Q(paciente__dni__icontains=consulta)
        )

    paginador = Paginator(paquetes, 15)
    pagina = paginador.get_page(request.GET.get('page'))

    return render(request, 'citas/paquete_list.html', {
        'pagina': pagina,
        'consulta': consulta,
        'estado_filtro': estado_filtro,
        'estados': PaqueteSesiones.ESTADO_CHOICES,
        'total_activos': PaqueteSesiones.objects.filter(estado='ACTIVO').count(),
        'total_completados': PaqueteSesiones.objects.filter(estado='COMPLETADO').count(),
    })


@never_cache
@login_required
def crear_paquete(request):
    """Crea un nuevo paquete de sesiones, generando una cita real por cada sesión."""
    paciente_id = request.GET.get('paciente')
    inicial = {}
    if paciente_id:
        inicial['paciente'] = paciente_id

    error_sesiones = ''
    sesiones_valores = []

    if request.method == 'POST':
        formulario = PaqueteForm(request.POST)

        try:
            total_sesiones = int(request.POST.get('sesiones_total') or 0)
        except ValueError:
            total_sesiones = 0

        for i in range(total_sesiones):
            sesiones_valores.append({
                'fecha': request.POST.get(f'sesion_fecha_{i}', ''),
                'hora_inicio': request.POST.get(f'sesion_hora_inicio_{i}', ''),
                'hora_fin': request.POST.get(f'sesion_hora_fin_{i}', ''),
            })

        if formulario.is_valid():
            if total_sesiones < 1:
                error_sesiones = 'Indica al menos 1 sesión y completa su fecha y hora.'
            else:
                paquete = formulario.save(commit=False)
                paquete.creado_por = request.user

                citas_construidas = []
                for i, datos in enumerate(sesiones_valores):
                    if not (datos['fecha'] and datos['hora_inicio'] and datos['hora_fin']):
                        error_sesiones = f'Falta la fecha u hora de la sesión {i + 1}.'
                        break
                    try:
                        fecha_sesion = date.fromisoformat(datos['fecha'])
                        hora_inicio_sesion = datetime.strptime(datos['hora_inicio'], '%H:%M').time()
                        hora_fin_sesion = datetime.strptime(datos['hora_fin'], '%H:%M').time()
                    except ValueError:
                        error_sesiones = f'La fecha u hora de la sesión {i + 1} no es válida.'
                        break
                    citas_construidas.append(Cita(
                        paciente=formulario.cleaned_data['paciente'],
                        especialista=formulario.cleaned_data['especialista'],
                        fecha=fecha_sesion,
                        hora_inicio=hora_inicio_sesion,
                        hora_fin=hora_fin_sesion,
                        motivo=formulario.cleaned_data['servicio'],
                        creado_por=request.user,
                    ))

                if not error_sesiones:
                    paquete.fecha_inicio = min(c.fecha for c in citas_construidas)
                    try:
                        with transaction.atomic():
                            paquete.full_clean()
                            paquete.save()
                            for indice, cita in enumerate(citas_construidas):
                                cita.paquete = paquete
                                cita.full_clean()
                                cita.save()
                    except ValidationError as error:
                        mensajes = (
                            error.message_dict if hasattr(error, 'message_dict')
                            else {'__all__': error.messages}
                        )
                        detalles = []
                        for lista_errores in mensajes.values():
                            detalles.extend(lista_errores)
                        error_sesiones = (
                            f'Sesión {indice + 1} ({cita.fecha:%d/%m/%Y}): ' + ' '.join(detalles)
                        )
                    else:
                        messages.success(
                            request,
                            f'Paquete creado con {total_sesiones} sesiones para '
                            f'"{paquete.paciente.nombres_apellidos}".'
                        )
                        return redirect('detalle_paquete', pk=paquete.pk)
    else:
        formulario = PaqueteForm(initial=inicial)

    return render(request, 'citas/paquete_form.html', {
        'formulario': formulario,
        'modo': 'crear',
        'error_sesiones': error_sesiones,
        'sesiones_valores': sesiones_valores,
    })


@never_cache
@login_required
def detalle_paquete(request, pk):
    """Muestra el detalle de un paquete y las citas (sesiones) vinculadas."""
    paquete = get_object_or_404(
        PaqueteSesiones.objects.select_related('paciente', 'especialista', 'creado_por'),
        pk=pk,
    )
    paquete.sincronizar_progreso()
    citas = list(paquete.citas.order_by('fecha', 'hora_inicio'))
    return render(request, 'citas/paquete_detalle.html', {
        'paquete': paquete,
        'citas': citas,
    })


@never_cache
@login_required
def accion_paquete(request, pk, accion):
    """Cancela un paquete completo (accion: 'cancelar')."""
    paquete = get_object_or_404(PaqueteSesiones, pk=pk)
    if request.method != 'POST':
        return redirect('detalle_paquete', pk=pk)

    if accion == 'cancelar':
        if paquete.estado == 'CANCELADO':
            messages.warning(request, 'El paquete ya estaba cancelado.')
        else:
            with transaction.atomic():
                paquete.estado = 'CANCELADO'
                paquete.save(update_fields=['estado', 'actualizado_en'])
                paquete.citas.filter(estado__in=['PENDIENTE', 'CONFIRMADA']).update(estado='CANCELADA')
            messages.success(request, 'Paquete y sus sesiones pendientes fueron cancelados.')
    else:
        messages.error(request, 'Acción no reconocida.')

    return redirect('detalle_paquete', pk=pk)


@never_cache
@login_required
def editar_paquete(request, pk):
    """Edita los datos de un paquete existente."""
    paquete = get_object_or_404(PaqueteSesiones, pk=pk)
    if request.method == 'POST':
        formulario = PaqueteForm(request.POST, instance=paquete)
        if formulario.is_valid():
            try:
                formulario.instance.full_clean()
            except Exception as error:
                for campo, lista_errores in error.message_dict.items():
                    for texto in lista_errores:
                        formulario.add_error(None if campo == '__all__' else campo, texto)
            else:
                formulario.save()
                messages.success(request, 'Paquete actualizado correctamente.')
                return redirect('detalle_paquete', pk=paquete.pk)
    else:
        formulario = PaqueteForm(instance=paquete)

    return render(request, 'citas/paquete_form.html', {
        'formulario': formulario,
        'modo': 'editar',
        'paquete': paquete,
    })
