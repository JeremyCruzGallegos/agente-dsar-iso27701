# Integración del agente DSAR al PIMS central

> **Estado vigente:** DSAR está desplegado en Contabo y dispone de un modo rápido basado en registros. Para instalación del equipo y pruebas actuales usa [GUIA_EQUIPO_ESTADO_ACTUAL.md](GUIA_EQUIPO_ESTADO_ACTUAL.md); para tiempos y aceptación central usa [INFERENCIA_CONTABO_2026-12-07.md](INFERENCIA_CONTABO_2026-12-07.md). Las notas históricas siguientes describen preparativos anteriores al despliegue.

Estado: **pruebas locales en Docker completadas; integración central pendiente**. Esta guía adapta el agente propio al kit PIMS del 6 de diciembre de 2026. El catálogo central confirma el ID `dsar` y un adaptador HTTP implementado, pero informa `configurado=false` y `contract_validated=false` al 7 de diciembre de 2026. El administrador debe configurar la URL interna, la credencial de servicio, el esquema y los recursos antes de desplegar. El panel web no entrega credenciales de base de datos ni permisos de despliegue. El acceso de la cuenta DSAR al panel se comprobó sin guardar su contraseña.

## Contrato del agente

| Elemento | Valor |
|---|---|
| Protocolo y adaptador previsto | HTTP; adaptador `dsar` del orquestador, pendiente de prueba real |
| Operación | `POST /api/case-analysis` |
| Entrada | JSON con `case` (pregunta), `scope` (`normativa`, `pims` o `registros`) y `history` (lista opcional) |
| Autenticación | `Authorization: Bearer <token>` o `X-API-Key` con el valor de `SERVICE_API_KEY`; la clave no se entrega al navegador |
| Salida | `status: success`, `data.answer`, `data.evidence`, `data.citations`, `data.mode` |
| Salud | `GET /api/health`; responde 200 solo si PostgreSQL y las tablas operativas están disponibles |
| Puerto interno | 5000/TCP; **sin publicación pública** en Contabo |
| Escrituras | El análisis registra un evento de auditoría. No resuelve ni cierra solicitudes automáticamente. |
| Tiempo | Ollama puede esperar hasta `OLLAMA_TIMEOUT_SECONDS` (120 s por defecto); Gunicorn espera 150 s. El timeout del orquestador debe acordarse con el administrador. |

La respuesta `mode` puede indicar recuperación o una respuesta sin IA cuando Ollama no esté disponible. Esto se debe mostrar como limitación, no como una conclusión generativa. El delegado confirmó para DSAR `OLLAMA_BASE_URL=http://ollama-dsar:11434` y `OLLAMA_MODEL=qwen2.5:1.5b` en la red externa `pims-dsar-inferencia`. Comunicó 1 vCPU y 2,5 GiB de RAM para el servicio de inferencia. La conectividad y el rendimiento reales desde el contenedor DSAR se verificarán después del despliegue.

Para responder al delegado: **puerto interno `5000`, servicio Docker `dsar` en [compose.pims.example.yaml](../compose.pims.example.yaml), variable `SERVICE_API_KEY` para recibir el token Bearer**. El Compose de desarrollo sigue llamando `backend` a su servicio; no se cambia para no romper los comandos locales existentes. El token técnico se recibe por variable de entorno y nunca se incluye en la imagen.

## Prueba local reproducible

Desde la raíz del repositorio, con Python 3.11, Docker Engine activo y PostgreSQL de prueba local:

```powershell
docker compose up -d --wait postgres
.\.venv\Scripts\python.exe scripts/setup.py
.\.venv\Scripts\python.exe scripts/seed_unsa_case_guides.py
docker compose build backend
docker compose up -d backend
docker compose ps
curl.exe http://127.0.0.1:5000/api/health
```

Si no existe `.venv`, crearla con `py -3.11 -m venv .venv` e instalar ` .\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt`. `scripts/setup.py` crea `backend/.env` con claves locales si hace falta; no publicar ese archivo. Para cargar los documentos PIMS ficticios del repositorio, ejecutar `docker compose exec backend python -m flask --app app import-pims`. La importación usa `docs/pims/catalogo.json` y los archivos editables incluidos. Las disposiciones normativas adicionales deben cargarse mediante el flujo documentado en [BASE_DE_DATOS_NORMATIVA.md](BASE_DE_DATOS_NORMATIVA.md); la copia local ISO excluida no viaja en la imagen.

