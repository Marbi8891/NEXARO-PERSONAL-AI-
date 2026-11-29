# ADR-0034: NEXARO Natural Writing Engine

- **Estado:** Aceptada
- **Fecha:** 2026-11-29

## Contexto

Se pidió primero una función para que los textos «no los detecten» los detectores de IA. Se
descartó: su único propósito sería engañar a quien revisa el texto y no se puede garantizar (los
detectores cambian y fallan en ambos sentidos). La especificación final («NEXARO NATURAL WRITING
ENGINE») pide lo contrario: mejorar calidad y naturalidad sin inventar nada, y prohíbe garantizar
que un texto sea indetectable. Esta ADR implementa esa especificación.

## Decisión

- **Dónde:** dentro de Writing (Asistente → «Redacción natural»), no una experiencia nueva:
  reutiliza editor, versiones, proyecto y agente (ADR-0031).
- **Motor** (`products/writing/naturalize.py`, sin HTTP ni proveedor):
  1. `analyze`: patrones por reglas en español e inglés (grandilocuencia, corporativo,
     contrastes de plantilla, conclusiones genéricas, conectores, vaguedad, énfasis, triadas
     repetidas, arranques repetidos, redundancia, ritmo, claridad, formato según el tipo de
     documento) y puntuaciones **heurísticas** 0-100 de calidad editorial. Se dice
     explícitamente que no indican autoría. Referencia conceptual:
     https://en.wikipedia.org/wiki/Signs_of_AI_writing (consultada el 2026-11-29); la lista es
     propia.
  2. Prompt **modular y versionado** (`nwe-1`): reglas de preservación + modo (7) + nivel (3) +
     tono + idioma + lista de revisión; el mensaje lleva el texto entre `<texto>` como datos y los
     patrones encontrados para orientar al modelo. «Cambios mínimos» fuerza el nivel ligero.
  3. `fidelity`: compara cifras, fechas, URLs, correos, citas y nombres propios entre original y
     propuesta; avisa de lo que falta o aparece. Por reglas: el aviso pide revisar, no prueba un
     error.
  4. `diff` palabra a palabra con `difflib` (biblioteca estándar).
- **API:** `POST /api/writing/naturalize`, sin documento: no guarda el texto ni la propuesta.
  Mismo camino que el resto (`complete_once`: guardia, límites, gateway, registro de uso como
  `writing`). Admite temperatura y `model: "router"`; en ese caso NEXARO Router usa la tarea
  «redacción» (`select_model(task=...)`). Devuelve el modelo que respondió y si se cortó.
- **Voz personal:** hasta 3 archivos PROPIOS del almacenamiento común (ADR-0030), resueltos con
  el usuario de la sesión (ajeno → 404 sin llamar al modelo), recortados a 6.000 caracteres en
  total y marcados como datos solo para el estilo. No se crea un perfil de escritura.
- **Interfaz:** modo, nivel, tono, idioma, modelo (del proyecto, «según la tarea» o uno
  instalado) y análisis opcional; vistas Resultado / Cambios / Análisis; avisos de fidelidad;
  aplicar, copiar, regenerar, descartar y deshacer. La temperatura es la que el usuario fijó en
  el chat (ADR-0032); no se añade otro control.

## Alternativas descartadas

- **Función «anti-detectores»:** engañosa e imposible de garantizar.
- **Pedir al modelo JSON con análisis y cambios:** los modelos locales de 3-4B lo rompen a
  menudo; el análisis y la fidelidad son deterministas y comprobables, y el modelo solo
  reescribe.
- **Historial persistente:** el deshacer vive en la sesión; las versiones de Writing ya guardan
  el historial cuando el usuario guarda.

## Consecuencias

- Límite de 6.000 caracteres por petición: la reescritura completa debe caber en
  `AI_MAX_OUTPUT_TOKENS` (2048 por defecto). Si se corta, se avisa.
- La petición no se cancela en el servidor si el usuario cierra la página (igual que el resto de
  la asistencia de Writing).
- Los patrones son orientativos y hay falsos positivos (p. ej. «realmente» justificado). El
  prompt pide no quitarlos si están justificados.
- No hay ajuste de «Zero Data Retention»: NEXARO no guarda estos textos y el modelo es local por
  defecto; con un proveedor en la nube aplican las condiciones de ese proveedor (ADR de nube).
