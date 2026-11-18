from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    # Autenticación
    path('login/', auth_views.LoginView.as_view(template_name='registration/login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),

    # Dashboard
    path('', views.dashboard, name='dashboard'),
    path('dashboard/calendario/', views.calendario_parcial, name='calendario_parcial'),

    # Pacientes
    path('pacientes/', views.lista_pacientes, name='lista_pacientes'),
    path('pacientes/nuevo/', views.crear_paciente, name='crear_paciente'),
    path('pacientes/<int:pk>/', views.detalle_paciente, name='detalle_paciente'),
    path('pacientes/<int:pk>/editar/', views.editar_paciente, name='editar_paciente'),
    path('pacientes/<int:pk>/historia-clinica/', views.historia_clinica, name='historia_clinica'),
    path('historia-clinica/', views.lista_pacientes_clinicos, name='lista_pacientes_clinicos'),

    # Citas
    path('citas/', views.lista_citas, name='lista_citas'),
    path('citas/semana/', views.lista_citas_semana, name='lista_citas_semana'),
    path('citas/mes/', views.lista_citas_mes, name='lista_citas_mes'),
    path('citas/nueva/', views.crear_cita, name='crear_cita'),
    path('citas/<int:pk>/pdf/', views.descargar_cita_pdf, name='descargar_cita_pdf'),
    path('citas/<int:pk>/imprimir/', views.imprimir_cita, name='imprimir_cita'),
    path('citas/<int:pk>/editar/', views.editar_cita, name='editar_cita'),
    path('citas/<int:pk>/estado/<str:nuevo_estado>/', views.cambiar_estado_cita, name='cambiar_estado_cita'),
    path('citas/<int:pk>/reprogramar/', views.reprogramar_cita, name='reprogramar_cita'),
    path('citas/<int:pk>/pago/', views.actualizar_pago, name='actualizar_pago'),
    
    # Especialistas (administrador o recepcionista)
    path('especialistas/', views.lista_especialistas, name='lista_especialistas'),
    path('especialistas/nuevo/', views.crear_especialista, name='crear_especialista'),
    path('especialistas/<int:pk>/editar/', views.editar_especialista, name='editar_especialista'),
    path('especialistas/<int:pk>/alternar-activo/', views.alternar_activo_especialista, name='alternar_activo_especialista'),

    # Recepcionistas (solo admin)
    path('recepcionistas/', views.lista_recepcionistas, name='lista_recepcionistas'),
    path('recepcionistas/nuevo/', views.crear_recepcionista, name='crear_recepcionista'),
    path('recepcionistas/<int:pk>/password/', views.cambiar_password_recepcionista, name='cambiar_password_recepcionista'),
    path('recepcionistas/<int:pk>/alternar-activo/', views.alternar_activo_recepcionista, name='alternar_activo_recepcionista'),

    # Paquetes de sesiones
    path('paquetes/', views.lista_paquetes, name='lista_paquetes'),
    path('paquetes/nuevo/', views.crear_paquete, name='crear_paquete'),
    path('paquetes/<int:pk>/pdf/', views.descargar_paquete_pdf, name='descargar_paquete_pdf'),
    path('paquetes/<int:pk>/imprimir/', views.imprimir_paquete, name='imprimir_paquete'),
    path('paquetes/<int:pk>/', views.detalle_paquete, name='detalle_paquete'),
    path('paquetes/<int:pk>/abonos/', views.registrar_abono_paquete, name='registrar_abono_paquete'),
    path('paquetes/<int:pk>/editar/', views.editar_paquete, name='editar_paquete'),
    path('paquetes/<int:pk>/accion/<str:accion>/', views.accion_paquete, name='accion_paquete'),

]
