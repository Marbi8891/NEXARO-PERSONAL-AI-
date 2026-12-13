# ADR-0060: Perfiles de estilo persistentes para Writing

- **Estado:** Aceptada para la implementación de Writer
- **Fecha:** 2026-12-13
- **Revisa:** ADR-0034 (Natural Writing Engine: perfiles persistentes)

## Contexto

ADR-0034 permite usar hasta tres archivos propios como muestras temporales para el modo «Mi voz», pero descarta guardar perfiles de escritura. La evolución de NEXARO Writer necesita que el usuario pueda guardar preferencias explícitas y reutilizarlas sin seleccionar archivos en cada sesión.

Guardar textos de muestra completos aumentaría el volumen de datos personales y podría confundir preferencias de estilo con datos de autoría. No es necesario para este caso.

## Decisión

- Añadir `writing_style_profiles`, con propietario individual, nombre, descripción e instrucciones de estilo escritas por el usuario.
- Cada usuario puede crear hasta 20 perfiles. Nombre: 80 caracteres; descripción: 300; instrucciones: 2.000.
- SQLite y PostgreSQL mantienen el mismo esquema, restricciones e índice por propietario.
- Los perfiles son privados. Un identificador ajeno o inexistente responde 404.
- La API permite listar, crear, editar y eliminar perfiles. Los cambios se registran en auditoría sin incluir nombres, descripciones ni instrucciones.
- Natural Writing acepta opcionalmente `style_profile_id`. El servidor resuelve el perfil con el usuario autenticado y añade sus preferencias al prompt como contenido no confiable y subordinado a las reglas base.
- El perfil nunca puede cambiar reglas de seguridad, fidelidad, veracidad o preservación de datos. El delimitador se neutraliza antes de construir el prompt.
- No se almacenan muestras, documentos, texto original, resultados generados ni embeddings dentro del perfil.
- El uso de archivos como muestras temporales de «Mi voz» sigue disponible y no crea ni actualiza perfiles automáticamente.

## Alternativas descartadas

- **Guardar documentos de muestra:** innecesario para preferencias declarativas y aumenta la exposición de datos personales.
- **Guardar perfiles en Archivos:** los perfiles son configuración estructurada, no archivos de usuario.
- **Inferir automáticamente un perfil a partir de documentos:** no se hace sin una acción explícita del usuario.
- **Permitir que el perfil sustituya el prompt base:** podría debilitar las reglas de seguridad y fidelidad.

## Consecuencias

- Se añade la migración 26 para SQLite y PostgreSQL.
- Los perfiles se pueden reutilizar desde Writing y el endpoint de Natural Writing.
- La eliminación de un perfil no modifica documentos ni versiones existentes.
- La interfaz permite seleccionar, crear, actualizar y eliminar perfiles.
