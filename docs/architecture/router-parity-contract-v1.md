# NEXARO Router: contrato de paridad Python/Rust v1

## Estado

Propuesta de contrato para portar el router avanzado de Python a Rust. No habilita el adaptador nativo en el gateway. La implementación debe mantener una frontera explícita entre ambos lenguajes y asignar cada componente al lenguaje que mejor resuelva sus requisitos.

## Criterio para elegir el lenguaje

NEXARO AI no será una aplicación Python con Rust limitado al router, ni una reescritura general en Rust. Python y Rust podrán implementar componentes de primer nivel. La elección se hará por requisitos y mediciones:

**Preferir Rust cuando el componente:**
- Sea intensivo en CPU y tenga un coste medible en latencia o throughput.
- Necesite concurrencia paralela con límites claros de recursos.
- Procese grandes volúmenes de datos con asignaciones y copias que convenga controlar.
- Implemente parsers, normalizadores, validadores, transformaciones o algoritmos deterministas que se beneficien de tipos estrictos y seguridad de memoria.
- Sea una ruta crítica estable, con interfaces y contratos de datos bien definidos.

**Preferir Python cuando el componente:**
- Coordine agentes, flujos de trabajo, herramientas y lógica de negocio que cambie con frecuencia.
- Integre SDK de proveedores, APIs, bases de datos o bibliotecas del ecosistema de IA.
- Sea principalmente I/O-bound y la concurrencia asíncrona de Python resulte suficiente.
- Dependa de experimentación rápida, bibliotecas de ML/IA o código de integración.
- No tenga evidencia de que Rust vaya a mejorar una métrica relevante.

**Reglas para la frontera:**
- No portar código a Rust por preferencia estética ni por anticipar mejoras sin medir.
- Mantener interfaces gruesas y tipadas; evitar llamadas Python/Rust por elemento o token.
- Medir latencia p50/p95, throughput, memoria, coste de serialización y complejidad operativa.
- Comparar implementaciones equivalentes con las mismas entradas y cargas.
- Elegir Rust cuando la mejora sea reproducible y compense el coste de mantenimiento e integración.
- Si no hay una ventaja demostrada, conservar la implementación Python.
- La decisión se documentará por componente y podrá revisarse cuando cambien las cargas o dependencias.

## Límites de responsabilidad del router

Python conserva:
- Descubrimiento e inventario de modelos instalados.
- Consulta y caché de metadatos del proveedor.
- Configuración de preferencias y overrides.
- Ejecución del proveedor, streaming y fallback operativo.
- Temperatura manual, telemetría y persistencia de conversaciones.

Rust puede ejecutar:
- Clasificación local de tareas y estimación determinista de complejidad.
- Evaluación y ordenación de candidatos a partir de una instantánea preparada.
- Otras operaciones deterministas del router si los benchmarks justifican el coste de la extensión nativa.

Rust recibe una instantánea ya preparada por Python y ejecuta únicamente decisiones deterministas. No recibe prompts para inferencia, no accede a red, proveedores, base de datos ni configuración, y no persiste datos.

## Entrada lógica

La función nativa debe aceptar un objeto equivalente a:

```json
{
  "message": "texto usado localmente para clasificar y estimar complejidad",
  "task_override": null,
  "installed": [
    {"name": "qwen2.5-coder:3b"}
  ],
  "model_metadata": [
    {
      "name": "qwen2.5-coder:3b",
      "capabilities": ["completion"],
      "context_length": 8192,
      "loaded": true
    }
  ],
  "overrides": {"coding": "qwen2.5-coder:3b"}
}
```

Reglas:
- `task_override` acepta `coding`, `writing`, `reasoning`, `general` o null.
- `installed` es la lista de nombres que Python confirma como instalados.
- `model_metadata` puede omitir campos. La ausencia de capacidades o contexto significa desconocido, no incapacidad.
- Los metadatos se asocian por nombre exacto de modelo normalizado: un nombre sin etiqueta equivale a `:latest`; etiquetas diferentes no se mezclan.
- El texto solo se analiza localmente para clasificación y complejidad. No se registra ni se devuelve.

