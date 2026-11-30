# Hardening de seguridad — 30-11-2026

Rama `security/hardening` sobre `main` `8c467db`. Decisiones en ADR-0040. Este informe no declara
NEXARO «seguro» ni «listo para producción»: dice qué se ha comprobado, cómo y qué no.

## 1. Resumen

- **Sin hallazgos Critical ni High verificados.** Se buscaron activamente en autenticación,
  autorización, SQL, XSS, subida de archivos, SSRF, IA y configuración; los controles existían y
  tenían tests.
- **1 Medium corregido:** en Docker, el `.env` no podía activar el modo producción ni ajustar los
  límites de abuso (F-01).
- **2 Low corregidos:** CSRF dependiente de que cada ruta recuerde comprobar el `Origin` (F-02) y
  acciones de la CI fijadas por etiqueta, sin actualizaciones automáticas (F-03).
- **6 Low/Informational aceptados o pendientes**, con motivo (sección 4).
- Tests: 1112 pasan (10 nuevos: 8 de seguridad y 2 de configuración de Docker), E2E 55/55, Ruff, Mypy, Bandit y pip-audit limpios.
  **No se pudieron ejecutar aquí** gitleaks, Trivy ni hadolint (sección 7).

## 2. Arquitectura y superficie de ataque

Monolito modular FastAPI (`apps/api` → `products/*` → `packages/*`), SQLite en un volumen,
frontend estático con módulos ES sin build, Ollama en la red de Docker sin puertos publicados.
Publicado solo en `127.0.0.1`.

| Superficie | Entrada | Autenticación |
|---|---|---|
| 140 combinaciones método-ruta en `/api/*` con sesión | JSON, multipart (`/api/files`), SSE | Cookie `HttpOnly`/`SameSite=Strict` + `Origin` |
| `/api/v1/chat` | JSON | Clave de API Bearer (solo hash en BD), scopes, límite por clave |
| Públicas | `/api/auth/login`, `/register` (cerrado por defecto), `/logout`, `/api/health*` | — |
| `/docs`, `/openapi.json` | — | Solo en `development` sin `API_DOCS=false`; compose las cierra; en producción nunca |
| Salidas | Ollama (red Docker), webs de ofertas (Empleo, ADR-0038), nube opcional (desactivada) | — |
| Archivos del host | Vault de Obsidian (solo lectura) | Admin o lista de correos |

Inventario de rutas obtenido recorriendo la aplicación real (`_flatten_routes`), no la
documentación: 141 combinaciones método-ruta en `/api` (144 con `/docs` en desarrollo); sin sesión, solo responden con datos `health/live`,
`/docs` en desarrollo y `logout` (sin efecto).

## 3. Modelo de amenazas

Fuente: `docs/security/THREAT_MODEL.md` (actualizado). Cambios de esta revisión:

- **Fronteras de confianza nuevas:** webs leídas por enlace (contenido no fiable que llega al
  modelo como datos) y la CI (acciones de terceros con acceso al código).
- **Actores revisados:** usuario no autenticado; usuario autenticado malicioso contra otros
  usuarios u organizaciones; miembro con permisos limitados; web maliciosa (CSRF, DNS rebinding,
  oferta con instrucciones para la IA); URL maliciosa (SSRF); dependencia o acción comprometida.
- **STRIDE resumido:** suplantación (scrypt, sesiones con hash, bloqueo por cuenta e IP);
  manipulación (SQL parametrizado, CSRF en dos capas); repudio (auditoría append-only);
  divulgación (aislamiento por usuario/organización, sin secretos en logs, nube opt-in);
  denegación (límites de cuerpo, ritmo, concurrencia, tokens, lectura de webs); elevación (RBAC
  en backend, admin nunca por registro, último admin protegido).

## 4. Hallazgos

| ID | Severidad | Título | CWE | Componente | Estado |
|---|---|---|---|---|---|
| F-01 | **Medium** | El `.env` no llega al contenedor para modo y límites de seguridad | CWE-1188 | `compose.yaml` | **Corregido** |
| F-02 | Low | CSRF depende de que cada ruta llame a `validate_origin` | CWE-352 | `apps/api` | **Corregido** |
| F-03 | Low | Acciones de GitHub fijadas por etiqueta; sin actualizaciones automáticas | CWE-1357 | `.github/` | **Corregido** |
| F-04 | Low | Imagen de Ollama `latest` en el perfil incluido | CWE-1104 | `compose.yaml` | Pendiente (decisión) |
| F-05 | Info | `assert` como comprobación de invariantes (Bandit B101 ×6) | CWE-703 | gateway, agentes, prompts | Aceptado |
| F-06 | Info | Exportación CSV de Data Lab sin neutralizar fórmulas | CWE-1236 | `frontend/js/dataset.js` | Aceptado |
| F-07 | Info | Sin `TrustedHostMiddleware` (DNS rebinding contra la instancia local) | CWE-350 | `apps/api` | Aceptado |
| F-08 | Info | Registro público revela si un correo existe (409) | CWE-204 | `/api/auth/register` | Aceptado |
| F-09 | Info | Sin política de datos por experiencia para la nube (solo opt-in global; Empleo pide confirmación) | CWE-359 | AI Gateway | Pendiente (P6 del roadmap) |

