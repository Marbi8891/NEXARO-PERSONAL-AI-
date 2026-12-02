# NEXARO IDE — Desktop MVP

Primera aplicación de escritorio experimental de NEXARO IDE.

## Requisitos

- Windows 10/11.
- Node.js 20.19+ o 22.12+.
- npm.
- Windows PowerShell (powershell.exe).

## Desarrollo

Desde la raíz del repositorio:

```powershell
cd apps/desktop
npm install
npm run dev
```

## Verificaciones

```powershell
npm run check
npm test
npm run build
```

## Incluido

- Shell Electron con aislamiento de contexto y renderer sin Node.js.
- Abrir una carpeta local como workspace.
- Explorador de directorios y archivos.
- Editor CodeMirror 6 con Python, JavaScript/TypeScript, HTML, CSS, JSON y Markdown.
- Pestañas y guardado con Ctrl+S.
- Panel Git de solo lectura: estado, resumen de cambios y últimos cinco commits.
- Configuración y comprobación de salud de NEXARO AI Core en `http://127.0.0.1:8001`.
- Emparejamiento de cuenta con aprobación desde la web de NEXARO.
- Credencial de dispositivo cifrada desde Electron Main con `safeStorage`; en Windows se exige DPAPI.
- Terminal PowerShell de ejecución manual, limitada a 120 segundos y 1 MB de salida.

## Límites conocidos

- La autenticación de dispositivo permite emparejar y comprobar la identidad, pero todavía no hay chat ni streaming. Cuando la credencial caduque o sea revocada, habrá que repetir el emparejamiento.
- La credencial se cifra y descifra exclusivamente en Electron Main. El renderer solo recibe el estado de vinculación; nunca recibe el token ni el verificador.
- Si `safeStorage` no está disponible o usa el backend `basic_text`, no se permite iniciar el emparejamiento.
- «Desvincular este equipo» elimina la copia local. Para invalidar también la credencial del servidor hay que revocarla desde Ajustes → Dispositivos conectados en la web.
- La integración Git es de consulta; no permite stage, commit, checkout, push ni pull.
- La URL de Core se guarda en el directorio de datos de Electron. Solo se admite HTTP en `127.0.0.1`, sin rutas adicionales ni credenciales. La credencial de dispositivo solo se envía al Core local por loopback; el contenido del workspace no se envía.
- No incluye LSP, DAP ni instalador.
- La terminal ejecuta un comando por proceso; no es una PTY interactiva persistente.
- La terminal es una herramienta manual local. No está expuesta como shell para agentes.
- Los archivos mayores de 1 MB no se abren en el editor.
- El explorador oculta carpetas que empiezan por punto, .git y node_modules.
- No ejecutar esta versión con proyectos o archivos no confiables sin revisar primero el modelo de seguridad.

La ejecución de comandos manuales tiene los permisos del usuario de Windows. Comprueba el comando antes de ejecutarlo.

El workspace es una carpeta local de confianza del usuario, no un sandbox. No abras proyectos no confiables ni ejecutes scripts de procedencia dudosa. La terminal requiere confirmación nativa antes de cada comando.
