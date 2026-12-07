"""Recuperación del conocimiento normativo almacenado en la base de datos."""
from __future__ import annotations

import math
import re
import unicodedata

from sqlalchemy import func

from ..extensions import db
from ..models import InstitutionalCaseGuide, LegalProvision, LegalSource


from .pims_import import PREFIX, SCOPES


class SearchUnavailable(RuntimeError):
    pass


def validar_consulta(value, k=5):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("query debe ser texto no vacío.")
    if len(value) > 4000:
        raise ValueError("query admite hasta 4000 caracteres.")
    if type(k) is not int or not 1 <= k <= 50:
        raise ValueError("k debe ser un entero entre 1 y 50.")
    return value.strip()


def _plain(value):
    return "".join(c for c in unicodedata.normalize("NFKD", (value or "").lower())
                   if not unicodedata.combining(c))


def _tokens(value):
    return {token for token in re.findall(r"[a-z0-9]{3,}", _plain(value))
            if token not in {"para", "como", "esta", "este", "debe", "datos", "sobre", "que", "una", "del", "las", "los", "por", "con", "sus", "son", "hay", "cual", "segun", "quien", "tiene", "hacer", "puede"}}


QUERY_EQUIVALENTS = {
    "acceso": {"access", "rights"},
    "consentimiento": {"consent"},
    "finalidad": {"purpose"},
    "tratamiento": {"processing"},
    "titular": {"principal", "subject"},
    "seguridad": {"security"},
    "incidente": {"incident", "breach"},
    "filtracion": {"breach", "disclosure"},
    "retencion": {"retention"},
    "transferencia": {"transfer"},
    "supresion": {"deletion", "erasure"},
    "cancelacion": {"deletion", "erasure"},
    "rectificacion": {"correction", "accuracy"},
    "portabilidad": {"portability"},
    "privacidad": {"privacy"},
}


def _query_tokens(value):
    tokens = _tokens(value)
    expanded = set(tokens)
    for token in tokens:
        expanded.update(QUERY_EQUIVALENTS.get(token, ()))
    return expanded


def _score(query_tokens, provision):
    fields = (
        (provision.source.code, 4.0), (provision.source.title, 3.0),
        (provision.provision_code, 4.0), (provision.heading, 3.0),
        (provision.topic, 2.5), (provision.right_type, 2.5),
        (provision.keywords, 2.0), (provision.content, 1.0),
    )
    score = 0.0
    for value, weight in fields:
        words = _tokens(value)
        score += weight * len(query_tokens & words)
    return score / math.sqrt(max(1, len(query_tokens)))


def comparison_codes(question):
    plain = _plain(question)
    if re.search(r'compar|contrast|indice|residual|inicial|aceptaci', plain):
        return list(dict.fromkeys(re.findall(r'\bR\d+\b', plain.upper())))
    return []


def _document_tokens(query):
    return set(re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)*', _plain(query)))


def explicit_document_scope(query, scope):
    candidates = [PREFIX + token.upper() for token in _document_tokens(query)]
    kinds = {kind: key for key, kind in SCOPES.items()}
    rows = LegalSource.query.with_entities(LegalSource.notes).filter(
        LegalSource.status == 'active', LegalSource.code.in_(candidates))
    if scope == 'auditoria':
        rows = rows.filter(LegalSource.code.startswith(PREFIX + 'AUD-'))
    else:
        rows = rows.filter(LegalSource.notes == SCOPES[scope])
    return next((kinds[note] for note, in rows if note in kinds), None)


