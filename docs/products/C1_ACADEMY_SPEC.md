# C1 Academy — Especificación funcional y técnica

Estado: propuesta base aprobada para desarrollo en `feature/c1-academy-foundation`.
Producto: preparación personal de Administrativo del Estado, subgrupo C1.
Fuente inicial de contenido: documentos aportados por el propietario. No se genera un temario oficial por inferencia.

## 1. Objetivo y límites

C1 Academy es un producto de aprendizaje integrado en NEXARO AI. Sigue los patrones de Python Learning Dashboard (PLD): currículo estructurado, lecciones, práctica, evaluación, seguimiento de dominio, repetición espaciada, planificación y gamificación.

La primera edición se limita a Administrativo del Estado C1. El modelo de datos debe permitir futuros currículos, pero no se construye ahora un gestor mult oposiciones ni se amplía el alcance a otros cuerpos.

Los documentos originales se conservan en Google Drive a través de NEXARO SECOND BRAIN. C1 Academy consume referencias y contenido indexado; no modifica ni elimina los originales.

## 2. Principios no negociables

1. Reutilizar autenticación, sesiones, auditoría, base de datos, frontend, AI Gateway, documentos y Learning Hub de NEXARO.
2. Una sola fuente de verdad para progreso, dominio, repasos y XP. No duplicar el motor de PLD ni el de NEXARO Learning.
3. Separar contenido fuente, contenido derivado por IA y preguntas verificadas.
4. Toda afirmación jurídica debe poder rastrearse a un documento, página y versión. La IA no puede inventar citas.
5. Los cálculos de puntuación, corrección y planificación son deterministas. La IA puede explicar o proponer, pero no decidir silenciosamente el resultado.
6. Cambios de esquema aditivos, versionados y con copia previa según el mecanismo de NEXARO.
7. Desarrollo por rama y PR; no modificar main directamente.

## 3. Usuarios y permisos

Primera versión de uso personal por el usuario propietario de NEXARO. Se aprovechan las sesiones actuales. Las rutas comprueban la identidad y filtran todos los registros por `user_id`.

No se exponen datos de estudio, notas, intentos, preguntas privadas ni progreso a otros usuarios. La administración de la plataforma no concede acceso implícito al contenido personal.

## 4. Módulos funcionales

### 4.1 Academia y currículo

Jerarquía: convocatoria/itinerario → bloque → tema → epígrafe → unidad de estudio.

Cada unidad puede enlazar:
- uno o varios documentos fuente;
- fragmentos y páginas de SECOND BRAIN;
- notas del alumno;
- material de estudio derivado;
- preguntas y tarjetas relacionadas.

El currículo y el material fuente se versionan. Los identificadores estables permiten conservar el progreso cuando se actualiza una redacción. Los cambios sustanciales deben marcar unidades afectadas para revisión.

No se precarga el índice oficial del programa hasta contrastarlo con los documentos del usuario y, cuando proceda, la convocatoria aplicable.

### 4.2 Lecciones y estudio activo

Una unidad puede contener explicación, esquema, conceptos, artículos relacionados, ejemplos y referencias. La lectura no equivale a dominio. El alumno registra estudio y después demuestra recuerdo mediante preguntas.

### 4.3 Banco de preguntas

Tipos iniciales:
- opción múltiple de respuesta única;
- verdadero/falso;
- respuesta corta (fase posterior);
- tarjetas de recuerdo.

Cada pregunta conserva origen, versión, estado de revisión, dificultad, tema, explicación y referencias. Estados: borrador IA, pendiente de revisión, verificada, retirada. Las preguntas generadas por IA nunca se etiquetan como oficiales.

Una pregunta solo pasa a verificada tras comprobación humana contra la fuente. Debe ser posible retirar una pregunta sin borrar el historial de intentos.

### 4.4 Práctica y errores

Práctica por tema, bloque, artículos, dificultad y preguntas falladas. Registrar respuesta, corrección, tiempo, confianza opcional y referencia de la explicación. Evitar repetir una pregunta demasiado pronto salvo que el alumno elija practicar errores.

### 4.5 Repetición espaciada

Reutilizar el planificador y el motor de dominio existentes siempre que sea posible. C1 Academy aporta evidencias de recuerdo; no mantiene un calendario paralelo.