## Salida lógica

```json
{
  "task": "coding",
  "complexity": "medium",
  "model": "qwen2.5-coder:3b",
  "fallback": false,
  "reason": "Modelo instalado preferido para esta tarea.",
  "candidates": ["qwen2.5-coder:3b", "qwen2.5:7b"]
}
```

- `task`: una de las cuatro tareas admitidas.
- `complexity`: `low`, `medium`, `high` o `very_high`.
- `model`: candidato principal o null si Python debe conservar su cadena de modelo configurada.
- `fallback`: true exactamente cuando `model` es null.
- `reason`: motivo estable y comprobable, no texto libre generado.
- `candidates`: candidatos instalados y aptos para chat, ordenados; máximo ocho. En ausencia de coincidencias preferidas, lista vacía.

## Semántica que debe conservarse

1. Clasificación: coding tiene prioridad sobre writing y reasoning; si no hay coincidencia, general.
2. Complejidad: reglas heurísticas locales idénticas a `analyze_complexity` de Python, incluidos umbrales, conectores, bloques de código, longitud y señales de complejidad.
3. Preferencias: replicar exactamente `DEFAULT_PREFERENCES` y los ajustes de preferencias para complejidad high/very_high.
4. Capacidades: si se declaran capacidades, excluir modelos que no declaren `completion`; si no se declaran o están vacías, mantener compatibilidad y tratarlas como desconocidas.
5. Contexto: calcular el contexto requerido con la misma fórmula Python. Un contexto explícito insuficiente penaliza el candidato; contexto desconocido permanece neutral según la implementación Python vigente.
6. Orden: conservar exactamente la puntuación lexicográfica de Python: ajuste de contexto, estado cargado y rango de familia. El orden de desempate debe ser determinista y estar cubierto por fixtures.
7. Override: solo gana si está instalado y es apto para chat. Se coloca primero y se conserva la lista de candidatos alternativos aptos.
8. Candidatos: nunca incluir nombres no instalados ni modelos declarados como solo embeddings; limitar a ocho.
9. Temperatura: los valores por tarea siguen siendo propiedad de Python/gateway: coding 0.2, writing 0.7, reasoning 0.3 y general 0.5. Una temperatura manual siempre prevalece. Rust no debe sobrescribirla.
10. Fallback: si no hay candidato preferido, devolver model=null y candidates=[]; Python mantiene la cadena configurada del gateway.

## Errores y activación

- Entradas mal formadas o tareas desconocidas deben producir errores explícitos.
- Si el módulo nativo no está instalado, Python puede usar su implementación.
- Si el módulo se carga y falla durante la ejecución, no ocultar el error con fallback silencioso.
- El gateway seguirá en Python por defecto. La activación Rust será explícita hasta superar las pruebas de paridad y los benchmarks.

## Pruebas de aceptación

- Fixtures JSON compartidos para Python, Rust y PyO3.
- Comparación de todos los campos de salida, incluidos complejidad, razón, modelo, fallback y candidatos.
- Casos para cada tarea y complejidad, overrides válidos/no válidos, capacidades conocidas/desconocidas, contexto suficiente/insuficiente/desconocido, estado loaded, nombres con/sin etiqueta, empates y más de ocho candidatos.
- Verificación de temperatura automática y precedencia manual en pruebas del gateway Python.
- Pruebas de que Rust no realiza I/O ni accede a proveedores.
- Benchmark reproducible de clasificación y selección con datos sintéticos representativos; no activar Rust por defecto sin una mejora medida y sin regresiones funcionales.
- Para cualquier nuevo módulo Rust, benchmark frente a una alternativa Python funcionalmente equivalente y pruebas de contrato de la frontera entre lenguajes.

## Dependencia de integración

La PR #79 contiene la semántica avanzada que sirve de referencia, pero su rama está divergida de main. Antes de portar el contrato al crate, hay que reconciliar esa PR con main y fijar una revisión estable de la implementación Python. Esta especificación no sustituye esa reconciliación.
