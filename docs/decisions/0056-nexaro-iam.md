# ADR-0056: NEXARO IAM — identidad, MFA y sesiones dentro del núcleo existente

- **Estado:** Aceptada por el usuario (2026-12-08, «hazlo» sobre las opciones recomendadas).
- **Fecha:** 2026-12-08
- **Relacionado:** ADR-0003 (sesiones), ADR-0005 (migraciones), ADR-0040 (CSRF por `Origin`),
  ADR-0052 (Control Center, rama `feat/control-center`, sin fusionar),
  [docs/iam/](../iam/README.md).

## Contexto

El prompt «NEXARO IAM» pide un sistema IAM completo: Google Sign-In, login local con Argon2id,
MFA (TOTP, passkeys, códigos de recuperación), recuperación de contraseña y de cuenta, gestión de
sesiones y dispositivos, RBAC con cuatro roles e integración con SENTINEL y el Control Center.

La auditoría previa (2026-12-08) encontró que buena parte del prompt no encaja con el repositorio:

| El prompt asume | Realidad |
|---|---|
| PostgreSQL | La aplicación solo ejecuta sobre SQLite (ADR-0005); el DDL PostgreSQL es par validado |
| Rutas `/api/v1/auth/*` | `/api/v1/` es el prefijo de las claves de API y está **exento del control CSRF** |
| SENTINEL recibe eventos | SENTINEL es solo defensa contra prompt injection |
| Control Center existe | Solo en la rama `feat/control-center` (ADR-0052), sin fusionar |
| Componentes Rust de seguridad | Los crates son del AI Gateway; Rust solo con ventaja medida |
| Envío de correo | No hay SMTP ni envío de ningún tipo |
| Varios usuarios y soporte | Hoy hay un usuario real (el propietario) |

## Opciones

1. **Servicio IAM aparte** (proceso, base y API propios). Segunda fuente de verdad de
   identidades, red entre servicios y otro despliegue: contradice ADR-0001 sin beneficio medible.
2. **Ampliar `nexaro_core.identity`** dentro del monolito modular. Las mismas tablas `users` y
   `sessions`, la misma auditoría, el mismo `get_current_user`.
3. **Delegar en un IdP externo** (Keycloak, Authentik, Auth0). Otro servicio pesado en un
   T480 o dependencia de un tercero en una aplicación local y privada.

## Decisión

**Opción 2**, con este alcance (opción «A» de la auditoría):

1. **Contraseñas:** Argon2id (m=19 MiB, t=2, p=1, mínimo de OWASP). Los hashes scrypt heredados
   se siguen verificando y se reescriben como Argon2id en el siguiente login correcto (cierra el
   ADR-5 de `docs/AUTH_AUDIT.md`). Política NIST/OWASP: ≥12 caracteres, frases largas, sin reglas
   de composición ni caducidad, rechazo de contraseñas triviales y comprobación opcional contra
   Have I Been Pwned por k-anonimato (`IAM_PASSWORD_BREACH_CHECK`, desactivada por defecto porque
   NEXARO funciona sin Internet).
2. **Sesiones:** se amplía la tabla `sessions` (sin crear `user_sessions`): nivel de
   autenticación `aal` (1 = contraseña, 2 = segundo factor o passkey), inactividad
   (`IAM_SESSION_IDLE_TIMEOUT`, 8 h), rotación del token al subir de nivel, reautenticación
   (`reauth_at`, ventana de 10 min), navegador, sistema e IP. El usuario lista y revoca sus
   sesiones. `last_seen_at` se escribe como mucho una vez por minuto (SQLite: un escritor).
3. **MFA:** TOTP (RFC 6238, implementado con `hmac` de la biblioteca estándar; secreto cifrado
   con AES-256-GCM y `user_id` como dato asociado), códigos de recuperación (80 bits, solo
   SHA-256, un solo uso) y passkeys (WebAuthn con `py_webauthn`). La política se aplica en
   `get_current_user`, el único punto por el que pasan todas las rutas: una sesión `aal1` de un
   usuario que debe tener MFA solo puede verificar o dar de alta el segundo factor y cerrar
   sesión. Modificar el frontend no lo salta.
4. **Política MFA:** obligatorio para administradores de la plataforma
   (`IAM_MFA_REQUIRED_FOR_ADMINS`, por defecto `true`); opcional para usuarios, pero obligatorio
   en cuanto lo activan; el administrador puede exigirlo a toda la plataforma (`mfa_required_all`).
