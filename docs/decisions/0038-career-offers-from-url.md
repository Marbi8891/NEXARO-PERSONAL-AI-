# ADR-0038: Empleo — ofertas desde su enlace

- **Estado:** Aceptada
- **Fecha:** 2026-11-30
- **Relacionada:** ADR-0037 (Career Assistant)

## Contexto

Se pidió que la IA analice ofertas a partir de su enlace, sin tener que pegar el texto. Leer una
URL desde el backend abre dos riesgos: SSRF (usar NEXARO para leer la red interna: Ollama, la red
de Docker, el router) y el incumplimiento de las condiciones de uso de portales que exigen sesión.

## Opciones

- **A. Descarga en el servidor con defensa SSRF** *(elegida)*.
- **B. Descarga en el navegador del usuario:** imposible por CORS en la práctica.
- **C. Navegador sin cabeza (Playwright) para páginas con JavaScript:** cientos de MB en la imagen,
  más superficie de ataque y saltaría protecciones de portales con login. Descartada.

## Decisión

- `POST /api/career/applications/from-url {url}` lee la página **una vez**, como un navegador sin
  sesión: no rastrea, no inicia sesión y no ejecuta JavaScript. Si la página no muestra la oferta
  (401/403/429, muro de login, contenido por JS), se pide pegar el texto.
- **SSRF:** solo http/https y puertos 80/443, sin credenciales en la URL; el nombre se resuelve y
  todas sus IP deben ser públicas y la conexión se hace **a esa IP** (httpx no vuelve a resolver;
  Host y SNI llevan el nombre y el certificado se valida contra él), así que con DNS rebinding no
  llega ni un byte a una IP interna; tras conectar se valida además la **IP real del servidor**;
  redirecciones a mano (máx. 5) validando cada salto, sin reutilizar conexiones; sin proxies del
  entorno; **plazo total** para DNS, saltos y cuerpo (`CAREER_FETCH_TIMEOUT_SECONDS`); tamaño
  máximo (`CAREER_FETCH_MAX_BYTES`) medido en la red y al descomprimir (solo gzip/deflate, con
  tope de salida: contra bombas de compresión); solo HTML o texto. Desactivable con `CAREER_URL_FETCH_ENABLED=false`. Límite de frecuencia por
  usuario (el del chat, con clave propia).
- **Extracción sin IA:** primero el `JobPosting` de schema.org (JSON-LD): título, empresa,
  ubicación, teletrabajo, jornada/contrato y salario **solo si es EUR anual**. Si no hay, el texto
  visible sin cabecera, menú, pie ni scripts.
- Se guarda el enlace que pegó el usuario (deduplicación sin descargar); si pega otro que lleva a
  la misma oferta, el duplicado se detecta por el texto.
- Tras leerla, la interfaz lanza «Extraer con IA» automáticamente. La propuesta de la IA solo
  rellena campos **vacíos**: lo leído de la página o escrito por el usuario no se sustituye.

## Trade-offs y consecuencias

- LinkedIn y portales con login o JavaScript a menudo no se podrán leer: es una limitación
  aceptada (no se saltan sus protecciones).
- El backend necesita salida a Internet (Docker la tiene por defecto). **VERIFY** en cada máquina.
- Sin dependencias nuevas (`httpx` y `html.parser` de la biblioteca estándar).
