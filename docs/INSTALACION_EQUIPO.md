# Preparar una copia local completa del agente UNSA

> Para reproducir la versión desplegada y el perfil rápido actual, sigue primero [GUIA_EQUIPO_ESTADO_ACTUAL.md](GUIA_EQUIPO_ESTADO_ACTUAL.md). Esta página conserva pasos de desarrollo anteriores y no describe el estado vigente de Contabo.

Esta guía se ejecuta **en cada computadora del equipo** después de `git pull`. Git trae código y archivos PIMS, pero no copia la base PostgreSQL, el modelo Ollama ni `backend/.env`. Usa una terminal PowerShell situada en la raíz del repositorio.

## 1. Programas necesarios

- Python 3.11 o posterior (`py --version`).
- Docker Desktop iniciado (`docker version`) para PostgreSQL; también sirve PostgreSQL 16 instalado localmente si ajustas `DATABASE_URL`.
- Ollama instalado y abierto. En Windows: `winget install --id Ollama.Ollama --exact`. Reinicia PowerShell después de instalarlo.
- Node.js solo si vas a ejecutar las pruebas del frontend; la página funciona sin instalar Node.

Descarga el modelo local una vez:

```powershell
ollama pull qwen2.5:1.5b
ollama list
```

Ollama debe permanecer en ejecución al usar el chat. No necesitas una clave de ChatGPT.

## 2. Actualizar y preparar dependencias

```powershell
git pull origin main
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
docker compose up -d postgres
```

Si ya existe `.venv`, omite `py -m venv .venv`. Espera a que PostgreSQL esté sano con `docker compose ps`.

Inicializa las tablas y genera las claves locales:

```powershell
.\.venv\Scripts\python.exe scripts\setup.py
```

Revisa `backend/.env` sin compartirlo. Con el PostgreSQL de `compose.yaml`, la conexión debe ser:

```env
DATABASE_URL=postgresql+psycopg://dsar:dsar_local@127.0.0.1:5432/dsar_agent
OLLAMA_MODEL=qwen2.5:1.5b
```

Si tu PostgreSQL usa otro puerto, usuario o contraseña, conserva tus propios valores en `DATABASE_URL`. El archivo `.env` está excluido de Git y cada integrante debe tener claves diferentes. No pegues una clave en el repositorio ni en una captura de pantalla.

## 3. Cargar los tres tipos de conocimiento

### Documentos PIMS y auditoría simulada

Desde la raíz, entra temporalmente en `backend` para que Flask encuentre su aplicación:

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m flask --app app import-pims
Pop-Location
```

Resultado esperado con esta revisión: `PIMS simulado: 37 documentos, 192 apartados.` Esta operación se puede repetir al recibir nuevos editables.

### Cincuenta casos guía UNSA

```powershell
.\.venv\Scripts\python.exe scripts\seed_unsa_case_guides.py
```

Resultado esperado: `Casos guía UNSA activos: 50.` Son orientación contextual; no son normas.

### Normativa local

La ISO/IEC 27701:2025 no se distribuye por Git. Si tienes una copia autorizada para este ejercicio, colócala en `docs/temporal/iso_iec_27701_2025_standard.md`. Después ejecuta:

```powershell
.\.venv\Scripts\python.exe scripts\import_normative_markdown.py
.\.venv\Scripts\python.exe scripts\import_normative_markdown.py --apply
.\.venv\Scripts\python.exe scripts\check_ai.py
```

El primer comando simula la carga; el segundo la aplica. Si falta la copia local de ISO, el importador indicará `AUSENTE` y las respuestas normativas no serán equivalentes a las de quien sí la tiene. Los archivos de reglamento o estatuto que el proyecto marca como no verificados permanecen fuera de los fundamentos del agente.

## 4. Iniciar y comprobar

```powershell
.\.venv\Scripts\python.exe backend\app.py
```

Abre `http://127.0.0.1:5000/agente`. La clave del formulario es el valor de `DPO_API_KEY` de `backend/.env`, **sin** `DPO_API_KEY=` ni las comillas. Selecciona **Auditoría 2024–2025** y pregunta:

> ¿Qué pasaría si las observaciones presentadas en la auditoría de 2024 no fueran levantadas?

Debe explicar las tres observaciones, sus causas e impactos posibles, el procedimiento D34 y mostrar las evidencias desplegables. Prueba también `me quieres`: debe pedir una consulta concreta y mostrar cero evidencias.

Para comprobar el cruce histórico:

> ¿Cuáles fueron las acciones y no conformidades de la auditoría de 2024 y cuántas se subsanaron en 2025?

Se esperan tres hallazgos originados en 2024, dos cierres verificados y uno en proceso. **Todo el expediente es una simulación académica**, no una auditoría real de la UNSA.

## Si algo falla

- `No module named docx` u `openpyxl`: vuelve a instalar `backend/requirements.txt` en `.venv`.
- `La base no contiene disposiciones verificadas`: verifica `DATABASE_URL` e importa la normativa autorizada.
- No aparecen 37 documentos PIMS: repite `import-pims` desde `backend`.
- No aparecen 50 casos guía: ejecuta `seed_unsa_case_guides.py`.
- Ollama no disponible: abre Ollama, ejecuta `ollama list` y confirma `OLLAMA_MODEL=qwen2.5:1.5b`.
- Error 401: copia solo el valor de `DPO_API_KEY`; reinicia Flask si cambiaste `.env`.
- La interfaz aún muestra una versión anterior: detén Flask y arráncalo de nuevo; recarga la página con `Ctrl+F5`.

La base de cada computadora es independiente. Para la futura VPS habrá que importar allí los mismos documentos y configurar secretos propios del servidor; el `git pull` por sí solo no traslada PostgreSQL ni Ollama.
