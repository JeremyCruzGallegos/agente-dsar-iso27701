# Auditoría interna simulada de matrícula · entrega 3

**Pregunta de exposición.** De las tres no conformidades detectadas en 2024, dos tienen cierre verificado en 2025. NC-2024-01 se cerró tras cotejar dos acuses con resultado de acreditación. NC-2024-02 se cerró tras contrastar dos comunicaciones con sus constancias. NC-2024-03 seguía en proceso. NC-2025-01 se detectó por primera vez en 2025 y quedó abierta. Son ejercicios retrospectivos con roles y muestras ficticias. D11, D20 y D34 aportan los criterios locales. El cotejo de referencias ISO con material autorizado y las aprobaciones institucionales siguen pendientes.

### Expediente y matriz de entrega

| Documento o requisito | Dónde se almacena | Uso en el agente y en la exposición | Pregunta o prueba |
|---|---|---|---|
| Programa bienal | [AUD-PROG](auditoria/AUD-PROG.md) | Calendario, responsables, alcance y criterios | Abrir la cabecera y el §1 en Documentos y registros |
| Planes anuales | [2024](auditoria/AUD-PLAN-2024.md), [2025](auditoria/AUD-PLAN-2025.md) | Relacionar trabajo de campo y muestra de cada ejercicio | ¿Qué prevé AUD-PLAN-2025 para el trabajo de campo? |
| Resultados | [2024](auditoria/AUD-RES-2024.md), [2025](auditoria/AUD-RES-2025.md) | Revisar detección, actuaciones y conclusión del auditor simulado | Abrir el apartado Actuaciones |
| Avance | [2024](auditoria/AUD-AVA-2024.md), [2025](auditoria/AUD-AVA-2025.md) | El editable documenta el corte. El panel añade el balance calculado desde las filas persistidas | ¿Cuál fue el avance de cada auditoría? |
| Registro de origen | [AUD-REG-2024.xlsx](auditoria/AUD-REG-2024.xlsx) | Una fila por no conformidad, identificada por código, hoja y número de fila | ¿Cuáles fueron las no conformidades de la auditoría de 2024? |
| Seguimiento | [AUD-REG-2025.xlsx](auditoria/AUD-REG-2025.xlsx) | Estado, acción, dueño, plazo y verificación. El primer corte donde aparece un código fija su cohorte | ¿Cuántas no conformidades de 2024 se subsanaron en 2025? ¿Quién responde por las pendientes? |
| Comprobantes ficticios | [AUD-EV-1](auditoria/AUD-EV-1.md), [AUD-EV-2](auditoria/AUD-EV-2.md) | Enlazar el código del comprobante y el del hallazgo; comprobar la muestra y la fecha | ¿Qué acción se tomó para cada hallazgo cerrado y con qué evidencia se verificó? |
| Alta y apertura del editable | Panel DPO, `/api/documents`, tablas de procedencia y apartados | Subir, listar, consultar y abrir una cita que contenga un dato único | [Pruebas de los tres formatos](../../backend/tests/test_audit_documents.py), [recorrido Edge](../../scripts/demo_entrega3.cjs) |
| Migración y repetición | [Importación observada](evidencias-auditoria-v1/importacion.json) | Conservación de ticket, códigos e ID de los apartados de la revisión anterior. Instalación limpia en otra base PostgreSQL | [Lanzador de prueba](../../scripts/demo_entrega3.py) |
| Chat y tramitación DSAR | [Consultas e indicadores de interfaz](evidencias-auditoria-v1/interfaz.json), [constancia](evidencias-auditoria-v1/oposicion.pdf) | D30, comparación de riesgos, plazo general, identidad, oposición y consulta sin modelo | Las seis preguntas de auditoría están incluidas en la misma corrida |
| Coordinación y revisión | [Minuta](coordinacion-entrega3.md) | Registrar únicamente acuerdos reales con sus evidencias | Continúan pendientes las confirmaciones de los grupos |

### Arquitectura ejecutada

```mermaid
flowchart TD
    DPO["Panel DPO"] -->|POST /api/documents| Import["Validación y extracción"]
    Demo["setup.py --demo y catálogo"] --> Import
    Import --> PG[("PostgreSQL")]
    Chat["Chat del agente"] -->|POST /api/case-analysis| Router["Análisis del caso"]
    Router --> Text["Recuperación por términos ponderados"]
    Router --> Audit["Consulta de cortes y cruce por código"]
    PG --> Text
    PG --> Audit
    Text --> Model["Ollama local"]
    Audit --> Model
    Audit --> View["Respuesta y citas"]
    Text --> View
    Model --> View
    View -->|GET /api/documents/id| Doc["Cabecera y apartado citado"]
    DPO -->|GET /api/documents| Doc
    PG --> Doc
```

