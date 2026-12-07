from io import BytesIO

import pytest
from docx import Document
from openpyxl import Workbook

from dsar_api.extensions import db
from dsar_api.models import LegalProvision, LegalSource
from dsar_api.services.pims_import import import_pims, PREFIX
from tests.conftest import DPO


def test_verified_cohort_changes_with_database(app,client):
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
