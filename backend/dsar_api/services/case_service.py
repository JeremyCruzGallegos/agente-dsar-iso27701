"""RAG de casos: recupera evidencia y genera una conclusión local con citas."""
from __future__ import annotations

from pathlib import Path
import re
from time import monotonic
import unicodedata

from flask import current_app

from ..errors import ApiError, ValidationError
from . import audit_service, llm_service
from .case_guide_service import buscar_casos_guia
from .record_analysis import guided_answer
from .legal_search import (comparison_codes, explicit_document_scope, SearchUnavailable,
                           buscar_normativa as buscar_pii_vectorial, validar_consulta)
from .validators import require_json

ROOT = Path(__file__).resolve().parents[3]
SKILL_PATH = ROOT / 'skills' / 'analizar-caso-normativo' / 'SKILL.md'
MAX_HISTORY = 8


def _plain(text):
    return ''.join(char for char in unicodedata.normalize('NFKD', text.lower())
                   if not unicodedata.combining(char))


def _is_followup(case):
    plain = _plain(case)
    markers = ('acciones concretas', 'que hacer', 'primero', 'ese caso', 'lo anterior',
               'y si', 'que plazo', 'puedes explicar', 'por que')
    return len(plain.split()) <= 7 or any(marker in plain for marker in markers)


def _retrieval_query(case, history):
    base = case
    followup = _is_followup(case)
    if followup:
        previous = next((item['content'] for item in reversed(history)
                         if item['role'] == 'user'), '')
        if previous:
            base = previous + '\nPregunta de seguimiento: ' + case
    plain = _plain(base)
    expansions = []
    if any(term in plain for term in ('acceso', 'consultar mis datos', 'conocer mis datos')):
        expansions.append('derecho de acceso e información datos personales titular ejercicio solicitud respuesta')
    if any(term in plain for term in ('filtr', 'fuga', 'incidente', 'expuest', 'vulneracion')):
        expansions.append('incidente de seguridad filtración datos personales notificación autoridad titulares afectados medidas de seguridad')
    if any(term in plain for term in ('rectific', 'corregir', 'actualizar datos')):
        expansions.append('derecho de rectificación actualización datos personales')
    if any(term in plain for term in ('suprim', 'eliminar', 'borrar', 'cancelacion')):
        expansions.append('derecho de cancelación supresión datos personales conservación')
    if 'consent' in plain:
        expansions.append('consentimiento tratamiento datos personales revocación finalidad')
    return (base + '\n' + ' '.join(expansions))[:4000], followup


def _history(value):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_HISTORY:
        raise ValidationError(f'history debe contener como máximo {MAX_HISTORY} mensajes.')
    clean = []
    for item in value:
        if not isinstance(item, dict) or item.get('role') not in ('user', 'assistant'):
            raise ValidationError('Cada mensaje de history requiere role user o assistant.')
        content = item.get('content')
        if not isinstance(content, str) or not content.strip() or len(content) > 4000:
            raise ValidationError('Cada mensaje de history debe contener entre 1 y 4000 caracteres.')
        clean.append({'role': item['role'], 'content': content.strip()})
    return clean


def _source_type(source):
    normalized = source.replace('\\', '/').lower()
    name = normalized.rsplit('/', 1)[-1]
    if normalized.startswith('casos_ficticios/'):
        return 'fictitious_case'
    if name.startswith(('formulario_', 'documentos_e_instrumentos_')):
        return 'reference'
    if normalized.startswith('unsa/'):
        return 'institutional'
    if normalized.startswith(('legislacion/', 'iso/')):
        return 'normative'
    return 'reference'


def _evidence(results):
    return [{
        'id': index,
        'source': result['fuente'],
        'section': result.get('seccion'),
        'excerpt': result['texto'],
        'score': result['score'],
        'source_type': result.get('source_type') or _source_type(result['fuente']),
        'source_id': result.get('source_id'),
        'provision_id': result.get('provision_id'),
        'origin': result.get('origin'),
        'record_code': result.get('record_code'),
        'official_url': result.get('official_url'),
    } for index, result in enumerate(results, 1)]


