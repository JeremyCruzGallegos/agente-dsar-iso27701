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
    if len(years) == 2 and closed and len(origins) == 2 and not cuts:
        ordered = sorted(origins)
        return ordered[0], ordered[1]
    # Un marco temporal inicial («En 2025, ...») fija el corte si la cohorte es explícita.
    if origins and not cuts:
        cuts = contextual
    if len(origins) == len(cuts) == 1 and origins | cuts == years:
        return next(iter(origins)), next(iter(cuts))
    raise ValueError('Aclara el año de origen de los hallazgos y el año de cierre o corte que deseas consultar.')


def answer(question, *, use_model=True):
    q = _plain(question)
    hypothetical = bool(re.search(r'que pasaria|que sucede|consecuencias?|si .*no (?:fueran |son |se )?(?:levantad|subsanad|corregid|cerrad)|sin (?:levantar|subsanar|corregir)', q))
    progress = 'avance' in q or 'progreso' in q
    pending = any(w in q for w in ('pendient','abiert','en proceso'))
    closed = any(w in q for w in ('subsan','cerr','cierre verificado','corregid'))
    full_cohort = bool(re.search(r'acciones\s+y\s+(?:no conformidades|hallazgos|disconformidades)', q))
    try:
        origin, requested_cut = _year_filters(q, progress=progress, pending=pending, closed=closed)
    except ValueError as exc:
        return dict(answer=str(exc), scope='registros', evidence=[], citations=[],
                    coverage='insufficient_evidence', mode='audit_records', model=None,
                    limitations=[], case_guides=[], notice='')
    if full_cohort and closed:
        progress, closed = True, False
    if hypothetical:
        pending, closed, progress = False, False, False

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
            if f.get('Causa probable'):
                note += (f". La causa probable registrada es {f['Causa probable']} "
                         f"El impacto potencial es {f['Impacto potencial']} "
                         f"El control asociado es {f['Control PIMS asociado']} "
                         f"Para cerrar se requiere {f['Criterio de cierre']}")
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

    if hypothetical and evidence:
        procedure = (LegalProvision.query.join(LegalSource).filter(
            LegalSource.code == PREFIX+'D34', LegalSource.status == 'active')
            .order_by(LegalProvision.sort_order).all())
        for row in procedure:
            cite(row)
            evidence[-1]['source_type'] = 'procedimiento'
        summary = (f'En el corte {cut} hay {len(details)} hallazgos sin cierre acreditado. '
                   'Mantenerlos sin corregir dejaría sin demostrar la eficacia de las medidas y permitiría '
                   'que se repitan los fallos de acreditación de identidad, comunicación al titular y control de copias.')
        if procedure:
            refs = ' '.join(cite(row) for row in procedure)
            summary += (f' Según D34, corresponde registrar cada desviación, contener su efecto, analizar la causa, '
                        f'asignar responsable y plazo, comprobar nuevos casos por un revisor distinto y documentar '
                        f'la decisión de cierre; si el fallo se repite, se reabre el registro. {refs}')
        summary += (' Esto es una consecuencia posible del escenario simulado, no evidencia de que haya ocurrido '
                    'una sanción o una auditoría real de la UNSA.\n\nHallazgos que requieren seguimiento:\n')
        generated, model = None, None
        if use_model and procedure:
            fragments = '\n'.join(
                f"[{item['id']}] {item['source']} {item['section']}: {item['excerpt'][:650]}"
                for item in evidence)
            try:
                response = llm_service.generate([
                    {'role': 'system', 'content': (
                        'Analiza una hipótesis sobre el PIMS académico simulado de la UNSA. '
                        'Explica en español claro las consecuencias para los titulares y el proceso, '
                        'la acción correctiva y el criterio de cierre. Distingue hechos registrados '
                        'de consecuencias posibles. Cita [n] en cada conclusión usando solo los IDs dados. '
                        'No inventes sanciones, plazos ni hechos nuevos. Máximo 180 palabras.')},
                    {'role': 'user', 'content': question+'\n\nEvidencia:\n'+fragments},
                ])
                found = set(response['citations'])
                if found and found.issubset(set(ids.values())) and re.search(r'\[\d+\]', response['answer']):
                    generated, model = response['answer'], response['model']
            except (llm_service.LLMUnavailable, llm_service.LLMInvalid):
                pass
        if generated:
            summary = generated + '\n\nHallazgos registrados:\n'
        else:
            interpretations = []
            for row in cohort.values():
                if origin and first_seen[row.provision_code] != origin:
                    continue
                fields = dict(line.split(': ', 1) for line in row.content.splitlines() if ': ' in line)
                if not fields.get('Causa probable'):
                    continue
                interpretations.append(
                    f"{row.provision_code}: La observación surge porque {fields['Causa probable']} "
                    f"Si no se corrige, {fields['Impacto potencial'].lower()} "
                    f"El control propuesto es {fields['Control PIMS asociado']} "
                    f"La medida solo puede considerarse cerrada al cumplir este criterio: "
                    f"{fields['Criterio de cierre']} {cite(row)}"
                )
            if interpretations:
                summary = summary.split('\n\nHallazgos que requieren seguimiento:')[0]
                summary += '\n\nInterpretación de cada observación:\n' + '\n\n'.join(interpretations)
                summary += '\n\nRegistros y estado:\n'
        return dict(answer=summary+'\n'.join(lines[1:]), scope='registros', evidence=evidence,
                    citations=list(ids.values()), coverage='evidence_found', mode='audit_model' if generated else 'audit_analysis',
                    model=model, limitations=['Consecuencias hipotéticas; no se infieren sanciones sin fuente aplicable.'],
                    case_guides=[], notice='Análisis académico sobre registros y procedimiento PIMS simulados.')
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
