# NEXARO IAM

Identidad, autenticación, MFA y sesiones de NEXARO (ADR-0056). Vive en `nexaro_core.identity`
(dominio) y en `apps/api/nexaro_api/routers/auth.py` y `admin.py` (HTTP). No es un servicio
aparte: hay una sola tabla `users` y una sola tabla `sessions`.

- [Configuración](CONFIGURATION.md)
- [Modelo de amenazas](THREAT_MODEL.md)
- [ADR-0056](../decisions/0056-nexaro-iam.md)

## Estado por fase

| Fase | Contenido | Estado |
|---|---|---|
| 1 | Argon2id con rehash, política de contraseñas, sesiones (inactividad, dispositivo, revocación, reauth) | IMPLEMENTADO Y PROBADO |
| 2 | MFA: TOTP, códigos de recuperación, nivel de sesión, política para administradores | Ver PR siguiente |
| 3 | Frontend: paso MFA en el login y Ajustes → Seguridad | Ver PR siguiente |
| 4 | Passkeys (WebAuthn) | Ver PR siguiente |
| 5 | Administración IAM y recuperación de contraseña por correo | Ver PR siguiente |
| — | Google Sign-In | PENDIENTE (aplazado por decisión) |
