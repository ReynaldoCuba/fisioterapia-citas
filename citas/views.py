import logging
from html import escape
from io import BytesIO
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.views.decorators.cache import never_cache

from django.conf import settings
from django.contrib.auth.models import Group, User

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from .decorators import (
    es_administrador, solo_administrador, solo_gestion_especialistas,
    solo_personal_operativo, solo_profesional_clinico,
)
from .forms import (
    CambiarPasswordForm, CitaForm, PacienteForm, RecepcionistaForm,
    EspecialistaForm, ReprogramarCitaForm, PaqueteForm, PagoCitaForm,
    RegistrarAbonoPaqueteForm,
)

from .models import (
    CAPACIDAD_POR_DEFECTO, CAPACIDAD_POR_ESPECIALIDAD, ESPECIALIDAD_CHOICES,
    TIPO_SESION_CHOICES, SERVICIOS_CON_TIPO_SESION,
    Cita, Paciente, Especialista, PaqueteSesiones, TransaccionPago,
    NotaClinica, EventoAuditoria, normalizar_especialidad,
)

import calendar
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
)

logger = logging.getLogger('citas.audit')


def registrar_auditoria(request, accion, objeto, objeto_id=None):
    EventoAuditoria.objects.create(
        actor=request.user if request.user.is_authenticated else None,
        accion=accion,
        objeto=objeto,
        objeto_id=objeto_id,
    )
    logger.info(
        'acción=%s objeto=%s id=%s usuario_id=%s',
        accion, objeto, objeto_id, request.user.pk if request.user.is_authenticated else None,
    )