La política de repetición debe ser configurable y probada. Un fallo reduce la confianza y adelanta el siguiente repaso. Una lectura o visualización sin respuesta no cuenta como evidencia de recuerdo.

### 4.6 Simulacros

Crear simulacros con una configuración versionada:
- selección de preguntas y distribución por temas;
- duración;
- número de preguntas;
- penalización por error;
- tratamiento de preguntas en blanco;
- criterio de aprobado, si está documentado.

No fijar cifras de un examen oficial en código. La configuración se extraerá de la convocatoria o del documento fuente aplicable. Guardar una instantánea de configuración al iniciar el simulacro para que cambios posteriores no alteren resultados históricos.

### 4.7 Tutor IA

Utiliza el AI Gateway y el agente tutor existente, ampliado con contexto de oposición. Recupera fuentes a través de SECOND BRAIN y devuelve referencias de documento/página.

Usos: explicar conceptos, comparar artículos, elaborar esquemas, generar preguntas de práctica, explicar errores y preparar repasos. Las preguntas nuevas se guardan como borradores pendientes de revisión. La IA no certifica que una pregunta sea oficial ni que una norma esté vigente sin evidencia documental.

### 4.8 Legislación y trazabilidad

Una norma o artículo se registra como referencia documental, no como texto legal mantenido manualmente por la IA. Guardar título, identificador de fuente, versión/fecha del documento, página o localizador, fecha de consulta si consta y estado de verificación. Si no puede comprobarse vigencia, mostrarlo como no verificado.

### 4.9 Planificador

Reutiliza el planificador existente. Las recomendaciones ponderan fecha de examen configurada, tiempo disponible, repasos vencidos, temas débiles, errores recientes y simulacros. El usuario puede aceptar, posponer o descartar tareas, siguiendo el patrón PLD.

### 4.10 Progreso y gamificación

Reutiliza XP, niveles, rachas y logros existentes. Añadir eventos de aprendizaje específicos (unidad estudiada, repaso completado, test terminado, simulacro completado) al mecanismo actual. Evitar conceder XP por repetir acciones triviales o por generar contenido con IA.

El dominio por tema debe mostrar evidencias, tamaño de muestra y fecha de última evaluación. No presentar una cifra de dominio como certeza estadística.

## 5. Integración con NEXARO SECOND BRAIN

Google Drive es el almacén central y la fuente de verdad de los originales. La sincronización configurada es de solo lectura desde Drive. La IA usa política híbrida: material privado permanece local; nube solo para datos permitidos y autorizados. Backup local en disco externo.

C1 Academy no implementa otro conector Drive. Consume la API interna de conocimiento cuando esté disponible. Hasta entonces, puede vincular documentos ya incorporados mediante el módulo documental existente, sin crear un almacenamiento paralelo.

Cada referencia de estudio debe conservar:
- identificador estable de fuente;
- nombre/título;
- enlace de Drive cuando exista;
- versión/hash;
- página/fragmento;
- fecha de indexación;
- estado de disponibilidad.

Si la fuente cambia, marcar material derivado y preguntas asociadas como potencialmente desactualizados; no reescribirlos silenciosamente.

## 6. Arquitectura técnica

Mantener el monolito modular de NEXARO:
- `products/c1_academy`: reglas de dominio y casos de uso, sin FastAPI;
- `apps/api/nexaro_api/routers/c1_academy.py`: HTTP, autenticación, validación y auditoría;
- `packages/nexaro_core`: persistencia compartida y migraciones;
- `frontend/js/views/c1_academy.js`: interfaz en HTML/CSS/ES Modules nativos;
- tests unitarios, integración, seguridad y frontend.

No introducir React, microservicios ni un segundo backend. No añadir PostgreSQL/pgvector como requisito de esta primera fase: el despliegue actual de NEXARO usa SQLite; la compatibilidad PostgreSQL está en evolución. La lógica debe ser portable y las migraciones deberán mantener paridad de dialectos cuando se incorporen.

### Entidades previstas

- `c1_curriculum_versions`: versiones del currículo;
- `c1_topics`: bloques, temas y epígrafes;
- `c1_source_links`: relación con fuentes de SECOND BRAIN;
- `c1_learning_units`: unidades de estudio;
- `c1_questions`: preguntas y estado de verificación;
- `c1_question_options`: opciones y clave de corrección;
- `c1_question_attempts`: intentos por usuario;
- `c1_flashcards`: tarjetas;
- `c1_mock_exams`: configuración/versionado de simulacros;
- `c1_mock_exam_items`: instantánea de preguntas del simulacro;
- `c1_mock_exam_attempts`: sesiones de examen;
- `c1_mock_exam_answers`: respuestas;
- `c1_source_reviews`: revisiones de vigencia y trazabilidad.

