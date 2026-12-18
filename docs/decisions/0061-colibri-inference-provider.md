# ADR-0061: Colibrì como proveedor local adicional del AI Gateway

- **Estado:** Propuesta (PR draft). Número provisional: se fija al fusionar (ADR-EAP-003).
- **Fecha:** 2026-12-14
- **Auditoría previa:** [COLIBRI_INTEGRATION_AUDIT.md](../audits/COLIBRI_INTEGRATION_AUDIT.md)

## Contexto
Colibrì (`JustVugg/colibri`, 2.4.0) es un motor de inferencia en C que ejecuta modelos MoE grandes
en hardware doméstico y expone `coli serve`, una API compatible con OpenAI. Se quiere poder usarlo
desde NEXARO sin un segundo gateway ni router, sin tocar el comportamiento por defecto (Ollama) y
sin abrir una vía de salida de datos fuera de la política de nube.

## Opciones
- **A. Proveedor `ColibriProvider` registrado en `build_gateway` con el contrato `ChatProvider`.**
  Reutiliza cortacircuitos, reintentos, timeout, uso, métricas y respaldo.
- **B. Proveedor genérico «compatible con OpenAI».** Valdría para otros servidores, pero cada uno
  admite parámetros y errores distintos: no se puede verificar en general y animaría a apuntar a
  servicios remotos.
- **C. Colibrì tras un proxy tipo LiteLLM.** Otro servicio que operar; descartado en ADR-0004.

## Decisión
**A.** Además:

1. **Doble activación.** `COLIBRI_ENABLED=true` **y** `colibri` en `AI_PROVIDER_ORDER`; sin las dos,
   nada cambia. Igual que la nube exige `AI_ALLOW_CLOUD`.
2. **Solo destinos locales.** `COLIBRI_BASE_URL` se valida al arrancar: loopback, IP privada,
   enlace local, CGNAT (Tailscale), `localhost`, nombre de un nivel (servicio de Compose) o
   `*.internal`/`*.local`/`*.home.arpa`; sin credenciales, ruta, consulta ni fragmento. El cliente
   no sigue redirecciones. Colibrì **no** entra en `CLOUD_PROVIDERS`.
3. **Timeout de la política.** No hay `COLIBRI_TIMEOUT_SECONDS`: el Gateway ya fija el de cada
   petición (`AI_TIMEOUT_SECONDS`); un segundo valor duplicaría la política.
4. **Sin gestión de modelos.** Colibrì no descarga ni borra modelos por HTTP: el proveedor no
   implementa `pull_model`/`delete_model`/`embed` y el Gateway responde que no puede.
5. **Errores.** `model_not_found` → `ModelNotAvailableError`; 429 (cola llena/agotada) y 502-504 →
   `ProviderUnavailableError` (reintento y cortacircuitos); resto → `ProviderHTTPError`; stream sin
   `[DONE]` → respuesta incompleta.
6. **Compose.** `compose.yaml` no cambia (sigue sin pasar `AI_PROVIDER_ORDER`, decisión previa para
   que un `.env` copiado no active la nube). La activación en Docker es un archivo aparte,
   `compose.colibri.yaml`, que fija el orden con `COLIBRI_PROVIDER_ORDER`. No se añade un servicio
   Colibrì: no hay imagen publicada fijable (su Dockerfile clona GitHub en cada build) y necesita
   sus pesos y su hardware.

## Lo que NO se decide aquí (propuesta para revisar)
**Router multi-proveedor.** Hoy `model_override` y el respaldo del router solo consultan el
proveedor principal y los nombres de modelo no llevan proveedor. Colibrì participa en el router
cuando es el principal (`AI_PROVIDER_ORDER=colibri,ollama`); como secundario solo es respaldo de la
cadena configurada. Para que el router compare modelos de Ollama y Colibrì a la vez haría falta,
como mínimo: candidatos de todas las rutas locales en `ModelInventory`, un identificador
`proveedor/modelo` en `model_override`/`model_fallbacks` y `_routes_for` resolviendo el proveedor
por modelo. Cambia contratos (API de modelos, conversaciones guardadas, fixtures Python/Rust): se
deja para una decisión aparte con datos de uso real.

## Consecuencias
- Con la configuración por defecto el código nuevo no se instancia.
- Lo declarado por Colibrì (contexto, capacidades con sus etiquetas) se muestra como tal; no hay
  ficha en `router_rules.json`, así que el router no le supone especialidades.
- `generation_ms` en streaming lo mide NEXARO (del primer fragmento al final): incluye la red local.
- `/api/health` sigue respondiendo `"ollama": "connected"` y el mensaje de proveedor caído nombra a
  Ollama aunque el principal sea Colibrì (contratos públicos sin cambiar; pendiente).

## Reversión
`COLIBRI_ENABLED=false` (o quitar `colibri` de `AI_PROVIDER_ORDER`) y reiniciar; en Docker, volver
a `docker compose -f compose.yaml up -d`. No hay migraciones ni datos que deshacer.