El Compose local intenta llegar a Ollama del anfitrión mediante `host.docker.internal:11434`. Si el servicio no es accesible desde Docker, ajustar `DSAR_DOCKER_OLLAMA_URL` a una dirección autorizada y comprobar `GET /api/agent/status` con clave DPO. En Contabo la URL la define el administrador; no copiar la dirección local.

Prueba de la operación real (sustituir la clave local sin imprimirla en capturas):

```powershell
$serviceKey = (Select-String -Path backend/.env -Pattern '^SERVICE_API_KEY=').Line.Split('=',2)[1].Trim('"')
$body = '{"case":"Un estudiante solicita acceso a sus datos de matrícula. ¿Qué debe revisar la UNSA?","scope":"pims","history":[]}'
Invoke-RestMethod -Uri http://127.0.0.1:5000/api/case-analysis -Method Post -Headers @{'X-API-Key'=$serviceKey} -ContentType 'application/json; charset=utf-8' -Body $body
Remove-Variable serviceKey
```

Probar además ausencia de clave (HTTP 401), entrada vacía (HTTP 422), dependencia Ollama apagada y reinicio del contenedor. Registrar solo respuestas depuradas, nunca claves ni datos personales. Para la suite: `.\.venv\Scripts\python.exe -m pytest backend/tests -q`. La CI existente ejecuta pruebas Python, frontend y Docker en GitHub Actions.

## PostgreSQL central: esquema y carga

En producción se exige `DB_SCHEMA=dsar` y una `DATABASE_URL` facilitada por el administrador para una **identidad técnica propia**. La conexión fija `search_path=dsar`, sin `public` de respaldo. `init-db` verifica `current_schema()` antes de crear tablas; falla si el esquema no existe o no está accesible. El contenedor **no ejecuta migraciones al arrancar**. Tampoco crea roles, esquemas ni permisos globales.

El administrador crea el esquema y otorga permisos mínimos a la identidad DSAR. El kit ejecuta los hooks del contenedor como jobs controlados. Antes de migrar, el diagnóstico es:

```text
/app/pims-db-check
```

Ese diagnóstico es de solo lectura y verifica que el rol no sea privilegiado y solo tenga CREATE en su esquema. El diagnóstico alternativo `python scripts/check_pims_db.py` muestra base, usuario y esquema sin imprimir la URL ni la contraseña. Con la migración y el contenido aprobados, el job controlado ejecuta:

```text
/app/pims-migrate
```

`pims-migrate` llama a `init-db`, `import-pims`, la carga de 50 casos guía y la importación selectiva de la política UNSA ya marcada como verificada (22 disposiciones). La copia local ISO no entra en la imagen. La importación normativa conserva los IDs de disposiciones existentes. No usar `seed-demo` con titulares ficticios en producción. Para datos ya existentes en el PostgreSQL local, el traslado al esquema central requiere inventario y revisión de fuente, titularidad, datos personales y vigencia; no se debe copiar un dump completo. Más detalles y resultados de prueba en [KIT_DESPLIEGUE_DSAR.md](KIT_DESPLIEGUE_DSAR.md).

Parámetros técnicos recibidos para el VPS: host interno `pims-postgres`, puerto `5432`, base `pims`, esquema `dsar`, usuario PostgreSQL `pims_dsar` y red `pims_backend`. La contraseña entregada y el token de servicio no se escriben en esta guía ni en `.env.example`. El administrador debe preparar una `DATABASE_URL` de psycopg válida y un archivo de secretos fuera del repositorio; su ruta se entrega como `DSAR_ENV_FILE` al Compose de ejemplo. Además del token y la URL, el entorno de producción necesita `DPO_API_KEY` y `AUDIT_HASH_KEY` propios. **La conectividad y los permisos efectivos del usuario PostgreSQL aún no se probaron** desde el contenedor del VPS.

