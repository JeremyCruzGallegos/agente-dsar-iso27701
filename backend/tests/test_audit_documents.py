from io import BytesIO

import pytest
from docx import Document
from openpyxl import Workbook

from dsar_api.extensions import db
from dsar_api.models import LegalProvision, LegalSource
from dsar_api.services.pims_import import import_pims, PREFIX
from tests.conftest import DPO


@pytest.fixture
def offline_chat(app, client, monkeypatch):
    monkeypatch.setattr('dsar_api.services.llm_service.select_passages', lambda *_: ([], None))
    with app.app_context():
        import_pims()

    def ask(scope, question):
        response = client.post('/api/case-analysis', headers=DPO, json=dict(scope=scope, case=question))
        assert response.status_code == 200
        return response.json['data']
    return ask


def test_year_roles_and_evidence(offline_chat):
    standard = offline_chat('auditoria', '¿Cuántas no conformidades de 2024 se subsanaron en 2025?')
    inverted = offline_chat('auditoria', 'En 2025, ¿cuántas no conformidades de 2024 se subsanaron?')
    assert inverted == standard
    assert standard['mode'] == 'audit_records'
    assert '2 cierres verificados originados en 2024' in standard['answer']
    cited = [row for row in standard['evidence'] if row['id'] in standard['citations']]
    for code in ('NC-2024-01', 'NC-2024-02'):
        matching = [row for row in cited if code in row['section']]
        for source in ('AUD-REG-2024', 'AUD-REG-2025', 'AUD-EV-'):
            assert any(source in row['source'] and f"[{row['id']}]" in standard['answer'] for row in matching)
    reverse = offline_chat('auditoria', '¿Cuántos hallazgos detectados en 2025 fueron cerrados durante 2024?')
    assert 'Corte 2024: 0 cierres verificados originados en 2025' in reverse['answer']
    unclear = offline_chat('auditoria', '¿Cuántos hallazgos se cerraron entre 2024 y 2025?')
    assert 'aclara' in unclear['answer'].lower() and not unclear['evidence']


def test_hypothetical_audit_uses_records_and_pims(offline_chat, monkeypatch):
    from dsar_api.services import llm_service
    monkeypatch.setattr(llm_service, 'generate', lambda *_: (_ for _ in ()).throw(
        llm_service.LLMUnavailable('Modelo apagado')))
    data = offline_chat('auditoria',
        '¿Qué pasaría si las observaciones presentadas en la auditoría de 2024 no fueran levantadas?')
    assert data['mode'] == 'audit_analysis'
    assert 'analizar la causa' in data['answer']
    assert 'NC-2024-01' in data['answer']
    assert any('D34' in item['source'] for item in data['evidence'])
    assert any('Impacto potencial:' in item['excerpt'] for item in data['evidence'])


def test_fast_audit_hypothesis_uses_records_without_ollama(offline_chat, app, monkeypatch):
    app.config['LLM_MAX_OUTPUT_TOKENS'] = 60
    monkeypatch.setattr('dsar_api.services.llm_service.generate', lambda *_: (_ for _ in ()).throw(
        AssertionError('No debe invocar Ollama')))
    data = offline_chat('auditoria',
        '¿Qué pasaría si las observaciones presentadas en la auditoría de 2024 no fueran levantadas?')
    assert data['mode'] == 'audit_analysis'
    assert 'NC-2024-01' in data['answer']


@pytest.mark.parametrize('scope,question,code', [
    ('pims', '¿Qué dice D34 sobre las acciones correctivas?', 'D34'),
    ('auditoria', 'Abre el plan de auditoría AUD-PLAN-2025', 'AUD-PLAN-2025'),
    ('auditoria', 'Explica los hallazgos del documento AUD-RES-2025', 'AUD-RES-2025'),
])
def test_explicit_document_content(offline_chat, scope, question, code):
    data = offline_chat(scope, question)
    cited = [row for row in data['evidence'] if row['id'] in data['citations']]
    assert cited and all(row['source'].startswith(PREFIX + code + ' —') for row in cited)
    assert cited[0]['excerpt'] in data['answer']
    if code == 'D34':
        assert 'acción contra la causa' in data['answer']


