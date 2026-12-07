# Inferencia DSAR en Contabo: mediciones y alternativa asíncrona

## Estado medido

El agente DSAR está activo con PostgreSQL y el corpus ya migrado. La imagen `sha256:5a3e42c11bd5fb4a7a247b29297bda7ec0b026d53f23d9dfa827642e7d0744df` responde al healthcheck. No se requiere otra migración.

| Prueba | Resultado |
| --- | --- |
| Delegado, solicitud Ollama directa anterior | 1532 tokens de prompt, 220 de salida, 193,29 s de generación (1,13 tokens/s), HTTP 200 |
| Aceptación con 220 tokens y espera de 300 s | El broker cortó a los 184,4 s; el agente registró `TimeoutError` de Ollama a los 300,1 s |
| Aceptación con 100 tokens y espera de 100 s | `retrieval_only` a los 104,1 s; el agente registró `TimeoutError` a los 100,1 s |
| Aceptación con 60 tokens y espera de 100 s | `retrieval_only` a los 105 s; el agente registró `TimeoutError` a los 100,1 s |
| Prueba local del prompt breve, Qwen 1,5B y 3 hilos | 1260 tokens de prompt, 37 de salida, cita `[1]`, 8,1 s; es una referencia local, no una medición del VPS |

La configuración activa es `OLLAMA_TIMEOUT_SECONDS=100`, `LLM_MAX_OUTPUT_TOKENS=60`, `LLM_CONTEXT_MAX_CHARS=2600`, `LLM_EVIDENCE_LIMIT=3`, `LLM_GUIDE_LIMIT=1`. El modo breve usa `num_ctx=2048`, reparte el presupuesto entre las evidencias recuperadas y pide una frase interpretativa con una cita real. La suite local tiene 141 pruebas aprobadas.

El agente sí llega a la llamada a Ollama. El origen del tiempo restante aún no está demostrado: hace falta medir `load_duration`, `prompt_eval_duration`, `eval_duration` y posibles solicitudes en cola en el servicio Ollama del VPS. No se debe atribuir el problema solo al modelo o al prompt antes de esa medición.

## Decisión para la integración

1. Medir una llamada directa a `/api/chat` desde la red DSAR con el mismo prompt, `num_ctx=2048` y `num_predict=60`. Registrar los tiempos que devuelve Ollama y las solicitudes simultáneas.
2. Si completa dentro de 90 s, revisar la diferencia entre esa llamada y la del contenedor DSAR (red, proxy, cola y configuración efectiva). Repetir `acceptance` solo después de corregirla.
3. Si la inferencia sigue superando el límite de 120 s del orquestador, acordar con el delegado un contrato asíncrono. Reducir más la respuesta sin medir la causa puede sacrificar interpretación y citas sin resolver la espera.

## Contrato asíncrono propuesto

| Operación | Respuesta |
| --- | --- |
| `POST /api/case-analysis/jobs` con el mismo cuerpo y token Bearer actuales; `Idempotency-Key` opcional | `202` con `job_id`, `status=pending` y `status_url` |
| `GET /api/case-analysis/jobs/{job_id}` con el mismo token | `202` mientras trabaja; `200` al terminar con el mismo objeto `data` de `/api/case-analysis`, incluidas `mode`, `evidence`, `citations` y `limitations` |
| Fallo o vencimiento | Estado `failed` con código de error acotado, sin presentar `retrieval_only` como conclusión generativa |

Los trabajos vivirían en tablas del esquema PostgreSQL `dsar`. Un trabajador separado reclamaría filas con bloqueo transaccional, guardaría el resultado y evitaría duplicados mediante la clave de idempotencia. El orquestador o panel consultaría `status_url` sin sostener una petición HTTP durante toda la inferencia. Se necesitaría acordar con el administrador el despliegue del trabajador, plazo de retención y prueba de aceptación asíncrona antes de implementarlo. El endpoint síncrono actual puede seguir disponible para consultas que completen dentro del límite.
