# ADR-0040: Hardening de seguridad de noviembre de 2026

- **Estado:** Aceptada
- **Fecha:** 2026-11-30
- **Informe:** `docs/security/HARDENING_2026-11-30.md`

## Contexto

Auditoría de seguridad completa sobre `main` (`8c467db`). No se verificó ningún hallazgo Critical
ni High: los controles de autenticación, aislamiento, SQL, XSS, subida de archivos y SSRF ya
estaban implementados y probados. Sí aparecieron tres puntos donde la seguridad dependía de que
nadie se equivocara en el futuro, y uno de configuración que dejaba controles sin efecto en Docker.

## Decisiones

1. **CSRF en dos capas.** Además de `validate_origin` en cada ruta, un filtro global rechaza con
   403 todo POST/PUT/PATCH/DELETE en `/api/` sin un `Origin` de `ALLOWED_ORIGINS`. `/api/v1`
   queda fuera porque se autentica con clave de API (Bearer), sin cookies. Un test recorre todas
   las rutas y comprueba las dos capas.
2. **Configuración de seguridad en Docker.** `compose.yaml` pasa al contenedor `NEXARO_ENV`, los
   límites de peticiones, concurrencia, tamaños y entrada/salida del modelo, y el nivel de log,
   con los mismos valores por defecto que `Settings` (lo comprueba un test). Las variables de la
   nube **no** se pasan: el despliegue con Compose es solo local.
   *No se usa `env_file` con todo el `.env`*: activaría de golpe variables que hoy se ignoran.
3. **Cadena de suministro.** Acciones de GitHub fijadas por SHA (con la versión en un
   comentario) y Dependabot semanal para acciones, pip, la imagen base y las herramientas de test.

## Consecuencias

- Con `NEXARO_ENV=production` en el `.env`, el contenedor ahora **se niega a arrancar** si
  `COOKIE_SECURE` no es `true` o algún origen no es `https://`. Es el comportamiento buscado, pero
  hay que revisar el `.env` antes de actualizar.
- Una petición que cambia estado sin `Origin` (p. ej. un script con cookie) recibe 403. Los
  scripts del repositorio ya enviaban `Origin`.
- Actualizar una acción de GitHub requiere cambiar el SHA (Dependabot lo propone).
