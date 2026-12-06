import copy
import json
import os
import queue
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook
from playwright.sync_api import sync_playwright

from studio import domain, store
from studio.sap import Review, Worker

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT/'models/il01.json').read_text(encoding='utf-8'))
MOCK = """<!doctype html><h1 id="session">Fiori de teste</h1>
<input id="query"><button id="find">Consultar</button><div id="result"></div>
<button id="open">Criar</button><div id="form" hidden>
<input id="tag"><input id="description"><button id="cancel">Cancelar</button>
<button id="save">Salvar</button></div><div id="discarded" hidden>Descartado</div>
<div id="success" hidden>Salvo</div>
<script>
const get = id => document.getElementById(id);
get('find').onclick = () => {
    const tag = get('query').value;
    get('result').innerHTML = '';
    const message = document.createElement('span');
    message.id = localStorage.getItem(tag) ? 'found' : 'missing';
    message.textContent = localStorage.getItem(tag) ? tag : 'Ausente';
    get('result').append(message);
};
get('open').onclick = () => get('form').hidden = false;
get('cancel').onclick = () => { get('form').hidden = true; get('discarded').hidden = false; };
get('save').onclick = () => {
    localStorage.setItem(get('tag').value, get('description').value);
    get('form').hidden = true;
    get('success').hidden = false;
};
</script>"""
MODEL = {
    **BASE, 'session':'#session', 'found':'#found', 'missing':'#missing', 'result_tag':'#found',
    'discarded':'#discarded','save':'#save','success':'#success',
    'steps':{
        'lookup':[{'action':'reset'},{'action':'fill','selector':'#query','field':'tag'},
                  {'action':'click','selector':'#find'}],
        'open':[{'action':'click','selector':'#open'}],
        'fill':[{'action':'fill','selector':'#tag','field':'tag'},
                {'action':'fill','selector':'#description','field':'descricao'},
                {'action':'value','selector':'#description','field':'descricao'}],
        'discard':[{'action':'click','selector':'#cancel'}],
    },
}


class StudioTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        original_root, original_db = store.ROOT, store.DB
        self.addCleanup(setattr,store,'ROOT',original_root)
        self.addCleanup(setattr,store,'DB',original_db)
        store.ROOT, store.DB = self.root, self.root/'db.sqlite3'
        store.init()

    def test_excel_mapping_and_original(self):
        wb = Workbook()
        sheet = wb.active
        sheet.title = 'Cadastro'
        for _,col,label in domain.FIELDS:
            sheet[col+'7'] = label
        for line, tag in [(8,'AAA-F1'),(10,'AAA-F2')]:
            for col, value in zip('BCDEFGHI', ['ICE',tag,'Área',100,'RESP A',4320,101,'RESP B']):
                sheet[f'{col}{line}'] = value
        sheet['G8'].number_format = '000000'
        sheet['G10'] = '=1+2'
        sheet['B10000'].number_format = '000000'
        source = self.root/'dados.xlsm'
        wb.save(source)
        digest = domain.hash_file(source)
        rows = domain.read_rows(source,'Cadastro',7,8,None,BASE)
        self.assertEqual([r['line'] for r in rows],[8,10])
        self.assertEqual(rows[0]['data']['ct_local'],'RESP A')
        self.assertEqual(rows[0]['data']['ct_responsavel'],'RESP B')
        self.assertEqual(rows[0]['data']['custo'],'004320')
        self.assertIn('Fórmula sem resultado',rows[1]['issues'][0])
        domain.export_rows(self.root/'resultados.xlsx',[(8,'=1+2')])
        self.assertEqual(load_workbook(self.root/'resultados.xlsx').active['B2'].data_type,'s')
        self.assertEqual(domain.hash_file(source),digest)

    def test_hierarchy_and_duplicates(self):
        def row(number, tag, parent=''):
            return {'line':number,'data':{'tag':tag,'pai':parent,'estrutura':'ICE','descricao':'A'}}
        rows = domain.validate([row(1,'FILHO','PAI'),row(2,'PAI'),row(3,'X','Y'),row(4,'Y','X'),
                                row(5,'DUP'),row(6,'dup')], BASE)
        self.assertEqual([r['line'] for r in rows[:2]],[2,1])
        self.assertTrue(all(r['status']=='ERRO' for r in rows[2:]))

    def test_imports_large_workbook(self):
        wb = Workbook(write_only=True)
        sheet = wb.create_sheet('Cadastro')
        for _ in range(6):
            sheet.append([])
        sheet.append([None]+[label for _,_,label in domain.FIELDS])
        for line in range(10000):
            sheet.append([None,'ICE',f'AAA-{line:05}','ÁREA'])
        filename = self.root/'grande.xlsx'
        wb.save(filename)
        rows = domain.read_rows(filename,'Cadastro',7,8,None,BASE)
        self.assertEqual(len(domain.validate(rows,BASE)),10000)
        self.assertEqual(rows[-1]['line'],10007)

    def test_recovery_and_backup(self):
        rows = domain.validate([{'line':8,'data':{'tag':'A','estrutura':'ICE','descricao':'A'}}],BASE)
        batch = store.create_batch({'name':'QA'},BASE,'digest','efetivo',rows)
        item = store.run('select id from items where batch=?',(batch,))[0]['id']
        store.status(item,'GRAVACAO_INICIADA')
        store.init()
        self.assertEqual(store.run('select status from items')[0]['status'],'REVISAO')
        file = self.root/'backup.sqlite3'
        store.backup(file)
        store.status(item,'CONCLUIDO')
        store.restore(file)
        self.assertEqual(store.run('select status from items')[0]['status'],'REVISAO')

    def test_engine_checkpoints_with_simulated_adapter(self):
        class Control:
            def __init__(self, click=lambda:None, wait=lambda:None):
                self.click = click
                self.wait_for = wait

        class Adapter(Worker):
            env = None

            def __init__(self):
                super().__init__(queue.Queue())
                self.env = {'name':'QA','type':'Qualidade','url':'https://fiori-test.invalid/app'}
                self.existing = set()
                self.clicks = 0
                self.fail_confirmation = False

            def guard(self, model):
                pass

            def lookup(self, data, model):
                self.tag = data['tag']
                return self.tag in self.existing

            def steps(self, steps, data, model):
                pass

            def locator(self, selector):
                if selector == '#save':
                    def save():
                        self.assert_checkpoint()
                        self.clicks += 1
                        self.existing.add(self.tag)
                    return Control(click=save)
                if selector == '#success' and self.fail_confirmation:
                    def wait():
                        raise Review('Confirmação indisponível.')
                    return Control(wait=wait)
                return Control()

            def assert_checkpoint(self):
                record = store.run('select status from items order by id desc limit 1')[0]
                if record['status'] != 'GRAVACAO_INICIADA':
                    raise AssertionError('Gravação sem checkpoint.')

        worker = Adapter()
        rows = domain.validate([{'line':8,'data':{'tag':'A','estrutura':'ICE','descricao':'A'}}], MODEL)

        def execute(mode):
            batch = store.create_batch(worker.env,MODEL,'digest',mode,rows)
            worker.execute(batch)
            state = store.run('select status from items where batch=?',(batch,))[0]['status']
            return batch,state

        self.assertEqual(execute('simulacao')[1],'SIMULADO')
        self.assertEqual(worker.clicks,0)
        self.assertEqual(execute('efetivo')[1],'CONCLUIDO')
        self.assertEqual(execute('efetivo')[1],'EXISTENTE')
        self.assertEqual(worker.clicks,1)
        rows[0]['data']['tag']='B'
        worker.fail_confirmation = True
        batch,state = execute('efetivo')
        self.assertEqual(state,'REVISAO')
        worker.execute(batch)
        self.assertEqual(worker.clicks,2)
        worker.execute(batch,reconcile=True)
        self.assertEqual(store.run('select status from items where batch=?',(batch,))[0]['status'],'EXISTENTE')
        self.assertEqual(worker.clicks,2)

    def test_browser_simulation_creation_and_reconciliation(self):
        with sync_playwright() as p:
            executable = os.environ.get('YNOVA_CHROMIUM_EXECUTABLE')
            if not executable and not Path(p.chromium.executable_path).exists():
                executable = shutil.which('chromium')
                if not executable or subprocess.run([executable, '--version'],capture_output=True).returncode:
                    self.skipTest('Chromium indisponível neste sistema')
            options = {'executable_path':executable} if executable else {}
            browser = p.chromium.launch(**options)
            try:
                worker = Worker(queue.Queue())
                worker.env = {'name':'QA','type':'Qualidade','url':'https://fiori-test.invalid/app'}
                worker.page = browser.new_page()
                worker.page.set_default_timeout(1600)
                worker.page.route('https://fiori-test.invalid/**',lambda route:route.fulfill(body=MOCK,content_type='text/html'))
                worker.page.goto(worker.env['url'])
                row = [{'line':8,'data':{'tag':'AAA-F1','estrutura':'ICE','descricao':'ÁREA'}}]
                rows = domain.validate(row,MODEL)

                def execute(model, mode):
                    batch = store.create_batch(worker.env,model,'digest',mode,rows)
                    worker.execute(batch)
                    return store.run('select id,status from items where batch=?',(batch,))[0]

                self.assertEqual(execute(MODEL,'simulacao')['status'],'SIMULADO')
                self.assertIsNone(worker.page.evaluate("localStorage.getItem('AAA-F1')"))
                blocked = copy.deepcopy(MODEL)
                blocked['steps']['fill'].append({'action':'click','selector':'button#save'})
                self.assertEqual(execute(blocked,'simulacao')['status'],'REVISAO')
                self.assertEqual(execute(MODEL,'efetivo')['status'],'CONCLUIDO')
                self.assertEqual(worker.page.evaluate("localStorage.getItem('AAA-F1')"),'ÁREA')
                self.assertEqual(execute(MODEL,'efetivo')['status'],'EXISTENTE')
                row[0]['data']['tag']='AAA-F2'
                uncertain = copy.deepcopy(MODEL)
                uncertain['success'] = '#unavailable'
                result = execute(uncertain,'efetivo')
                self.assertEqual(result['status'],'REVISAO')
                batch = store.run('select batch from items where id=?',(result['id'],))[0]['batch']
                worker.execute(batch, reconcile=True)
                self.assertEqual(store.run('select status from items where id=?',(result['id'],))[0]['status'],'EXISTENTE')
            finally:
                browser.close()


if __name__ == '__main__':
    unittest.main()