def redireccion_referer_local(request, destino_predeterminado):
    referer = request.META.get('HTTP_REFERER', '')
    if url_has_allowed_host_and_scheme(
        referer,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(referer)
    return redirect(destino_predeterminado)

# Horario de atención de la clínica (ajusta estos valores según tu horario real)
HORA_INICIO_ATENCION = time(8, 0)
HORA_FIN_ATENCION = time(20, 0)
MESES_NOMBRE = (
    '', 'ENERO', 'FEBRERO', 'MARZO', 'ABRIL', 'MAYO', 'JUNIO',
    'JULIO', 'AGOSTO', 'SEPTIEMBRE', 'OCTUBRE', 'NOVIEMBRE', 'DICIEMBRE',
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
@solo_personal_operativo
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
        .select_related('paciente', 'especialista', 'paquete')
    )

    especialistas_activos = list(Especialista.objects.filter(activo=True))

    # Construir columnas_dashboard: las especialidades con tipo_sesion se expanden
    # en subcolumnas (CUERPO_COMPLETO, MEDIO_CUERPO); las demas con tipo_sesion=None
    columnas_dashboard = []
    grupos_cabecera = []
    for codigo_esp, nombre_esp in ESPECIALIDAD_CHOICES:
        if codigo_esp in SERVICIOS_CON_TIPO_SESION:
            subtipos = list(TIPO_SESION_CHOICES)
            for tipo_cod, tipo_nombre in subtipos:
                columnas_dashboard.append({
                    'especialidad': codigo_esp,
                    'tipo_sesion': tipo_cod,
                    'tipo_sesion_nombre': tipo_nombre,
                })
            grupos_cabecera.append({
                'nombre': nombre_esp,
                'colspan': len(subtipos),
                'rowspan': 1,
                'subtipos': [{'codigo': tc, 'nombre': tn} for tc, tn in subtipos],
            })
        else:
            columnas_dashboard.append({
                'especialidad': codigo_esp,
                'tipo_sesion': None,
                'tipo_sesion_nombre': None,
            })
            grupos_cabecera.append({
                'nombre': nombre_esp,
                'colspan': 1,
                'rowspan': 2,
                'subtipos': [],
            })

    tabla = []
    for hora in bloques:
        siguiente_hora = (datetime.combine(fecha, hora) + timedelta(hours=1)).time()
        fila = {'hora': hora, 'hora_fin': siguiente_hora, 'celdas': []}

        for columna in columnas_dashboard:
            codigo_especialidad = columna['especialidad']
            tipo_sesion_filtro = columna['tipo_sesion']
            especialistas_de_esta_especialidad = [
                e for e in especialistas_activos if e.especialidad == codigo_especialidad
            ]
            hay_especialistas = len(especialistas_de_esta_especialidad) > 0
            capacidad = CAPACIDAD_POR_ESPECIALIDAD.get(codigo_especialidad, CAPACIDAD_POR_DEFECTO)

            citas_base = [
                c for c in citas_del_dia
                if (
                    (
                        c.especialista_id
                        and c.especialista.especialidad == codigo_especialidad
                    )
                    or (
                        not c.especialista_id
                        and c.motivo == codigo_especialidad
                    )
                )
                and c.hora_inicio <= hora < c.hora_fin
            ]

            # Filtrar por tipo_sesion cuando la columna es una subcolumna
            if tipo_sesion_filtro is not None:
                citas_en_esta_hora = [
                    c for c in citas_base
                    if c.tipo_sesion == tipo_sesion_filtro
                ]
            else:
                citas_en_esta_hora = citas_base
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
            for cita_ocupante in citas_en_esta_hora[:capacidad]:
                espacios.append({
                    'ocupado': True,
                    'paciente_nombre': cita_ocupante.paciente.nombres_apellidos.split()[0],
                    'cita': cita_ocupante,
                })

            if hay_especialistas:
                # Rellenar hasta la capacidad con especialistas que aún tengan cupo propio
                citas_por_especialista = {}
                for c in citas_en_esta_hora:
                    citas_por_especialista[c.especialista_id] = citas_por_especialista.get(c.especialista_id, 0) + 1

                # Primero los que están completamente libres, luego los que tienen algo de cupo
                candidatos = sorted(
                    especialistas_de_esta_especialidad,
                    key=lambda e: citas_por_especialista.get(e.id, 0),
                )
                while len(espacios) < capacidad:
                    asignado = False
                    for e in candidatos:
                        if citas_por_especialista.get(e.id, 0) < capacidad:
                            espacios.append({'ocupado': False, 'especialista': e})
                            citas_por_especialista[e.id] = citas_por_especialista.get(e.id, 0) + 1
                            asignado = True
                            break
                    if not asignado:
                        break

            fila['celdas'].append({
                'especialista_libre': especialista_libre,
                'hay_especialistas': hay_especialistas,
                'ocupadas': len(citas_en_esta_hora),
                'capacidad': capacidad,
                'espacios': espacios,
                'cita_ocupante': citas_en_esta_hora[0] if citas_en_esta_hora else None,
                'paciente_nombre': (
                    citas_en_esta_hora[0].paciente.nombres_apellidos.split()[0]
                    if citas_en_esta_hora else ''
                ),
                'tipo_sesion': tipo_sesion_filtro,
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
        'grupos_cabecera': grupos_cabecera,
        'columnas_dashboard': columnas_dashboard,
        'tabla': tabla,
        'fecha_anterior': fecha - timedelta(days=1),
        'fecha_siguiente': fecha + timedelta(days=1),
        **datos_calendario,
    }
    return render(request, 'citas/dashboard.html', contexto)

@never_cache
@solo_personal_operativo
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
@solo_personal_operativo
def lista_pacientes(request):
    consulta = request.GET.get('q', '').strip()
    pacientes = Paciente.objects.all()
    if consulta:
        pacientes = pacientes.filter(
            Q(nombres_apellidos__icontains=consulta)
            | Q(historia_clinica__icontains=consulta)
            | Q(dni__icontains=consulta)
        )

    paginador = Paginator(pacientes, 15)
    pagina = paginador.get_page(request.GET.get('page'))

    return render(
        request, 'citas/paciente_list.html', {'pagina': pagina, 'consulta': consulta}
    )

@never_cache
@solo_personal_operativo
def crear_paciente(request):
    if request.method == 'POST':
        formulario = PacienteForm(request.POST)
        if formulario.is_valid():
            paciente = formulario.save(commit=False)
            paciente.creado_por = request.user
            paciente.save()
            registrar_auditoria(request, 'paciente_creado', 'Paciente', paciente.pk)
            messages.success(request, f'Paciente "{paciente.nombres_apellidos}" registrado correctamente.')
            return redirect('detalle_paciente', pk=paciente.pk)
    else:
        formulario = PacienteForm()

    return render(request, 'citas/paciente_form.html', {'formulario': formulario, 'modo': 'crear'})

@never_cache
@solo_personal_operativo
def editar_paciente(request, pk):
    paciente = get_object_or_404(Paciente, pk=pk)
    if request.method == 'POST':
        formulario = PacienteForm(request.POST, instance=paciente)
        if formulario.is_valid():
            formulario.save()
            registrar_auditoria(request, 'paciente_actualizado', 'Paciente', paciente.pk)
            messages.success(request, 'Datos del paciente actualizados.')
            return redirect('detalle_paciente', pk=paciente.pk)
    else:
        formulario = PacienteForm(instance=paciente)

    return render(
        request, 'citas/paciente_form.html',
        {'formulario': formulario, 'modo': 'editar', 'paciente': paciente},
    )

@never_cache
@solo_personal_operativo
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
@solo_personal_operativo
def lista_citas(request):
    fecha_str = request.GET.get('fecha')
    try:
        fecha_filtro = date.fromisoformat(fecha_str) if fecha_str else date.today()
    except ValueError:
        fecha_filtro = date.today()

    citas = (
        Cita.objects.filter(fecha=fecha_filtro)
        .select_related('paciente', 'especialista', 'paquete')
        .prefetch_related('transacciones_pago')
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
@solo_personal_operativo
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
def lista_citas_mes(request):
    """Muestra las citas del mes seleccionado agrupadas en semanas."""
    hoy = date.today()
    try:
        mes_actual = int(request.GET.get('mes', hoy.month))
        anio_actual = int(request.GET.get('anio', hoy.year))
        if not 1 <= mes_actual <= 12 or not 1 <= anio_actual <= 9999:
            raise ValueError
    except (TypeError, ValueError):
        mes_actual = hoy.month
        anio_actual = hoy.year

    primer_dia = date(anio_actual, mes_actual, 1)
    ultimo_dia = date(
        anio_actual, mes_actual, calendar.monthrange(anio_actual, mes_actual)[1]
    )
    especialista_id = request.GET.get('especialista')
    try:
        especialista_seleccionado = int(especialista_id) if especialista_id else None
    except (TypeError, ValueError):
        especialista_seleccionado = None

    citas = (
        Cita.objects.filter(fecha__range=(primer_dia, ultimo_dia))
        .select_related('paciente', 'especialista')
        .order_by('fecha', 'hora_inicio')
    )
    if especialista_seleccionado is not None:
        citas = citas.filter(especialista_id=especialista_seleccionado)

    citas_por_fecha = {}
    for cita in citas:
        citas_por_fecha.setdefault(cita.fecha, []).append(cita)

    calendario_mes = calendar.Calendar(firstweekday=0)
    semanas_mes = [
        [
            {
                'fecha': date(anio_actual, mes_actual, dia) if dia else None,
                'citas': citas_por_fecha.get(date(anio_actual, mes_actual, dia), [])
                if dia else [],
            }
            for dia in semana
        ]
        for semana in calendario_mes.monthdayscalendar(anio_actual, mes_actual)
    ]

    mes_anterior = (
        date(anio_actual - 1, 12, 1) if mes_actual == 1 and anio_actual > 1
        else date(anio_actual, mes_actual - 1, 1) if mes_actual > 1
        else None
    )
    mes_siguiente = (
        date(anio_actual + 1, 1, 1) if mes_actual == 12 and anio_actual < 9999
        else date(anio_actual, mes_actual + 1, 1) if mes_actual < 12
        else None
    )

    return render(request, 'citas/cita_mes.html', {
        'mes_actual': mes_actual,
        'anio_actual': anio_actual,
        'nombre_mes': MESES_NOMBRE[mes_actual],
        'primer_dia_mes': primer_dia,
        'ultimo_dia_mes': ultimo_dia,
        'mes_anterior': mes_anterior,
        'mes_siguiente': mes_siguiente,
        'mes_hoy': date(hoy.year, hoy.month, 1),
        'semanas_mes': semanas_mes,
        'especialistas': Especialista.objects.filter(activo=True),
        'especialista_seleccionado': especialista_seleccionado,
    })

@never_cache
@solo_personal_operativo
def crear_cita(request):
    if request.method == 'POST':
        formulario = CitaForm(request.POST, user=request.user)
        if formulario.is_valid():
            cita = formulario.save(commit=False)
            cita.creado_por = request.user
            pago_inicial = formulario.cleaned_data.get('pago_inicial') or Decimal('0')
            cita.monto_pagado = pago_inicial
            try:
                with transaction.atomic():
                    if formulario.cleaned_data['paciente_mode'] == 'nuevo':
                        paciente = Paciente.objects.create(
                            nombres_apellidos=formulario.cleaned_data['nuevo_paciente_nombre'],
                            dni=formulario.cleaned_data['nuevo_paciente_dni'] or None,
                            nacionalidad='',
                            creado_por=request.user,
                        )
                        cita.paciente = paciente
                    cita.full_clean()
                    cita.save()
                    if pago_inicial:
                        TransaccionPago.objects.create(
                            cita=cita,
                            monto=pago_inicial,
                            metodo='OTRO',
                            fecha_pago=timezone.now(),
                            registrado_por=request.user,
                        )
                    registrar_auditoria(request, 'cita_creada', 'Cita', cita.pk)
            except ValidationError as error:
                for campo, lista_errores in error.message_dict.items():
                    for texto in lista_errores:
                        formulario.add_error(None if campo == '__all__' else campo, texto)
            except IntegrityError:
                dni = formulario.cleaned_data['nuevo_paciente_dni']
                if (
                    formulario.cleaned_data['paciente_mode'] == 'nuevo'
                    and dni
                    and Paciente.objects.filter(dni=dni).exists()
                ):
                    formulario.add_error(
                        'nuevo_paciente_dni',
                        'Este DNI ya está registrado. Busca y selecciona al paciente existente.',
                    )
                else:
                    raise
            else:
                messages.success(request, 'Cita registrada correctamente.')
                return redirect('lista_citas')
    else:
        paciente_id = request.GET.get('paciente')
        especialista_id = request.GET.get('especialista')
        fecha_param = request.GET.get('fecha')
        hora_param = request.GET.get('hora')
        tipo_sesion_param = request.GET.get('tipo_sesion')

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
        if tipo_sesion_param:
            inicial['tipo_sesion'] = tipo_sesion_param
            hora_inicio_obj = datetime.strptime(hora_param, '%H:%M').time()
            hora_fin_calculada = (
                datetime.combine(date.today(), hora_inicio_obj) + timedelta(hours=1)
            ).time()
            inicial['hora_fin'] = hora_fin_calculada.strftime('%H:%M')
        else:
            inicial['hora_inicio'] = '00:00'
            inicial['hora_fin'] = '00:00'
        formulario = CitaForm(initial=inicial, user=request.user)

    especialidad_por_especialista = {
        str(e.pk): normalizar_especialidad(e.especialidad)
        for e in Especialista.objects.filter(activo=True)
    }
    return render(
        request, 'citas/cita_form.html',
        {
            'formulario': formulario, 'modo': 'crear',
            'especialidad_por_especialista': especialidad_por_especialista,
        },
    )


@never_cache
@solo_personal_operativo
def editar_cita(request, pk):
    cita = get_object_or_404(Cita, pk=pk)
    fecha_original = cita.fecha
    hora_inicio_original = cita.hora_inicio
    hora_fin_original = cita.hora_fin
    estado_original = cita.estado

    if request.method == 'POST':
        formulario = CitaForm(
            request.POST, instance=cita, user=request.user, allow_new_patient=False
        )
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
                registrar_auditoria(request, 'cita_actualizada', 'Cita', cita.pk)
                messages.success(request, 'Cita actualizada correctamente.')
                return redirect('lista_citas')
    else:
        formulario = CitaForm(
            instance=cita, user=request.user, allow_new_patient=False
        )

    especialidad_por_especialista = {
        str(e.pk): normalizar_especialidad(e.especialidad)
        for e in Especialista.objects.filter(activo=True)
    }
    return render(
        request, 'citas/cita_form.html',
        {
            'formulario': formulario, 'modo': 'editar', 'cita': cita,
            'especialidad_por_especialista': especialidad_por_especialista,
        },
    )


def _obtener_cita_para_documento(pk):
    return get_object_or_404(
        Cita.objects.select_related('paciente', 'especialista', 'paquete'),
        pk=pk,
    )


@never_cache
@solo_personal_operativo
def imprimir_cita(request, pk):
    cita = _obtener_cita_para_documento(pk)
    return render(request, 'citas/cita_imprimir.html', {
        'cita': cita,
        'fecha_impresion': timezone.localtime(),
    })


@never_cache
@solo_personal_operativo
def descargar_cita_pdf(request, pk):
    cita = _obtener_cita_para_documento(pk)
    buffer = BytesIO()
    documento = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f'Cita {cita.pk}',
        author='Sistema de citas',
    )
    estilos = getSampleStyleSheet()
    estilos.add(ParagraphStyle(
        name='KickerCita',
        parent=estilos['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8,
        leading=10,
        textColor=colors.HexColor('#008f91'),
        tracking=1.1,
    ))
    estilos.add(ParagraphStyle(
        name='TituloCita',
        parent=estilos['Title'],
        alignment=TA_LEFT,
        fontName='Helvetica-Bold',
        fontSize=21,
        leading=25,
        textColor=colors.HexColor('#17324d'),
        spaceAfter=1.5 * mm,
    ))
    estilos.add(ParagraphStyle(
        name='SubtituloCita',
        parent=estilos['Normal'],
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor('#667788'),
    ))
    estilos.add(ParagraphStyle(
        name='EtiquetaCita',
        parent=estilos['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12,
        textColor=colors.HexColor('#526675'),
    ))
    estilos.add(ParagraphStyle(
        name='DatoCita',
        parent=estilos['Normal'],
        fontSize=10.5,
        leading=14,
        textColor=colors.HexColor('#243746'),
    ))
    estilos.add(ParagraphStyle(
        name='ResumenPagoCita',
        parent=estilos['Normal'],
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor('#526675'),
        alignment=TA_CENTER,
    ))

    def parrafo(valor, estilo='DatoCita'):
        return Paragraph(escape(str(valor or '—')), estilos[estilo])

    pagos = cita.paquete if cita.paquete_id else cita
    filas = [
        [parrafo('Paciente', 'EtiquetaCita'), parrafo(cita.paciente.nombres_apellidos)],
        [parrafo('DNI', 'EtiquetaCita'), parrafo(cita.paciente.dni or 'Pendiente')],
        [parrafo('Fecha', 'EtiquetaCita'), parrafo(cita.fecha.strftime('%d/%m/%Y'))],
        [parrafo('Horario', 'EtiquetaCita'), parrafo(
            f'{cita.hora_inicio.strftime("%H:%M")} - {cita.hora_fin.strftime("%H:%M")}'
        )],
        [parrafo('Servicio', 'EtiquetaCita'), parrafo(cita.servicio_detalle or 'Sin servicio')],
        [parrafo('Especialista', 'EtiquetaCita'), parrafo(cita.especialista or 'Sin asignar')],
        [parrafo('Estado', 'EtiquetaCita'), parrafo(cita.get_estado_display())],
    ]
    if cita.paquete_id:
        filas.append([
            parrafo('Paquete', 'EtiquetaCita'),
            parrafo(f'Paquete #{cita.paquete_id}'),
        ])

    tabla = Table(filas, colWidths=[38 * mm, 132 * mm], hAlign='LEFT')
    tabla.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.white),
        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#f2f7f8')),
        ('LINEBELOW', (0, 0), (-1, -1), 0.45, colors.HexColor('#d9e5e8')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 10),
        ('RIGHTPADDING', (0, 0), (-1, -1), 10),
        ('TOPPADDING', (0, 0), (-1, -1), 9),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 9),
    ]))

    def resumen_pago(etiqueta, importe):
        return Paragraph(
            f'<font size="8"><b>{escape(etiqueta.upper())}</b></font><br/>'
            f'<font size="14"><b>S/ {importe:.2f}</b></font>',
            estilos['ResumenPagoCita'],
        )

    resumen = Table(
        [[
            resumen_pago(
                'Total',
                pagos.precio_paquete if cita.paquete_id else pagos.monto_total,
            ),
            resumen_pago('Pagado', pagos.monto_pagado),
            resumen_pago('Saldo pendiente', pagos.saldo_pendiente),
        ]],
        colWidths=[170 * mm / 3] * 3,
        hAlign='LEFT',
    )
    resumen.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f2f7f8')),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#d9e5e8')),
        ('INNERGRID', (0, 0), (-1, -1), 0.45, colors.HexColor('#d9e5e8')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 12),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
    ]))

    def dar_formato_pagina(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor('#008f91'))
        canvas.rect(0, A4[1] - 4 * mm, A4[0], 4 * mm, fill=1, stroke=0)
        canvas.setStrokeColor(colors.HexColor('#d9e5e8'))
        canvas.line(20 * mm, 13 * mm, A4[0] - 20 * mm, 13 * mm)
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(colors.HexColor('#667788'))
        canvas.drawString(20 * mm, 8 * mm, f'Cita #{cita.pk} · Documento informativo')
        canvas.drawRightString(A4[0] - 20 * mm, 8 * mm, f'Página {doc.page}')
        canvas.restoreState()

    documento.build([
        Table(
            [[
                Paragraph('SISTEMA DE CITAS · FISIOTERAPIA', estilos['KickerCita']),
                Paragraph(
                    f'<font color="#667788" size="9">CITA</font><br/>'
                    f'<font color="#17324d" size="13"><b>#{cita.pk}</b></font>',
                    ParagraphStyle(
                        'NumeroCita',
                        parent=estilos['Normal'],
                        alignment=TA_RIGHT,
                        leading=15,
                    ),
                ),
            ]],
            colWidths=[130 * mm, 40 * mm],
            hAlign='LEFT',
            style=TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('LINEBELOW', (0, 0), (-1, -1), 0.8, colors.HexColor('#d9e5e8')),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4 * mm),
            ]),
        ),
        Spacer(1, 7 * mm),
        Paragraph('DETALLE DE CITA', estilos['TituloCita']),
        Paragraph(
            f'Información del paciente y atención · Generado '
            f'{timezone.localtime().strftime("%d/%m/%Y %H:%M")}',
            estilos['SubtituloCita'],
        ),
        Spacer(1, 6 * mm),
        Paragraph('Datos de la cita', estilos['KickerCita']),
        Spacer(1, 2 * mm),
        tabla,
        Spacer(1, 7 * mm),
        Paragraph('Resumen de pago', estilos['KickerCita']),
        Spacer(1, 2 * mm),
        resumen,
    ], onFirstPage=dar_formato_pagina, onLaterPages=dar_formato_pagina)

    respuesta = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    respuesta['Content-Disposition'] = f'attachment; filename="cita-{cita.pk}.pdf"'
    return respuesta