def buscar_normativa(query_text, k=5, *, user_id=None, scope="normativa", complete_comparison=False):
    """Devuelve disposiciones verificadas y vigentes ordenadas por coincidencia."""
    del user_id  # El corpus normativo no contiene datos personales de titulares.
    query = validar_consulta(query_text, k)
    tokens = _query_tokens(query)
    try:
        query_rows = (LegalProvision.query.join(LegalSource)
                .filter(LegalProvision.verified.is_(True), LegalSource.status == "active"))
        simulated = LegalSource.code.startswith(PREFIX)
        if scope in SCOPES:
            query_rows = query_rows.filter(simulated, LegalSource.notes == SCOPES[scope])
        else:
            query_rows = query_rows.filter(~simulated)
        rows = query_rows.all()
    except Exception as exc:
        raise SearchUnavailable("No se pudo consultar el corpus normativo en la base de datos.") from exc
    risks = comparison_codes(query) if scope == "registros" else []
    if risks:
        rows = [row for row in rows if row.provision_code in risks and row.origin
                and row.origin.file.endswith('.xlsx')]
        if complete_comparison:
            k = len(rows)
    topic_terms = set()
    if scope in SCOPES:
        codes = {row.source.code[len(PREFIX):].lower() for row in rows}
        requested = codes.intersection(_document_tokens(query))
        if requested:
            rows = [row for row in rows if row.source.code[len(PREFIX):].lower() in requested]
            _, separator, topic = _plain(query).partition(' sobre ')
            if separator:
                topic_terms = _tokens(topic)
                if 'acciones' in topic_terms:
                    topic_terms.add('accion')
    ranked = [(row, _score(tokens, row)) for row in rows]
    if topic_terms:
        ranked = [(row, score + 4 * len(topic_terms & _tokens(row.heading + ' ' + row.content))
                   if row.provision_code != 'ficha' else score) for row, score in ranked]
    if scope in SCOPES and re.search(r'clausul|control(?:es)? (?:cita|menciona)|referencia', _plain(query)):
        ranked = [(row, score + (8 if score and row.provision_code == 'ficha' else 0))
                  for row, score in ranked]
    ranked = [(row, score) for row, score in ranked if score > 0]
    ranked.sort(key=lambda item: (-item[1], item[0].source.code, item[0].sort_order))
    return [{
        "origin": row.origin.to_dict() if scope in SCOPES and row.origin else None,
        "record_code": row.provision_code,
        "texto": row.content,
        "fuente": f"{row.source.code} — {row.source.title}",
        "seccion": " — ".join(filter(None, (row.provision_code, row.heading))),
        "score": round(float(score), 6),
        "source_type": (scope if scope in SCOPES else "institutional" if row.source.source_type == "institutional" else "normative"),
        "database_source_type": row.source.source_type,
        "source_id": row.source_id,
        "provision_id": row.id,
        "official_url": row.source.official_url,
    } for row, score in ranked[:k]]


def buscar_exacta(term):
    term = validar_consulta(term)
    pattern = f"%{term}%"
    rows = (LegalProvision.query.join(LegalSource)
            .filter(LegalProvision.verified.is_(True), LegalSource.status == "active",
                    ~LegalSource.code.startswith(PREFIX), LegalProvision.content.ilike(pattern)).limit(50).all())
    return [{"texto": row.content, "fuente": f"{row.source.code} — {row.source.title}",
             "seccion": row.provision_code, "score": 1.0,
             "source_type": row.source.source_type, "provision_id": row.id}
            for row in rows]


def estado_corpus():
    try:
        sources = LegalSource.query.filter_by(status="active").count()
        provisions = (db.session.query(func.count(LegalProvision.id)).join(LegalSource)
                      .filter(LegalSource.status == "active", LegalProvision.verified.is_(True)).scalar())
        guides = InstitutionalCaseGuide.query.filter_by(active=True).count()
        ready = bool(provisions)
        return {"ready": ready, "documents": sources, "chunks": provisions,
                "sources": sources, "provisions": provisions,
                "pims_sources": LegalSource.query.filter(LegalSource.code.startswith(PREFIX), LegalSource.status == "active").count(),
                "case_guides": guides,
                "message": ("Corpus normativo de base de datos listo."
                            if ready else "La base no contiene disposiciones verificadas.")}
    except Exception as exc:
        raise SearchUnavailable("No se pudo comprobar el corpus normativo.") from exc