def _skill_rules(*, compact=False):
    try:
        text = SKILL_PATH.read_text(encoding='utf-8')
        text = re.sub(r'^---.*?---\s*', '', text, flags=re.DOTALL).strip()
        if compact:
            match = re.search(r'## Reglas de inferencia breve\s*(.*?)(?=\n## |\Z)', text, re.DOTALL)
            if match:
                return match.group(1).strip()
        return text
    except OSError:
        return ('Cita toda conclusión con [n]. No inventes obligaciones. '
                'Indica cuando la evidencia sea insuficiente.')


def _messages(case, history, evidence, *, followup=False, guides=None):
    max_chars = current_app.config['LLM_CONTEXT_MAX_CHARS']
    compact = current_app.config['LLM_MAX_OUTPUT_TOKENS'] <= 120
    blocks, used = [], 0
    normative = [item for item in evidence if item['source_type'] in ('normative', 'institutional')]
    # Una conclusión normativa no debe contaminarse con la resolución inventada
    # de un caso de estudio cuando ya existen normas recuperadas.
    prompt_evidence = normative or evidence
    for index, item in enumerate(prompt_evidence):
        label = 'CASO FICTICIO, NO ES NORMA' if item['source_type'] == 'fictitious_case' else item['source_type'].upper()
        header = (f"[{item['id']}] {item['source']} / {item['section'] or 'Sin sección'}: " if compact else
                  f"[{item['id']}] Tipo: {label}\nFuente: {item['source']}\n"
                  f"Sección: {item['section'] or 'Sin sección'}\nFragmento:\n")
        # Reparte el presupuesto para que un apartado largo no excluya a los demás.
        slots = len(prompt_evidence) - index
        excerpt_budget = (max_chars - used) // slots - len(header) - 22
        if excerpt_budget < 80:
            continue
        excerpt = item['excerpt'][:excerpt_budget]
        if len(excerpt) < len(item['excerpt']):
            excerpt = excerpt.rsplit(' ', 1)[0] + ' [extracto abreviado]'
        block = header + excerpt
        blocks.append(block)
        used += len(block)
    shape = (
        'Responde únicamente la PREGUNTA DE SEGUIMIENTO. No repitas el análisis ni la conclusión anterior. '
        'Si pide acciones, entrega una lista numerada de pasos concretos y ordenados.'
        if followup else
        'Responde el CASO ACTUAL con tres apartados: Análisis, Conclusión y Acciones recomendadas.'
    )
    if compact:
        allowed_cites = ', '.join(f"[{item['id']}]" for item in prompt_evidence if
                                  any(block.startswith(f"[{item['id']}] ") for block in blocks))
        response_rules = (
            'Escribe una sola frase en español de 20 a 30 palabras: explica el fundamento, '
            'la conclusión y la primera acción para la UNSA. Termina con una cita real. '
            f'Citas permitidas: {allowed_cites}. Nunca escribas la letra n entre corchetes. '
            'No incluyas títulos, listas, nombres de fichas ni transcripciones. No devuelvas JSON.'
        )
    else:
        response_rules = (
        'Responde únicamente con el resultado final en texto plano. ' + shape + ' '
        'Usa exactamente estos títulos y ningún otro: ANÁLISIS, CONCLUSIÓN, ACCIONES RECOMENDADAS y LÍMITES. '
        'Sé breve: ANÁLISIS debe tener como máximo 3 viñetas de una oración; CONCLUSIÓN una oración; '
        'ACCIONES un máximo de 4 pasos de una oración. '
        'No crees apartados llamados Hechos, Derecho, Fuentes o Condiciones. '
        'Cada afirmación documental debe incluir citas [n] usando solo los IDs proporcionados. '
        'No inventes causales de rechazo, requisitos, plazos ni obligaciones. Si falta información, '
        'indícalo al final bajo el apartado Límites. No devuelvas JSON.'
        )
    system = (
        'Eres el agente académico de derechos de la UNSA. Responde solo con la evidencia numerada. '
        + _skill_rules(compact=True) + ' ' + response_rules
        if compact else
        'Eres un agente académico de análisis normativo de la UNSA. Usa EXCLUSIVAMENTE la evidencia '
        'proporcionada. Los casos ficticios sirven como ejemplo, nunca como autoridad normativa. '
        'Los formularios y documentos-resumen son referencias auxiliares, no crean obligaciones. '
        'No afirmes vigencia, jerarquía ni texto completo si el fragmento no lo demuestra. '
        'No combines frases de fuentes diferentes como si pertenecieran a una sola.\n\n'
        + _skill_rules() + '\n\n' + response_rules
    )
    messages = [{'role': 'system', 'content': system}]
    messages.extend(history[-4:])
    context = '\n\n'.join(blocks)
    guide_blocks = []
    for guide in guides or []:
        guide_blocks.append(
            f"{guide['code']} — {guide['title']} ({guide['area']})\n"
            f"Situación similar: {guide['scenario']}\nEnfoque sugerido: {guide['reasoning_focus']}"
        )
    guide_context = '\n\n'.join(guide_blocks) or 'No se recuperó un caso guía similar.'
    messages.append({'role': 'user', 'content': (
        f'CASO ACTUAL:\n{case}\n\nEVIDENCIA NORMATIVA RECUPERADA:\n{context}\n\n'
        'CASOS GUÍA UNSA (solo orientan el razonamiento; no son normas ni se citan como fundamento):\n'
        f'{guide_context}'
    )})
    return messages


