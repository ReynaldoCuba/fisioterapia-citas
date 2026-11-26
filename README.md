# Sistema de citas de fisioterapia

Aplicación interna Django para gestionar pacientes, agenda, especialistas, pagos por cita y paquetes de sesiones. El personal de recepción administra la agenda; la gestión financiera de pagos/paquetes está limitada al grupo **Administradores**. Las notas clínicas longitudinales se guardan aparte y solo las puede consultar y crear el grupo **Profesionales clínicos**, con su permiso Django dedicado. No se incluyen notas clínicas en agenda, vistas de recepción ni registros de auditoría.

## Requisitos e instalación local

- Python 3.10 o posterior.
- Dependencias de `requirements.txt` (Django 5.x).

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
# Define DJANGO_SECRET_KEY con un secreto generado y almacenado fuera del repositorio.
python manage.py migrate
python manage.py configurar_grupos
python manage.py createsuperuser
python manage.py runserver
```

En PowerShell, define `DJANGO_SECRET_KEY` en el entorno del proceso antes de abrir el servidor; no escribas una clave real en `settings.py`, README, `.env` versionado o comandos que compartas. Para una sesión local en HTTP no actives la redirección SSL. `DEBUG` permanece desactivado por defecto; si necesitas depurar localmente, establece `DJANGO_DEBUG=1` solo en ese entorno y no lo uses en producción.

## Roles y datos

- **Administradores**: acceso financiero, paquetes y gestión administrativa.
- **Recepcionistas**: pacientes y citas; pueden mantener los datos de especialistas. No tienen acceso a la historia clínica ni a importes y transacciones.
- **Profesionales clínicos**: necesitan pertenecer al grupo **Profesionales clínicos** y tener el permiso `citas.access_clinical_records`. Pueden buscar pacientes en la sección clínica y registrar notas, evoluciones y tratamientos. El comando `configurar_grupos` crea el grupo y asigna el permiso.

Los permisos se aplican en las vistas, no solo en los enlaces de navegación. Crear usuarios en Django Admin no asigna automáticamente un rol clínico: un administrador debe hacerlo expresamente.

## Pagos e historial

Los totales y pagos existentes se conservan al migrar. Para cada saldo pagado existente se crea una transacción marcada como **heredada**, sin inventar método ni fecha de pago. Los pagos nuevos se registran como transacciones acumulativas con método, fecha y usuario. Los importes históricos no se pueden editar desde los formularios de citas/paquetes como si fueran pagos nuevos.

## Seguridad de producción

`SECRET_KEY` es obligatoria y se toma de `DJANGO_SECRET_KEY`. `DJANGO_ALLOWED_HOSTS` acepta hosts explícitos separados por comas. Por defecto se permiten `127.0.0.1`, `localhost` y `reynaldocuba.pythonanywhere.com`. Si defines la variable, reemplaza esa lista predeterminada; incluye el dominio exacto de la aplicación:

```text
DJANGO_ALLOWED_HOSTS=reynaldocuba.pythonanywhere.com
DJANGO_DEBUG=0
DJANGO_SECURE_SSL_REDIRECT=1
DJANGO_SECURE_HSTS_SECONDS=0
```

Después de actualizar una instalación existente, aplica las migraciones antes
de abrir **Nueva cita**. La migración `0017` convierte valores antiguos como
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

## Estructura del proyecto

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

Activa primero HTTPS en el host y confirma que está operativo antes de poner `DJANGO_SECURE_SSL_REDIRECT=1`. Esto también marca las cookies de sesión y CSRF como seguras. Después de verificar HTTPS estable, puedes aumentar HSTS gradualmente; no actives `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS=1` salvo que todos los subdominios estén preparados para HTTPS. `DJANGO_SECURE_HSTS_PRELOAD=1` solo se habilita con HSTS de al menos un año y subdominios activos; úsalo únicamente si se acepta solicitar el preload permanente en navegadores. La opción `DJANGO_TRUST_X_FORWARDED_PROTO=1` solo se debe usar cuando el proxy confiable elimina/reemplaza ese encabezado y establece `X-Forwarded-Proto` correctamente. No se confía en encabezados proxy por defecto.

En **PythonAnywhere**:

1. Configura `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS=reynaldocuba.pythonanywhere.com` y `DJANGO_DEBUG=0` mediante el mecanismo de variables de entorno disponible en tu plan o el archivo WSGI privado no versionado. El origen HTTPS para CSRF de este dominio ya está configurado.
2. Ejecuta en la consola del entorno virtual: `python manage.py migrate` y `python manage.py configurar_grupos`.
3. Configura HTTPS en la pestaña **Web** y prueba inicio de sesión, formularios y CSRF bajo HTTPS. Luego establece `DJANGO_SECURE_SSL_REDIRECT=1`; recarga la aplicación. Mantén HSTS apagado hasta verificar el dominio y todos sus subdominios.
4. Define la ruta de respaldo mediante `DJANGO_BACKUP_DIR` en un directorio privado persistente con espacio y permisos restringidos. No incluyas las copias en el repositorio ni las publiques/subas a servicios externos.
5. Para restaurar en PythonAnywhere, desactiva la app desde **Web**, conserva una copia del estado actual, ejecuta `python manage.py restaurar_fisioterapia <nombre-del-respaldo> --confirmar` desde una consola y, si restauras media, añade `--media-destination` con una ruta nueva. Luego migra y reactiva/recarga la app.

## Respaldo local y PythonAnywhere

Ejecuta:

```text
python manage.py backup_fisioterapia
```

El comando usa la API `sqlite3.Connection.backup()` para crear un snapshot consistente mientras SQLite está activo, y copia `MEDIA_ROOT` si existe. Cada ejecución crea una carpeta `backup-AAAAMMDD-HHMMSS` con `database.sqlite3` y, si aplica, `media/`. El snapshot de DB es consistente; la copia de media es secuencial, no un snapshot atómico de filesystem. La aplicación actual no escribe archivos de media; si se habilitan cargas concurrentes, programe respaldos durante una pausa de cargas o complemente con snapshot del filesystem. `DJANGO_BACKUP_DIR` permite elegir un directorio fuera del proyecto; el predeterminado es `backups/`, ignorado por Git. El directorio de destino debe ser privado porque contiene datos personales. El comando aplica permisos restrictivos en plataformas POSIX; en Windows configura una ACL NTFS para el usuario que lo ejecuta. Solo se retienen/eliminan respaldos de primer nivel que tengan el formato de nombre esperado; la retención predeterminada es 30 días.

El mismo directorio de cada respaldo también incluye `datos-AAAAMMDD-HHMMSS.xlsx`, con hojas separadas para los modelos de la aplicación (pacientes, citas, especialistas, paquetes, pagos, notas clínicas y auditoría), más usuarios y sus grupos. Las relaciones se muestran con nombres legibles, por ejemplo el paciente en la hoja Citas aparece como su nombre y apellidos en lugar de solo su ID. En citas ligadas a un paquete, el total, pago, estado de pago y saldo de esa fila reflejan los importes del paquete, igual que la agenda; la hoja Paquetes conserva el registro completo del paquete. Incluye datos personales y de salud: protégelo con los mismos permisos que la base de datos, no lo adjuntes a correos ni lo guardes en una carpeta pública. La hoja de usuarios no incluye contraseñas, sesiones ni tokens; para restaurar el software se usa `database.sqlite3`, no Excel. El Excel sirve para consulta manual y no conserva todas las propiedades relacionales necesarias para reconstruir la aplicación.

Para restaurar, primero detén **todos** los procesos web/workers que usan SQLite y guarda el nombre exacto del respaldo. El comando valida la integridad de la copia y exige confirmación; la base activa se sustituye mediante un archivo temporal validado y cambio atómico. La media nunca se mezcla ni sobrescribe con la carpeta actual: si se desea restaurar, se indica una ruta nueva:

```text
python manage.py restaurar_fisioterapia backup-20261004-144555 --confirmar --media-destination /ruta/nueva/media
```

Omite `--media-destination` para restaurar solo la base. En Windows usa una ruta nueva absoluta, por ejemplo `D:\restauraciones\media`. Tras restaurar, ejecuta `python manage.py migrate` y reinicia la aplicación. La restauración requiere mantenimiento offline; no la ejecutes con la aplicación atendiendo tráfico concurrente.

Configura la ejecución periódica con una tarea del sistema operativo en el equipo local o **Scheduled tasks** de PythonAnywhere, usando la ruta al Python del entorno virtual y al `manage.py`, por ejemplo:

```text
/home/usuario/.virtualenvs/fisio/bin/python /home/usuario/fisioterapia_citas/manage.py backup_fisioterapia
```

En PythonAnywhere, programa ese comando como tarea diaria a una hora de poco uso. La tarea debe recibir las mismas variables privadas `DJANGO_SECRET_KEY` y `DJANGO_BACKUP_DIR` que usa la aplicación web; las variables configuradas solo en WSGI no siempre están disponibles en una tarea programada. Una opción es crear el archivo privado `/home/usuario/.fisioterapia-backup.env` con:

```bash
export DJANGO_SECRET_KEY='la misma clave privada configurada para la web'
export DJANGO_BACKUP_DIR='/home/usuario/backups-fisioterapia'
```

Edítalo con un editor privado del servidor, no incluyas la clave en Git ni la pegues en mensajes. Protege el archivo y crea el directorio de respaldo:

```bash
chmod 600 /home/usuario/.fisioterapia-backup.env
mkdir -p /home/usuario/backups-fisioterapia
chmod 700 /home/usuario/backups-fisioterapia
```

En **Tasks → Scheduled tasks**, crea una tarea diaria con el comando siguiente, sustituyendo `usuario`, `fisio` y las rutas por los valores reales de tu cuenta:

```bash
bash -lc 'source /home/usuario/.fisioterapia-backup.env && /home/usuario/.virtualenvs/fisio/bin/python /home/usuario/fisioterapia_citas/manage.py backup_fisioterapia'
```

Guarda y verifica la primera ejecución en **Tasks** y confirma que se creó una carpeta `backup-...` con `database.sqlite3` y `datos-....xlsx`. No pongas la clave en Git ni en el campo del comando programado. Define `DJANGO_BACKUP_DIR` en un directorio persistente y privado de tu cuenta.

Para desactivar la eliminación automática usa `DJANGO_BACKUP_RETENTION_DAYS=0`. Comprueba periódicamente que el respaldo finalice y restaura una copia en un entorno separado para verificarla. El comando no incluye secretos ni el entorno virtual y no transmite información fuera de la máquina.

## Actualizaciones y comprobaciones

Tras actualizar el código:

```text
python manage.py migrate
python manage.py configurar_grupos
python manage.py check
python manage.py makemigrations --check
python manage.py test
```

Las migraciones son aditivas y no eliminan datos. `configurar_grupos` puede volver a ejecutarse para garantizar el grupo y permiso clínico. Las acciones sensibles relevantes generan registros de auditoría con actor, acción y referencia del objeto; los contenidos de notas clínicas y otros datos clínicos no se escriben en logs.
