"""Consulta DPO e importación atómica del editable recibido."""
from datetime import date
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from flask import Blueprint, request
from sqlalchemy.exc import IntegrityError
from werkzeug.utils import secure_filename

from ..errors import ValidationError, ConflictError, NotFoundError, ok
from ..extensions import db
from ..models import LegalSource, LegalProvision
from ..models.legal_knowledge import PimsHeader
from ..security import require_role
from ..services.pims_import import import_document, PREFIX

bp = Blueprint('documents', __name__)


@bp.get('/documents')
@require_role('dpo')
def documents():
    rows = db.session.query(PimsHeader, LegalSource).join(LegalSource).filter(
        LegalSource.status == 'active').order_by(LegalSource.code)
    return ok([dict(h.metadata_json, id=s.id) for h,s in rows])


@bp.get('/documents/<int:source_id>')
@require_role('dpo')
def document(source_id):
    header = db.session.get(PimsHeader, source_id)
    if not header:
        raise NotFoundError('Documento no disponible.')
    rows = LegalProvision.query.filter_by(source_id=source_id).order_by(LegalProvision.sort_order)
    extra = {}
    code = header.metadata_json['code']
    if code.startswith('AUD-AVA-'):
        from ..services.audit_findings import answer
        extra['balance'] = answer('avance '+code[-4:], use_model=False)['answer']
    return ok(dict(header.metadata_json, **extra, id=source_id, sections=[
        dict(id=r.id, code=r.provision_code, title=r.heading, content=r.content, locator=r.origin.locator)
        for r in rows]))


@bp.post('/documents')
@require_role('dpo')
def upload():
    request.max_content_length = 4 * 1024 * 1024
    item = {key: request.form.get(key, '').strip() for key in
            ('code','title','period','owner','date','version','state','kind')}
    if not all(0 < len(v) <= 120 for v in item.values()):
        raise ValidationError('Completa los campos de cabecera (hasta 120 caracteres).')
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{1,59}', item['code']) or item['kind'] not in ('procedimiento','registro'):
        raise ValidationError('Revisa el código y el tipo documental.')
    if not re.fullmatch(r'\d{4}(?:[-–]\d{4})?', item['period']) or len(item['version']) > 40:
        raise ValidationError('Periodo o versión inválidos.')
    try:
        date.fromisoformat(item['date'])
    except ValueError:
        raise ValidationError('Fecha inválida.')
    if item['code'].startswith('AUD-'):
        raise ValidationError('El prefijo AUD- está reservado para el expediente catalogado.')
    file = request.files.get('file')
    name = secure_filename(file.filename or '') if file else ''
    ext = Path(name).suffix.lower()
    if ext not in ('.docx','.xlsx','.md'):
        raise ValidationError('Selecciona un DOCX, XLSX o Markdown.')
    if LegalSource.query.filter_by(code=PREFIX+item['code']).first():
        raise ConflictError('El código ya existe.')
    item.update(file=name, template=None)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / ('documento'+ext)
        file.save(path)
        try:
            if ext != '.md':
                with ZipFile(path) as archive:
                    if len(archive.infolist()) > 1000 or sum(i.file_size for i in archive.infolist()) > 8_000_000:
                        raise ValueError()
            source, count = import_document(item, path, uploaded=True)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            raise ConflictError('El código o el contenido del archivo ya está registrado.')
        except Exception:
            db.session.rollback()
            raise ValidationError('Archivo inválido. Comprueba los apartados numerados o las filas con encabezado Código.')
    return ok(dict(id=source.id, sections=count),201)
