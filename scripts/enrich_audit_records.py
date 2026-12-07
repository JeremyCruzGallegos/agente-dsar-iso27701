"""Amplía las matrices del ejercicio académico con criterios trazables de seguimiento."""
from pathlib import Path
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1] / 'docs' / 'pims' / 'auditoria'
DETAILS = {
    'NC-2024-01': ('No queda documentado si la identidad fue acreditada antes de tramitar el derecho.',
        'Acuse sin campo obligatorio para registrar el resultado de la comprobación.',
        'D20 §2: registrar resultado y mantener pendiente el expediente si falta acreditación.',
        'Muestra de acuses con resultado registrado y revisión independiente conforme a D34.'),
    'NC-2024-02': ('El titular podría no recibir constancia comprobable de la respuesta y el cierre.',
        'Revisión de cierre sin referencia obligatoria al envío o entrega.',
        'D20 §4 y D34: conservar referencia de comunicación y revisar su eficacia.',
        'Muestra de cierres con constancia de entrega y acta de verificación independiente.'),
    'NC-2024-03': ('Dos versiones vigentes pueden producir actuaciones contradictorias o uso de instrucciones obsoletas.',
        'Inventario de copias sin conciliación y retirada documentada.',
        'D11 §2: identificar versión vigente, retirar duplicados y actualizar inventario.',
        'Inventario conciliado, constancia de retirada y muestra sin copias duplicadas.'),
    'NC-2025-01': ('La derivación sin destinatario impide atribuir y seguir la atención de la solicitud.',
        'Hoja de derivación sin destinatario obligatorio.',
        'D20 §3: registrar destinatario, fecha y estado de la derivación.',
        'Muestra de derivaciones completas y comprobación por responsable distinto.'),
}

for year in (2024, 2025):
    path = ROOT / f'AUD-REG-{year}.xlsx'
    book = load_workbook(path)
    sheet = book['Seguimiento']
    headers = ('Impacto potencial', 'Causa probable', 'Control PIMS asociado', 'Criterio de cierre')
    for col, label in enumerate(headers, 11):
        sheet.cell(2, col, label)
    for row in range(3, sheet.max_row + 1):
        code = sheet.cell(row, 1).value
        if code in DETAILS:
            for col, value in enumerate(DETAILS[code], 11):
                sheet.cell(row, col, value)
    book.save(path)
    print(f'{path.name}: {sheet.max_row - 2} hallazgos enriquecidos')