@never_cache
@solo_personal_operativo
@require_POST
def cambiar_estado_cita(request, pk, nuevo_estado):
    cita = get_object_or_404(Cita, pk=pk)
    estados_validos = dict(Cita.ESTADO_CHOICES)
    if nuevo_estado not in estados_validos:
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
        registrar_auditoria(request, 'estado_cita_cambiado', 'Cita', cita.pk)
        messages.success(request, f'Cita marcada como "{estados_validos[nuevo_estado]}".')
    return redireccion_referer_local(request, 'lista_citas')

@never_cache
@solo_personal_operativo
def reprogramar_cita(request, pk):
    cita = get_object_or_404(Cita, pk=pk)
    if cita.estado not in ('PENDIENTE', 'CONFIRMADA'):
        messages.error(request, 'Solo se pueden reprogramar citas pendientes o confirmadas.')
        return redireccion_referer_local(request, 'lista_citas')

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
                paquete=cita.paquete,
                motivo=cita.motivo,
                tipo_sesion=cita.tipo_sesion,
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
                    cita.transacciones_pago.update(cita=nueva_cita)
                    if cita.monto_pagado:
                        cita.monto_pagado = 0
                        cita.save(update_fields=['monto_pagado', 'estado_pago', 'actualizado_en'])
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
                    registrar_auditoria(request, 'cita_reprogramada', 'Cita', nueva_cita.pk)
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
@solo_personal_operativo
@require_POST
def actualizar_pago(request, pk):
    cita = get_object_or_404(Cita, pk=pk)
    formulario = PagoCitaForm(request.POST)
    if formulario.is_valid():
        total = formulario.cleaned_data['monto_total']
        nuevo_pago = formulario.cleaned_data['monto']
        with transaction.atomic():
            cita = get_object_or_404(
                Cita.objects.select_for_update(), pk=pk,
            )
            if cita.paquete_id:
                messages.error(
                    request,
                    'Esta cita pertenece a un paquete. Registra los abonos desde el detalle del paquete.',
                )
            elif cita.monto_pagado + nuevo_pago > total:
                messages.error(request, 'El pago acumulado no puede superar el monto total.')
            else:
                cita.monto_total = total
                if nuevo_pago > 0:
                    cita.monto_pagado += nuevo_pago
                cita.save()
                if nuevo_pago > 0:
                    TransaccionPago.objects.create(
                        cita=cita,
                        monto=nuevo_pago,
                        metodo='OTRO',
                        fecha_pago=timezone.now(),
                        registrado_por=request.user,
                    )
                    registrar_auditoria(request, 'pago_registrado', 'Cita', cita.pk)
                    messages.success(request, 'Pago actualizado correctamente.')
                else:
                    messages.success(request, 'Información de pago actualizada correctamente.')
    else:
        for errores in formulario.errors.values():
            for error in errores:
                messages.error(request, error)
    return redireccion_referer_local(request, 'lista_citas')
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
            registrar_auditoria(request, 'especialista_creado', 'Especialista', formulario.instance.pk)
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
            registrar_auditoria(request, 'especialista_actualizado', 'Especialista', especialista.pk)
            messages.success(request, 'Datos del especialista actualizados.')
            return redirect('lista_especialistas')
    else:
        formulario = EspecialistaForm(instance=especialista)
    return render(
        request, 'citas/especialista_form.html',
        {'formulario': formulario, 'modo': 'editar', 'especialista': especialista},
    )