def _fallback(evidence, reason):
    if not evidence:
        answer = ('No se encontró sustento suficiente en la documentación indexada. No corresponde '
                  'inventar una conclusión; incorpora una fuente aplicable o reformula el caso.')
        coverage = 'insufficient_evidence'
    else:
        refs = ', '.join(f'[{row["id"]}]' for row in evidence[:3])
        answer = (f'Se recuperó evidencia relacionada {refs}, pero el modelo generativo local no pudo '
                  'producir una conclusión validada. Revisa los fragmentos mostrados.')
        coverage = 'evidence_found'
    return {'answer': answer, 'coverage': coverage, 'mode': 'retrieval_only',
            'model': None, 'confidence': 'baja', 'citations': [], 'limitations': [reason]}


def _remove_unsupported_rejections(answer):
    """Retira causales de denegación sensibles si el modelo no las cita en esa frase."""
    forbidden = ('puede rechazar', 'no cumple con los requisitos', 'no tiene el derecho',
                 'justificacion valida', 'debe justificar', 'falta de justificacion')
    parts = re.split(r'(?<=[.!?])\s+', answer)
    kept, removed = [], False
    for part in parts:
        plain = _plain(part)
        if any(term in plain for term in forbidden) and not re.search(r'\[\d+\]', part):
            removed = True
        else:
            kept.append(part)
    return ' '.join(kept).strip(), removed


PRESCRIPTIVE_MARKERS = (
    'debe ', 'deben ', 'debera ', 'tiene que ', 'corresponde ', 'es obligatorio',
    'esta obligado', 'esta obligada', 'revisar ', 'consultar ', 'solicitar ',
    'establecer ', 'mantener ', 'notificar ', 'verificar ', 'implementar ', 'registrar ',
)


def _has_uncited_prescriptions(answer):
    for part in re.split(r'(?<=[.!?])\s+', answer):
        if (any(marker in _plain(part) for marker in PRESCRIPTIVE_MARKERS)
                and not re.search(r'\[\d+\]', part)):
            return True
    return False


def _claim_terms(value):
    ignored = {'para', 'como', 'esta', 'este', 'debe', 'deben', 'revisar', 'consultar',
               'solicitar', 'universidad', 'datos', 'personales', 'segun', 'fuente'}
    return {word for word in re.findall(r'[a-z0-9]{4,}', _plain(value)) if word not in ignored}


def _ground_prescriptions(generated, evidence):
    """Atribuye una recomendación solo si coincide con una evidencia concreta."""
    if not evidence:
        return generated
    evidence_terms = [(item['id'], _claim_terms(
        ' '.join(filter(None, (item.get('section'), item.get('excerpt')))))) for item in evidence]
    parts = re.split(r'(?<=[.!?])\s+', generated['answer'])
    grounded = []
    for part in parts:
        plain_part = _plain(part)
        if (any(marker in plain_part for marker in PRESCRIPTIVE_MARKERS)
                and not re.search(r'\[\d+\]', part)):
            terms = _claim_terms(part)
            ranked = sorted(((len(terms & words), item_id) for item_id, words in evidence_terms),
                            reverse=True)
            if ranked and ranked[0][0] >= 2:
                marker = f' [{ranked[0][1]}]'
                part = re.sub(r'([.!?])$', marker + r'\1', part) if re.search(r'[.!?]$', part) else part + marker
        grounded.append(part)
    answer = ' '.join(grounded)
    inline = [int(value) for value in re.findall(r'\[(\d+)\]', answer)]
    citations = list(dict.fromkeys([*generated.get('citations', []), *inline]))
    return {**generated, 'answer': answer, 'citations': citations}


