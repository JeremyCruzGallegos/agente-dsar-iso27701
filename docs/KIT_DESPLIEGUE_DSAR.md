# Adaptación del kit de despliegue DSAR

El kit recibido el 7 de diciembre de 2026 aportó herramientas de publicación y ejemplos de hooks. Se incorporaron al agente los hooks `pims-db-check`, `pims-migrate`, `pims-import`, `pims-backup`, `pims-restore` y el helper `pims_postgres.py`. El código ejecutable se revisó y ajustó al esquema propio antes de usarlo; las herramientas administrativas del kit permanecen fuera del repositorio DSAR.

## Qué hace la imagen

- Imagen `linux/amd64`, Python 3.11 sobre Debian 13, PostgreSQL client 17, UID/GID 10001, puerto interno 5000, sin secretos ni copia local de ISO en la imagen.
- El servidor arranca sin migrar y funciona con raíz de solo lectura y `/data` escribible. `pims-migrate` es un job explícito: inicializa las tablas de `dsar`, importa 37 documentos PIMS (192 apartados), carga 50 casos guía y la política UNSA revisada (22 disposiciones verificadas). Repetirlo conserva los IDs de esas disposiciones.
- `pims-db-check` verifica que el rol no sea privilegiado y que CREATE pertenezca solo al esquema propio. Los hooks usan `DB_SCHEMA` para fijar `PGOPTIONS=-c search_path=dsar` en el cliente PostgreSQL.
- `pims-backup` genera un dump personalizado de su propio esquema. `pims-restore` solo admite archivos `.dump` bajo `/data`, excluye la creación del esquema y restaura los objetos contenidos en una transacción. El respaldo y la restauración se probaron en PostgreSQL 17 de ensayo.
- `pims-import` acepta un documento en `/data` con ficha `.metadata.json`; una fuente nueva entra como borrador y no participa en respuestas hasta tener estado activo y apartados verificados por el equipo.

## Pruebas locales realizadas

- 139 pruebas Python correctas; imagen construida con `--platform linux/amd64` y cliente `psql 17.12`.
- Imagen de unos 105 MB en archivo `docker save`, inferior al límite de 512 MiB del kit.
- Contenedor de prueba con raíz de solo lectura: `GET /api/health` HTTP 200 y healthcheck Docker saludable.
- PostgreSQL 17 temporal con rol limitado: `pims-db-check` correcto; migración repetida sin duplicar registros; respaldo y restauración correctos; después de restaurar quedaron 37 fuentes PIMS y 50 guías.
- Consulta ficticia `scope=normativa` sobre la política UNSA: HTTP 200, modo `generative_rag`, 5 evidencias y una cita. `scope=pims` conserva el modo `document_selection` y 5 evidencias.
- El servidor de ensayo y el esquema temporal del PostgreSQL local se retiraron tras las pruebas.

## Estado en Contabo

El 7 de diciembre, `ssh -T pimsdep-dsar@77.216.205.19 status` autenticó la clave DSAR y respondió `{"agent":"dsar","running":false,"digest":null}`: el mecanismo restringido ya está habilitado y todavía no hay contenedor DSAR real. Por ahora no se publicaron imagen, proyecto ni datos en el VPS. El delegado está corrigiendo rollback y retirando su contenedor sintético; esperar su confirmación antes de `deploy`. Después debe recargar y probar el orquestador; aún no existe aceptación funcional central.

La aceptación descrita en el kit exige `generative_rag`. Ese modo se obtiene con consultas de alcance `normativa` y evidencia verificada, como se comprobó localmente. Las consultas de procedimientos PIMS usan legítimamente `document_selection`; la prueba central debe enviar un caso y alcance adecuados, o aceptar ambos modos según la operación que pretende validar.

## Precauciones con las herramientas externas

- El `tools/transferir.py` original recorre archivos locales fuera del control de Git y **podría subir la copia local de ISO**, que está excluida del repositorio. No usarlo sin un filtro de archivos aprobados.
- `tools/datos.py` del kit DSAR importa `validar_despliegue` desde el paquete administrativo general, que no viene dentro de este tar. Pedir el helper completo o corregido antes de utilizar la carga de datos.
- `tools/publicar.py` llama a `ssh` sin seleccionar nuestra clave con nombre específico. Antes de publicar hay que configurar `ssh-agent` o una entrada SSH propia, sin copiar la clave privada al repositorio.
- En esta computadora `ssh-agent` está deshabilitado y el usuario de las herramientas no puede activarlo; el dueño debe iniciarlo una vez en PowerShell como administrador y cargar la clave con `ssh-add` en su sesión. No se escribe la passphrase en scripts.
- El mecanismo autentica al publicador y al archivo, pero el propio kit indica que esto no demuestra qué commit exacto produjo la imagen. Entregar por separado el SHA de Git probado y el digest de imagen publicado.

El [Compose de referencia para PIMS](../compose.pims.example.yaml) usa las redes `pims_backend` y `pims-dsar-inferencia`, `OLLAMA_BASE_URL=http://ollama-dsar:11434` y `OLLAMA_MODEL=qwen2.5:1.5b`. Las credenciales se inyectan desde un archivo externo al repositorio mediante `DSAR_ENV_FILE` o el mecanismo de secretos del administrador.
