# Seguridad

## Controles implementados

- Contraseñas con Argon2id (m=19 MiB, t=2, p=1); los hashes scrypt heredados se reescriben al iniciar sesión (ADR-0056). Política: ≥12 caracteres, frases largas, sin composición ni caducidad. Sin contraseñas ni secretos en código ni logs.
- MFA (ADR-0056): TOTP RFC 6238 con antirreplay y secreto cifrado (AES-256-GCM), passkeys WebAuthn (segundo factor y acceso sin contraseña, resistentes al phishing) y 10 códigos de recuperación de un solo uso. Obligatorio para administradores; el servidor lo aplica en todas las rutas.
- Recuperación de contraseña con enlace de un solo uso (≤15 min, solo el hash en base), respuesta genérica y envío en segundo plano; no toca el MFA. El envío depende del backend de correo: `disabled` es el valor por defecto, `file` se usa en desarrollo y `smtp` requiere configuración explícita. Recuperación de MFA por código, otra passkey, otro administrador (con motivo y reautenticación) o la consola del servidor.
- Sesiones con nivel de autenticación, caducidad por inactividad, rotación al subir de nivel, reautenticación para operaciones sensibles y gestión de sesiones por el usuario (`docs/iam/`).
- Sesiones: token opaco de 256 bits, solo se almacena su SHA-256; cookie HttpOnly,
  `SameSite=Strict`, `Secure` configurable (obligatoria en producción).
- Validación de `Origin` en rutas que modifican estado.
- Limitación de intentos de login por IP+correo; hash ficticio para igualar tiempos.
- Auditoría append-only (triggers que impiden UPDATE/DELETE), con correo seudonimizado.
- Sin administradores ni registro público creados automáticamente.
- Contenedor no root (uid 10001), cabeceras `X-Content-Type-Options`, `X-Frame-Options`,
  `Referrer-Policy`.
- CI: pip-audit, gitleaks, escaneo de imagen con Trivy.
- Claves de API con scopes (`chat:write`, `conversations:read`) y límite por minuto por clave.
- Cambio de contraseña con la actual; revoca las demás sesiones (`POST /api/auth/password`).
- Vault de Obsidian: solo lectura, solo administradores y `OBSIDIAN_ALLOWED_EMAILS`, con topes de tamaño, archivos y peticiones.
- Copias de seguridad verificadas fuera del repositorio ([BACKUP_RESTORE.md](BACKUP_RESTORE.md)); acceso remoto solo por Tailscale Serve, nunca Funnel, con el estado y las alertas en el Control Center y sin que el panel pueda cambiar la red ([REMOTE_ACCESS.md](REMOTE_ACCESS.md), ADR-0053).

- Aislamiento entre organizaciones: `organization_id NOT NULL` + claves foráneas compuestas
  (la base rechaza referencias entre organizaciones), acceso por membresía y permiso (404 si no
  eres miembro, incluso siendo admin de plataforma) y, en PostgreSQL, Row Level Security.
  Un test inspecciona el esquema y falla si una tabla nueva no lo cumple.

- Frontend: CSP estricta (`script-src 'self'`, sin estilos ni manejadores en línea), sin `innerHTML`/`eval`
  (un test lo vigila) y fuentes autoalojadas.
- Claves de API: solo se guarda el hash SHA-256 (clave de 256 bits), el secreto se muestra una vez, caducan
  y se revocan, dejan de valer si su creador pierde cuenta o membresía, y los fallos se limitan por IP
  con respuesta uniforme. Nunca se registran en auditoría (ADR-0009).
- Resumen de seguridad (`/api/admin/security`): solo administradores; muestra IP de origen de accesos fallidos (dato personal: acceso restringido) y nunca correos, seudónimos ni `details`.
- Avisos y panel: se calculan en servidor a partir de datos reales; no incluyen correos, IPs ni contenido.
- Infraestructura (Terraform): rol de la tarea sin comodines, cifrado con KMS, buckets sin acceso
  público, HTTPS obligatorio, credenciales de base de datos gestionadas por AWS. Tests estáticos
  lo vigilan; `terraform validate` solo se ejecuta en CI.

## Pendiente / límites

- El límite de intentos (login y claves de API) es en memoria del proceso; con varias instancias haría falta un almacén compartido. `client_ip` debe reflejar la IP real tras un proxy (VERIFY en el despliegue).
- Subir el coste de scrypt exige verificación versionada y rehash (no hecho).
- RLS solo existe en el DDL de PostgreSQL y no protege frente a superusuarios; la aplicación aún no
  ejecuta sobre PostgreSQL (ADR-0005). En SQLite el aislamiento depende de claves compuestas y de la capa de aplicación.
- Tareas y embeddings tienen tablas pero aún no API: el aislamiento está probado a nivel de esquema.
- Recuperación de contraseña: el flujo de tokens está implementado, pero no se envía el enlace mientras `IAM_MAIL_BACKEND=disabled`. Para habilitar correo hay que configurar y probar el backend `smtp`; en desarrollo puede usarse `file`. El administrador conserva el procedimiento de recuperación por CLI (`bootstrap_admin`). El cambio con la contraseña actual también está disponible en Perfil.
- ADR-0056 define una caducidad por inactividad de 8 horas (`IAM_SESSION_IDLE_TIMEOUT`). Verificar el valor efectivo de esa variable en cada despliegue.

Revisión completa de la v1.0 (hallazgos, correcciones y riesgos): [SECURITY_REVIEW_V1.md](SECURITY_REVIEW_V1.md).

## Reporte de vulnerabilidades

Escribe a mrabehfathiprofesional@gmail.com. No abras un issue público con detalles explotables.
