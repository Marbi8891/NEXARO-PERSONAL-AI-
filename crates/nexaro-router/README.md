# nexaro-router

Implementación Rust paralela del router determinista de `packages/ai_gateway/router.py`.

## Alcance

- Clasificación local de mensajes en `coding`, `writing`, `reasoning` y `general`.
- Selección por preferencias de familia, respetando el orden configurado.
- Overrides por tarea solo cuando el modelo está instalado.
- Comparación de nombres compatible con la regla Ollama `:latest`.
- Fallback explícito al modelo y a la cadena configurados cuando no hay coincidencia.

El crate no accede a proveedores, configuración, red ni almacenamiento. Recibe los nombres de modelos instalados desde quien lo invoque.

## Paridad

`contracts/fixtures/router-cases.json` es consumida por los tests Python y Rust. Cualquier cambio en patrones, prioridades, preferencias o fallback debe actualizar ambos comportamientos y esa fixture.

## Estado de integración

La implementación Python sigue siendo la activa. Este crate es una implementación paralela para comprobar equivalencia; no se conecta al gateway ni enruta tráfico de producción.
