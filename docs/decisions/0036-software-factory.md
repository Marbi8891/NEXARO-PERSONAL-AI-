# ADR-0036: Fábrica de software, fase 1 — encargos de clientes

- **Estado:** Aceptada
- **Fecha:** 2026-11-30

## Contexto

Se pidió una «fábrica de software» dentro de NEXARO en tres fases: (1) gestionar encargos de
clientes desde el brief hasta la propuesta, (2) generar proyectos a partir de plantillas y
(3) agentes de código en un entorno aislado. Esta ADR cubre solo la fase 1. Las fases 2 y 3
necesitan decisiones propias; la 3 queda como **NEEDS_HUMAN** (aislamiento, modelo y permisos).

## Decisión

- **Experiencia nueva «Fábrica»** (`#/factory`, categoría Trabajo) que reutiliza la estructura
  de Writing (lista a la izquierda, hoja a la derecha).
- **Flujo:** brief → requisitos → desglose del trabajo en horas → presupuesto → propuesta.
  - **La IA propone, la persona decide.** Requisitos y desglose se piden al modelo por el gateway
    (`complete_once`, temperatura y NEXARO Router). La respuesta se lee como **texto no fiable**
    con un formato de líneas fijo (`F:/NF:/S:/P:` y `Fase | Tarea | Horas`); lo que no cumple el
    formato se descarta y se dice cuántas líneas. Nada se guarda hasta que la persona marca las
    sugerencias y pulsa Guardar. Se guarda el origen (`ia`/`usuario`) de cada línea.
  - **El presupuesto lo calcula el código, nunca el modelo:** horas × tarifa, imprevistos e IVA
    con `Decimal` y redondeo a céntimo (`ROUND_HALF_UP`) en cada concepto. Importes en céntimos,
    IVA en puntos básicos y horas ×100: enteros exactos en la base de datos.
  - **La propuesta es determinista:** un Markdown generado con lo guardado (contexto, alcance,
    calidad, supuestos, preguntas pendientes, plan, presupuesto y condiciones a completar), que se
    crea o actualiza como documento de Writing de tipo «proposal» en el proyecto del encargo. Cada
    actualización es una versión nueva; no inventa plazos ni condiciones.
- **Datos (migración 20):** `factory_engagements`, `factory_requirements`, `factory_work_items`,
  del propietario (`owner_user_id`), con triggers que impiden enlazar un proyecto o una propuesta
  de otra persona. Cada ruta comprueba el propietario: lo ajeno responde 404.
- **No se usa la tabla reservada `tasks`:** exige organización y no tiene horas ni estimación.
  Pasar el desglose a tareas será una conversión explícita en una fase posterior.
- **IVA por defecto 21 %** (`FACTORY_VAT_PERCENT`), tipo general de la Ley 37/1992 del IVA,
  art. 90.Uno (https://www.boe.es/buscar/act.php?id=BOE-A-1992-28740, consultada el
  2026-11-29). Es un valor por defecto editable en cada encargo, no una regla: algunos servicios o
  clientes tienen otro tratamiento (exenciones, inversión del sujeto pasivo, operaciones fuera de
  España). **VERIFY** con asesoría en cada caso. No se calcula IRPF ni se emiten facturas.

## Alternativas descartadas

- **Que el modelo escriba el presupuesto o la propuesta completa:** inventa cifras y condiciones.
- **Guardar directamente lo que propone la IA:** convierte una sugerencia en un compromiso con el
  cliente sin revisión.
- **Una tabla genérica de «líneas» con JSON:** pierde las restricciones (tipos, rangos, propietario)
  que hoy pone la base de datos.

## Consecuencias

- Límites: 200 encargos por persona, 100 requisitos y 200 tareas por encargo; 0,01–1000 h por
  tarea (0,25–200 h en lo que propone la IA).
- Borrar un encargo no borra su proyecto ni su propuesta de Writing.
- Fuera de esta fase: plantillas de proyecto (fase 2), agentes de código (fase 3), facturación,
  firma de propuestas y envío al cliente.
