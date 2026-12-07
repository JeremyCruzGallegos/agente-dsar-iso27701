"""Cortes históricos de auditoría. Cada fila conserva su código y su procedencia."""
import re
from datetime import date

from ..models import LegalProvision, LegalSource
from . import llm_service
from .legal_search import _plain
from .pims_import import PREFIX


YEAR = r'(?<![\w-])20\d\d\b'
ORIGIN_PHRASE = re.compile(
    r'(?:\b(?:hallazgos?|no conformidad(?:es)?|auditoria)\s+de'
    r'|\b(?:detectad[oa]s?|originad[oa]s?|identificad[oa]s?|nuev[oa]s?)\s+(?:en|durante|de))'
    r'\s+(?:el (?:ano )?)?$')
CUT_PHRASE = re.compile(
    r'(?:\b(?:subsan\w*|cerr\w*|correg\w*|pendientes?|abiert[oa]s?)\s+(?:en|durante)'
    r'|\b(?:cierre|corte)\s+de)\s+(?:el (?:ano )?)?$')


def _year_filters(q, *, progress, pending, closed):
    origins, cuts, contextual = set(), set(), set()
    years = set()
    for match in re.finditer(YEAR, q):
        year = match.group()
        years.add(year)
        before = q[:match.start()]
        if ORIGIN_PHRASE.search(before):
            origins.add(year)
        elif CUT_PHRASE.search(before):
            cuts.add(year)
        elif re.search(r'\b(?:en|durante)\s+(?:el ano )?$', before):
            contextual.add(year)
    if not years:
        return None, None
    if len(years) == 1:
        year, = years
        if progress or pending:
            return None, year
        if origins and closed and not cuts and not contextual:
            return year, None
        return (year if origins or not (cuts or closed) else None), year
    # Un marco temporal inicial («En 2025, ...») fija el corte si la cohorte es explícita.
    if origins and not cuts:
        cuts = contextual
    if len(origins) == len(cuts) == 1 and origins | cuts == years:
        return next(iter(origins)), next(iter(cuts))
    raise ValueError('Aclara el año de origen de los hallazgos y el año de cierre o corte que deseas consultar.')


def answer(question, *, use_model=True):
    q = _plain(question)
    progress = 'avance' in q or 'progreso' in q
    pending = any(w in q for w in ('pendient','abiert','en proceso'))
    closed = any(w in q for w in ('subsan','cerr','cierre verificado','corregid'))
    try:
        origin, requested_cut = _year_filters(q, progress=progress, pending=pending, closed=closed)
    except ValueError as exc:
        return dict(answer=str(exc), scope='registros', evidence=[], citations=[],
                    coverage='insufficient_evidence', mode='audit_records', model=None,
                    limitations=[], case_guides=[], notice='')

    evidence, ids = [], {}

    def cite(row):
        if row.id not in ids:
            ids[row.id] = len(evidence)+1
            evidence.append(dict(id=ids[row.id], source=row.source.code+' — '+row.source.title,
                section=row.provision_code+' — '+row.heading, excerpt=row.content, score=1,
                source_type='registros', source_id=row.source_id, provision_id=row.id,
                origin=row.origin.to_dict(), record_code=row.provision_code))
        return f'[{ids[row.id]}]'

    rows = LegalProvision.query.join(LegalSource).filter(LegalSource.status=='active',
        LegalSource.code.like(PREFIX+'AUD-%')).order_by(LegalSource.code, LegalProvision.sort_order).all()
    snapshots, proofs = {}, {}
    for row in rows:
        code = row.source.code.removeprefix(PREFIX)
        if code.startswith('AUD-REG-'):
            snapshots.setdefault(code[-4:], {})[row.provision_code] = row
        elif code.startswith('AUD-EV-'):
            proofs[(code,row.heading)] = row
    cut = requested_cut or max(snapshots,default='')
    first_seen = {}
    for year in sorted(snapshots):
        for code in snapshots[year]:
            first_seen.setdefault(code, year)
    lines, explanations = [], {}
    for year in sorted(snapshots) if progress and not requested_cut else [cut]:
        if year not in snapshots:
            lines.append(f'Sin registro de auditoría para {year}.')
            continue
        details, verified = [], 0
        cohort = {code: snapshots[year].get(code,snapshots[first][code])
                  for code,first in first_seen.items() if first <= year}
        for code,row in cohort.items():
            if origin and first_seen[code] != origin:
                continue
            f = dict(line.split(': ',1) for line in row.content.splitlines() if ': ' in line)
            proof = proofs.get((f['Evidencia'],code))
            try:
                verified_year = str(date.fromisoformat(f['Verificación']).year)
            except ValueError:
                verified_year = ''
            valid = bool(code in snapshots[year] and proof and f['Estado']=='Cerrado'
                         and verified_year and first_seen[code] <= verified_year <= year)
            if closed and (not valid or verified_year != year) or pending and valid:
                continue
            verified += int(valid)
            status = 'Cierre verificado' if valid else ('Sin cierre acreditado' if f['Estado']=='Cerrado' else f['Estado'])
            if code not in snapshots[year]:
                status = 'Sin seguimiento en este corte'
            note = (f"{code} · {f['Proceso']} · {f['Detección']}. {f['Acción']}. Responsable: "
                    f"{f['Responsable']}. {status} {cite(row)}")
            detected = snapshots[first_seen[code]][code]
            if detected.id != row.id:
                note += f". Detección inicial {cite(detected)}"
            if valid:
                note += f". Verificación {f['Verificación']}: {f['Evidencia']} {cite(proof)}"
            else:
                note += '. Sin evidencia de cierre verificado.'
            details.append(note)
            explanations[str(len(explanations)+1)] = (
                f"{code} cuenta con un acta de comprobación {cite(proof)}." if valid else
                f"La revisión de {code} corresponde a {f['Responsable']} y la fila sigue sin cierre acreditado {cite(row)}.")
        label = 'cierres verificados' if closed else 'hallazgos pendientes' if pending else 'hallazgos'
        summary = f"Corte {year}: {len(details)} {label}" + (f' originados en {origin}' if origin else '') + '.'
        if progress:
            summary += f' {verified} con cierre verificado y {len(details)-verified} pendientes.'
        lines.extend([summary,*details])

    selected, model = [], None
    if explanations and use_model:
        try:
            selected, model = llm_service.select_passages(question, explanations)
        except (llm_service.LLMUnavailable,llm_service.LLMInvalid):
            pass
    if selected:
        lines.append('Interpretación seleccionada por el modelo: '+' '.join(explanations[i] for i in selected))
    return dict(answer='\n'.join(lines), scope='registros', evidence=evidence, citations=list(ids.values()),
                coverage='evidence_found' if cut in snapshots else 'insufficient_evidence',
                mode='audit_model' if selected else 'audit_records', model=model if selected else None,
                limitations=[], case_guides=[], notice='Cómputo sobre registros del ejercicio académico UNSA.')
