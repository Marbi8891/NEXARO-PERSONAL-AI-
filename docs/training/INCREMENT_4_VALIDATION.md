# NEXARO Training — incremento 4: validación, cuarentena y particionado

Estado: contrato e implementación del incremento 4 (PR #206). El importador aplica los detectores, separa la cuarentena y genera los tres conjuntos deterministas. El entrenamiento sigue fuera de alcance.

## Objetivo

Cerrar la puerta de entrada entre el Dataset Manager (incremento 3) y cualquier pipeline de entrenamiento. Una versión importada debe poder demostrar qué registros son utilizables, cuáles necesitan revisión y cómo se distribuyen los registros aprobados entre train, validation y test.

## Reglas de seguridad

1. **No se eliminan ni se reescriben datos personales automáticamente.** Se detectan patrones de PII (correo, teléfono, IBAN y documentos de identidad españoles) y se envía el registro completo a cuarentena. La detección es heurística: no garantiza identificar todos los datos personales.
2. **No se entrena con contenido sospechoso.** Indicadores de prompt injection (por ejemplo, instrucciones para ignorar reglas previas, revelar prompts o asumir privilegios) envían el registro a cuarentena. No se considera que una lista de patrones demuestre ausencia de prompt injection.
3. **La cuarentena es independiente del conjunto utilizable.** Los registros en cuarentena se guardan fuera de los ficheros train/validation/test, con motivo y número de línea. No se incluyen en el hash del conjunto de entrenamiento; el manifiesto conserva hashes separados del contenido total y del contenido utilizable.
4. **Revisión humana obligatoria.** Una versión con al menos un registro en cuarentena queda en estado `quarantine`. No puede pasar a entrenamiento hasta que un administrador revise y resuelva los registros señalados. No se añade una vía automática de aprobación.
5. **Datos de usuario excluidos.** El sistema no convierte conversaciones, documentos ni memoria de usuarios en datos de entrenamiento. Cualquier futuro flujo de feedback requerirá consentimiento y una cola de curación separada.

## Particionado reproducible

- Los registros limpios se asignan por SHA-256 del JSON normalizado, no por orden de entrada ni aleatoriedad.
- Distribución objetivo: 80 % train, 10 % validation y 10 % test.
- La misma conversación normalizada siempre cae en la misma partición, incluso si cambia el orden del fichero.
- No se fuerza que un conjunto pequeño tenga registros en las tres particiones. El manifiesto declara los recuentos reales y advierte si validation o test quedan vacíos.
- El conjunto test no se usa para seleccionar hiperparámetros ni para iterar el entrenamiento.

## Artefactos de cada versión

El manifiesto debe registrar, como mínimo:

- hash SHA-256 del contenido normalizado completo y del contenido limpio;
- recuentos de entrada, duplicados, rechazados, cuarentena y particiones;
- hashes de los ficheros train, validation, test y quarantine;
- versión del algoritmo de detección y del algoritmo de particionado;
- fecha de importación, fuente y licencia ya congeladas por el incremento 3;
- estado `draft` si no hay incidencias y `quarantine` si las hay.

Los datos siguen fuera de git, en el volumen de entrenamiento. El manifiesto contiene metadatos y nunca copia texto sensible ni fragmentos de los registros.

## Límites y comportamiento ante errores

- Se conservan los límites actuales de tamaño, longitud de línea y número de registros.
- Un fallo de escritura debe limpiar todos los ficheros temporales y finales parciales y no crear una fila de versión.
- El importador sigue procesando ficheros fuera del bloqueo de escritura SQLite; la transacción corta solo registra la versión.
- Los motivos de cuarentena se limitan a códigos estables (por ejemplo, `pii_email`, `pii_phone`, `prompt_injection`), sin incluir el valor detectado.

## Pruebas de aceptación

- Detección positiva y negativa para cada patrón PII; no registrar el dato detectado en logs, auditoría ni manifiestos.
- Detección de los indicadores de prompt injection en cualquier rol, con pruebas de falsos positivos documentadas.
- Ningún registro en cuarentena aparece en train, validation o test.
- El particionado es determinista, independiente del orden y mantiene las proporciones objetivo en muestras grandes.
- Versiones pequeñas declaran particiones vacías sin inventar ejemplos ni mover datos de forma no determinista.
- Reimportación idéntica sigue bloqueada por el hash del incremento 3.
- Fallos durante escritura y registro dejan el volumen y la base de datos sin artefactos parciales.
- CI: pytest, ruff check, ruff format --check, mypy, Bandit y paridad SQLite/PostgreSQL.

## Fuera de alcance

- Anonimización o redacción automática de PII.
- Entrenamiento, selección de modelo, aprobación de modelos y despliegue en Ollama.
- API y Training Center (incremento 9).
- Incorporación de feedback de usuarios.
- Inclusión de los datasets en las copias de seguridad: permanece pendiente la decisión de producto sobre tamaño, retención y restauración del volumen.

## Dependencia

Se apoya en `feat/training-increment-3-datasets` (PR #204). Esta propuesta no fusiona PRs ni cambia `main`.