def _remove_uncited_prescriptions(answer):
    """Evita presentar como obligación una frase que no cite evidencia en línea."""
    parts = re.split(r'(?<=[.!?])\s+', answer)
    kept, removed = [], False
    for part in parts:
        plain = _plain(part)
        if any(marker in plain for marker in PRESCRIPTIVE_MARKERS) and not re.search(r'\[\d+\]', part):
            removed = True
        else:
            kept.append(part)
    cleaned = ' '.join(kept).strip()
    cleaned = re.sub(r'Acciones recomendadas:\s*(?:\d+\.\s*)*(?=Límites:)', '', cleaned)
    while re.search(r'\b\d+\.\s+(?=\d+\.\s+)', cleaned):
        cleaned = re.sub(r'\b\d+\.\s+(?=\d+\.\s+)', '', cleaned)
    cleaned = re.sub(r'(acciones recomendadas:\s*)\d+\.', r'\g<1>1.', cleaned,
                     flags=re.IGNORECASE)
    return cleaned, removed


def _generate_with_citation_retry(messages, evidence=None):
    generated = _ground_prescriptions(llm_service.generate(messages), evidence or [])
    if generated['citations'] and not _has_uncited_prescriptions(generated['answer']):
        return generated
    if not current_app.config.get('LLM_ENABLE_RETRY', False):
        if not generated['citations']:
            raise llm_service.LLMInvalid('El modelo no produjo una respuesta con citas en línea.')
        return generated
    correction = (
        'Reescribe tu respuesta anterior conservando únicamente afirmaciones sustentadas. '
        'Cada viñeta de ANÁLISIS, cada oración de CONCLUSIÓN y cada paso de ACCIONES RECOMENDADAS '
        'debe terminar con una o más citas [n] tomadas de la EVIDENCIA RECUPERADA. '
        'No uses una lista general de fuentes al final como sustituto de citas en línea. '
        'Mantén el formato breve solicitado y no agregues información nueva.'
    )
    retry_messages = [*messages, {'role': 'assistant', 'content': generated['answer']},
                      {'role': 'user', 'content': correction}]
    retried = _ground_prescriptions(llm_service.generate(retry_messages), evidence or [])
    if not retried['citations']:
        raise llm_service.LLMInvalid('El modelo no produjo una respuesta con citas en línea.')
    return retried


def _risk_comparison(codes, evidence):
    """El índice inicial procede de la evaluación y el previsto de la matriz de tratamiento."""
    lines = ['Riesgo | Índice inicial | Residual previsto | Estado de aceptación']
    citations, missing = [], []
    for code in codes:
        values = {}
        for row in evidence:
            if row['record_code'] != code:
                continue
            fields = dict(line.split(': ', 1) for line in row['excerpt'].splitlines() if ': ' in line)
            for field in ('Índice inicial', 'Índice residual previsto', 'Aceptación'):
                if field not in fields or (field == 'Índice inicial' and 'Índice residual previsto' in fields):
                    continue
                values[field] = f"{fields[field]} [{row['id']}]"
                citations.append(row['id'])
        cells = []
        for field in ('Índice inicial', 'Índice residual previsto', 'Aceptación'):
            cells.append(values.get(field, 'Sin dato'))
            if field not in values:
                missing.append(f'{code}: {field}')
        lines.append(' | '.join([code, *cells]))
    lines.append('El residual previsto es una meta cuya eficacia requiere verificación.')
    result = _fallback(evidence, 'Comparación de filas importadas de las matrices.')
    result.update(answer='\n'.join(lines), citations=list(dict.fromkeys(citations)),
                  coverage=('partial' if citations else 'insufficient_evidence') if missing else 'evidence_found',
                  limitations=missing, mode='document_comparison')
    return result


