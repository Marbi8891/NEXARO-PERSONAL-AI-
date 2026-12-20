# ADR-TRAIN-003: Validación de datasets, cuarentena, reparto y aprobación

- **Estado:** Propuesta (incremento 4), pendiente de revisión del propietario.
- **Fecha:** 2026-12-20
- **Relacionado:** ADR-TRAIN-001 (D1, D4, D5), [`docs/training/ARCHITECTURE.md`](../training/ARCHITECTURE.md)

## Contexto

El incremento 3 importa versiones normalizadas y sin duplicados, pero cualquier registro limpio de
formato entra en el fichero de entrenamiento. Un modelo afinado puede memorizar y repetir datos
personales o secretos, y aprender a obedecer instrucciones inyectadas. Además, la evaluación
necesita conjuntos de validación y prueba que no se mezclen con el de entrenamiento.

## Decisiones

### D1. Detectores deterministas, sin modelos ni red

`packages/nexaro_training/validation.py`: correo (excepto los dominios reservados de RFC 2606/6761),
teléfono español (con prefijo o agrupado), DNI/NIE con letra de control, IBAN con mod-97, tarjeta
con Luhn, claves privadas y tokens con formato conocido (AWS, GitHub, `sk-`, Slack, JWT) y frases
fuertes de prompt injection en español e inglés.

Razón: se pueden auditar, son reproducibles y no envían datos fuera. Los dígitos de control evitan
marcar cualquier número largo de un ejemplo de código.

### D2. Cuarentena, no redacción automática

Un registro con hallazgos va a `vNNNN-<sha12>.quarantine.jsonl`, con la línea de origen y los tipos
encontrados, y **no** entra en el fichero de entrenamiento de esa versión. Para usarlo, se corrige
en origen y se importa una versión nueva.

Razón: sustituir el dato por un marcador cambia el ejemplo (un correo dentro de código, una
conversación sobre un IBAN) y oculta el problema en lugar de revisarlo. La cuarentena deja la
decisión a una persona.

Los hallazgos guardan el **tipo** y el **rol**, nunca el valor. El manifiesto, la base de datos y la
auditoría solo tienen recuentos por tipo. El fichero de cuarentena sí contiene el registro: vive en
el volumen de entrenamiento y entra en las copias de seguridad, como el resto de los datasets.

### D3. Reparto train/val/test por hash del registro

El conjunto lo decide `sha256(línea normalizada)[:8] mod 100`: menos de 80, train; menos de 90, val;
el resto, test. No hay ficheros por conjunto: `iter_split()` los lee en streaming.

Razón: un registro cae siempre en el mismo conjunto, en cualquier versión y en cualquier máquina.
Una versión nueva que repite registros no pasa ejemplos de test a train, y no hay copias que puedan
desincronizarse.

### D4. Aprobación humana por versión

Una versión nace `draft`. Solo un administrador activo la pasa a `approved` o `rejected`, y no se
aprueba una versión sin registros de entrenamiento. Solo las versiones aprobadas podrá usarlas el
`trainer` (incremento 5).

## Trade-offs

- Los detectores por patrón tienen falsos negativos: un dato personal sin formato reconocible (un
  nombre, una dirección postal) no se detecta. La aprobación humana es la segunda barrera.
- También hay falsos positivos (un número de 16 dígitos que pasa Luhn). Van a cuarentena, no se
  pierden.
- Los casi duplicados (paráfrasis) pueden quedar en conjuntos distintos. Solo se eliminan los
  duplicados exactos.

## Consecuencias

- Migración 0038: recuentos de cuarentena y del reparto, `validation_json` y quién/cuándo decidió.
- CLI: `approve` y `reject`.
- El estado `quarantine` de la tabla queda reservado: la cuarentena es por registro, no por versión.
