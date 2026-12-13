# NEXARO IAM

Identidad, autenticación, MFA y sesiones de NEXARO ([ADR-0056](../decisions/0056-nexaro-iam.md)).

- **Dominio:** `nexaro_core.identity`.
- **HTTP:** `apps/api/nexaro_api/routers/{auth,mfa,passkeys,admin}.py`.
- **Interfaz:** `frontend/js/views/{login,mfa,recovery,account-security,admin}.js` y `frontend/js/webauthn.js`.

IAM no es un servicio aparte: hay una sola tabla `users` y una sola tabla `sessions`, y todas las rutas pasan por `deps.get_current_user`.

- [Configuración](CONFIGURATION.md) (variables, clave TOTP, passkeys, correo)
- [Modelo de amenazas](THREAT_MODEL.md)
- [Referencia de la API](../../API.md)

## Estado

| Área | Estado |
|---|---|
| Argon2id con rehash de scrypt, política de contraseñas | IMPLEMENTADO Y PROBADO |
| Sesiones: `aal`, inactividad, rotación, dispositivo, revocación, reautenticación | IMPLEMENTADO Y PROBADO |
| TOTP, códigos de recuperación, MFA obligatorio para administradores y opcional para todos | IMPLEMENTADO Y PROBADO |
| Passkeys: segundo factor y acceso sin contraseña | IMPLEMENTADO Y PROBADO con autenticador por software; falta un autenticador físico en un navegador real |
| Pantallas de login MFA y Ajustes → Seguridad | IMPLEMENTADO Y PROBADO (E2E con jsdom) |
| Administración IAM (panel, restablecer MFA, cerrar sesiones, política) | IMPLEMENTADO Y PROBADO |
| Recuperación de contraseña por correo | IMPLEMENTADO PENDIENTE DE CONFIGURACIÓN (SMTP) |
| Recuperación desde la consola del servidor | IMPLEMENTADO Y PROBADO |
| Comprobación de contraseñas filtradas (HIBP) | IMPLEMENTADO PENDIENTE DE CONFIGURACIÓN (desactivada por defecto) |
| Alertas IAM en el Control Center | IMPLEMENTADO Y PROBADO |
| Google Sign-In | PENDIENTE (aplazado por decisión) |
| Verificación de correo en el registro | PENDIENTE (el registro público está cerrado y lo aprueba un administrador) |
| Bloqueo progresivo | PARCIALMENTE IMPLEMENTADO (bloqueo temporal por ventana, sin escalado) |
| Roles SUPPORT / SUPER_ADMIN | PENDIENTE (YAGNI: un solo operador; `admin` hace de SUPER_ADMIN) |

## Componentes

```mermaid
flowchart LR
  subgraph Navegador
    UI[login · mfa · recovery<br/>account-security · admin]
    WA[webauthn.js]
  end
  subgraph Backend FastAPI
    MW[Filtro Origin / CSRF]
    DEP[deps.get_current_user<br/>política MFA]
    R[routers: auth · mfa · passkeys · admin]
  end
  subgraph nexaro_core
    ID[identity: service · sessions · mfa · totp<br/>passkeys · recovery · admin_iam]
    SEC[security: Argon2id · política · RateLimiter]
    AUD[audit: eventos append-only]
    MAIL[mail: disabled · file · smtp]
  end
  DB[(SQLite)]
  KEY[[IAM_TOTP_ENCRYPTION_KEY<br/>o /data/iam-totp.key]]
  WA --> UI --> MW --> R --> DEP --> ID
  ID --> SEC
  ID --> DB
  R --> AUD --> DB
  R --> KEY
  R --> MAIL
```

## Inicio de sesión

```mermaid
sequenceDiagram
  participant N as Navegador
  participant A as /api/auth
  participant D as get_current_user
  N->>A: POST /login (correo, contraseña)
  A->>A: límite IP+cuenta · Argon2id (hash señuelo si no existe) · rehash si scrypt
  A-->>N: cookie aal1 + mfa: ok | mfa_required | enrollment_required
  alt mfa = ok
    N->>D: cualquier ruta → 200
  else mfa_required
    N->>D: cualquier ruta → 403 mfa_required
    N->>A: /mfa/verify · /mfa/recovery · /passkeys/authenticate
    A-->>N: aal2 + token rotado
  else enrollment_required
    N->>A: /mfa/totp/setup → QR · /mfa/totp/confirm (o registrar passkey)
    A-->>N: 10 códigos de recuperación + aal2 + token rotado
  end
```

