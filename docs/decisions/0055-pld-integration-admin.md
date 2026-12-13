# ADR-0055: Integración con Python Learning Dashboard en Administración (estado, métricas e interruptor)

- **Estado:** Propuesta. Fase 7 del plan de integración: el usuario la aprobó con «Adelante» el
  2026-12-08. La PR está pendiente de su revisión.
- **Fecha:** 2026-12-08
- **Relacionado:**
  - ADR-0011 (claves de API).
  - ADR-0029 (atribución de uso).
  - ADR-0054 (`/api/v1/chat` para PLD, agente Milo, `store=false`).

## Contexto

Python Learning Dashboard (PLD) llama a NEXARO con una clave de API para que Milo atienda a sus
alumnos (ADR-0054). El administrador tiene que poder:
- ver si la integración funciona;
- ver qué modelos usa, la latencia, los errores, los tokens y los fallos de respaldo;
- desactivarla.

Todo eso sin entrar en el servidor y sin que NEXARO guarde las conversaciones de los alumnos.

NEXARO ya registra cada llamada al modelo en `model_usage` con `api_key_id`: modelo, estado,
tokens, latencia y tipo de error. No guarda el texto. Lo que faltaba era saber qué claves son
de PLD.

## Opciones

- **A. Reconocer el tráfico de PLD por el agente** (`milo`). Descartada: la revisión de código
  usa `developer`, y cualquier usuario puede usar `milo`.
- **B. Reconocerlo por el nombre de la clave.** Descartada: es frágil y se puede cambiar sin
  querer.
- **C. Una columna `api_keys.integration`** (`NULL` o `'pld'`), que se elige al crear la clave.
  **Elegida.** Es explícita, la base de datos la valida con un CHECK y no hay que adivinar nada.

## Decisión

1. **Migración 0024** (SQLite y PostgreSQL): añade `api_keys.integration`, con un CHECK que solo
   admite `NULL` o `'pld'` y un índice parcial.
2. **Una clave de integración solo puede tener `chat:write`** (mínimo privilegio): PLD no lee
   conversaciones. En Developer, el campo «Uso» permite elegir «Python Learning Dashboard
   (Milo)».
3. **Interruptor** en `app_settings` (`integration_pld_enabled`), igual que el del registro
   público.
   - Sin fila, la integración está activada: crear una clave de PLD ya es una decisión explícita.
   - Desactivada, `/api/v1/chat` responde **503** a las claves de PLD antes de llegar al modelo.
     PLD lo muestra como «Milo no está disponible» y el resto de PLD sigue funcionando.
   - Las demás claves no se ven afectadas.
   - Activarla o desactivarla queda en auditoría (`admin.integration_toggle`).
4. **Bloqueos de SENTINEL en `/api/v1/chat`:** se registran en auditoría como
   `api.prompt_blocked`, con `target=api_key`, y nunca con el texto. Así el panel puede contar los
   intentos de inyección de los alumnos.
5. **`GET /api/admin/integrations/pld?days=1..90`**, solo administradores. Devuelve:
   - el interruptor;
   - el estado de la conexión: `no_key`, `idle`, `ok` o `failing`, según la última fila por
     orden de inserción (las fechas tienen resolución de segundos y empatarían);
   - las claves de PLD, sin hash ni secreto;
   - los totales: peticiones, correctas, fallos, rechazos, tasa de error, latencia media y
     máxima, tokens, último acierto y último fallo, y bloqueos;
   - el uso por modelo;
   - los fallos por motivo (cada modelo que falla antes de que responda el de respaldo deja su
     fila);
   - la serie diaria.

   Son 7 consultas agregadas, ninguna por clave ni por modelo (sin N+1).
6. **Pestaña «Integraciones» en Administración.** Usa los componentes existentes (`card`, `stats`,
   `badge`, `dataTable`) y pide confirmación antes de desactivar.

## Consecuencias

- El administrador ve el estado y las métricas de PLD sin acceder al servidor. NEXARO sigue sin
  guardar nada de los alumnos.
- **Pendiente: más integraciones.** Para añadir otra hay que ampliar el CHECK y `INTEGRATIONS`.
  Hoy solo existe PLD, así que no se generaliza más (*complexity must be earned*).
- **Pendiente: `/api/health` de NEXARO no refleja el interruptor.** Con la integración
  desactivada, el estado de PLD puede decir «conectado» y la primera pregunta recibe el aviso de
  no disponible. Se acepta para no exponer en una ruta pública qué integraciones hay.
- **Pendiente: pruebas con el proveedor inyectado.** Con ese proveedor (pruebas), `create_app` no
  registra uso. Las pruebas de esta ADR montan el Gateway real sobre el proveedor falso.