@solo_gestion_especialistas
@require_POST
def alternar_activo_especialista(request, pk):
    especialista = get_object_or_404(Especialista, pk=pk)
    especialista.activo = not especialista.activo
    especialista.save(update_fields=['activo'])
    registrar_auditoria(request, 'especialista_estado_cambiado', 'Especialista', especialista.pk)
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
            registrar_auditoria(request, 'recepcionista_creado', 'Usuario', usuario.pk)
            messages.success(request, f'Recepcionista "{usuario.username}" creado correctamente.')
            return redirect('lista_recepcionistas')
    else:
        formulario = RecepcionistaForm()
    return render(request, 'citas/recepcionista_form.html', {'formulario': formulario, 'modo': 'crear'})


@solo_administrador
def cambiar_password_recepcionista(request, pk):
    usuario = get_object_or_404(User, pk=pk)
    if request.method == 'POST':
        formulario = CambiarPasswordForm(request.POST, user=usuario)
        if formulario.is_valid():
            usuario.set_password(formulario.cleaned_data['password1'])
            usuario.save()
            registrar_auditoria(request, 'password_recepcionista_cambiada', 'Usuario', usuario.pk)
            messages.success(request, f'Contraseña de "{usuario.username}" actualizada.')
            return redirect('lista_recepcionistas')
    else:
        formulario = CambiarPasswordForm(user=usuario)
    return render(
        request, 'citas/recepcionista_password.html',
        {'formulario': formulario, 'usuario_editado': usuario},
    )


