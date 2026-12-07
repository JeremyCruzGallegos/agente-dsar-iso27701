"""Respuesta rápida y trazable a partir de casos guía y disposiciones verificadas."""
from __future__ import annotations

import re

from .legal_search import _plain, _query_tokens, _tokens


MIN_GUIDE_SCORE = 3.5
ACTORS = {
    'estudiante': ('estudiante', 'alumno'),
    'docente': ('docente', 'profesor'),
    'postulante': ('postulante',),
    'egresado': ('egresado',),
    'trabajador': ('trabajador', 'personal administrativo'),
}


def _actors(text: str) -> set[str]:
    plain = _plain(text)
    return {name for name, variants in ACTORS.items() if any(word in plain for word in variants)}


def _passage(excerpt: str, query_tokens: set[str]) -> str:
    text = re.sub(r'\s+', ' ', excerpt).strip()
    candidates = [part.strip() for part in re.split(r'(?<=[.!?;])\s+', text) if len(part.strip()) >= 25]
    if not candidates:
        candidates = [text]
    ranked = sorted(candidates, key=lambda part: (len(query_tokens & _tokens(part)),
                                                   -len(part)), reverse=True)
    chosen = ranked[0]
    if len(chosen) > 240:
        chosen = chosen[:237].rsplit(' ', 1)[0].rstrip(' ,;:') + '…'
    return chosen


def guided_answer(question: str, evidence: list[dict], guides: list[dict]):
    """Nunca convierte una guía en fundamento legal ni inventa una cita."""
    if not guides or guides[0]['score'] < MIN_GUIDE_SCORE:
        return None
    sources = [row for row in evidence if row['source_type'] in ('normative', 'institutional')]
    if not sources:
        return None
    guide = guides[0]
    terms = _query_tokens(question)
    requested_actors = _actors(question)
    pertinent = [row for row in sources if not _actors(row.get('section') or '') or
                 not requested_actors or _actors(row.get('section') or '') & requested_actors]
    cited = pertinent[:2]
    if not cited:
        return None
    references, citation_ids = [], []
    for row in cited:
        sentence = _passage(row['excerpt'], terms)
        if sentence:
            references.append(f"{row['section'] or row['source']}: «{sentence}» [{row['id']}]")
            citation_ids.append(row['id'])
    if not references:
        return None
    focus = guide['reasoning_focus'].strip().rstrip('.')
    answer = (
        f"Este caso se relaciona con «{guide['title']}» ({guide['code']}). "
        f"La base verificada aporta: {'; '.join(references)}. "
        f"Como criterio operativo del ejercicio UNSA, conviene {focus[0].lower() + focus[1:]}."
    )
    return {
        'answer': answer, 'mode': 'guided_record_analysis', 'model': None,
        'confidence': 'documental', 'coverage': 'evidence_found',
        'citations': citation_ids,
        'limitations': [
            'El caso guía orienta el análisis; no establece por sí mismo una obligación.',
            'Verifica el texto completo y la vigencia de las disposiciones antes de decidir.',
        ],
    }