- `frontend/dpo.js` envía el formulario multipart autenticado a `backend/dsar_api/api/documents.py`. `services/pims_import.py` extrae encabezados y tablas Word, filas Excel o apartados Markdown. Guarda la cabecera y la huella de contenido en `pims_headers`, los apartados en `legal_provisions` y su localización en `pims_origins`. Las cargas del panel conservan el texto y las filas extraídos; el catálogo conserva los editables originales del curso. Los archivos recibidos para extracción son temporales.
- `services/legal_search.py` pondera la coincidencia de términos en el código, título, tema y texto. `services/case_service.py` elige el recorrido. La skill [analizar-caso-normativo](../../skills/analizar-caso-normativo/SKILL.md) aporta instrucciones al análisis normativo con hechos, historial y evidencia como entrada, y conclusiones con citas como salida. Los límites y las citas se prueban en `backend/tests/test_case_analysis.py`.
- La capacidad de auditoría se ejecuta en `services/audit_findings.py`. Recibe la pregunta y lee registros y actas persistidos. Para contar un cierre verifica estado, fecha, registro de seguimiento en el corte y acta del mismo código. El primer año observado delimita la cohorte. `llm_service.select_passages` permite al modelo seleccionar explicaciones fundamentadas. El cómputo se mantiene cuando Ollama se abstiene o falla. La interfaz distingue ambos modos. La regresión cambia un estado y marca otra fila como cerrada sin acta para comprobar la exclusión.
- `frontend/agent.js` conserva los identificadores de documento y apartado de cada cita. `frontend/documents.js` presenta cabecera y secciones o filas de la matriz y marca el apartado citado. La autorización se vuelve a comprobar al abrirlo.

### Demostración manual

1. Instala las dependencias y arranca PostgreSQL y Ollama. Desde la raíz, inicia la aplicación con los comandos de tu plataforma.
2. En `/dpo`, autentícate con la clave DPO local y abre **Documentos y registros**. Selecciona **AUD-REG-2025**. Muestra los responsables y las fechas de verificación.
3. Guarda un archivo Markdown que contenga el encabezado `## 1. Muestra` y debajo la oración «El testigo se llama azurquince». Sube el archivo como procedimiento con código **MUESTRA-01**, título, versión, año, fecha, responsable y estado simulados. También se admiten DOCX con apartados numerados y XLSX con una fila de encabezados cuyo primer campo sea **Código**. El límite de la solicitud multipart es 4 MiB.
4. En `/agente`, selecciona **Procedimientos** y pregunta «¿Qué testigo menciona MUESTRA-01?». Despliega la evidencia, pulsa **Abrir documento y apartado** y contrasta la palabra con el editable.
5. En **Auditoría 2024–2025**, pide los cierres de 2024 subsanados en 2025. Abre una fila de seguimiento, su fila de origen y el acta. Inicia una conversación nueva para mostrar los pendientes y el hallazgo nuevo.

### Resumen preparado para el pull request

Incorpora un expediente bienal con once fuentes simuladas, importación transaccional de editables, catálogo DPO y apertura de la fila citada. El chat cruza detección, seguimiento y actas usando identificadores persistidos y conserva el cómputo al faltar el modelo.

**Verificación local en Windows.** Pasaron 111 pruebas de backend y 8 de interfaz. El recorrido adicional con Edge, PostgreSQL 19 y Ollama comprobó las seis preguntas, la carga de un archivo con dato exclusivo, el acceso al documento desde la cita y la oposición con constancia. Los JSON y el PDF del directorio `evidencias-auditoria-v1` registran el resultado de la versión v1. Las instrucciones de Linux se proporcionan para reproducción; esta corrida se realizó en Windows.

### Comandos desde la raíz

Requisitos para la demo interactiva: Python 3.11 o posterior, Docker Compose con PostgreSQL o una base PostgreSQL configurada en `DATABASE_URL`, y Ollama en ejecución. Para reproducir las pruebas de navegador usa Node compatible con `package.json`, binarios de PostgreSQL, el historial Git con `12c47fa` y Edge o Chromium.

**Windows PowerShell**

```powershell
if (!(Test-Path .venv/Scripts/python.exe)) { py -3.14 -m venv .venv }
$env:PYTHON=(Resolve-Path .venv/Scripts/python.exe).Path
& $env:PYTHON -m pip install -r backend/requirements.txt
npm.cmd ci
if (!(Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
docker compose up -d --wait postgres
ollama pull qwen2.5:1.5b
& $env:PYTHON iniciar.py --demo
```

En otra terminal desde la raíz, con `$env:PYTHON` apuntando al mismo intérprete:

```powershell
& $env:PYTHON -m pytest backend/tests -q
npm.cmd test
& $env:PYTHON scripts/demo_entrega3.py --pg-bin 'C:/Program Files/PostgreSQL/19/bin' --salida "$env:TEMP/auditoria-v1"
```

**Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
export PYTHON="$PWD/.venv/bin/python"
python -m pip install -r backend/requirements.txt
npm ci
test -f backend/.env || cp backend/.env.example backend/.env
docker compose up -d --wait postgres
ollama pull qwen2.5:1.5b
python iniciar.py --demo --no-browser
```

Para las pruebas, activa el mismo entorno en otra terminal. Ejecuta el lanzador con un usuario ordinario que pueda crear un clúster temporal.

```bash
python -m pytest backend/tests -q
npm test
export CHROMIUM_BIN="$(command -v chromium)"
python scripts/demo_entrega3.py --pg-bin "$(pg_config --bindir)" --salida /tmp/auditoria-v1
```

El ensayo aislado crea y detiene sus propios servidores. Las evidencias vigentes se identifican con la versión **auditoria-v1**. Las carpetas y constancias de la entrega de noviembre se conservan como historial.