Acceso SSH comunicado: `pimsdep-dsar@77.216.205.19:22`, directorio asignado `/opt/pims/agentes/dsar`, clave pública DSAR autorizada. La huella ED25519 presentada por el servidor coincidió con la confirmada por el delegado (`SHA256:329U7PknO9CNxwQ5hcVzq6GxfYaTu3j3hMH+DOm3m9U`) y la clave DSAR fue aceptada. **La cuenta no permite todavía ejecutar comandos ni transferir archivos**: SSH devuelve `DENEGADO: operación no habilitada`, SFTP falla antes de abrir el subsistema y SCP clásico devuelve `protocol error: bad mode`. No se transfirió ningún archivo ni se desplegó el agente. El delegado informó que ya desarrolló localmente un mecanismo de transferencia, despliegue, migraciones, respaldo y reversión, pero falta instalarlo y validarlo en Contabo. Hasta entonces, la restricción sigue vigente. La clave privada permanece fuera del repositorio.

**Inventario de tablas propias:** `data_subjects`, `dsar_requests`, `request_submissions`, `audit_logs`, `retention_policies`, `legal_sources`, `legal_provisions`, `legal_relations`, `institutional_case_guides`, `pims_headers` y `pims_origins`. La ruta de inicialización usa `create_all`: crea faltantes pero no altera tablas existentes. Una actualización futura del modelo requiere una migración SQL revisada, con respaldo y reversión. Para revertir una primera instalación, detener el agente y restaurar el respaldo del esquema; no ejecutar `DROP SCHEMA` de forma automática.

## Contenedor, recursos y límites

El Dockerfile usa Python 3.11, UID 10001 sin privilegios, Gunicorn con un proceso y cuatro hilos, puerto 5000 y healthcheck real. No monta el socket Docker ni publica puertos en producción. El `compose.yaml` actual es **solo local**: incluye PostgreSQL y n8n de prueba, usa credenciales de demostración y publica servicios únicamente en `127.0.0.1`. No se copia tal cual al VPS. [compose.pims.example.yaml](../compose.pims.example.yaml) conecta `dsar` a `pims_backend` y `pims-dsar-inferencia`, sin publicar el puerto 5000.

CPU, memoria, disco, tiempo de respuesta y tamaño del corpus **no están medidos en el VPS**. Para la ficha se propone inicialmente 1 vCPU y 512 MiB a 1 GiB para la API **sin Ollama en el mismo contenedor**, sujeto a medición T12. El delegado asignó al servicio de inferencia separado 1 vCPU y 2,5 GiB de RAM y descargó `qwen2.5:1.5b`; estos recursos no son el límite de la API DSAR. El estado del agente reside en PostgreSQL; el kit monta `/data` para documentos, temporales de Gunicorn y respaldos. El corpus editable se incluye en la imagen solo para la carga inicial; después la consulta se hace contra la base de datos. El archivo local de ISO 27701 se excluye del contexto Docker.

## Pendientes con el administrador

1. Registrar la URL interna `http://dsar:5000` y el token de servicio en el orquestador; probar el adaptador HTTP `dsar` de contrato `1.0` con una llamada real de ensayo. El catálogo confirma su existencia, no su operación.
2. Comprobar permisos efectivos del usuario `pims_dsar` en el esquema `dsar` desde el contenedor; las credenciales se recibieron, pero no se ha probado la conexión interna.
3. Verificar desde `dsar` el acceso a `ollama-dsar:11434`, el modelo `qwen2.5:1.5b`, la latencia con 1 vCPU y el timeout permitido por el orquestador.
4. Revisar migración inicial, datos del corpus, respaldo, privacidad y métricas de recursos; probar acceso autorizado y denegado en la red privada.
5. Habilitar en Contabo el mecanismo restringido de publicación. El comando `status` autenticó a `pimsdep-dsar` pero respondió «Despliegue: no habilitado»; no publicar hasta que cambie ese estado y el administrador confirme el procedimiento.

La [ficha de entrega](FICHA_INTEGRACION_DSAR.md) registra el estado real. El repositorio y esta guía no contienen credenciales de Contabo.
