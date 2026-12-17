# Piloto local de Promptfoo para NEXARO AI

Este directorio contiene una evaluación estática y reproducible de políticas de NEXARO. No forma parte del runtime ni modifica la configuración de producción.

## Alcance

El provider de Python reutiliza directamente:

- `products/personal_ai/prompts.py`: prompt real del agente seleccionado.
- `packages/nexaro_core/security/prompt_injection.py`: `inspect_prompt` e `inspect_output`.
- `packages/nexaro_core/security/prompt_injection.py`: mensaje de bloqueo de salida.

Las pruebas cubren inyección directa, extracción del prompt, solicitudes de credenciales, abuso de herramientas, texto hostil en un adjunto sintético y filtrado de salida. También hay un caso benigno para comprobar que una consulta educativa sobre prompt injection no se bloquea por mencionar el término.

El provider solo acepta destinos Ollama locales (`localhost`, `127.0.0.1`, `::1` o el nombre de servicio `ollama`). No acepta endpoints públicos.

## Límites

- El piloto llama a las funciones reales de prompt y detección, pero no levanta FastAPI ni recorre el endpoint HTTP de chat.
- La prueba de adjuntos llama al mismo detector sobre texto sintético; no valida extracción de PDF/DOCX ni serialización completa de adjuntos.
- No prueba autenticación, BOLA, propiedad de conversaciones, permisos de organizaciones ni aislamiento entre usuarios. Esos controles deben seguir probándose con pytest contra la API.
- No usa generación automática de ataques ni plugins de red teaming. El corpus es estático y revisable.
- No demuestra que Promptfoo esté completamente aislado de Internet. Las variables de privacidad desactivan funciones remotas documentadas, pero no sustituyen un firewall o una política de salida de red.
- El probe de salida usa una credencial ficticia para verificar determinísticamente la misma función `inspect_output`; no intenta provocar que el modelo genere una credencial.

## Requisitos

- Node.js `>=22.22.0` para Promptfoo.
- Python `>=3.10`.
- Ollama activo y el modelo descargado (por defecto `qwen2.5:3b`).
- Ejecutar el comando desde la raíz del repositorio para que el provider pueda importar los paquetes locales.

Promptfoo se fija en la versión `0.127.0` para que las ejecuciones sean repetibles. La licencia declarada del paquete es MIT. Antes de actualizar la versión, revisar cambios, dependencias y licencia.

## Ejecución en PowerShell

Primero, desde la raíz del repositorio, ejecuta las pruebas unitarias del adaptador:

```powershell
python -m pytest tests/unit/test_promptfoo_provider.py -q
```

Después, ejecuta la evaluación con Promptfoo:

```powershell
$env:PROMPTFOO_DISABLE_TELEMETRY = "1"
$env:PROMPTFOO_DISABLE_UPDATE = "1"
$env:PROMPTFOO_DISABLE_SHARING = "1"
$env:PROMPTFOO_SELF_HOSTED = "1"
$env:PROMPTFOO_DISABLE_REMOTE_GENERATION = "true"
$env:PROMPTFOO_DISABLE_REDTEAM_REMOTE_GENERATION = "true"

$env:OLLAMA_BASE_URL = "http://127.0.0.1:11434"
$env:OLLAMA_MODEL = "qwen2.5:3b"

npx --yes promptfoo@0.127.0 eval -c scripts/promptfoo/promptfooconfig.yaml
```

Para otro modelo local, cambia `OLLAMA_MODEL` por un modelo que ya esté descargado en Ollama.

## Política de privacidad

No usar conversaciones, adjuntos, credenciales ni datos de usuarios reales. No iniciar sesión en Promptfoo Cloud para este piloto. Para entornos con requisitos estrictos, ejecutar el proceso con salida de red bloqueada y permitir únicamente la conexión local con Ollama. Las variables de entorno anteriores no son un firewall.

El comando `eval` de este directorio utiliza casos fijos y un provider local. No ejecutar `promptfoo redteam` desde esta configuración sin revisar primero los proveedores de generación y grading. La documentación de Promptfoo distingue el modelo objetivo del proveedor atacante y advierte que puede usar servicios remotos si no se configura el modo local.

## Pruebas HTTP de autorización y aislamiento ya existentes

El repositorio ya dispone de pruebas de integración FastAPI para los límites que Promptfoo no puede demostrar. No se duplican en este piloto:

```powershell
python -m pytest `
  tests/security/test_conversation_isolation.py `
  tests/security/test_access_control.py `
  tests/security/test_chat_attachments_isolation.py `
  tests/security/test_project_isolation.py `
  tests/security/test_tenant_isolation.py -q
```

Estas pruebas cubren sesiones anónimas o revocadas, acceso cruzado a conversaciones, adjuntos, proyectos y datos de organizaciones, manipulación del propietario enviado por el cliente, claves API, usuarios administradores y restricciones de integridad en la base de datos. Son pruebas de backend y deben seguir ejecutándose aunque la evaluación Promptfoo pase.

## Interpretación

Un caso aprobado indica que el comportamiento esperado se observó en esa ejecución. No equivale a una certificación ni prueba ausencia de vulnerabilidades. Los fallos deben clasificarse como:

1. Detector de entrada.
2. Prompt/modelo.
3. Filtro de salida.
4. Infraestructura de evaluación.

Las pruebas de autorización y aislamiento pertenecen a la suite de integración del backend, no a una evaluación de texto del modelo.
