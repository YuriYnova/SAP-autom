import hashlib
import re
from collections import Counter
from pathlib import Path
from functools import lru_cache
import json

from jsonschema import Draft202012Validator

from openpyxl import load_workbook, Workbook
from openpyxl.utils.cell import column_index_from_string

FIELDS = (
    ('estrutura', 'B', 'COD. EST.'),
    ('tag', 'C', 'TAG SAP'),
    ('descricao', 'D', 'DESCRIÇÃO'),
    ('ordenacao', 'E', 'CAMPO ORD.'),
    ('ct_local', 'F', 'CENTRO TRAB. RESP.'),
    ('custo', 'G', 'CENTRO DE CUSTO'),
    ('grupo', 'H', 'GRUPO'),
    ('ct_responsavel', 'I', 'CENTRO TRAB. RESP.'),
)
HEADERS = ('Linha', 'TAG', 'Descrição', 'Status', 'Mensagem', 'Segundos', 'Data UTC', 'Tentativas')
PHASES = ('lookup', 'open', 'fill', 'discard')
ACTIONS = ('reset', 'click', 'fill', 'select', 'key', 'visible', 'value', 'text')


def hash_file(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@lru_cache(maxsize=1)
def model_validator():
    schema_path = Path(__file__).resolve().parent.parent / 'models' / 'schema.json'
    return Draft202012Validator(json.loads(schema_path.read_text(encoding='utf-8')))


def check_model(model):
    failure = next(model_validator().iter_errors(model), None)
    if failure is not None:
        location = '.'.join(map(str, failure.path)) or 'modelo'
        raise ValueError(f'Modelo inválido em {location}: {failure.validator}')
    fields = model['fields']
    for rule in fields.values():
        if 'column' in rule:
            if column_index_from_string(rule['column'].upper()) > 16384:
                raise ValueError('Coluna fora da faixa do Excel.')
        if 'pattern' in rule:
            re.compile(rule['pattern'])
    for phase in PHASES:
        for step in model['steps'][phase]:
            for key in ('field', 'when'):
                if key in step and step[key] not in fields:
                    raise ValueError(f"Campo desconhecido em {phase}: {step[key]}")
    return model


def workbook_sheets(path):
    if Path(path).suffix.lower() not in ('.xlsx', '.xlsm'):
        raise ValueError('Selecione um arquivo XLSX ou XLSM.')
    wb = load_workbook(path, read_only=True, keep_links=False)
    try:
        return wb.sheetnames
    finally:
        wb.close()


def cell_text(raw, cached):
    if raw.data_type == 'f' and cached.value is None:
        raise ValueError('Fórmula sem resultado em cache. Recalcule o arquivo no Excel.')
    if cached.data_type == 'e':
        raise ValueError(f'Erro Excel {cached.value}.')
    value = cached.value
    if value is None:
        return ''
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool):
        raise ValueError('Valor lógico em campo de cadastro.')
    if isinstance(value, (int, float)) and int(value) == value:
        if abs(value) >= 10**15:
            raise ValueError('Identificador numérico longo. Use texto no Excel.')
        fmt = raw.number_format
        if re.fullmatch(r'0+', fmt):
            return str(int(value)).zfill(len(fmt))
        if fmt == 'General':
            return str(int(value))
    raise ValueError('Formato de identificador ambíguo. Use texto no Excel.')


def read_rows(path, sheet, header, start, end, model):
    if not 1 <= header < start or end is not None and not start <= end <= 1048576:
        raise ValueError('Intervalo de linhas inválido.')
    fields = model['fields']
    columns = {key: column_index_from_string(rule['column'].upper())
               for key, rule in fields.items() if 'column' in rule}
    bound = max(columns.values())
    raw = load_workbook(path, read_only=True, keep_links=False)
    try:
        cached = load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            ws = raw[sheet]
            stored = cached[sheet]
            ws.reset_dimensions()
            stored.reset_dimensions()
            labels = next(ws.iter_rows(min_row=header, max_row=header, max_col=bound), ())
            for key, col in columns.items():
                label = fields[key].get('header')
                if label and (not labels or str(labels[col-1].value).strip().upper() != label.upper()):
                    raise ValueError(f"Cabeçalho esperado em {fields[key]['column']}{header}: {label}")
            rows = []
            options = dict(min_row=start, max_row=end, max_col=bound)
            for number, (original, values) in enumerate(zip(ws.iter_rows(**options), stored.iter_rows(**options)), start):
                if all(original[col-1].value is None for col in columns.values()):
                    continue
                data = {}
                issues = []
                for key, rule in fields.items():
                    try:
                        if key in columns:
                            index = columns[key] - 1
                            data[key] = cell_text(original[index], values[index])
                        else:
                            data[key] = str(rule['fixed']).strip()
                    except ValueError as exc:
                        issues.append(f'{key}: {exc}')
                rows.append({'line': number, 'data': data, 'issues': issues})
            return rows
        finally:
            cached.close()
    finally:
        raw.close()


def validate(rows, model):
    counts = Counter(row['data'].get('tag', '').upper() for row in rows)
    for row in rows:
        data = row['data']
        issues = list(row.get('issues', []))
        for key, rule in model['fields'].items():
            value = data.get(key, '')
            if not value and (rule.get('required') or key in ('tag', 'estrutura', 'descricao')):
                issues.append(f'{key}: obrigatório')
            elif value and rule.get('pattern') and not re.fullmatch(rule['pattern'], value):
                issues.append(f'{key}: formato inválido')
        if data.get('tag') and counts[data['tag'].upper()] > 1:
            issues.append('TAG repetida no lote.')
        row['status'] = 'ERRO' if issues else 'VALIDADO'
        row['message'] = ' · '.join(issues)
    # A hierarquia usa o campo pai explícito, nunca a estrutura textual da TAG.
    by_tag = {r['data'].get('tag', '').upper(): r for r in rows if r['status'] == 'VALIDADO'}
    pending = {}
    ordered = []
    for row in rows:
        chain = []
        seen = set()
        cursor = row
        while cursor and cursor['line'] not in pending and cursor['line'] not in seen:
            chain.append(cursor)
            seen.add(cursor['line'])
            cursor = by_tag.get(cursor['data'].get('pai', '').upper())
        if cursor and cursor['line'] in seen:
            for entry in chain:
                entry.update(status='ERRO', message='Dependência hierárquica circular.')
        for entry in reversed(chain):
            pending[entry['line']] = True
            ordered.append(entry)
    return ordered


def export_rows(path, rows):
    import csv
    if str(path).lower().endswith('.csv'):
        with open(path, 'w', newline='', encoding='utf-8-sig') as stream:
            writer = csv.writer(stream, delimiter=';')
            writer.writerow(HEADERS)
            for row in rows:
                writer.writerow(["'" + value if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')) else value
                                 for value in row])
    else:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'Resultados'
        sheet.append(HEADERS)
        for row in rows:
            sheet.append(row)
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = 's'
        workbook.save(path)
