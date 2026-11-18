from .decorators import (
    es_administrador, puede_gestionar_especialistas, es_profesional_clinico,
    es_personal_operativo,
)


def rol_usuario(request):
    """Agrega los roles y permisos de navegación al contexto."""
    return {
        'es_admin': es_administrador(request.user),
        'puede_gestionar_especialistas': puede_gestionar_especialistas(request.user),
        'puede_ver_historia_clinica': es_profesional_clinico(request.user),
        'es_personal_operativo': es_personal_operativo(request.user),
    }