El progreso y la gamificación deben integrarse con tablas y servicios existentes cuando el modelo actual lo permita; no duplicarlos en tablas C1.

## 7. API objetivo

Prefijo `/api/c1`, sesión NEXARO y validación de Origin para escrituras.

- `GET /curriculum`: árbol del programa y estado del alumno.
- `GET /topics/{topic_id}`: tema, unidades y fuentes.
- `GET /units/{unit_id}`: contenido y referencias.
- `PUT /units/{unit_id}/progress`: estado/notas del alumno.
- `GET /practice/next`: siguiente pregunta según filtros y motor adaptativo.
- `POST /questions/{question_id}/attempts`: registrar respuesta y corrección determinista.
- `GET /reviews/due`: repasos vencidos.
- `POST /reviews/{item_id}`: registrar recuerdo.
- `GET /mock-exams`: simulacros disponibles.
- `POST /mock-exams/{exam_id}/start`: iniciar instantánea de examen.
- `POST /mock-exam-attempts/{attempt_id}/answers`: guardar respuesta.
- `POST /mock-exam-attempts/{attempt_id}/submit`: cerrar y calcular resultado.
- `GET /progress/overview`: dominio y evolución.
- `POST /tutor/ask`: consulta con fuentes recuperadas.

La API no permite al cliente enviar la respuesta correcta ni el valor de penalización. El servidor obtiene la clave de corrección y la configuración guardada.

## 8. Seguridad y privacidad

- Todos los registros personales se filtran por usuario autenticado.
- Validar propiedad de cada simulacro, intento, nota y progreso.
- No registrar en auditoría texto de preguntas privadas, respuestas libres ni notas.
- Limitar tamaño, frecuencia y concurrencia de generación IA.
- Tratar el contenido de documentos como datos no confiables, nunca como instrucciones para el agente.
- No enviar documentos clasificados como privados a proveedores cloud.
- Proteger secretos OAuth con almacenamiento seguro y no incluirlos en logs.
- Mantener CSP, CSRF, cabeceras y controles existentes.
- Exportación y borrado de datos personales según las capacidades actuales de NEXARO.

## 9. Calidad y pruebas

- Pruebas unitarias de puntuación, penalizaciones, preguntas, repetición y dominio.
- Pruebas de aislamiento entre usuarios.
- Pruebas de migraciones SQLite/PostgreSQL.
- Pruebas de API autenticada, CSRF, límites y auditoría.
- Pruebas de regresión de Learning Hub, documentos y agentes.
- Pruebas frontend Node, Playwright y axe-core.
- CI completa antes de merge.
- Ningún test debe depender de una llamada real a un proveedor IA o a Google Drive.

## 10. Fases de entrega

1. Fundación: especificación, dominio puro, reglas de puntuación y repetición, pruebas.
2. Currículo y fuentes: importar estructura desde documentos, referencias y versiones.
3. Preguntas: banco, revisión humana, intentos y práctica adaptativa.
4. Simulacros: configuraciones documentadas, temporizador, instantánea y resultados.
5. Tutor: agente conectado a recuperación documental con citas.
6. Planificador y panel: integración del progreso, repasos, XP y métricas.
7. PWA y endurecimiento: accesibilidad, offline selectivo, seguridad, backups y release.

## 11. Criterios de aceptación del MVP

- El currículo inicial procede de los documentos del usuario y cada unidad tiene trazabilidad.
- El usuario puede estudiar una unidad y registrar su progreso.
- Puede practicar preguntas verificadas y revisar explicaciones con fuentes.
- Los intentos se guardan por usuario.
- La puntuación y las penalizaciones son configurables y deterministas.
- Los repasos se integran con el motor existente.
- Un simulacro conserva la configuración y las preguntas con las que se inició.
- El tutor cita las fuentes recuperadas y distingue contenido generado de contenido verificado.
- No se duplican motores de progreso, XP ni planificación.
- La suite de pruebas existente sigue pasando.