### F-01 — Configuración de seguridad ignorada en Docker (Medium)

- **Evidencia:** comparando los alias de `Settings` con `environment:` de `compose.yaml`, 40
  variables no llegaban al contenedor, entre ellas `NEXARO_ENV`, `CHAT_REQUESTS_PER_MINUTE`,
  `CHAT_MAX_CONCURRENT*`, `MAX_BODY_BYTES`, `FILE_MAX_BYTES`, `FILE_QUOTA_BYTES`,
  `AI_MAX_INPUT_CHARS`, `AI_MAX_OUTPUT_TOKENS`, `LOG_LEVEL` y `OBSIDIAN_REQUESTS_PER_MINUTE`.
- **Escenario:** quien expone NEXARO (p. ej. con Tailscale) pone `NEXARO_ENV=production` en el
  `.env` y cree activa la validación de producción (cookie `Secure`, orígenes https); el
  contenedor sigue en `development`. Igual con un límite de ritmo endurecido.
- **Impacto:** controles de seguridad configurados pero sin efecto, sin aviso.
- **Causa:** Compose solo pasa al contenedor las variables listadas en `environment`.
- **Corrección:** se pasan explícitamente con el mismo valor por defecto que `Settings`. La nube
  se excluye a propósito.
- **Tests:** `test_security_settings_from_env_reach_the_backend_with_the_same_defaults`,
  `test_cloud_settings_never_reach_the_local_container`.

### F-02 — CSRF en una sola capa (Low)

- **Evidencia:** 0 rutas sin comprobación (análisis estático de las 83 rutas que cambian estado, sin contar `/api/v1`),
  pero la comprobación era manual en cada ruta. El único caso sin `validate_origin` es
  `POST …/prompts/{id}/render`, que no cambia estado.
- **Escenario:** una ruta nueva que olvide `validate_origin` sería atacable por CSRF desde una
  web del mismo sitio (`SameSite=Strict` no protege entre subdominios del mismo sitio).
- **Corrección:** filtro global en `main.py` (403 sin `Origin` permitido en `/api/` salvo
  `/api/v1`), dentro del middleware de cabeceras para que el 403 lleve CSP y `nosniff`.
- **Tests:** `tests/security/test_csrf_coverage.py` recorre **todas** las rutas: cada una
  comprueba el `Origin` por sí misma y el filtro global responde 403 con sesión válida sin
  `Origin`, con un origen ajeno y con `Origin: null`; `/api/v1` sigue funcionando sin `Origin`.

### F-03 — Cadena de suministro de la CI (Low)

- **Evidencia:** `actions/checkout@v4`, `setup-python@v5`, `setup-node@v4`,
  `upload-artifact@v4`, `setup-terraform@v3`: etiquetas movibles. Sin Dependabot.
- **Escenario:** si se compromete el repositorio de una acción y se mueve la etiqueta, la CI
  ejecuta ese código con acceso al repositorio.
- **Mitigación existente:** token de solo lectura, `pull_request` (no `pull_request_target`).
- **Corrección:** SHAs de las mismas versiones mayores (sin cambio de comportamiento) y
  `.github/dependabot.yml` (acciones, pip, imagen base, herramientas de test).
- **Tests:** `tests/security/test_supply_chain.py`.

### Aceptados o pendientes

- **F-04:** fijar la imagen de Ollama puede bajar la versión que ya tienes y romper modelos
  descargados; no se cambia sin probarlo en tu equipo. Recomendado: fijar el digest de la versión
  que usas.
- **F-05:** son comprobaciones de tipo sobre invariantes ya garantizadas por `Settings` o por la
  misma transacción, no controles de seguridad.
- **F-06:** Data Lab exporta los datos del propio usuario; neutralizarlos cambiaría los valores al
  reimportarlos. La exportación de gastos (datos compartidos de la organización) sí neutraliza
  fórmulas.
- **F-07:** con DNS rebinding, el navegador no envía la cookie de `127.0.0.1` al dominio del
  atacante, y el login exige `Origin` permitido: solo quedan `health` y `logout` sin efecto.
  Añadir hosts de confianza rompería el healthcheck interno y Tailscale sin más diseño.
- **F-08:** el registro público está cerrado por defecto; las altas las hace un administrador.
- **F-09:** la nube está desactivada por defecto y compose no puede activarla (F-01).

## 5. Controles verificados (ya existentes)

Comprobados en el código y con tests, no solo en la documentación:

- **Contraseñas:** scrypt (N=2¹⁴, r=8, p=1, sal de 16 bytes), mínimo 12 caracteres, comparación
  en tiempo constante y hash ficticio para correos inexistentes.
- **Sesiones:** token de 256 bits, solo su SHA-256 en BD, caducidad, revocación al cerrar sesión,
  al cambiar la contraseña (las demás) y al desactivar o rechazar la cuenta. Sin fijación de
  sesión: el token lo genera siempre el servidor al entrar.
