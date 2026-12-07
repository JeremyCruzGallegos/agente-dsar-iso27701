# Guía del equipo: reproducir el DSAR actual

Esta guía deja una computadora del equipo con el mismo **código y corpus base** del agente DSAR en Contabo. Cada integrante usa su propia base local y sus propias claves. Los documentos PIMS representan una implementación **simulada** para el curso; los casos guía orientan, pero no crean normas.

## 1. Requisitos y código

En Windows, inicia Docker Desktop. Instala Python 3.11 o posterior y Git. Abre PowerShell en la raíz del repositorio:

```powershell
git pull origin main
git log -1 --oneline
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
docker compose up -d postgres
.\.venv\Scripts\python.exe scripts\setup.py
```

Si `.venv` ya existe, omite `py -m venv .venv`. `setup.py` crea `backend/.env` y claves locales solo si faltan; no sustituye valores existentes. `backend/.env` no se sube a Git. Para Docker local, `compose.yaml` conecta al PostgreSQL del proyecto; en el VPS se usa el esquema privado `dsar` y secretos distintos.

## 2. Iniciar el perfil rápido

El archivo versionado `compose.fast.yaml` fija los mismos límites de inferencia que usamos en Contabo: 60 tokens, contexto de 2600 caracteres, tres disposiciones y un caso guía. No contiene contraseñas.

```powershell
docker compose -f compose.yaml -f compose.fast.yaml up -d --build backend
docker compose ps
```

Si Docker tarda indefinidamente al reconstruir, se puede reutilizar la compilación local con:

```powershell
docker build --platform linux/amd64 -t agente-dsar-iso27701-backend .
docker compose -f compose.yaml -f compose.fast.yaml up -d --no-build --force-recreate backend
```

## 3. Cargar el mismo corpus base

Ejecuta desde la raíz, con el contenedor `backend` encendido:

```powershell
docker compose exec -T backend python -m flask --app app init-db
docker compose exec -T backend python -m flask --app app import-pims
docker compose exec -T backend python scripts/seed_unsa_case_guides.py
docker compose exec -T backend python scripts/import_normative_markdown.py --apply --only pol_tica_de_protecci_n_de_datos_personales_unsa.md
docker compose exec -T backend python scripts/check_ai.py
```

En una base local nueva, se esperan **37 documentos PIMS con 192 apartados**, **50 casos guía** y **una política UNSA con 22 disposiciones verificadas**: en total, **38 fuentes y 214 disposiciones**. Los importadores son idempotentes. Si ya habías cargado otros documentos, el total puede ser mayor; comprueba cuáles están activos antes de comparar respuestas. Para reproducir exactamente el corpus base del VPS, no cargues una ISO local adicional en esta base.

Los Markdown y editables sirven para la **importación**. El chat consulta las tablas PostgreSQL (`legal_sources`, `legal_provisions`, `institutional_case_guides` y registros PIMS); no relee esos archivos para responder.

## 4. Probar el chat

Abre `http://127.0.0.1:5000/agente`. La **clave del responsable** es solo el valor de `DPO_API_KEY` dentro de tu `backend/.env`, sin el nombre de la variable. No la compartas en el chat del equipo ni en capturas.

| Alcance en la página | Pregunta | Resultado esperado |
| --- | --- | --- |
| Normativa | `Un estudiante solicita acceso a sus datos personales del aula virtual. ¿Qué debe revisar la UNSA?` | `guided_record_analysis`: cita la política UNSA y muestra el caso guía `UNSA-CG-001`; distingue la guía del fundamento verificado |
| PIMS | `D20: identidad ya verificada, ¿a quién se deriva la rectificación de matrícula?` | `record_selection`: muestra el apartado y una cita del documento PIMS |
| Auditoría | `¿Qué pasaría si las observaciones presentadas en la auditoría de 2024 no fueran levantadas?` | `audit_analysis`: explica las observaciones, causas y seguimiento con los registros y D34 |
| Cualquier alcance | `me quieres` | Pide una consulta concreta y no reutiliza evidencias anteriores |

Estas consultas frecuentes responden desde los registros sin esperar a Ollama. El modo `guided_record_analysis` **no significa** que un modelo haya redactado la conclusión en ese momento. Si no hay caso guía suficientemente parecido, el alcance Normativa todavía puede llamar a Ollama y devolver `generative_rag` cuando haya respuesta válida con citas. En el VPS, esa vía sigue pendiente de resolver el rendimiento de inferencia; el modo documental rápido funciona independientemente.

Para probar también la vía generativa local, instala Ollama, ejecuta `ollama pull qwen2.5:1.5b` y mantén su servicio abierto. La página indicará si el modelo está disponible. Ollama no es necesario para las tres primeras pruebas rápidas.

## 5. Comprobar pruebas y colaboración

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q
node --test frontend\tests\agent.dom.test.cjs
```

Node.js es necesario solo para la prueba del navegador. Si una prueba del portal DPO falla por conexión local, ejecuta la prueba del chat por separado; no uses ese fallo como prueba de que el análisis DSAR dejó de funcionar.

Al recibir cambios nuevos del equipo: `git pull origin main`, reconstruye `backend` con el perfil rápido y repite el paso 3 si se agregaron documentos o guías. Los cambios de Git **no copian** automáticamente las tablas de PostgreSQL ni `backend/.env`.

El DSAR de Contabo es un servicio compartido del grupo. Cada integrante puede reproducirlo localmente; solo quien tenga acceso SSH asignado debe desplegar mediante el kit controlado. No se debe compartir la clave privada, la contraseña PostgreSQL ni el token de servicio. Para el estado de latencia y el contrato asíncrono propuesto, consulta [INFERENCIA_CONTABO_2026-12-07.md](INFERENCIA_CONTABO_2026-12-07.md).
