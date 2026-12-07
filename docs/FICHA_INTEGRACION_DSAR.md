# Ficha de integración PIMS — DSAR

| Campo | Estado |
|---|---|
| Grupo | Derechos de titulares / DSAR |
| Responsable y contacto privado | Por completar por el grupo, fuera del repositorio si es dato personal |
| ID registrado en el orquestador | `dsar` |
| Repositorio | `https://github.com/JeremyCruzGallegos/agente-dsar-iso27701` |
| Rama | `main` actualmente; SHA exacto del commit entregado pendiente |
| Imagen OCI y digest | `pims/dsar:publish` linux/amd64 construida localmente; digest publicado pendiente |
| Estado | Prueba Docker local completada; contrato central y despliegue pendientes; no integrado |

## API y contrato

- HTTP 1.0 con adaptador `dsar` previsto; `POST /api/case-analysis`, puerto interno 5000, servicio Docker `dsar` en el Compose para PIMS.
- Entrada ficticia: `{"case":"Un estudiante pide acceso a sus datos de matrícula","scope":"pims","history":[]}`.
- Salida: `{"status":"success","data":{"answer":"...","evidence":[],"citations":[],"mode":"..."}}`; el contenido real depende del corpus importado y de Ollama. No se afirma que el ejemplo sea una respuesta completa.
- Autenticación: `Authorization: Bearer` o `X-API-Key` con `SERVICE_API_KEY`, transmitida por canal interno autorizado; HTTP 401 si falta o no coincide. El token recibido no se guarda en el repositorio.
- `GET /api/health` verifica base de datos y tablas. El análisis escribe un evento de auditoría; no tiene clave de idempotencia propia para ese evento. No modifica casos ni cierra hallazgos.
- Timeout de Ollama local: 120 s configurables; Gunicorn: 150 s. Falta coordinar timeout del orquestador.

## Despliegue y datos

- Imagen Docker linux/amd64 construida y contenedor saludable incluso con raíz de solo lectura. Proceso con UID 10001 sin privilegios y PostgreSQL client 17. Archivo `docker save` de unos 105 MB; digest publicable pendiente.
- Dependencias: Python 3.11, Flask, SQLAlchemy, psycopg 3, Gunicorn, PostgreSQL; Ollama para generación. No GPU para API. Requisitos aproximados sin medición central: 1 vCPU, 512 MiB–1 GiB API; inferencia separada con 1 vCPU y 2,5 GiB según el delegado.
- PostgreSQL central: `pims-postgres:5432/pims`, usuario `pims_dsar`, esquema `dsar`, `DB_SCHEMA=dsar`, red `pims_backend`. Contraseña recibida por conversación, sin guardar; **conexión efectiva aún no probada**. Job inicial propuesto: `/app/pims-db-check` y luego `/app/pims-migrate` bajo el mecanismo restringido, tras revisión y respaldo. Reversión: imagen anterior y restauración coordinada del esquema cuando corresponda.
- Datos tratados: solicitudes DSAR, identificadores, posibles datos personales y eventos de auditoría. No usar datos reales en pruebas de integración.
- Persistencia: PostgreSQL para estado; `/data` del kit para documentos y respaldos. La copia local ISO no se incluye en la imagen.

## Evidencias y pendientes

- Suite Python después de la adaptación del kit: 139 pruebas correctas en Windows y 139 dentro de la imagen final. CI del commit final pendiente.
- Pruebas del contrato local y de esquema añadidas en `backend/tests/test_pims_runtime.py`.
- Base local: `GET /api/health` HTTP 200. Caso ficticio de acceso a datos de matrícula: HTTP 200, `mode=document_selection`, 5 evidencias y respuesta presente en 5,4 s. La prueba no acredita el adaptador central.
- Docker local: 37 documentos PIMS, 192 apartados y 50 casos guía cargados; caso ficticio desde el contenedor HTTP 200, `mode=document_selection`, 5 evidencias y respuesta presente.
- Ollama local accesible desde Docker: `GET /api/agent/status` HTTP 200, `ready=true`, modelo `qwen2.5:1.5b`.
- Contrato Bearer local: consulta ficticia HTTP 200 con 5 evidencias; token incorrecto HTTP 401. No se usó el token central en esta prueba.
- Diagnóstico PostgreSQL de solo lectura `scripts/check_pims_db.py`: correcto en Docker local (`schema_matches=true`, USAGE/CREATE=true). Falta ejecutarlo en el contenedor del VPS.
- Kit: `pims-db-check`, `pims-migrate`, `pims-import`, `pims-backup`, `pims-restore` integrados. Prueba con rol limitado sobre PostgreSQL 17 temporal: migración, importación, respaldo y restauración correctos; política UNSA con 22 disposiciones verificadas e IDs conservados tras repetir migración. Consulta normativa ficticia: `generative_rag`, 5 evidencias, una cita.
- `compose.pims.example.yaml` define `dsar` en las redes externas `pims_backend` y `pims-dsar-inferencia`, con `ollama-dsar:11434` y `qwen2.5:1.5b`, sin publicar puertos ni almacenar secretos. La conectividad central no se ha probado.
- Panel central: acceso de la cuenta DSAR verificado por HTTPS con HTTP 200 el 7 de diciembre de 2026. Es una cuenta `viewer`; esta prueba no otorga conexión a PostgreSQL ni permisos de despliegue.
- Catálogo central DSAR consultado el 7 de diciembre de 2026: adaptador `adaptador_http` implementado, contrato `1.0`, `configurado=false`, `state=not_configured`, `conectividad=sin_configurar`, `interfaz_url=null`, `contract_validated=false`. El orquestador registra `source_commit=a9420a4839c2d86d546c3eec1f796478ae6d1017`, anterior a los cambios locales de esta ficha. No hubo llamada del orquestador al contenedor.
- SSH delegado: usuario `pimsdep-dsar`, host `77.216.205.19`, puerto 22, directorio `/opt/pims/agentes/dsar`. Huella ED25519 confirmada y autenticación por clave completada. Comandos SSH, SFTP y SCP clásico no permitieron transferir; sin despliegue remoto.
- El comando SSH `status` ahora responde `{"agent":"dsar","running":false,"digest":null}`: mecanismo habilitado, sin contenedor DSAR real. Pendiente corrección de rollback y retiro del contenedor sintético por el administrador antes de desplegar.
- El delegado anunció un mecanismo restringido desarrollado localmente para transferir, desplegar, migrar, respaldar y revertir; aún no instalado ni validado en Contabo. La URL y token del orquestador están preparados, pendientes de recarga y prueba funcional.
- CI existente: `.github/workflows/tests.yml`; resultado del commit final pendiente.
- Medición de recursos, conexión a credencial técnica propia, prueba de Ollama desde el contenedor VPS y prueba real del adaptador del orquestador: pendientes.
- No hay contraseña, token, `.env`, datos reales ni dump de producción en esta ficha.

Procedimiento reproducible y límites: [INTEGRACION_PIMS_VPS.md](INTEGRACION_PIMS_VPS.md).
