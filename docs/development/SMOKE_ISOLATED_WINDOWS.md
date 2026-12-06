# Prueba aislada de una imagen nueva en Windows (Docker Desktop + PowerShell 7)

Objetivo: probar una imagen candidata contra el Ollama real **sin tocar** el contenedor `nexaro-backend` ni el volumen persistente `nexaro-personal-ai_nexaro_data`.

`scripts/smoke_isolated.ps1` crea un contenedor y un volumen temporales con nombre `nexaro-smoke-<fecha>-<8 hex>` y la etiqueta `nexaro.test=<mismo id>`. Al terminar borra **solo** lo que lleva esa etiqueta.

## Garantías del script

| Riesgo | Protección |
|---|---|
| Borrar un contenedor o volumen ajeno | Antes de crear nada, aborta si ya existe un contenedor o volumen con el nombre temporal. Al limpiar, borra el contenedor solo si su etiqueta es la de esta ejecución, y los volúmenes solo si llevan esa etiqueta y el prefijo `nexaro-smoke-`. |
| Dos pruebas a la vez | El id combina fecha y 8 caracteres aleatorios: dos ejecuciones nunca comparten etiqueta. |
| Escribir en un volumen ajeno | Tras crear el volumen, comprueba que lleva la etiqueta de esta ejecución. |
| Conflicto de puertos | Aborta si `127.0.0.1:<Port>` ya está en uso. Publica solo en loopback y lo verifica al final (`solo-loopback`). |
| Restos tras un fallo | Al final lista lo que quede con la etiqueta de la ejecución; no reintenta borrados. |
| Exposición | Mismo endurecimiento que `compose.yaml`: solo lectura, `cap-drop ALL`, `no-new-privileges`, límites de memoria, CPU y pids. |

## Procedimiento

Todos los comandos se ejecutan en **PowerShell 7**, desde la carpeta del repositorio (por ejemplo, `C:\Users\pc\NEXARO-main`). Ninguno borra datos persistentes.

### 1. Inventario previo, para comparar al final

```powershell
docker ps -a --format "{{.Names}}`t{{.Status}}" | Sort-Object | Set-Content "$env:TEMP\nexaro-antes-contenedores.txt"
docker volume ls -q | Sort-Object | Set-Content "$env:TEMP\nexaro-antes-volumenes.txt"
docker network ls --format "{{.Name}}" | Select-String ollama
```

La última línea muestra la red de Ollama. Por defecto el script usa `ollama-local_default`. Si la tuya tiene otro nombre, pásalo con `-Network`.

### 2. Construir la imagen candidata con una etiqueta propia

```powershell
git fetch origin
git switch <rama-a-probar>
docker build -t nexaro-personal-ai-backend:smoke-candidate .
```

Una etiqueta distinta no modifica la imagen que usa el contenedor en marcha.

### 3. Ejecutar la prueba

```powershell
pwsh -File .\scripts\smoke_isolated.ps1 -Image nexaro-personal-ai-backend:smoke-candidate -Port 8093
```

Resultado esperado: una línea `OK` por comprobación (`healthcheck-docker`, `ollama-y-modelo`, `login`, `respuesta-real-ia`, `panel-operaciones`, `healthcheck-tras-reinicio`, `persistencia-tras-reinicio`, `solo-loopback`) y al final `SMOKE AISLADO: PASS`. Con un modelo de 3B en CPU, la respuesta real puede tardar decenas de segundos.

### 4. Comprobar que no queda nada y que tus datos siguen intactos

```powershell
docker ps -a --filter "label=nexaro.test" --format "{{.Names}}"
docker volume ls -q --filter "label=nexaro.test"
Compare-Object (Get-Content "$env:TEMP\nexaro-antes-volumenes.txt") (docker volume ls -q | Sort-Object)
docker inspect -f "{{.State.Status}}" nexaro-backend
docker volume inspect -f "{{.Name}} {{.CreatedAt}}" nexaro-personal-ai_nexaro_data
```

Esperado: las dos primeras órdenes no devuelven nada, `Compare-Object` no muestra diferencias, `nexaro-backend` sigue en el estado previo y el volumen persistente existe con su fecha de creación original.

## Qué enviar si algo falla

La salida completa del paso 3 y la de los cinco comandos del paso 4. No incluyas el contenido de `.env`.

## Limpieza opcional (requiere tu decisión)

La imagen `nexaro-personal-ai-backend:smoke-candidate` queda en el equipo para reutilizarla. `docker image rm nexaro-personal-ai-backend:smoke-candidate` elimina **solo esa etiqueta**: no afecta a contenedores, volúmenes ni a la imagen en uso.
