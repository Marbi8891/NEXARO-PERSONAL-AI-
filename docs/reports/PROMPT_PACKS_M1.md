# Prompt Packs M1

Estado: implementación en revisión. Alcance asociado a ADR-0053.

## Modelo

- Los ocho packs oficiales se definen en `products/personal_ai/catalogue/packs.json`. Agrupan los 100 prompts actuales por categoría mediante sus identificadores estables del catálogo; el contenido no se duplica en el repositorio.
- Al exportar un pack oficial, NEXARO resuelve esos identificadores y genera un manifiesto portable con snapshots completos.
- Los packs de organización se guardan como snapshots versionados. Crear un pack no mueve ni modifica los prompts de origen.
- El manifiesto usa `schema_version: 1.0`, un identificador estable, versión SemVer y entre 1 y 100 prompts.
- La importación valida tamaño, metadatos, variables y plantillas con las reglas actuales de Prompt Library. Una misma combinación de identificador y versión no se puede importar dos veces en una organización.
- La instalación queda registrada por organización, identificador y versión. Repetirla devuelve el resultado previo sin duplicar prompts.
- Los conflictos de nombre requieren elegir explícitamente `skip` o `duplicate` antes de instalar. La primera opción omite el prompt; la segunda crea una copia con sufijo. No hay sobrescritura automática.

## API

| Método | Ruta | Función |
|---|---|---|
| GET | `/api/prompt-catalogue/packs` | Lista los packs oficiales |
| GET | `/api/prompt-catalogue/packs/{pack_id}/export` | Exporta el manifiesto portable de un pack oficial |
| POST | `/api/organizations/{org}/prompts/packs/official/{pack_id}/install` | Instala un pack oficial |
| GET | `/api/organizations/{org}/prompts/packs` | Lista packs de la organización |
| POST | `/api/organizations/{org}/prompts/packs` | Crea un pack desde prompts existentes |
| GET | `/api/organizations/{org}/prompts/packs/{pack_id}/export` | Exporta el manifiesto |
| POST | `/api/organizations/{org}/prompts/packs/import` | Importa un manifiesto |
| POST | `/api/organizations/{org}/prompts/packs/{pack_id}/{version}/install` | Instala una versión importada |

Las escrituras exigen el permiso existente `prompts:write`, validación de Origin y registro de auditoría. La lectura usa `prompts:read`. Los datos persistidos quedan aislados por organización en SQLite y el DDL PostgreSQL aplica RLS.

## Persistencia y límites

La migración `0026_prompt_packs` crea `prompt_packs` y `prompt_pack_installs` en ambos dialectos. El runtime de la API continúa usando el adaptador SQLite existente; añadir DDL PostgreSQL no implica que la aplicación ya ejecute sobre PostgreSQL.

M1 no implementa edición de packs, borrado, interfaz frontend específica, Workflow Builder ni ejecución de workflows. Los prompts instalados siguen usando el chat normal y sus controles actuales.
