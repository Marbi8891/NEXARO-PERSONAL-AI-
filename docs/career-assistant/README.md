# Career Assistant («Empleo»)

Fase 1 implementada (ADR-0037). Auditoría y plan: [AUDIT.md](AUDIT.md).

## Flujo

1. **Perfil profesional** (`#/career/profile`): datos, preferencias y elementos (experiencia,
   formación, certificaciones, competencias, idiomas, proyectos). Es la única fuente de hechos.
   Se puede **importar** (JSON propio o una exportación) sin duplicar. Los elementos **pendientes
   de verificar** se guardan pero nunca llegan al modelo ni sirven como evidencia. El botón
   **Contexto profesional** genera en Writing un documento con el perfil (sin IA) para usarlo con
   asistentes o para preparar un CV.
2. **Nueva oferta**: desde su **enlace** (ADR-0038; se lee la página una vez con defensa SSRF y la
   propuesta de la IA se lanza sola) o pegando el texto. Se trata como datos no fiables; duplicados detectados por
   SHA-256 del texto normalizado.
3. **Extraer con IA**: el modelo propone empresa, puesto, modalidad, salario y requisitos
   (obligatorio/valorable + categoría). La persona elige y guarda.
4. **Analizar encaje con IA**: veredicto por requisito en lotes de 6, enviando al modelo solo los
   elementos del perfil relacionados (`select_items`). Un «cumple/parcial» sin evidencia enviada se
   baja a «sin datos». La persona revisa y guarda.
5. **Puntuación**: la calcula `products/career/matching.py` (algoritmo v1, documentado en el
   propio módulo). Se guarda la versión del algoritmo y el modelo que propuso los veredictos.

## Garantías comprobadas por tests

- Lo ajeno responde 404 en todas las rutas; nadie puede citar elementos de otro perfil
  (`tests/security/test_career_isolation.py`).
- Una oferta con instrucciones para la IA no consigue que se acredite nada que no esté en el
  perfil (`tests/integration/test_career.py`).
- Puntuación determinista y topes (`tests/unit/test_career.py`).
- El contenido del perfil y de las ofertas no llega a la auditoría.

## Pendiente (fases 2-5)

CV adaptado con validador de veracidad y exportación DOCX/PDF, carta y respuestas de formulario,
salario, entrevista, importación de CV/ofertas en DOCX/PDF/URL y contrato con JobRadar.
