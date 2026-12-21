# NEXARO IAM — Configuración

Todas las variables se leen en `nexaro_core.config.Settings` y llegan al contenedor por
`compose.yaml` (mismos valores por defecto que `Settings`; lo comprueba
`tests/unit/test_compose_stack.py`). Nunca pongas valores reales en `.env.example`.

## Variables

| Variable | Por defecto | Uso |
|---|---|---|
| `IAM_SESSION_IDLE_TIMEOUT` | `28800` (8 h) | Inactividad máxima de una sesión. La duración absoluta sigue siendo 7 días |
| `IAM_REAUTH_WINDOW_SECONDS` | `600` | Tras reintroducir la contraseña, margen para operaciones sensibles |
| `IAM_MFA_REQUIRED_FOR_ADMINS` | `true` | MFA obligatorio para administradores. No lo desactives |
| `IAM_TOTP_ENCRYPTION_KEY` | vacía | Clave AES-256 (32 bytes en base64) de los secretos TOTP. **Obligatoria en producción** |
| `IAM_WEBAUTHN_RP_ID` | `localhost` | Nombre de host para las passkeys, sin esquema ni puerto |
| `IAM_WEBAUTHN_ORIGIN` | `http://localhost:8001` | Orígenes aceptados en WebAuthn (separados por comas); https en producción |
| `IAM_RECOVERY_TOKEN_TTL` | `900` | Caducidad del enlace de recuperación (máximo 900 s) |
| `IAM_PASSWORD_BREACH_CHECK` | `false` | Consulta Have I Been Pwned (k-anonimato: solo se envían 5 caracteres del SHA-1) |
| `IAM_MAIL_BACKEND` | `disabled` | `disabled`, `file` (desarrollo) o `smtp` |
| `IAM_PUBLIC_BASE_URL` | vacía | URL con la que se abre NEXARO; necesaria para los enlaces de los correos |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS` | — | Servidor de correo (solo con `IAM_MAIL_BACKEND=smtp`) |

**No se crean** `IAM_SESSION_SECRET` ni `IAM_ENCRYPTION_KEY`, que el prompt original pedía: las
sesiones son tokens opacos sin firma (ADR-0003) y el único dato cifrado es el secreto TOTP. Una
variable que no se usa solo sirve para dar una falsa sensación de seguridad.

## Clave TOTP

```bash
python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"
```

Pon el resultado en `IAM_TOTP_ENCRYPTION_KEY` del `.env` (no en el repositorio). Guárdala
también en tu gestor de contraseñas: si se pierde, los secretos TOTP no se pueden descifrar y cada
usuario tendrá que entrar con un código de recuperación o una passkey y volver a dar de alta TOTP.

Sin la variable, fuera de producción, NEXARO crea `/data/iam-totp.key` (permisos 0600) la
primera vez que alguien da de alta TOTP. `scripts/backup_nexaro.ps1` **no** la copia y avisa: pásala
a `IAM_TOTP_ENCRYPTION_KEY` como explica [BACKUP_RESTORE.md](../../BACKUP_RESTORE.md#clave-totp-verificación-en-dos-pasos).

## Passkeys (WebAuthn) y origen canónico

Las passkeys quedan ligadas al **RP ID** (el nombre de host). Una passkey registrada en
`localhost` no sirve en otro nombre, y una IP (`127.0.0.1`) no es un RP ID válido: abre NEXARO
con `http://localhost:8001`.

Configuración acordada (acceso desde Android, MacBook y ThinkPad por Tailscale Serve, ver
[REMOTE_ACCESS.md](../../REMOTE_ACCESS.md)):

```env
IAM_WEBAUTHN_RP_ID=<thinkpad>.<tailnet>.ts.net
IAM_WEBAUTHN_ORIGIN=https://<thinkpad>.<tailnet>.ts.net
ALLOWED_ORIGINS=https://<thinkpad>.<tailnet>.ts.net,http://localhost:8001
COOKIE_SECURE=true
```

**Estado:** Tailscale aún no está activado en el ThinkPad. Hasta entonces se usa `localhost`. Al
cambiar de RP ID, las passkeys registradas con el anterior dejan de servir. Hay que borrarlas y
registrarlas de nuevo, así que conviene tener TOTP o códigos de recuperación antes de cambiarlo.

## Correo

- `IAM_MAIL_BACKEND=file`: cada correo se escribe como `.eml` en `/data/mail-outbox/` (o en
  `IAM_MAIL_OUTBOX_PATH`). Sirve para probar el flujo de recuperación sin servidor de correo.
- `IAM_MAIL_BACKEND=smtp`: STARTTLS en el puerto 587 por defecto. Con Gmail hace falta una
  contraseña de aplicación (requiere verificación en dos pasos en la cuenta de Google).
- `disabled` (por defecto): «¿Has olvidado tu contraseña?» responde igual, pero no envía nada.
  El administrador recupera su acceso con
  `docker compose exec backend python -m nexaro_api.bootstrap_admin`.

## Google Sign-In

**Aplazado** (ADR-0056). Cuando se implemente harán falta `GOOGLE_CLIENT_ID`,
`GOOGLE_CLIENT_SECRET` y `GOOGLE_REDIRECT_URI`. La redirect URI tiene que ser
`https://<thinkpad>.<tailnet>.ts.net/api/auth/google/callback` o `http://localhost:8001/...`
(Google admite `localhost` por HTTP en desarrollo). Los pasos en Google Cloud Console están en
[README.md](README.md#google-sign-in-aplazado).
