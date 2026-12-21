# Copias de seguridad y restauración (v1.0)

Sistema de copias para el despliegue personal en Windows + Docker Desktop. Scripts en PowerShell
(5.1 y 7) que hacen el trabajo con SQLite **dentro de un contenedor** de la propia imagen del
backend: el equipo no necesita Python ni `sqlite3`.

> Ruta del repositorio en los ejemplos: `C:\Users\pc\NEXARO-PERSONAL-AI-` (el clon desde el que
> despliegas con `docker compose`). Destino por defecto de las copias: `C:\Users\pc\NEXARO-Backups`
> (variable `NEXARO_BACKUP_ROOT` o parámetro `-BackupRoot`). **Nunca dentro del repositorio**: el
> script se niega.

## Qué se copia

Cada copia es una carpeta `nexaro-<AAAAMMDD-HHMMSS>-<motivo>` con:

| Archivo | Contenido |
|---|---|
| `nexaro.db` | Base SQLite completa (usuarios, sesiones, conversaciones, mensajes, organizaciones, **documentos y sus fragmentos**, claves de API (solo hash), gastos, auditoría, uso del modelo). Copia consistente con la API de backup de SQLite. |
| `workspaces.tar.gz` | Workspaces de los agentes (volumen `nexaro_workspaces`), leídos en solo lectura y con sus permisos. Entran siempre en la copia (decisión del 2026-12-07). Si el volumen aún no existe, el manifiesto lo anota (`workspaces.present = false`). Con el ejecutor en marcha, un archivo que esté escribiendo un trabajo puede quedar a medias en la copia. |
| `config/compose.yaml`, `config/.env.example` | Configuración del despliegue. |
| `config/env.redacted` | Tu `.env` con los valores de claves sensibles (`*SECRET*`, `*TOKEN*`, `*PASSWORD*`, `*_KEY`, credenciales) sustituidos por `<redacted>`. |
| `container.json` | Imagen del backend y variables de entorno **no sensibles** del contenedor. |
| `models.txt` | Modelo configurado y `ollama list` (los modelos se vuelven a descargar con `make model`; no se copian los GB de pesos). |
| `manifest.json` | Motivo, fecha, commit, imagen, versión del esquema, recuentos por tabla e integridad. `totp_key_source` dice de dónde sale la clave TOTP (`env`, `file` o `unknown`), nunca su valor. |
| `SHA256SUMS` | SHA-256 de cada archivo. |

Los archivos se marcan como **solo lectura**; el nombre lleva fecha y hora y el script falla si ya
existe (no se sobrescribe nunca). Una copia a medias se escribe en `*.partial` y se borra si algo falla.

**Las copias contienen datos personales** (conversaciones, documentos). Guárdalas en una unidad
cifrada (BitLocker) y, si las sacas del equipo, en un destino cifrado.

## Uso

```powershell
pwsh -File C:\Users\pc\NEXARO-PERSONAL-AI-\scripts\backup_nexaro.ps1
```

```powershell
pwsh -File C:\Users\pc\NEXARO-PERSONAL-AI-\scripts\verify_backup.ps1
```

| Parámetro de `backup_nexaro.ps1` | Por defecto | Uso |
|---|---|---|
| `-Reason` | `manual` | `daily`, `pre-migration`, `pre-update`, `pre-restore`, `manual` |
| `-Keep` | 14 | Copias que se conservan **de ese motivo**. Solo se retiran carpetas creadas por el script (patrón exacto + `manifest.json`); una carpeta con un archivo `.keep` nunca se retira |
| `-NoPrune` | — | No aplica la retención |
| `-BackupRoot` | `C:\Users\pc\NEXARO-Backups` | Destino (fuera del repositorio) |

- **Con el backend en marcha**: `docker exec` + API de backup de SQLite (no bloquea la app; las
  transacciones sin confirmar no entran en la copia). La copia temporal dentro del volumen se borra.
- **Con el backend parado**: contenedor temporal sin red con el volumen montado **en solo lectura**.
- Tras cada copia se verifica `integrity_check` y `foreign_key_check` en un contenedor sin red.
- Resultado en `C:\Users\pc\NEXARO-Backups\backup-log.jsonl` (una línea por ejecución) y
  `last-backup.json`; si el backend está en marcha, también en `/data/backup-status.json`, que
  muestra **Administración → Operaciones** (copia «Al día», «Antigua» (> 26 h), «Falló»…).

### Antes de migrar o actualizar

Las migraciones se aplican al arrancar el backend. Antes de reconstruirlo:

