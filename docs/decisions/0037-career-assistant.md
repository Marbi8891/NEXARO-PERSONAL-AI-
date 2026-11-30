# ADR-0037: Career Assistant — alcance y relación con JobRadar

- **Estado:** Aceptada (fase 1 implementada)
- **Fecha:** 2026-11-30
- **Auditoría:** [docs/career-assistant/AUDIT.md](../career-assistant/AUDIT.md)

## Contexto

Se pidió un módulo «Career Assistant» para analizar ofertas de empleo, compararlas con un perfil
profesional persistente y preparar CV, carta, respuestas, salario, entrevista y seguimiento.
JobRadar (repositorio aparte, local) ya cubre descubrimiento de ofertas, scoring 0-100 y
seguimiento. Tener ambos completos crea dos fuentes de verdad para el perfil y las candidaturas.

## Opciones

- **A.** Career Assistant lo hace todo y JobRadar se abandona.
- **B.** *(propuesta)* JobRadar descubre y prefiltra ofertas; NEXARO es la fuente de verdad del
  perfil, del análisis, de los documentos y del seguimiento. JobRadar envía ofertas a un endpoint
  de importación con clave de API y scope `career:import` (ADR-0011).
- **C.** JobRadar lo hace todo y NEXARO solo lo muestra.

## Decisión

B, con estas reglas (validadas el 2026-11-30 junto con D2-D6 de la auditoría):

1. **La IA propone, la persona decide** (mismo patrón que ADR-0036): requisitos extraídos y
   veredictos por requisito se muestran como sugerencias; se guardan al confirmar.
2. **La puntuación la calcula el código**, nunca el modelo, a partir de los veredictos por
   requisito y de criterios duros (ubicación, modalidad, salario, idiomas, vehículo). Se guarda la
   versión del algoritmo.
3. **Veracidad por construcción:** cada bloque generado cita el `id` del elemento del perfil del
   que sale; un validador determinista rechaza empresas, fechas, títulos, herramientas o niveles
   que no estén en el perfil, y cifras sin respaldo (`[MÉTRICA A CONFIRMAR]`).
4. **Formato de líneas, no JSON,** en las respuestas del modelo (los modelos locales pequeños
   rompen el JSON).
5. **CV y carta se editan en Writing** (tipos `cv` y `cover_letter` ya existen), con versiones.
6. **Sin dependencias nuevas:** DOCX con `zipfile`; PDF por impresión del navegador.
7. **Contenido no fiable:** ofertas y documentos van delimitados como datos; la guardia de temas
   evalúa solo la instrucción del usuario, no el texto de la oferta.
8. **Privacidad:** solo modelo local por defecto; sin contenido en logs ni en auditoría; exportar
   y borrar el perfil completo.
9. **Nunca se envía una candidatura** sin acción explícita de la persona.

## Trade-offs

- B obliga a mantener un contrato versionado entre dos repositorios.
- Editar en Writing pierde la garantía del validador tras la edición manual; se mitiga con
  «Revisar veracidad» sobre el texto editado.
- El PDF depende del diálogo de impresión del navegador (un paso más para el usuario).

## Consecuencias

- Nueva experiencia «Empleo» (`#/career`), migración 0021 en los dos dialectos.
- Fases 1-5 de AUDIT.md §7. Entrada por imagen: **NEEDS_HUMAN** (OCR o modelo con visión).