Acceso sin contraseña: `POST /passkeys/authenticate/options` sin sesión y después `/passkeys/authenticate` con una credencial descubrible. Crea directamente una sesión `aal2`.

## Política MFA

Se decide en el servidor (`identity.mfa.session_mfa_state`) en cada petición:

| Condición | Sesión aal1 |
|---|---|
| Administrador y `IAM_MFA_REQUIRED_FOR_ADMINS=true` | Bloqueada hasta tener y usar un factor |
| `mfa_required_all = 1` (Control Center → Seguridad de cuentas) | Igual, para todos |
| El usuario ha activado TOTP o una passkey | Debe usarlo en cada inicio de sesión |
| Ninguna de las anteriores | Acceso normal |

## Recuperación de contraseña

```mermaid
sequenceDiagram
  participant U as Usuario
  participant A as /api/auth/password
  participant M as Correo
  U->>A: POST /forgot {email}
  A-->>U: 202 mensaje genérico (exista o no la cuenta)
  A--)M: en segundo plano: enlace /#/reset/<token> (256 bits, ≤15 min)
  U->>A: POST /reset {token, nueva}
  A->>A: hash del token sin usar ni caducar → política → Argon2id
  A->>A: token usado · TODAS las sesiones revocadas · el MFA se mantiene
  A-->>U: 200 · aviso por correo
```

## Recuperación del segundo factor

Por orden de preferencia:

1. **Código de recuperación** en el segundo paso del login (cada uno vale una vez).
2. **Otra passkey** registrada en otro dispositivo.
3. **Otro administrador** desde Control Center → Usuarios → «Restablecer MFA»: reautenticación, motivo (≥10 caracteres) en la auditoría, nunca sobre la propia cuenta, cierra sus sesiones y se le avisa por correo.
4. **Consola del servidor** (último recurso, p. ej. el único administrador lo ha perdido todo; tener el equipo cuenta como verificación reforzada):

   ```bash
   docker compose exec backend python -m nexaro_api.iam_recovery \
     --confirm-database /data/nexaro.db --email tu@correo --reset-mfa [--reset-password]
   ```

   Pide un motivo, copia la base, cierra las sesiones y registra `admin.cli_recovery`.

**El enlace de cambio de contraseña nunca quita el MFA.**

## Modelo de datos (migración `0025_iam`, aditiva)

| Tabla | Contenido | Secretos |
|---|---|---|
| `users` (+`last_login_at`, `password_changed_at`) | Cuenta | `password_hash` Argon2id |
| `sessions` (+`aal`, `auth_method`, `last_seen_at`, `reauth_at`, `user_agent`, `ip`) | Sesión por dispositivo | `token_hash` SHA-256 |
| `user_totp` | Secreto, confirmación, último paso usado | `secret_enc` AES-256-GCM (AAD = `user_id`) |
| `recovery_codes` | 10 por usuario, `used_at` | `code_hash` SHA-256 (80 bits) |
| `user_passkeys` | Credencial, contador, transportes, AAGUID, nombre | Solo la clave pública |
| `webauthn_challenges` | Retos de un solo uso (5 min) | — |
| `password_reset_tokens` | Un solo uso, ≤15 min | `token_hash` SHA-256 |
| `app_settings['mfa_required_all']` | Política de plataforma | — |

Todas con `ON DELETE CASCADE` hacia `users` e índice por `user_id`. Par PostgreSQL en `migrations/postgresql/0025_iam.sql`.

## Eventos (auditoría)

