# NEXARO IAM — Modelo de amenazas (STRIDE)

Alcance: autenticación, sesiones, MFA, passkeys, recuperación y administración de cuentas
(ADR-0056). Despliegue de referencia: un backend en Docker publicado solo en `127.0.0.1`,
opcionalmente detrás de Tailscale Serve (HTTPS, solo dispositivos de la tailnet).

## Activos

| Activo | Dónde vive | Protección |
|---|---|---|
| Contraseñas | `users.password_hash` | Argon2id; nunca en claro, ni en logs ni en auditoría |
| Token de sesión | Cookie del navegador; `sessions.token_hash` | 256 bits, solo el SHA-256 en base; HttpOnly, SameSite=Strict |
| Secreto TOTP | `user_totp.secret_enc` | AES-256-GCM, AAD = `user_id`; clave fuera de la base en producción |
| Códigos de recuperación | `recovery_codes.code_hash` | 80 bits, solo SHA-256, un solo uso |
| Clave pública de passkey | `user_passkeys.public_key` | Pública por naturaleza; el secreto nunca sale del autenticador |
| Token de recuperación | Enlace del correo; `password_reset_tokens.token_hash` | 256 bits, SHA-256, ≤15 min, un solo uso |
| Clave TOTP del servidor | `IAM_TOTP_ENCRYPTION_KEY` o `/data/iam-totp.key` | Variable de entorno (producción) o archivo 0600 |

## Amenazas y controles

| # | STRIDE | Amenaza | Control | Prueba |
|---|---|---|---|---|
| T1 | S | Adivinar contraseñas (fuerza bruta, credential stuffing) | Límite por cuenta y por IP, hash señuelo, Argon2id, política de contraseñas, MFA | `test_auth_flow`, `test_iam_passwords` |
| T2 | S | Enumerar cuentas (login, recuperación, tiempo) | Respuesta y estado idénticos; hash señuelo; recuperación con mensaje genérico y envío en segundo plano | `test_iam_recovery` |
| T3 | S | Saltarse el MFA con un cliente modificado | Política en `get_current_user`; `aal` en servidor; el cliente no decide nada | `test_iam_mfa` |
| T4 | S | Reutilizar un código TOTP observado | `last_used_step`: un paso ya usado no vale | `test_iam_mfa` |
| T5 | S | Phishing del segundo factor | Passkeys ligadas al RP ID y al origen (WebAuthn) | `test_iam_passkeys` |
| T6 | S | Robo de la cookie de sesión | HttpOnly, SameSite=Strict, Secure (producción), inactividad, revocación, rotación al subir de nivel | `test_iam_sessions` |
| T7 | T | CSRF sobre operaciones de cuenta | Filtro global de `Origin` + `validate_origin` por ruta; nada IAM bajo `/api/v1` | `test_iam_sessions` |
| T8 | T | Restablecer el MFA solo con el correo | El reset de contraseña no toca el MFA; el MFA se recupera con código, passkey u otro admin | `test_iam_recovery` |
| T9 | R | Un administrador niega haber cambiado una cuenta | Auditoría append-only con actor, objetivo, resultado y motivo obligatorio | `test_iam_admin` |
| T10 | I | Filtración de secretos por logs o auditoría | Redacción de claves sensibles; los eventos nunca llevan códigos, tokens ni secretos | `test_iam_mfa`, `test_iam_recovery` |
| T11 | I | Filtración de la base de datos | Hashes (Argon2id, SHA-256) y TOTP cifrado; la clave no está en la base (producción) | `test_iam_totp`, `test_iam_mfa` |
| T12 | I | Un administrador lee secretos de otro | Ninguna API devuelve hashes, secretos TOTP ni códigos; el panel solo muestra estados | `test_iam_admin` |
| T13 | D | Bloquear a la víctima fallando su login a propósito | Bloqueo temporal (ventana), no permanente; el limitador por IP es independiente | `test_auth_flow` |
| T14 | E | Un administrador desactiva su propio MFA o el de otro sin control | Sin quitar el último factor mientras la política lo exija; reset ajeno con reauth y motivo; nunca el propio | `test_iam_admin` |
| T15 | E | Ver o revocar sesiones ajenas | Toda consulta filtra por `user_id` de la sesión; lo ajeno es 404 | `test_iam_isolation` |
| T16 | E | Usar un token de recuperación dos veces o caducado | `used_at` + `expires_at` en la misma transacción | `test_iam_recovery` |
| T17 | S | Reintroducir un reto WebAuthn ya usado | Reto de un solo uso, caduca en 5 min, ligado al usuario y al propósito | `test_iam_passkeys` |
| T18 | I | Los modelos de IA reciben credenciales | IAM no pasa nada al AI Gateway; SENTINEL bloquea patrones de credenciales en la salida | `NEXARO_SENTINEL.md` |

## Riesgos aceptados

- **R1.** El limitador de intentos vive en memoria del proceso: se reinicia con el contenedor
  (ADR-0003). Aceptable con una instancia.
- **R2.** Sin `IAM_TOTP_ENCRYPTION_KEY` (solo desarrollo), la clave vive en el mismo volumen que
  la base: el cifrado solo protege copias de la base sin ese archivo.
- **R3.** Las claves de API y los dispositivos IDE no pasan por MFA (credenciales de larga
  duración, ADR-0009).
- **R4.** El User-Agent de las sesiones lo controla el cliente: el aviso de «nuevo dispositivo» es
  informativo, no un control.
- **R5.** La lista local de contraseñas comunes es pequeña. La comprobación real contra
  filtraciones (HIBP) es opcional porque necesita Internet.