```powershell
pwsh -File C:\Users\pc\NEXARO-PERSONAL-AI-\scripts\backup_nexaro.ps1 -Reason pre-update
```

(El PR #5 `fix/copia-antes-de-migrar` añade además una copia automática dentro del volumen justo
antes de aplicar migraciones; ver AUDIT_V1.md §4.)

### Copia diaria automática

Programarla modifica el Programador de tareas de Windows: **requiere tu autorización** y no se ha
hecho. El script, por defecto, solo muestra lo que haría:

```powershell
pwsh -File C:\Users\pc\NEXARO-PERSONAL-AI-\scripts\register_backup_task.ps1
```

```powershell
pwsh -File C:\Users\pc\NEXARO-PERSONAL-AI-\scripts\register_backup_task.ps1 -Register -At 03:30
```

Crea la tarea «NEXARO Backup diario» para tu usuario (sin privilegios elevados), con
`StartWhenAvailable` (si el portátil estaba apagado, se ejecuta al volver).


Con el controller activo (perfil `control`), Control Center → Backups lista las copias y comprueba
las sumas SHA-256 de cualquiera de ellas (el mismo paso 1 de `verify_backup.ps1`). La
restauración no se lanza desde el navegador: se hace con `restore_nexaro.ps1` (ver
[docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md), sección 8).

## Clave TOTP (verificación en dos pasos)

La clave que cifra los secretos TOTP **no entra en la copia**: guardada junto a la base, el cifrado
no protegería nada. Sin ella, tras restaurar en otro volumen los códigos de la app autenticadora
no valen (el acceso responde 503 y lo explica); los códigos de recuperación y las passkeys sí.

- **`totp_key_source = env`:** la clave es `IAM_TOTP_ENCRYPTION_KEY` de tu `.env`. Consérvala en tu
  gestor de contraseñas y ponla en el `.env` del equipo donde restaures.
- **`totp_key_source = file`:** vive solo en `/data/iam-totp.key`, dentro del volumen. Pásala al
  `.env` con el mismo valor, sin volver a dar de alta la app. Este comando **muestra la clave en
  pantalla**: cópiala a tu gestor de contraseñas y a `IAM_TOTP_ENCRYPTION_KEY`, y no la compartas.

  ```powershell
  docker exec nexaro-backend cat /data/iam-totp.key
  ```

**Copias anteriores al 2026-12-21:** si ya tenías `IAM_TOTP_ENCRYPTION_KEY` en el `.env`, esas copias
la contienen **en claro** en `config/env.redacted` y `container.json` (el filtro no la reconocía).
Trátalas como secretas.

**Si has perdido la clave:** entra con un código de recuperación, registra una passkey, desactiva la
app autenticadora con otro código de recuperación y vuelve a darla de alta.

## Restauración

`restore_nexaro.ps1` verifica la copia antes de escribir nada.

**Restaurar para probar (por defecto, seguro):** crea un volumen NUEVO `nexaro-restore-<fecha>` y no
toca el real.

```powershell
pwsh -File C:\Users\pc\NEXARO-PERSONAL-AI-\scripts\restore_nexaro.ps1 -Path C:\Users\pc\NEXARO-Backups\nexaro-20261124-033000-daily
```

Arranca un backend de prueba sobre él (puerto distinto, solo local) para comprobarlo:

```powershell
docker run --rm -d --name nexaro-restore-check -p 127.0.0.1:8011:8000 -v nexaro-restore-20261124-090000:/data nexaro-personal-ai-backend
```

**Restaurar de verdad (sustituir la base en uso):**

```powershell
docker stop nexaro-backend
```

```powershell
pwsh -File C:\Users\pc\NEXARO-PERSONAL-AI-\scripts\restore_nexaro.ps1 -Path C:\Users\pc\NEXARO-Backups\nexaro-20261124-033000-daily -IntoLiveVolume
```

```powershell
docker start nexaro-backend
```

Con `-IntoLiveVolume` el script hace esto, en orden (no admite `-Yes`):

1. Exige el backend parado, y también el ejecutor (`docker stop nexaro-executor`) si está en marcha.
2. Hace una copia `pre-restore` del estado actual, con los workspaces incluidos.
3. Pide que escribas `RESTAURAR`.
4. **Renombra** la base anterior a `nexaro.replaced-<fecha>.db` dentro del volumen, sin borrarla, y
   copia la restaurada.
5. Si la copia trae workspaces, **mueve** los actuales a `.replaced-<fecha>/` dentro del volumen,
   sin borrarlos; después extrae los de la copia y reaplica los permisos de M1 (0770 y 0660).