def test_document_code_with_finding_count(offline_chat):
    data = offline_chat('pims', 'Según D34, ¿cuántas no conformidades de 2024 se subsanaron en 2025?')
    assert data['mode'] == 'audit_records' and '2 cierres verificados' in data['answer']


@pytest.mark.parametrize('question,summary', [
    ('¿Cuál fue el avance de la auditoría de 2025?', '2 con cierre verificado y 2 pendientes'),
    ('¿Qué hallazgos seguían pendientes al cierre de 2025?', '2 hallazgos pendientes'),
    ('¿Qué hallazgos nuevos se detectaron en 2025?', '1 hallazgos originados en 2025'),
    ('Al cierre de 2025, ¿qué hallazgos de la auditoría de 2024 seguían pendientes?',
     '1 hallazgos pendientes originados en 2024'),
])
def test_audit_cut_and_cohort(offline_chat, question, summary):
    assert summary in offline_chat('auditoria', question)['answer']


def test_verified_cohort_changes_with_database(app,client, monkeypatch):
    monkeypatch.setattr('dsar_api.services.llm_service.select_passages', lambda *_: ([], None))
    with app.app_context():
        import_pims()
    def count():
        data = client.post('/api/case-analysis', headers=DPO, json=dict(scope='auditoria',
            case='¿Cuántas no conformidades de 2024 se subsanaron en 2025?')).json['data']
        assert 'NC-2025-01' not in data['answer']
        return data['answer']
    assert '2 cierres verificados' in count()
    with app.app_context():
        rows = LegalProvision.query.join(LegalSource).filter(LegalSource.code==PREFIX+'AUD-REG-2025')
        r = rows.filter(LegalProvision.provision_code=='NC-2024-01').one()
        r.content = r.content.replace('Estado: Cerrado','Estado: En proceso')
        other = rows.filter(LegalProvision.provision_code=='NC-2024-03').one()
        other.content = other.content.replace('Estado: En proceso','Estado: Cerrado')
        db.session.commit()
    answer = count()
    assert '1 cierres verificados' in answer and 'NC-2024-02' in answer and 'NC-2024-03' not in answer


@pytest.mark.parametrize('ext',['docx','xlsx','md'])
def test_uploaded_document_search_duplicate_and_rollback(app,client,ext):
    stream = BytesIO()
    if ext == 'docx':
        doc = Document()
        doc.add_heading('1. Control',level=1)
        doc.add_paragraph('control marfilnube')
        doc.save(stream)
    elif ext == 'xlsx':
        book = Workbook()
        book.active.append(['Código','Indicador'])
        book.active.append(['M01','control marfilnube'])
        book.save(stream)
    else:
        stream.write(b'## 1. Control\n\ncontrol marfilnube')
    content = stream.getvalue()
    def send(code,body,headers):
        return client.post('/api/documents',headers=headers,data=dict(code=code,title='Ensayo',owner='Curso',
            kind='procedimiento',state='Simulado',period='2025',date='2025-11-30',version='1',
            file=(BytesIO(body),'muestra.'+ext)))
    assert send('PRUEBA',content,{}).status_code == 401
    response = send('PRUEBA',content,DPO)
    assert response.status_code == 201
    assert send('PRUEBA',content,DPO).status_code == 409
    assert send('OTRO',content,DPO).status_code == 409
    assert send('INVALIDO',b'archivo sin apartados',DPO).status_code == 422
    with app.app_context():
        import_pims()
    data = client.post('/api/case-analysis',headers=DPO,json=dict(case='PRUEBA marfilnube',scope='pims')).json['data']
    assert 'marfilnube' in data['answer']
    row = data['evidence'][0]
    detail = client.get('/api/documents/'+str(row['source_id']),headers=DPO).json['data']
    assert any(s['id']==row['provision_id'] for s in detail['sections'])
    assert not any(d['code']=='INVALIDO' for d in client.get('/api/documents',headers=DPO).json['data'])
