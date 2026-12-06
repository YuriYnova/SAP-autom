import json
import os
import queue
import threading
import time
from urllib.parse import urlsplit

from . import store
from .domain import PHASES


class Review(Exception):
    pass


def origin(url):
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or 443


def check_environment(env):
    url = urlsplit(env['url'])
    if not env['name'].strip() or url.scheme != 'https' or not url.hostname or url.username or url.password:
        raise ValueError('Informe nome e URL HTTPS corporativa sem credenciais.')
    if env.get('type') not in ('Qualidade', 'Produção'):
        raise ValueError('Selecione Qualidade ou Produção.')
    return env


def check_ready(env, model, mode):
    for key in ('session', 'found', 'missing', 'result_tag', 'discarded'):
        if not model.get(key):
            raise ValueError(f'Configure o indicador SAP: {key}.')
    for phase in PHASES:
        if not model['steps'][phase]:
            raise ValueError(f'Configure as etapas de {phase}.')
    if model['steps']['lookup'][0]['action'] != 'reset':
        raise ValueError('A consulta precisa começar por Reset para limpar resultados anteriores.')
    if not model.get('save'):
        raise ValueError('Identifique o botão Salvar para protegê-lo também durante a simulação.')
    if mode == 'efetivo' and not model.get('success'):
        raise ValueError('Configure a confirmação SAP de sucesso após salvar.')
    if mode == 'efetivo' and env['type'] == 'Produção':
        proof = store.run("""select distinct b.snapshot from batches b join items i on i.batch=b.id
                            where b.mode='efetivo' and i.status='CONCLUIDO'
                            and json_extract(b.snapshot,'$[0].type')='Qualidade'""")
        if not any(json.loads(row['snapshot'])[1] == model for row in proof):
            raise ValueError('Execute esta versão do modelo em Qualidade antes de usá-la em Produção.')