En la restauración de prueba, los workspaces van a un volumen nuevo,
`nexaro-restore-<fecha>-workspaces`. Antes de extraer nada, el archivo se inspecciona: se rechaza
cualquier entrada que salga del destino o que no sea un archivo, un directorio o un enlace. Un
enlace que apunte fuera del destino se omite, y el informe lo cuenta en `skipped`.

Si la copia es de un esquema más antiguo, el backend aplica las migraciones pendientes al arrancar.
Si es de un esquema **más nuevo** que el código (o de una rama con otra numeración de migraciones),
el backend se niega a arrancar sin modificar la base (probado en `tests/integration/test_upgrade_paths.py`).

## Prueba de restauración (obligatoria) — resultado

`scripts/test_backup_restore.ps1` hace la prueba completa en un entorno **temporal**: volúmenes y
contenedores `nexaro-bkptest-*` con la etiqueta `nexaro.test=<id>`, puertos 127.0.0.1:8091/8092,
datos sintéticos. Al terminar borra **solo** lo que creó (filtro por etiqueta y prefijo). No toca
`nexaro-personal-ai_nexaro_data`.

```powershell
docker build -t nexaro-personal-ai-backend:v1-candidate C:\Users\pc\NEXARO-PERSONAL-AI-
```

```powershell
pwsh -File C:\Users\pc\NEXARO-PERSONAL-AI-\scripts\test_backup_restore.ps1 -Image nexaro-personal-ai-backend:v1-candidate
```

Ejecutada el 2026-11-23 con la imagen construida desde esta rama (esquema v7):

| Comprobación | Resultado |
|---|---|
| Arranque del backend de origen | PASS |
| Datos sintéticos (admin, conversación con 2 mensajes, organización, documento) | PASS |
| Copia con el backend en marcha (`docker exec`) | PASS |
| Copia con el backend parado (volumen `:ro`) | PASS |
| `verify_backup.ps1` de las dos copias (SHA-256, integridad, FK, manifiesto) | PASS |
| Archivos de la copia en solo lectura | PASS |
| Copia manipulada detectada (un byte cambiado → verificación falla) | PASS |
| Restauración en un volumen nuevo | PASS |
| Negativa a restaurar sobre un volumen que ya tiene base | PASS |
| Arranque del backend sobre la copia restaurada | PASS |
| Login con la cuenta de la copia | PASS |
| Conversación y mensajes recuperados (contenido idéntico) | PASS |
| Documento recuperado | PASS |
| Limpieza: 0 contenedores y 0 volúmenes `nexaro-bkptest-*` restantes | PASS |

**Copias reales (2026-11-23):** `nexaro-20261123-154227-pre-update` (esquema v6, backend parado)
y `nexaro-20261123-154314-manual` (v7, backend en marcha), ambas «COPIA VÁLIDA». La primera destapó
un fallo que los datos sintéticos no cubrían: una base WAL cerrada limpiamente no tiene `-shm` y
SQLite no puede crearlo en un volumen de solo lectura («unable to open database file»). La copia en
frío abre ahora el origen en modo `immutable` (solo con el backend parado y el volumen `:ro`); test
de regresión en `test_backup_scripts.py`.

**Copia diaria:** tarea «NEXARO Backup diario» (03:30, retención 14) que ejecuta
`C:\Users\pc\NEXARO-v1\scripts\backup_nexaro.ps1`. Ejecución de prueba del 2026-11-23 17:15: código 0,
`nexaro-20261123-171517-daily` (esquema v13). Para quitarla:
`Unregister-ScheduledTask -TaskName 'NEXARO Backup diario'`.

**Pendiente:** la restauración con
`-IntoLiveVolume` no se ha ejecutado sobre datos reales (por diseño: solo tú debes hacerla).

## Tests automáticos

`tests/unit/test_backup_scripts.py`: copia consistente con un escritor activo, no sobrescritura,
detección de una copia corrupta, borrado limitado a sus temporales, scripts sin `down -v`/`volume rm`
(salvo la prueba, filtrada por etiqueta), destino fuera del repositorio, restauración por defecto
en volumen nuevo y sintaxis de todos los `.ps1`.

## Scripts bash anteriores (macOS)

`scripts/rebuild_backend.sh` y `scripts/prune_backups.sh` (bash, macOS) siguen existiendo para el
MacBook. `rebuild_backend.sh` depende de una copia concreta de noviembre (`BACKUP_SHA`); en Windows
usa este documento.