def _identity_states(text):
    plain = _plain(text)
    if not re.search(r'identidad|acreditacion', plain):
        return set()
    states = set()
    if re.search(r'pendiente|falta (?:de )?acreditacion|sin (?:identidad |verificar|acreditar)|no (?:se )?(?:ha )?verific', plain):
        states.add('pendiente')
    positive = re.sub(r'(?:no (?:se )?(?:ha )?verific\w* (?:la )?identidad|sin identidad verificada|identidad no verificada)', '', plain)
    if re.search(r'identidad (?:ya )?(?:fue |esta )?(?:verificada|acreditada)|(?:verifico|acredito) (?:la |su )?identidad', positive):
        states.add('verificada')
    return states


def _pims_answer(question, evidence):
    passages, owners = {}, {}
    remaining = current_app.config['LLM_CONTEXT_MAX_CHARS']
    plain = _plain(question)
    deadline = re.search(r'plazo|cuantos dias|cuanto tiempo|termino legal', plain)
    wants_duration = re.search(r'legal|habiles|exact[oa]|cuantos dias', plain)
    wants_approval = 'aprob' in plain and re.search(r'fecha|quien|cuando|firma', plain)
    wants_table = re.search(r'\b(tabla|celda)\b', plain)
    course_refs = re.search(r'clausul|controles|referencias', plain)
    candidates = []
    for row in evidence:
        for idx, paragraph in enumerate(row['excerpt'].splitlines(), 1):
            if not paragraph.strip() or paragraph.startswith(('|---', '| Momento simulado')):
                continue
            normalized = _plain(paragraph)
            if (wants_table and not (row.get('origin') or {}).get('file', '').endswith('.xlsx')
                    and not (re.match(r'Tabla \d+, fila \d+:', paragraph) or paragraph.startswith('|'))):
                continue
            if deadline and wants_duration:
                if not (re.search(r'\b(?:\d+|un[oa]?|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|quince|veinte|treinta) dias? (?:habi(?:l|les)|calendario|natural(?:es)?)\b', normalized)
                        and re.search(r'legal|ley|reglamento', normalized)
                        and not re.search(r'sla|plazo interno', normalized)):
                    continue
            if wants_approval and not (re.search(r'aprobad[oa] (?:por|el)', normalized)
                                       and not re.search(r'pendiente|sin aprobar', normalized)):
                continue
            if course_refs and any(item['record_code'] == 'ficha' for item in evidence):
                if 'guia del curso' not in normalized:
                    continue
            candidates.append((row, idx, paragraph))
    if not candidates:
        field = 'el plazo legal exacto en días' if deadline and wants_duration else ('la aprobación solicitada' if wants_approval else 'el dato solicitado')
        first = evidence[0]
        reason = f"Los apartados consultados de {first['source']} no especifican {field}."
        result = _fallback(evidence, reason)
        result.update(answer=f"{reason} [{first['id']}]", coverage='partial', citations=[first['id']])
        return result
    # Alternar apartados dentro del presupuesto de contexto.
    for row, idx, paragraph in sorted(candidates, key=lambda item: item[1]):
        label = f"{row['id']}.{idx}"
        descriptor = f"{row['source']} §{row['section']} — {paragraph}"
        if len(descriptor) <= remaining:
            passages[label] = descriptor
            owners[label] = (row['id'], paragraph)
            remaining -= len(descriptor)
    row, _, fallback_text = candidates[0]
    if not (deadline and wants_duration or course_refs or wants_approval or wants_table):
        fallback_text = row['excerpt']
    requested_states = _identity_states(question)
    eligible = {label for label, passage in passages.items()
                if len(requested_states) == 1 and requested_states <= _identity_states(passage)}
    if eligible:
        eligible_rows = {owners[label][0] for label in eligible}
        row = next(item for item in evidence if item['id'] in eligible_rows)
        fallback_text = row['excerpt']
    if current_app.config['LLM_MAX_OUTPUT_TOKENS'] <= 120 and passages:
        # El servidor de inferencia compartido puede tardar más que el orquestador.
        # Seleccionar pasajes ya recuperados conserva la procedencia sin esperar a Ollama.
        choices = eligible if len(requested_states) == 1 else set(passages)
        if choices:
            terms = set(re.findall(r'[a-z0-9]{3,}', plain))
            selected = sorted(choices, key=lambda key: (
                -len(terms & set(re.findall(r'[a-z0-9]{3,}', _plain(passages[key])))),
                list(passages).index(key)))[:2]
            citations = list(dict.fromkeys(owners[key][0] for key in selected))
            return {'answer': '\n\n'.join(
                f"{owners[key][1]} [{owners[key][0]}]" for key in selected),
                'mode': 'record_selection', 'coverage': 'evidence_found',
                'confidence': 'documental', 'model': None, 'citations': citations,
                'limitations': ['Pasajes seleccionados desde los registros; verifica el documento completo.']}
        result = _fallback(evidence, 'No se encontró un pasaje con el estado de identidad solicitado.')
        result.update(answer=f"Coincidencia documental para revisión [{row['id']}]\n{fallback_text}",
                      citations=[row['id']])
        return result
    try:
        selected, model = llm_service.select_passages(question, passages) if passages else ([], None)
    except (llm_service.LLMInvalid, llm_service.LLMUnavailable) as exc:
        answer = _fallback(evidence, str(exc))
        answer.update(answer=f"Fragmento recuperado [{row['id']}]\n{fallback_text}", citations=[row['id']])
        return answer
    if eligible:
        selected = [label for label in selected if label in eligible]
        if not any(owners[label][0] == row['id'] for label in selected):
            selected = []
    if not selected:
        result = _fallback(evidence, 'El modelo no seleccionó un pasaje. Revisa la coincidencia documental.')
        result['answer'] = f"Coincidencia documental para revisión [{row['id']}]\n{fallback_text}"
        result['citations'] = [row['id']]
        return result
    citations = list(dict.fromkeys(owners[key][0] for key in selected))
    return {'answer': '\n\n'.join(f"{owners[key][1]} [{owners[key][0]}]" for key in selected),
            'mode': 'document_selection', 'coverage': 'evidence_found', 'confidence': 'documental',
            'model': model, 'citations': citations, 'limitations': []}