`auth.login`, `auth.lockout`, `auth.new_device`, `auth.logout`, `auth.reauth`, `auth.password_change`, `auth.password_reset_request`, `auth.password_reset`, `auth.session_revoke`, `auth.session_revoke_all`, `mfa.verify`, `mfa.lockout`, `mfa.totp_enabled`, `mfa.totp_disabled`, `mfa.recovery_code_used`, `mfa.recovery_codes_regenerated`, `passkey.registered`, `passkey.removed`, `admin.mfa_reset`, `admin.mfa_policy`, `admin.sessions_revoke`, `admin.cli_recovery`.

### Alertas en el Control Center

El monitor del Control Center (ADR-0052) evalúa en cada ciclo cuatro reglas sobre la auditoría. Las alertas se deduplican por regla y se resuelven solas cuando la condición desaparece:

| Regla | Severidad | Condición |
|---|---|---|
| `iam_failed_logins` | warning ≥10 · critical ≥50 (umbrales editables) | Accesos y segundos factores fallidos en 15 min |
| `iam_lockouts` | warning ≥1 · critical ≥5 (umbrales editables) | Bloqueos temporales en 15 min |
| `iam_admin_without_mfa` | warning (con MFA obligatorio) · critical (sin él) | Administradores activos sin ningún segundo factor |
| `iam_account_recovery` | warning | MFA restablecido por un admin, recuperación por consola o código de recuperación usado en 24 h |

Los mensajes no incluyen correos ni IPs: el detalle está en la auditoría.

Cada evento guarda actor, objetivo, resultado, IP y, en las acciones de administración, el motivo. **Nunca** contraseñas, códigos, tokens ni secretos (lo comprueba `test_iam_mfa.py`).

SENTINEL sigue siendo la defensa contra prompt injection. Ningún dato de IAM llega a los modelos de IA.

## RBAC

- **Plataforma:** `admin` (hace de SUPER_ADMIN) y `user`. `/api/admin/*` exige `admin` **y** la sesión completa con MFA.
- **Organización** (sin cambios): `owner` / `admin` / `member` / `viewer` + permisos con `require_permission`.
- El rol se lee siempre de la base; el cliente no envía roles ni niveles.

## Guía de administración

- **Control Center → Seguridad de cuentas:** cuentas, administradores protegidos, factores, eventos de 14 días, política efectiva y «Exigirlo a todos» (pide la contraseña).
- **Control Center → Usuarios:** columna «Segundo factor», último acceso, sesiones y las acciones «Cerrar sesiones» y «Restablecer MFA».
- **Auditoría:** filtra por `auth.`, `mfa.`, `passkey.` o `admin.`.
- Ningún panel muestra contraseñas, secretos TOTP, códigos de recuperación ni tokens.

## Despliegue (Docker)

1. Genera la clave TOTP y ponla en `.env` como `IAM_TOTP_ENCRYPTION_KEY` ([CONFIGURATION.md](CONFIGURATION.md)). Guárdala también en tu gestor de contraseñas.
2. Abre NEXARO con `http://localhost:8001` (no `127.0.0.1`) si vas a usar passkeys. Con Tailscale, configura `IAM_WEBAUTHN_RP_ID` e `IAM_WEBAUTHN_ORIGIN`.
3. Reconstruye la imagen: `make up` (dependencias nuevas en `requirements/base.txt`).
4. En el primer acceso, NEXARO pedirá al administrador activar TOTP o una passkey. Guarda los 10 códigos.
5. Opcional: SMTP para la recuperación por correo y los avisos.

## Google Sign-In (aplazado)

Diseño previsto, sin implementar:

- Authorization Code + PKCE; validación de `state`, `nonce`, firma por JWKS, `iss`, `aud`, `exp` y `email_verified`.
- Tabla `external_identities(provider, sub, user_id)`: vinculación por `sub`, **nunca** por coincidencia de correo; vincular y desvincular desde Ajustes → Seguridad con reautenticación.
- No se crean contraseñas locales para cuentas de Google.

Pasos en Google Cloud Console cuando se implemente:

1. Proyecto y pantalla de consentimiento con los alcances `openid email profile`.
2. Credenciales OAuth «Aplicación web» con la URI `https://<host>/api/auth/google/callback`.
3. Client ID y secret en `GOOGLE_CLIENT_ID` y `GOOGLE_CLIENT_SECRET` del `.env`, nunca en el repositorio.
