# Sistema de Reservas de Citas — Fisioterapia

Sistema web (Django) para uso interno de un consultorio de fisioterapia.
Pensado para correr en una computadora local ("modo escritorio") con:

- **1 administrador**: gestiona Especialistas y tiene acceso total.
- **1-2 recepcionistas**: registran pacientes y gestionan citas.
- **Los pacientes NO tienen acceso al sistema** (solo se les atiende por recepción).

No incluye: notificaciones, portal del paciente, pagos, ni gestión de tratamientos
(tal como se solicitó). Se puede agregar después si lo necesitas.

## 1. Requisitos

- Python 3.10 o superior instalado en la computadora del consultorio.

## 2. Instalación (solo la primera vez)

Abre una terminal dentro de la carpeta `fisioterapia_citas` y ejecuta:

```bash
# 1. Crear un entorno virtual (recomendado)
python -m venv venv

# 2. Activarlo
# En Windows:
venv\Scripts\activate
# En Linux/Mac:
source venv/bin/activate

# 3. Instalar Django
pip install -r requirements.txt

# 4. Crear la base de datos (SQLite, un solo archivo, no requiere servidor)
python manage.py migrate

# 5. Crear los grupos de permisos "Administradores" y "Recepcionistas"
python manage.py configurar_grupos

# 6. Crear el usuario administrador
python manage.py createsuperuser
```

## 3. Ejecutar el sistema

```bash
python manage.py runserver
```

Luego abre el navegador en: **http://127.0.0.1:8000/**

Deja esa ventana de terminal abierta mientras usas el sistema (es el "servidor").
Para apagarlo, presiona `Ctrl + C` en la terminal.

## 4. Crear usuarios recepcionistas

Como administrador, ingresa al panel de Django en:
**http://127.0.0.1:8000/admin/**

1. Ve a **Usuarios** → **Agregar usuario**.
2. Crea el usuario (ej. `recepcion1`) y su contraseña.
3. Edítalo y en la sección **Grupos**, agrégalo al grupo **Recepcionistas**.
4. Marca la casilla **Staff** (para que pueda iniciar sesión, aunque no accederá
   al panel de Django, solo al sistema normal).

Con eso, ese usuario ya puede entrar por **http://127.0.0.1:8000/** y usar
el sistema de citas y pacientes (pero NO la sección de Especialistas, que es
solo para administradores).

## 5. Registrar Especialistas

Solo el administrador puede hacerlo, desde el menú **Especialistas** dentro
del sistema (no es necesario usar el panel de Django para esto).

Después de actualizar una instalación existente, aplica las migraciones antes
de abrir **Nueva cita**. La migración `0009` convierte valores antiguos como
`Medicina General` al código interno `MEDICINA_GENERAL`:

```bash
python manage.py migrate
```

Si la base local todavía no tiene especialistas, registra uno con datos reales
del consultorio usando el comando siguiente (no uses nombres de ejemplo):

```bash
python manage.py registrar_especialista ^
  --nombres "Nombres reales" ^
  --apellidos "Apellidos reales" ^
  --especialidad MEDICINA_GENERAL
```

El especialista se registra activo por defecto. Para Fisioterapia usa
`--especialidad FISIOTERAPIA`; los códigos disponibles también se muestran con
`python manage.py registrar_especialista --help`.

## 6. Estructura del proyecto

```
fisioterapia_citas/
├── manage.py
├── requirements.txt
├── fisioterapia_citas/        # Configuración del proyecto Django
│   ├── settings.py
│   └── urls.py
└── citas/                     # La aplicación principal
    ├── models.py               # Paciente, Especialista, Cita
    ├── forms.py
    ├── views.py
    ├── urls.py
    ├── admin.py
    ├── decorators.py           # Control de acceso admin/recepcionista
    ├── context_processors.py
    ├── management/commands/configurar_grupos.py
    └── templates/citas/        # Todas las pantallas (HTML)
```

## 7. Funcionalidades incluidas

- **Pacientes**: registro con los mismos campos de la ficha física
  (nombres, DNI, celular, fecha de nacimiento, edad calculada automáticamente,
  sexo, estado civil, nacionalidad, ocupación, domicilio), búsqueda por
  nombre/DNI, historial de citas por paciente.
- **Citas**: agenda por día, crear/editar, cambio de estado (pendiente,
  confirmada, atendida, cancelada, no asistió), y **validación automática
  para evitar que un Especialista tenga dos citas que se cruzan en el mismo
  horario**.
- **Especialistas**: alta, edición y activar/desactivar (solo administrador).
- **Roles**: administrador (control total) y recepcionista (pacientes y
  citas, sin acceso a la gestión de Especialistas).

## 8. Notas de seguridad antes de usar en el consultorio

- Cambia el valor de `SECRET_KEY` en `fisioterapia_citas/settings.py`.
- Cambia `DEBUG = True` a `DEBUG = False` si vas a dejarlo accesible
  desde otras computadoras de la red.
- Haz respaldos periódicos del archivo `db.sqlite3` (contiene todos los
  datos de pacientes y citas).
