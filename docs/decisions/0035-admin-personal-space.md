# ADR-0035: Espacio «Personal» del administrador

- **Estado:** Aceptada
- **Fecha:** 2026-11-29

## Contexto

El propietario, único administrador, quiere «acceso a todo». Ya gestiona cuentas, auditoría,
modelos, uso y operaciones, pero la Biblioteca de prompts, Conocimiento, Finanzas y las claves de
API cuelgan de una organización y, sin ninguna, mostraban un estado vacío. Se le preguntó qué
quería decir con «todo» y eligió **usar todas las funciones**; no eligió ver datos de otros
usuarios ni administrar organizaciones ajenas.

## Decisión

- `POST /api/organizations/personal` (solo administradores de plataforma, con `Origin`): crea una
  organización «Personal» con el administrador como propietario. Idempotente: el identificador
  (`personal-<id del usuario>`) es fijo, así que llamarla de nuevo devuelve la misma. Si existe
  pero está desactivada, 409: no se reactiva sola.
- La interfaz la llama al abrir Biblioteca de prompts, Conocimiento, Finanzas o Desarrollador
  cuando un **administrador** no tiene ninguna organización. Para el resto de usuarios no cambia
  nada (crear organizaciones sigue reservado a administradores).
- Auditoría: `org.create` con `details.personal`.

## Alternativas descartadas

- **Funciones de equipo sin organización** (prompts, gastos y documentos con propietario usuario):
  más correcto a largo plazo, pero toca el modelo de datos de cuatro módulos. Se puede hacer
  después sin romper esto.
- **Acceso del administrador a datos de otros usuarios:** no se pidió; implicaría RGPD, avisos y
  auditoría específica. Queda fuera.

## Consecuencias

- El administrador ve una organización más, «Personal», en Organizaciones y en los selectores.
- Si ya pertenece a otra organización, no se crea el espacio Personal: las funciones usan esas.