@solo_administrador
@require_POST
def alternar_activo_recepcionista(request, pk):
    usuario = get_object_or_404(User, pk=pk)
    usuario.is_active = not usuario.is_active
    usuario.save(update_fields=['is_active'])
    registrar_auditoria(request, 'recepcionista_estado_cambiado', 'Usuario', usuario.pk)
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

        if total_sesiones < 0 or total_sesiones > 100:
            error_sesiones = 'El paquete debe incluir entre 1 y 100 sesiones.'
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
                citas_reutilizadas = []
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
                    
                    cita_existente = Cita.objects.filter(
                        paciente=formulario.cleaned_data['paciente'],
                        especialista=formulario.cleaned_data['especialista'],
                        fecha=fecha_sesion,
                        hora_inicio=hora_inicio_sesion,
                        hora_fin=hora_fin_sesion,
                        paquete__isnull=True,
                    ).exclude(estado__in=['CANCELADA', 'REPROGRAMADA']).first()
                    if cita_existente:
                        citas_reutilizadas.append(cita_existente)
                        citas_construidas.append(cita_existente)
                        continue

                    citas_construidas.append(Cita(
                        paciente=formulario.cleaned_data['paciente'],
                        especialista=formulario.cleaned_data['especialista'],
                        fecha=fecha_sesion,
                        hora_inicio=hora_inicio_sesion,
                        hora_fin=hora_fin_sesion,
                        motivo=formulario.cleaned_data['servicio'],
                        creado_por=request.user,
                    ))

                traspaso_pagado = sum(
                    (c.monto_pagado for c in citas_reutilizadas), Decimal('0')
                )
                if (
                    not error_sesiones
                    and traspaso_pagado
                    and traspaso_pagado
                    + (formulario.cleaned_data['pago_inicial'] or Decimal('0'))
                    > (paquete.precio_paquete or Decimal('0'))
                ):
                    error_sesiones = (
                        f'Las citas incluidas ya tienen S/ {traspaso_pagado:.2f} pagados, '
                        'y eso más el abono inicial supera el precio del paquete.'
                    )

                if not error_sesiones:
                    paquete.fecha_inicio = min(c.fecha for c in citas_construidas)
                    indice_sesion = None
                    cita_en_validacion = None
                    try:
                        with transaction.atomic():
                            paquete.full_clean()
                            paquete.save()
                            pago_inicial = formulario.cleaned_data['pago_inicial']
                            if pago_inicial:
                                paquete.monto_pagado = pago_inicial
                                paquete.save(update_fields=['monto_pagado', 'actualizado_en'])
                                TransaccionPago.objects.create(
                                    paquete=paquete,
                                    monto=pago_inicial,
                                    metodo='OTRO',
                                    fecha_pago=timezone.now(),
                                    registrado_por=request.user,
                                )

                            for cita_pagada in citas_reutilizadas:
                                if cita_pagada.monto_pagado:
                                    cita_pagada.transacciones_pago.update(
                                        cita=None, paquete=paquete
                                    )
                                    paquete.monto_pagado += cita_pagada.monto_pagado
                                    paquete.save(
                                        update_fields=['monto_pagado', 'actualizado_en']
                                    )
                                cita_pagada.monto_total = 0
                                cita_pagada.monto_pagado = 0

                            for indice_sesion, cita_en_validacion in enumerate(citas_construidas):
                                cita_en_validacion.paquete = paquete
                                cita_en_validacion.full_clean()
                                cita_en_validacion.save()
                            registrar_auditoria(
                                request, 'paquete_creado', 'PaqueteSesiones', paquete.pk
                            )
                    except ValidationError as error:
                        errores = getattr(
                            error, 'message_dict', {'__all__': error.messages}
                        )
                        detalles = [
                            texto for lista in errores.values() for texto in lista
                        ]
                        if cita_en_validacion is not None:
                            error_sesiones = (
                                f'Sesión {indice_sesion + 1} '
                                f'({cita_en_validacion.fecha:%d/%m/%Y}): '
                                + ' '.join(detalles)
                            )
                        else:
                            for campo, lista in errores.items():
                                for texto in lista:
                                    formulario.add_error(
                                        None if campo == '__all__' else campo,
                                        texto,
                                    )
                    else:
                        mensaje = (
                            f'Paquete creado con {total_sesiones} sesiones para '
                            f'"{paquete.paciente.nombres_apellidos}".'
                        )
                        if citas_reutilizadas:
                            mensaje += (
                                f' Se incluyeron {len(citas_reutilizadas)} cita(s) '
                                f'ya registrada(s) como sesiones del paquete.'
                            )
                        messages.success(request, mensaje)
                        return redirect('detalle_paquete', pk=paquete.pk)
    else:
        formulario = PaqueteForm(initial=inicial)

    especialidad_por_especialista = {
        str(especialista.pk): especialista.especialidad
        for especialista in formulario.fields['especialista'].queryset
    }
    return render(request, 'citas/paquete_form.html', {
        'formulario': formulario,
        'modo': 'crear',
        'error_sesiones': error_sesiones,
        'sesiones_valores': sesiones_valores,
        'especialidad_por_especialista': especialidad_por_especialista,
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
    pagos = paquete.transacciones_pago.select_related('registrado_por').all()
    return render(request, 'citas/paquete_detalle.html', {
        'paquete': paquete,
        'citas': citas,
        'pagos': pagos,
        'fecha_ultima_cita': paquete.fecha_ultima_cita,
    })


@never_cache
@login_required
def imprimir_paquete(request, pk):
    """Muestra una versión lista para imprimir desde el navegador."""
    paquete = get_object_or_404(
        PaqueteSesiones.objects.select_related(
            'paciente', 'especialista', 'creado_por',
        ),
        pk=pk,
    )
    paquete.sincronizar_progreso()
    pagos = paquete.transacciones_pago.select_related('registrado_por').order_by(
        'registrado_en', 'pk',
    )
    citas = paquete.citas.order_by('fecha', 'hora_inicio')
    return render(request, 'citas/paquete_imprimir.html', {
        'paquete': paquete,
        'pagos': pagos,
        'citas': citas,
        'fecha_ultima_cita': paquete.fecha_ultima_cita,
        'fecha_impresion': timezone.localtime(),
    })


@never_cache
@login_required
def descargar_paquete_pdf(request, pk):
    """Genera un resumen PDF del paquete, sus pagos y sus sesiones."""
    paquete = get_object_or_404(
        PaqueteSesiones.objects.select_related(
            'paciente', 'especialista', 'creado_por',
        ),
        pk=pk,
    )
    paquete.sincronizar_progreso()
    pagos = list(
        paquete.transacciones_pago.select_related('registrado_por').order_by(
            'registrado_en', 'pk',
        )
    )
    citas = list(paquete.citas.order_by('fecha', 'hora_inicio'))
    fecha_ultima_cita = paquete.fecha_ultima_cita

    buffer = BytesIO()
    documento = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
        title=f'INFORMACIÓN DEL PAQUETE Nº {paquete.pk}',
        author='Sistema de citas',
    )
    estilos = getSampleStyleSheet()
    estilos.add(ParagraphStyle(
        name='TituloPaquete',
        parent=estilos['Title'],
        alignment=TA_CENTER,
        fontSize=21,
        leading=24,
        textColor=colors.HexColor('#17324d'),
        spaceAfter=4 * mm,
    ))
    estilos.add(ParagraphStyle(
        name='SeccionPaquete',
        parent=estilos['Heading2'],
        textColor=colors.HexColor('#008f91'),
        fontSize=12.8,
        leading=15.4,
        spaceBefore=4 * mm,
        spaceAfter=2 * mm,
    ))
    estilos.add(ParagraphStyle(
        name='TextoPaquete',
        parent=estilos['BodyText'],
        fontSize=11,
        leading=13.2,
    ))
    estilos.add(ParagraphStyle(
        name='TextoPequenoPaquete',
        parent=estilos['BodyText'],
        fontSize=11,
        leading=13.2,
    ))

    def parrafo(valor, estilo='TextoPaquete'):
        return Paragraph(escape(str(valor or '—')), estilos[estilo])

    def etiqueta_pdf(valor):
        return Paragraph(
            f'<font size="8.4"><b>{escape(str(valor))}</b></font>',
            estilos['TextoPaquete'],
        )

    def resumen_pdf(etiqueta, valor):
        return Paragraph(
            f'<font size="8.4"><b>{escape(etiqueta)}</b></font><br/>'
            f'<font size="11.6">{escape(str(valor))}</font>',
            estilos['TextoPaquete'],
        )

    def dar_formato_pagina(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor('#d9e5e8'))
        canvas.line(20 * mm, 14 * mm, A4[0] - 20 * mm, 14 * mm)
        canvas.setFont('Helvetica', 8.4)
        canvas.setFillColor(colors.HexColor('#667788'))
        canvas.drawString(20 * mm, 9 * mm, f'Paquete #{paquete.pk} · Documento informativo')
        canvas.drawRightString(A4[0] - 20 * mm, 9 * mm, f'Página {doc.page}')
        canvas.restoreState()

    historia_pagos = [
        [
            parrafo('Fecha', 'TextoPequenoPaquete'),
            parrafo('Detalle', 'TextoPequenoPaquete'),
            parrafo('Registrado por', 'TextoPequenoPaquete'),
            parrafo('Importe', 'TextoPequenoPaquete'),
        ],
    ]
    for pago in pagos:
        fecha_pago = (
            timezone.localtime(pago.fecha_pago).strftime('%d/%m/%Y %H:%M')
            if pago.fecha_pago else 'Fecha desconocida'
        )
        registrado_por = (
            pago.registrado_por.get_full_name()
            or pago.registrado_por.username
            if pago.registrado_por else '—'
        )
        historia_pagos.append([
            parrafo(fecha_pago, 'TextoPequenoPaquete'),
            parrafo('Saldo heredado' if pago.es_heredado else 'Abono registrado', 'TextoPequenoPaquete'),
            parrafo(registrado_por, 'TextoPequenoPaquete'),
            parrafo(f'S/ {pago.monto:.2f}', 'TextoPequenoPaquete'),
        ])
    if not pagos:
        historia_pagos.append([
            parrafo('No hay pagos registrados.', 'TextoPequenoPaquete'), '', '', '',
        ])

    sesiones = [[
        parrafo('N.º', 'TextoPequenoPaquete'),
        parrafo('Fecha', 'TextoPequenoPaquete'),
        parrafo('Horario', 'TextoPequenoPaquete'),
        parrafo('Estado', 'TextoPequenoPaquete'),
    ]]
    for indice, cita in enumerate(citas, start=1):
        sesiones.append([
            parrafo(indice, 'TextoPequenoPaquete'),
            parrafo(cita.fecha.strftime('%d/%m/%Y'), 'TextoPequenoPaquete'),
            parrafo(
                f'{cita.hora_inicio:%H:%M} - {cita.hora_fin:%H:%M}',
                'TextoPequenoPaquete',
            ),
            parrafo(cita.get_estado_display(), 'TextoPequenoPaquete'),
        ])
    if not citas:
        sesiones.append([
            parrafo('No hay sesiones programadas.', 'TextoPequenoPaquete'), '', '', '',
        ])

    tabla_estilo = TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e3f4f2')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor('#17324d')),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#d9e5e8')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (-1, 1), (-1, -1), 'RIGHT'),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ])

    contenido = [
        Paragraph(f'INFORMACIÓN DEL PAQUETE Nº {paquete.pk}', estilos['TituloPaquete']),
        parrafo(f'Generado el {timezone.localtime().strftime("%d/%m/%Y %H:%M")}'),
        Paragraph('Datos del tratamiento', estilos['SeccionPaquete']),
    ]
    datos_paquete = [
        [etiqueta_pdf('Paciente'), parrafo(paquete.paciente.nombres_apellidos),
         etiqueta_pdf('DNI'), parrafo(paquete.paciente.dni)],
        [etiqueta_pdf('Servicio'), parrafo(paquete.get_servicio_display()),
         etiqueta_pdf('Especialista'), parrafo(paquete.especialista)],
        [etiqueta_pdf('Estado'), parrafo(paquete.get_estado_display()),
         etiqueta_pdf('Inicio'), parrafo(paquete.fecha_inicio.strftime('%d/%m/%Y'))],
        [etiqueta_pdf('Progreso'), parrafo(
            f'{paquete.sesiones_usadas} usadas de {paquete.sesiones_total}; '
            f'{paquete.sesiones_restantes} restantes'
        ), etiqueta_pdf('Vencimiento'), parrafo(
            fecha_ultima_cita.strftime('%d/%m/%Y')
            if fecha_ultima_cita else 'Sin vencimiento'
        )],
    ]
    contenido.extend([
        Table(datos_paquete, colWidths=[25 * mm, 62 * mm, 25 * mm, 58 * mm],
              style=TableStyle([
                  ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                  ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#d9e5e8')),
                  ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#f5f8f9')),
                  ('BACKGROUND', (2, 0), (2, -1), colors.HexColor('#f5f8f9')),
                  ('LEFTPADDING', (0, 0), (-1, -1), 6),
                  ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                  ('TOPPADDING', (0, 0), (-1, -1), 6),
                  ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
              ])),
        Paragraph('Resumen de pago', estilos['SeccionPaquete']),
        Table([[
                  resumen_pdf('Precio total', f'S/ {paquete.precio_paquete:.2f}'),
                  resumen_pdf('Pagado', f'S/ {paquete.monto_pagado:.2f}'),
                  resumen_pdf('Saldo pendiente', f'S/ {paquete.saldo_pendiente:.2f}'),
        ]], colWidths=[57 * mm] * 3, style=TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f5f8f9')),
            ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#d9e5e8')),
            ('INNERGRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#d9e5e8')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 8),
            ('RIGHTPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ])),
        Paragraph('Historial de pagos', estilos['SeccionPaquete']),
        Table(historia_pagos, colWidths=[34 * mm, 50 * mm, 65 * mm, 21 * mm],
              repeatRows=1, style=tabla_estilo),
        Paragraph('Sesiones programadas', estilos['SeccionPaquete']),
        Table(sesiones, colWidths=[15 * mm, 40 * mm, 54 * mm, 61 * mm],
              repeatRows=1, style=tabla_estilo),
    ])
    if paquete.observaciones:
        contenido.extend([
            Paragraph('Observaciones', estilos['SeccionPaquete']),
            parrafo(paquete.observaciones),
        ])

    documento.build(
        contenido,
        onFirstPage=dar_formato_pagina,
        onLaterPages=dar_formato_pagina,
    )
    respuesta = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    respuesta['Content-Disposition'] = f'attachment; filename="paquete-{paquete.pk}.pdf"'
    return respuesta


@never_cache
@login_required
@require_POST
def registrar_abono_paquete(request, pk):
    formulario = RegistrarAbonoPaqueteForm(request.POST)
    if not formulario.is_valid():
        for errores in formulario.errors.values():
            for error in errores:
                messages.error(request, error)
        return redirect('detalle_paquete', pk=pk)

    monto = formulario.cleaned_data['monto']
    with transaction.atomic():
        paquete = get_object_or_404(
            PaqueteSesiones.objects.select_for_update(), pk=pk
        )
        if paquete.estado == 'CANCELADO':
            messages.error(request, 'No se pueden registrar abonos en un paquete cancelado.')
        elif monto > paquete.saldo_pendiente:
            messages.error(
                request,
                f'El abono supera el saldo pendiente de S/ {paquete.saldo_pendiente:.2f}.',
            )
        else:
            paquete.monto_pagado += monto
            paquete.save(update_fields=['monto_pagado', 'actualizado_en'])
            TransaccionPago.objects.create(
                paquete=paquete,
                monto=monto,
                metodo='OTRO',
                fecha_pago=timezone.now(),
                registrado_por=request.user,
            )
            registrar_auditoria(
                request, 'pago_registrado', 'PaqueteSesiones', paquete.pk
            )
            messages.success(request, 'Abono registrado y saldo del paquete actualizado.')

    return redirect('detalle_paquete', pk=pk)


@never_cache
@login_required
@require_POST
def accion_paquete(request, pk, accion):
    """Cancela un paquete completo (accion: 'cancelar')."""
    paquete = get_object_or_404(PaqueteSesiones, pk=pk)
    if accion == 'cancelar':
        if paquete.estado == 'CANCELADO':
            messages.warning(request, 'El paquete ya estaba cancelado.')
        else:
            with transaction.atomic():
                paquete.estado = 'CANCELADO'
                paquete.save(update_fields=['estado', 'actualizado_en'])
                paquete.citas.filter(estado__in=['PENDIENTE', 'CONFIRMADA']).update(estado='CANCELADA')
                registrar_auditoria(request, 'paquete_cancelado', 'PaqueteSesiones', paquete.pk)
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
            except ValidationError as error:
                for campo, lista_errores in error.message_dict.items():
                    for texto in lista_errores:
                        formulario.add_error(None if campo == '__all__' else campo, texto)
            else:
                guardado = False
                with transaction.atomic():
                    monto_actual = PaqueteSesiones.objects.select_for_update().get(
                        pk=paquete.pk
                    ).monto_pagado
                    paquete = formulario.save(commit=False)
                    pago = formulario.cleaned_data['pago_inicial']
                    if monto_actual + pago > paquete.precio_paquete:
                        formulario.add_error(
                            'pago_inicial',
                            'El pago supera el saldo actualizado del paquete.',
                        )
                    else:
                        paquete.monto_pagado = monto_actual + pago
                        paquete.save()
                        if pago:
                            TransaccionPago.objects.create(
                                paquete=paquete,
                                monto=pago,
                                metodo='OTRO',
                                fecha_pago=timezone.now(),
                                registrado_por=request.user,
                            )
                            registrar_auditoria(
                                request, 'pago_registrado', 'PaqueteSesiones', paquete.pk
                            )
                        registrar_auditoria(
                            request, 'paquete_actualizado', 'PaqueteSesiones', paquete.pk
                        )
                        guardado = True
                if guardado:
                    messages.success(request, 'Paquete actualizado correctamente.')
                    return redirect('detalle_paquete', pk=paquete.pk)
    else:
        formulario = PaqueteForm(instance=paquete)

    especialidad_por_especialista = {
        str(especialista.pk): especialista.especialidad
        for especialista in formulario.fields['especialista'].queryset
    }
    return render(request, 'citas/paquete_form.html', {
        'formulario': formulario,
        'modo': 'editar',
        'paquete': paquete,
        'especialidad_por_especialista': especialidad_por_especialista,
    })


@never_cache
@solo_profesional_clinico
@require_http_methods(['GET', 'POST'])
def historia_clinica(request, pk):
    paciente = get_object_or_404(Paciente, pk=pk)
    registrar_auditoria(request, 'historia_clinica_consultada', 'Paciente', paciente.pk)
    if request.method == 'POST':
        tipo = request.POST.get('tipo', '')
        contenido = request.POST.get('contenido', '').strip()
        tipos = dict(NotaClinica.TIPO_CHOICES)
        if tipo not in tipos or not contenido:
            messages.error(request, 'Selecciona un tipo e ingresa el contenido de la nota.')
        else:
            nota = NotaClinica.objects.create(
                paciente=paciente,
                profesional=request.user,
                tipo=tipo,
                contenido=contenido,
            )
            registrar_auditoria(request, 'nota_clinica_creada', 'NotaClinica', nota.pk)
            messages.success(request, 'Nota clínica registrada.')
            return redirect('historia_clinica', pk=paciente.pk)
    notas = paciente.notas_clinicas.select_related('profesional').all()
    return render(request, 'citas/historia_clinica.html', {
        'paciente': paciente,
        'notas': notas,
        'tipos_nota': NotaClinica.TIPO_CHOICES,
    })


@never_cache
@solo_profesional_clinico
def lista_pacientes_clinicos(request):
    consulta = request.GET.get('q', '').strip()
    pacientes = Paciente.objects.all()
    if consulta:
        pacientes = pacientes.filter(
            Q(nombres_apellidos__icontains=consulta) | Q(dni__icontains=consulta)
        )
    pagina = Paginator(pacientes, 20).get_page(request.GET.get('page'))
    return render(request, 'citas/paciente_clinico_list.html', {
        'pagina': pagina,
        'consulta': consulta,
    })