def analyze(payload):
    payload = require_json(payload)
    try:
        case = validar_consulta(payload.get('case'), 12)
    except ValueError as exc:
        raise ValidationError(str(exc).replace('query', 'case')) from exc
    scope = payload.get('scope', 'normativa')
    plain = _plain(case)
    history = _history(payload.get('history'))
    words = re.findall(r'[a-z]+', plain)
    social = re.fullmatch(r'(?:hola|buenas|gracias|adios|me quieres|me amas|como estas|que haces|eres mi amigo)[!? .]*', plain)
    gibberish = len(words) == 1 and len(words[0]) >= 4 and not re.search(r'[aeiou]', words[0])
    if social or gibberish:
        return {'answer': 'No logro identificar una consulta sobre la UNSA, los derechos o el PIMS. '
                'Formula una pregunta concreta; por ejemplo: ¿qué ocurrió con las observaciones de la auditoría 2024?',
                'scope': scope, 'evidence': [], 'case_guides': [], 'citations': [],
                'coverage': 'insufficient_evidence', 'mode': 'unclear_query', 'model': None,
                'limitations': [], 'notice': ''}
    audit_topic = re.search(r'hallazgo|no conformidad|auditoria|acci(?:on|ones).*correctiva', plain)
    document_scope = None
    if scope == 'auditoria' or (scope in ('pims', 'registros') and audit_topic):
        document_scope = explicit_document_scope(case, scope)
    record_request = re.search(
        r'\b(?:cuant[oa]s|conteo|cantidad|numero|total|cruce|cruza\w*)\s+(?:de\s+)?'
        r'(?:las?\s+|los?\s+)?(?:hallazgos?|no conformidad|acciones correctivas|cierres?)'
        r'|\b(?:cuant[oa]s|cuales)\b.*\b(?:subsan\w*|cerr\w*|siguen pendientes)', plain)
    audit_hypothetical = re.search(r'que pasaria|que sucede|consecuencias?|si .*no (?:fueran |son |se )?(?:levantad|subsanad|corregid|cerrad)', plain)
    if scope in ('pims', 'registros', 'auditoria') and audit_topic and (
            record_request or audit_hypothetical or not document_scope):
        from .audit_findings import answer
        result = answer(case, use_model=current_app.config['LLM_MAX_OUTPUT_TOKENS'] > 120)
        audit_service.record('CASE_ANALYSIS', entity_type='legal_provision', detail={'mode':result['mode']})
        return result
    if document_scope:
        scope = document_scope
    elif scope == 'auditoria':
        scope = 'registros'
    if scope not in ('normativa', 'pims', 'registros'):
        raise ValidationError('Selecciona normativa, pims o registros.')
    guides = []
    try:
        retrieval_query, followup = _retrieval_query(case, history)
        evidence = _evidence(buscar_pii_vectorial(
            retrieval_query, current_app.config['LLM_EVIDENCE_LIMIT'], scope=scope, complete_comparison=True))
        if scope == 'normativa':
            guides = buscar_casos_guia(retrieval_query, current_app.config['LLM_GUIDE_LIMIT'])
    except SearchUnavailable as exc:
        raise ApiError(str(exc), code='case_analysis_unavailable', status_code=503) from exc
    except Exception as exc:
        raise ApiError('No se pudo analizar el caso.', code='case_analysis_failed', status_code=500) from exc

    risks = comparison_codes(retrieval_query) if scope == 'registros' else []
    record_answer = (guided_answer(case, evidence, guides)
                     if scope == 'normativa' and current_app.config['LLM_MAX_OUTPUT_TOKENS'] <= 120
                     else None)
    if risks:
        generated = _risk_comparison(risks, evidence)
    elif not evidence:
        generated = _fallback([], 'No existe evidencia recuperada para fundamentar una conclusión.')
    elif scope != 'normativa':
        previous = next((m['content'] for m in reversed(history) if m['role'] == 'user'), '')
        question = f'{previous}\n{case}' if followup and previous else case
        generated = _pims_answer(question, evidence)
    elif record_answer:
        generated = record_answer
    else:
        generation_started = monotonic()
        try:
            generated = _generate_with_citation_retry(_messages(
                case, history if followup else [], evidence, followup=followup, guides=guides), evidence)
            generated['answer'], removed = _remove_unsupported_rejections(generated['answer'])
            if removed:
                generated['limitations'].append(
                    'Se omitió una posible causal de rechazo porque el modelo no aportó una cita directa.')
            generated['answer'], uncited = _remove_uncited_prescriptions(generated['answer'])
            if uncited:
                generated['limitations'].append(
                    'Se omitieron recomendaciones prescriptivas que no incluían una cita directa.')
            allowed = {row['id'] for row in evidence}
            cited = generated['citations']
            mentioned = {int(value) for value in re.findall(r'\[(\d+)\]', generated['answer'])}
            if not set(cited).issubset(allowed):
                raise llm_service.LLMInvalid('La respuesta no contiene citas válidas.')
            if not cited:
                cited = [row['id'] for row in evidence
                         if row['source_type'] in ('normative', 'institutional')][:3]
                generated['citations'] = cited
            missing = [item for item in cited if item not in mentioned]
            if missing:
                generated['answer'] += '\n\nFuentes utilizadas: ' + ', '.join(f'[{item}]' for item in missing) + '.'
            generated['limitations'] = list(dict.fromkeys(generated['limitations'])) or [
                'La conclusión depende de fragmentos recuperados; verifica los documentos completos y su vigencia.'
            ]
            generated.update({'coverage': 'evidence_found', 'mode': 'generative_rag'})
        except (llm_service.LLMUnavailable, llm_service.LLMInvalid) as exc:
            current_app.logger.warning(
                'Generación normativa fallida: %s; causa=%s; duración=%.1fs',
                type(exc).__name__,
                type(exc.__cause__).__name__ if exc.__cause__ else 'ninguna',
                monotonic() - generation_started,
            )
            generated = _fallback(evidence, str(exc))

    audit_service.record('CASE_ANALYSIS', entity_type='legal_provision', detail={
        'count': len(evidence), 'mode': generated['mode'], 'model': generated.get('model')})
    return {**generated, 'scope': scope, 'evidence': evidence, 'case_guides': guides,
        'notice': ('Texto importado de editables académicos. Las referencias ISO indican la correspondencia propuesta según la guía del curso. La revisión y aprobación requieren evidencia humana.' if scope != 'normativa' else 'Análisis académico preliminar basado únicamente en disposiciones verificadas '
                   'de la base de datos. Confirma vigencia y jerarquía antes de decidir.')}