- **Fuerza bruta:** bloqueo por cuenta y por IP (la IP no sale de `X-Forwarded-For`), auditado una
  vez al cruzar el umbral.
- **Autorización:** todo en backend; aislamiento por usuario y organización con tests por
  módulo (`test_12e` obliga a que cada ruta nueva de esos tipos tenga test de aislamiento).
- **SQL:** parámetros siempre; las f-strings solo con huecos fijos y su test.
- **Frontend:** cero `innerHTML`/`eval`/`document.write`; Markdown propio sin enlaces; CSP
  `script-src 'self'` sin `unsafe-inline`; `X-Frame-Options: DENY`; COOP/CORP.
- **Archivos:** tipo por lista cerrada, contenido comprobado (PDF por cabecera, resto UTF-8 sin
  binarios), nombre saneado, descarga como adjunto, cuota; PDF con límite de páginas y texto.
- **SSRF (Empleo):** ver `THREAT_MODEL.md`; incluye conexión a la IP comprobada (contra DNS
  rebinding), plazo total y límite de descompresión.
- **IA:** prompt de sistema solo del backend; contenido externo delimitado como datos; la salida
  del modelo se valida por formato y nunca se ejecuta; no hay herramientas invocadas por el modelo;
  las evidencias que propone se comprueban contra el perfil real.
- **Logs:** JSON, redacción de claves sensibles, sin contenido de mensajes; el log del gateway no
  incluye el prompt.
- **Contenedor:** usuario 10001, raíz de solo lectura, `cap_drop: ALL`, `no-new-privileges`,
  límites de PID, memoria y CPU, sin socket de Docker, puerto solo en loopback.
- **ReDoS:** guardia de temas y analizadores de Empleo probados con entradas de 32.000
  caracteres: < 15 ms.

## 6. Tests

| Conjunto | Antes | Después |
|---|---|---|
| pytest (todo) | 1102 pasan, 21 omitidos | **1112 pasan**, 21 omitidos |
| Tests de seguridad (`tests/security`) | 171 | 179 |
| E2E con el frontend real (jsdom) | 55/55 | 55/55 |

Omitidos: 20 necesitan Docker (sandbox de evaluación) y 1 `pgserver` (paridad de PostgreSQL);
los ejecuta la CI.

## 7. Escáneres

| Herramienta | Resultado |
|---|---|
| Ruff / formato | Sin incidencias |
| Mypy | Sin incidencias (con `--python-version 3.12`: el numpy de este entorno no admite el modo 3.10 del proyecto) |
| Bandit (todas las severidades) | 6 × B101 (F-05) y 1 × B105 falso positivo (nombre de campo `password`). Medium+: 0 |
| pip-audit | Sin vulnerabilidades conocidas |
| Búsqueda de secretos con patrones (repositorio y último mes de historial) | Sin secretos; solo ejemplos ya listados en `.gitleaksignore` |
| gitleaks, Trivy, hadolint | **No ejecutados aquí:** este entorno no permite descargar sus binarios. gitleaks (historial completo) y Trivy (imagen, HIGH/CRITICAL con parche) se ejecutan en la CI de cada PR |
| Terraform | `fmt` y `validate` en la CI |

## 8. Riesgo residual

- F-04, F-06 a F-09 (sección 4).
- SQLite y las copias **no están cifrados**; dependen del cifrado del disco del equipo.
- Limitadores de intentos en memoria: se reinician al reiniciar el backend.
- La guardia de temas es por expresiones regulares (best-effort); el prompt no contiene secretos.
- Un modelo comprometido o una inyección de prompt pueden sesgar lo que la IA **propone**; no
  pueden ejecutar acciones, y Empleo exige revisión humana antes de guardar.
- No se ha hecho prueba de penetración dinámica contra un despliegue real ni revisión del host
  Windows (Docker Desktop, cortafuegos, BitLocker).

## 9. Archivos

- **Modificados:** `apps/api/nexaro_api/main.py`, `compose.yaml`, `.github/workflows/ci.yml`,
  `docs/security/THREAT_MODEL.md`, `docs/security/SECURITY_BASELINE.md`,
  `docs/decisions/README.md`, `tests/unit/test_compose_stack.py`, `CHANGELOG.md`.
- **Nuevos:** `.github/dependabot.yml`, `docs/decisions/0040-security-hardening-2026-11.md`,
  `docs/security/HARDENING_2026-11-30.md`, `tests/security/test_csrf_coverage.py`,
  `tests/security/test_supply_chain.py`.

## 10. Recomendaciones (por prioridad)

1. Antes de actualizar, revisar `NEXARO_ENV` en el `.env` (con `production` y orígenes `http://`
   el contenedor no arranca, a propósito).
2. Fijar el digest de la imagen de Ollama que uses (F-04).
3. Cifrar las copias de seguridad (p. ej. `age`) o confirmar BitLocker en el disco.
4. Política de datos por experiencia para proveedores en la nube antes de activarlos (F-09).
5. Pasar el escaneo Terraform de Trivy de informativo a bloqueante tras revisar sus hallazgos.