class Worker(threading.Thread):
    def __init__(self, events):
        super().__init__(daemon=True)
        self.events = events
        self.commands = queue.Queue()
        self.pause = threading.Event()
        self.stop = threading.Event()
        self.recording = False
        self.env = None
        self.page = None
        self.context = None

    def emit(self, action, value=None):
        self.events.put((action, value))

    def run(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as playwright:
            self.playwright = playwright
            while True:
                try:
                    command, args = self.commands.get(timeout=.15)
                except queue.Empty:
                    if self.page:
                        try:
                            self.page.wait_for_timeout(10)
                        except Exception:
                            self.page = None
                            self.emit('session', 'Navegador fechado')
                    continue
                if command == 'close':
                    return
                try:
                    getattr(self, command)(*args)
                except Exception as exc:
                    # Erros do navegador podem incluir URL de autenticação e conteúdo de páginas.
                    message = str(exc) if isinstance(exc, (ValueError, Review)) else f'Falha no navegador ({type(exc).__name__}). Confira a sessão e os seletores.'
                    self.emit('error', message)
                finally:
                    self.emit('idle')

    def connect(self, env):
        check_environment(env)
        self.recording = False
        if self.context:
            self.context.close()
        if getattr(self, 'browser', None):
            self.browser.close()
        opts = {'headless': False}
        if env.get('browser') == 'Edge':
            opts['channel'] = 'msedge'
        if os.environ.get('YNOVA_CHROMIUM_EXECUTABLE') and 'channel' not in opts:
            opts['executable_path'] = os.environ['YNOVA_CHROMIUM_EXECUTABLE']
        self.browser = self.playwright.chromium.launch(**opts)
        self.context = self.browser.new_context()
        self.page = self.context.new_page()
        self.env = env
        self.page.set_default_timeout(max(1000, min(60000, int(env.get('timeout', 10000)))))
        self.page.expose_binding('ynovaCapture', self.capture)
        self.page.add_init_script("""
          (() => {
            const selector = el => {
              if (el.id && !el.id.startsWith('__')) return '#' + CSS.escape(el.id);
              if (el.getAttribute('aria-label'))
                return el.localName + '[aria-label=' + JSON.stringify(el.getAttribute('aria-label')) + ']';
              return null;
            };
            document.addEventListener('click', e => {
              const el = e.target.closest('button, [role=button], [role=tab], [role=option], a');
              if (el && selector(el)) window.ynovaCapture('click', selector(el)).catch(() => {});
            }, true);
            document.addEventListener('change', e => {
              const el = e.target;
              if (!el.matches('input:not([type=password]),select,textarea') ||
                  /pass|senha|user|login|otp|token|mfa|email/i.test([el.id,el.name,el.autocomplete,el.getAttribute('aria-label')].join(' '))) return;
              if (selector(el)) window.ynovaCapture(el.matches('select') ? 'select' : 'fill', selector(el)).catch(() => {});
            }, true);
          })();
        """)
        self.page.goto(env['url'], wait_until='domcontentloaded')
        self.emit('session', 'Navegador aberto · login manual')

    def capture(self, source, action, selector):
        if self.recording and source['frame'] == self.page.main_frame and origin(source['frame'].url) == origin(self.env['url']):
            step = {'action': action, 'selector': selector}
            if action in ('fill', 'select'):
                step['literal'] = ''
            self.emit('capture', step)

    def set_recording(self, enabled, model):
        if enabled:
            if not model.get('session'):
                raise ValueError('Configure o indicador de sessão antes de gravar.')
            self.guard(model)
        self.recording = enabled
        self.emit('log', 'Captura iniciada no Fiori.' if enabled else 'Captura encerrada.')

    def guard(self, model):
        if not self.page or self.page.is_closed():
            raise Review('Reconecte o navegador.')
        if origin(self.page.url) != origin(self.env['url']):
            raise Review('Confirme a autenticação e o endereço do ambiente no navegador.')
        if model.get('session'):
            self.page.locator(model['session']).wait_for()

    def locator(self, selector):
        # Os modelos usam seletores declarativos. Valores importados não viram seletores.
        return self.page.locator(selector)

    def steps(self, steps, data, model):
        for step in steps:
            condition = step.get('when')
            if condition and not data.get(condition):
                continue
            self.guard(model)
            if model.get('busy'):
                self.locator(model['busy']).wait_for(state='hidden')
            action = step['action']
            if action == 'reset':
                self.page.goto(self.env['url'], wait_until='domcontentloaded')
                continue
            loc = self.locator(step['selector'])
            value = data.get(step['field'], '') if 'field' in step else str(step.get('literal', ''))
            if action in ('click', 'fill', 'select', 'key'):
                protected = model.get('save')
                if protected and loc.and_(self.locator(protected)).count():
                    raise Review('A etapa declarativa aponta para o controle Salvar.')
                if action == 'key' and value == 'Enter' and protected and self.locator(protected).count():
                    raise Review('Enter bloqueado enquanto o formulário de criação está aberto.')
            if action == 'click':
                loc.click()
            elif action == 'fill':
                loc.fill(value)
                loc.press('Tab')
            elif action == 'select':
                loc.select_option(value=value)
            elif action == 'key':
                if value not in ('Tab', 'Enter', 'ArrowDown', 'ArrowUp', 'Escape'):
                    raise ValueError('Tecla fora da lista de ações.')
                loc.press(value)
            elif action == 'visible':
                loc.wait_for()
            elif action == 'value':
                from playwright.sync_api import expect
                expect(loc).to_have_value(value)
            elif action == 'text':
                from playwright.sync_api import expect
                expect(loc).to_have_text(value)

    def lookup(self, data, model):
        self.steps(model['steps']['lookup'], data, model)
        self.guard(model)
        found = self.locator(model['found'])
        missing = self.locator(model['missing'])
        found.or_(missing).first.wait_for()
        has_result = found.is_visible()
        no_result = missing.is_visible()
        if has_result == no_result:
            raise Review('Consulta SAP sem resultado conclusivo.')
        if has_result:
            text = self.locator(model['result_tag']).inner_text().strip()
            if text.upper() != data['tag'].upper():
                raise Review('TAG retornada pela consulta difere da TAG solicitada.')
        return has_result

    def test_lookup(self, model, tag):
        if not model['steps']['lookup'] or model['steps']['lookup'][0]['action'] != 'reset':
            raise ValueError('Configure Reset no início da consulta.')
        if not tag or not all(model.get(key) for key in ('found', 'missing', 'result_tag', 'session')):
            raise ValueError('Informe a TAG e configure os indicadores da consulta.')
        self.emit('log', 'Consulta SAP: ' + ('TAG encontrada.' if self.lookup({'tag': tag}, model) else 'TAG ausente.'))

    def execute(self, batch, reconcile=False):
        batch_row = store.run('select * from batches where id=?', (batch,))[0]
        env, model = json.loads(batch_row['snapshot'])
        mode = batch_row['mode']
        if self.env != env:
            raise ValueError('Conecte-se ao ambiente com a configuração registrada neste lote.')
        check_ready(env, model, mode)
        self.guard(model)
        self.recording = False
        state = 'REVISAO' if reconcile else 'VALIDADO'
        items = store.run('select * from items where batch=? and status=? order by id', (batch, state))
        for item in items:
            while self.pause.is_set() and not self.stop.wait(.1):
                self.page.wait_for_timeout(10)
            if self.stop.is_set():
                break
            start = time.monotonic()
            data = json.loads(item['data'])
            attempted = False
            opened = False
            try:
                if reconcile:
                    exists = self.lookup(data, model)
                    result = 'EXISTENTE' if exists else 'REVISAO'
                    message = ('Objeto encontrado na reconciliação. Confira os campos.'
                               if exists else 'TAG ausente na consulta. Confira a situação no SAP antes de criar outro lote.')
                else:
                    store.status(item['id'], 'PROCESSANDO')
                    self.emit('refresh', batch)
                    if self.lookup(data, model):
                        result, message = 'EXISTENTE', 'TAG encontrada no SAP. Nenhuma alteração executada.'
                        for field, selector in model.get('compare', {}).items():
                            if self.locator(selector).inner_text().strip() != data.get(field, ''):
                                message += f' Divergência: {field}.'
                    else:
                        parent = data.get('pai', '')
                        if parent and not self.lookup({**data, 'tag': parent}, model):
                            raise ValueError('Local superior ausente no SAP.')
                        opened = True
                        store.mark_form_open(item['id'])
                        self.steps(model['steps']['open'], data, model)
                        self.steps(model['steps']['fill'], data, model)
                        self.guard(model)
                        if model.get('warning') and self.locator(model['warning']).is_visible():
                            raise Review('Mensagem SAP exige revisão.')
                        if mode == 'simulacao':
                            self.steps(model['steps']['discard'], data, model)
                            self.locator(model['discarded']).wait_for()
                            result, message = 'SIMULADO', 'Preenchimento testado e formulário descartado.'
                        else:
                            store.status(item['id'], 'GRAVACAO_INICIADA')
                            attempted = True
                            self.locator(model['save']).click()
                            if model.get('success'):
                                self.locator(model['success']).wait_for()
                            if not self.lookup(data, model):
                                raise Review('Criação sem confirmação na consulta posterior.')
                            result, message = 'CONCLUIDO', 'TAG confirmada na consulta posterior.'
                store.status(item['id'], result, message, round(time.monotonic() - start, 2))
                self.emit('log', f"Linha {item['line']} · {result} · {message}")
                self.emit('refresh', batch)
            except Exception as exc:
                result = 'REVISAO' if attempted or opened or reconcile or isinstance(exc, Review) else 'ERRO'
                message = str(exc) if isinstance(exc, (Review, ValueError)) else f'Operação interrompida ({type(exc).__name__}). Confira o Fiori.'
                if opened and not attempted:
                    try:
                        self.steps(model['steps']['discard'], data, model)
                        self.locator(model['discarded']).wait_for()
                    except Exception:
                        message += ' Descarte sem confirmação.'
                store.status(item['id'], result, message, round(time.monotonic() - start, 2))
                self.emit('refresh', batch)
                self.emit('error', message)
                break