5. **Recuperación de contraseña:** enlace de un solo uso (token de 256 bits, solo su SHA-256,
   ≤15 min), respuesta genérica, envío en segundo plano para no revelar por tiempo si la cuenta
   existe, revocación de todas las sesiones y aviso por correo. **El MFA no se toca**: tras
   restablecer la contraseña se sigue pidiendo el segundo factor.
6. **Correo:** interfaz intercambiable con tres modos: `disabled` (por defecto), `file`
   (desarrollo: `.eml` en disco) y `smtp` (biblioteca estándar, STARTTLS). Sin SMTP configurado,
   la recuperación por correo queda **pendiente de configuración** y el administrador conserva la
   recuperación por CLI (`bootstrap_admin`).
7. **Recuperación de MFA:** códigos de recuperación, otra passkey registrada o restablecimiento
   asistido por **otro** administrador: con reautenticación, motivo obligatorio y auditoría. Un
   administrador no puede restablecer su propio MFA ni quitarse su último factor mientras la
   política lo exija.
8. **Rutas:** se quedan en `/api/auth/*` y `/api/admin/*`. **No** se usa `/api/v1/auth/*`: ese
   prefijo está exento del filtro CSRF porque es el de las claves de API.
9. **Roles:** se mantienen `admin`/`user` de plataforma (`admin` hace de SUPER_ADMIN) y el RBAC
   por organización existente (`owner/admin/member/viewer` + permisos). No se añaden `SUPPORT` ni
   `SUPER_ADMIN`: en SQLite exigiría reconstruir la tabla `users` y hoy no hay nadie que ocupe
   esos roles (YAGNI). Se reabre cuando haya un segundo operador.
10. **Eventos:** todos los eventos IAM van a la auditoría append-only existente con nombres
    estables (`auth.*`, `mfa.*`, `passkey.*`, `admin.*`), sin secretos. Las alertas se derivan de
    ella; cuando se fusione el Control Center (ADR-0052) se conectarán a su tabla `alerts`.
11. **Origen de las passkeys:** el RP ID es configurable. El destino acordado es el dominio
    `*.ts.net` de Tailscale Serve, para usar NEXARO desde Android, MacBook y ThinkPad. Por
    defecto, `localhost` (una IP como `127.0.0.1` no es un RP ID válido).

**Aplazado:** Google Sign-In (OIDC). Queda diseñado (tabla `external_identities`, vinculación por
`sub`, nunca por correo) pero sin implementar: en una aplicación privada y local añade una
dependencia externa en cada inicio de sesión y Google conocería cada acceso.

**No aplica:** Rust. No hay una medición que justifique mover nada de IAM a Rust.

## Razón

Opción 2: una sola fuente de verdad, ningún servicio nuevo y todas las rutas protegidas por el
mismo punto de control. Es la opción más simple que cubre los riesgos reales de este despliegue
(robo de contraseña, sesión olvidada en otro dispositivo, acceso remoto por Tailscale).

## Trade-offs y consecuencias

- **Dependencias nuevas:** `argon2-cffi`, `cryptography`, `webauthn` y `segno` (QR SVG). Todas
  tienen ruedas para amd64 y arm64. TOTP no añade dependencia.
- **Clave TOTP:** sin `IAM_TOTP_ENCRYPTION_KEY`, fuera de producción, se crea
  `/data/iam-totp.key` (0600) junto a la base. Cifrar con una clave que vive en el mismo volumen
  protege menos (solo si se filtra la base sin el volumen). Por eso producción exige la variable.
  Si se pierde la clave, los secretos TOTP no se pueden descifrar: los códigos de recuperación y
  las passkeys siguen funcionando.
- **Al actualizar,** las sesiones abiertas quedan en `aal1`. Un administrador tendrá que dar de
  alta TOTP o una passkey en su siguiente petición. Sin bloqueo posible: el alta se permite con
  la sesión `aal1`.
- **Claves de API y dispositivos IDE** no pasan por MFA: son credenciales de larga duración por
  diseño (ADR-0009). Riesgo aceptado y documentado.
- **El limitador de intentos** sigue en memoria (ADR-0003): se reinicia con el proceso.
- **Numeración:** la migración `0024_iam` coincide con `0024_control_center` (PR #141),
  `0024_api_key_integration` (PR #144) y las ramas IDE. La que se fusione después se renumera
  (nombre del archivo y su línea en `platform_migrations`). Las ADR 0052-0055 ya están tomadas
  por PR abiertas (#141-#144); por eso esta es la 0056.
