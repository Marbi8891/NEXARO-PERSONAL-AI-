# Recuperación de contraseña

La recuperación usa las cuentas y sesiones existentes. No crea usuarios ni cambia el mecanismo de inicio de sesión.

## Configuración SMTP

La función queda desactivada mientras `SMTP_HOST` esté vacío. Para activarla, define estas variables en el entorno de ejecución de NEXARO (no las guardes en Git):

```dotenv
APP_BASE_URL=https://nexaro.example.com
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USERNAME=mailer@example.com
SMTP_PASSWORD=secreto-del-proveedor
SMTP_FROM_EMAIL=no-reply@example.com
SMTP_FROM_NAME=NEXARO
SMTP_TIMEOUT_SECONDS=10
```

- `APP_BASE_URL` es el origen público de la aplicación, sin ruta, query ni fragmento.
- `SMTP_SECURITY=starttls` usa STARTTLS, normalmente en el puerto 587.
- `SMTP_SECURITY=ssl` usa TLS implícito, normalmente en el puerto 465.
- `SMTP_SECURITY=none` solo se admite fuera de producción y para servidores SMTP locales de desarrollo.
- Si el servidor no requiere autenticación, deja `SMTP_USERNAME` vacío. Si defines usuario, la contraseña es obligatoria.
- En producción, el origen debe ser HTTPS y SMTP debe usar TLS.

El proveedor puede cambiarse modificando estas variables. No hace falta cambiar el código.

## Funcionamiento y seguridad

1. El endpoint de solicitud responde con el mismo mensaje para cuentas inexistentes, inactivas o aprobadas.
2. Solo se generan tokens para cuentas activas y aprobadas.
3. El token contiene 256 bits aleatorios; la base de datos conserva únicamente su SHA-256.
4. Cada token dura 15 minutos. Una nueva solicitud invalida los anteriores.
5. El token se consume una sola vez. La contraseña nueva se guarda con scrypt.
6. Al completar la recuperación se revocan todas las sesiones del usuario.
7. Las solicitudes están limitadas por IP y por cuenta; los eventos de auditoría no guardan el correo en claro, el token ni la contraseña.
8. El correo se envía como tarea de fondo para que el endpoint no espere al servidor SMTP.

La migración 0024 crea la tabla de tokens en SQLite y su DDL equivalente en PostgreSQL. Se aplica con el mecanismo de migraciones existente al iniciar la API.

## Pruebas

Ejecutar desde la raíz del repositorio:

```powershell
pytest tests/security/test_password_recovery.py tests/unit/test_settings.py
```

Para validar la paridad de esquema SQLite/PostgreSQL:

```powershell
pytest tests/integration/test_postgres_schema.py
```
