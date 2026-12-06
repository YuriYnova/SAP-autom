import json
import queue
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import domain, store
from .sap import Worker, check_environment, check_ready

VERSION = '0.1.0'
ASSETS = Path(__file__).resolve().parent.parent


class Studio:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.worker = Worker(self.events)
        self.worker.start()
        self.busy = False
        self.rows = []
        self.batch = None
        self.digest = ''
        self.screen = None
        self.captured = []
        root.title('YNOVA SAP Automation Studio')
        root.geometry('1360x820')
        root.minsize(1280, 720)
        root.configure(bg='#eef2f8')
        root.protocol('WM_DELETE_WINDOW', self.close)
        style = ttk.Style()
        style.theme_use('clam')
        root.option_add('*Font', ('Segoe UI', 10))
        style.configure('TButton', padding=(10, 6))
        style.configure('TFrame', background='#eef2f8')
        style.configure('TLabel', background='#eef2f8', foreground='#182947')
        style.configure('Treeview', rowheight=26, fieldbackground='white', foreground='#182947')
        style.configure('Treeview.Heading', background='#dce5f3', foreground='#182947')
        self.sidebar = tk.Frame(root, bg='#132747', padx=16, pady=14)
        self.sidebar.pack(side='left', fill='y')
        tk.Label(self.sidebar, text='YNOVA', font=('Segoe UI', 24, 'bold'), bg='#132747', fg='white').pack(anchor='w')
        self.nav_items = tk.Frame(self.sidebar, bg='#132747')
        self.nav_items.pack(fill='x')
        self.button(self.sidebar, 'Recolher / expandir menu', self.toggle_nav)
        for label, action in [('Ajuda', self.help), ('Sobre', self.about), ('Sair', self.close)]:
            self.button(self.sidebar, label, action, fill='x')
        self.content = ttk.Frame(root, padding=(24, 18))
        self.content.pack(side='left', expand=True, fill='both')
        self.session = tk.StringVar(value='Desconectado')
        self.env = tk.StringVar()
        self.profile = tk.StringVar()
        self.source = tk.StringVar()
        self.sheet = tk.StringVar(value='Cadastro')
        self.start = tk.StringVar(value='8')
        self.end = tk.StringVar()
        self.header = tk.StringVar(value='7')
        self.filter_status = tk.StringVar(value='Todos')
        self.metrics = tk.StringVar(value='Importe uma planilha para começar.')
        self.logtext = []
        self.names = {}
        self.profiles = {}
        self.sections = {}
        self.tabs = {}
        self.build_operation()
        self.build_automations()
        self.build_management()
        for screen, sections in {
            'Operação': [('Conexão SAP', 0), ('Importar Excel', 0), ('Prévia', 0), ('Validação', 0), ('Execução', 0), ('Console', 1)],
            'Automações': [('Modelos', 0), ('Gravador', 1), ('Editor de ações', 1), ('Mapeamento', 2), ('Testes', 3), ('Importar/exportar', 0)],
            'Gestão': [('Histórico', 0), ('Relatórios', 0), ('Logs e evidências', 0), ('Ambientes SAP', 1), ('Preferências', 1),
                       ('Backup/restauração', 2), ('Atualizações', 2), ('Licença/Sobre', 2)]
        }.items():
            group = tk.Frame(self.nav_items, bg='#132747')
            header = tk.Frame(self.nav_items, bg='#132747')
            header.pack(fill='x', pady=(8, 0))
            self.nav_button(header, screen, lambda s=screen: self.show(s)).pack(side='left', fill='x', expand=True)
            self.nav_button(header, '▾', lambda g=group,h=header: self.toggle_group(g,h)).pack(side='right')
            group.pack(fill='x', after=header)
            for section, tab in sections:
                self.nav_button(group, '  '+section, lambda s=screen,t=tab: self.show(s,t)).pack(fill='x')
        self.reload_settings()
        self.show('Operação')
        self.poll()

    def nav_button(self, parent, label, command):
        return tk.Button(parent, text=label, command=command, relief='flat', bg='#132747',
                         fg='#e7f0ff', activebackground='#26446c', activeforeground='white', anchor='w', padx=8)

    def toggle_group(self, group, header):
        if group.winfo_manager():
            group.pack_forget()
        else:
            group.pack(fill='x', after=header)

    def toggle_nav(self):
        if self.nav_items.winfo_manager():
            self.nav_items.pack_forget()
        else:
            self.nav_items.pack(fill='x', before=self.sidebar.winfo_children()[2])

    def attempt(self, command):
        try:
            command()
        except Exception as exc:
            messagebox.showerror('YNOVA', str(exc))

    def button(self, parent, label, command, **pack):
        widget = ttk.Button(parent, text=label, command=lambda: self.attempt(command))
        widget.pack(**(pack or {'side':'left', 'padx':3}))
        return widget

    def panel(self, parent):
        panel = ttk.Frame(parent)
        panel.pack(fill='x', pady=5)
        return panel

    def screen_base(self, name, subtitle):
        frame = ttk.Frame(self.content)
        ttk.Label(frame, text=name, font=('Segoe UI', 25, 'bold')).pack(anchor='w')
        ttk.Label(frame, text=subtitle).pack(anchor='w', pady=(0, 12))
        tabs = ttk.Notebook(frame)
        tabs.pack(fill='both', expand=True)
        self.sections[name] = frame
        self.tabs[name] = tabs
        return tabs

    def tab(self, tabs, title):
        frame = ttk.Frame(tabs, padding=10)
        tabs.add(frame, text=title)
        return frame

    def show(self, name, tab=None):
        if self.screen:
            self.sections[self.screen].pack_forget()
        self.screen = name
        self.sections[name].pack(fill='both', expand=True)
        if tab is not None:
            self.tabs[name].select(tab)
        if name == 'Gestão':
            self.history()

    def combo(self, bar, text, var, width=24):
        ttk.Label(bar,text=text).pack(side='left', padx=(4, 3))
        widget = ttk.Combobox(bar,textvariable=var,width=width,state='readonly')
        widget.pack(side='left', padx=(0, 8))
        return widget

    def entry(self, parent, name, var, width=12):
        ttk.Label(parent,text=name).pack(side='left', padx=(4, 3))
        entry = ttk.Entry(parent,textvariable=var,width=width)
        entry.pack(side='left', padx=(0, 8))
        return entry

    def table(self, parent, labels, widths):
        host = ttk.Frame(parent)
        host.pack(fill='both', expand=True)
        tree = ttk.Treeview(host, columns=labels, show='headings')
        scroll = ttk.Scrollbar(host, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        tree.pack(fill='both',expand=True)
        for label, width in zip(labels, widths):
            tree.heading(label,text=label)
            tree.column(label,width=width, stretch=width>100)
        return tree

    def build_operation(self):
        tabs = self.screen_base('Operação','Cadastro de locais de instalação no SAP Fiori')
        work = self.tab(tabs, 'Lote de trabalho')
        console = self.tab(tabs, 'Console')
        bar = self.panel(work)
        self.env_combo = self.combo(bar,'Ambiente',self.env,18)
        self.model_combo = self.combo(bar,'Modelo',self.profile,24)
        self.button(bar,'Conectar', self.connect)
        ttk.Label(bar,textvariable=self.session).pack(side='left',padx=8)
        bar = self.panel(work)
        self.button(bar,'Escolher Excel', self.choose_excel)
        ttk.Label(bar,textvariable=self.source,width=36).pack(side='left')
        self.sheet_combo = self.combo(bar,'Aba',self.sheet,12)
        self.entry(bar,'Cabeçalho',self.header,4)
        self.entry(bar,'Início',self.start,4)
        self.entry(bar,'Fim',self.end,5)
        self.button(bar,'Importar',self.import_excel)
        bar = self.panel(work)
        for label, action in [('Validar',self.validate),('Simular',lambda:self.start_batch('simulacao')),
                              ('Iniciar',lambda:self.start_batch('efetivo')),('Pausar',self.pause),
                              ('Retomar',self.resume),('Parar',self.stop),
                              ('Reprocessar',self.reprocess),('Exportar',self.export)]:
            self.button(bar,label,action)
        bar = self.panel(work)
        combo = self.combo(bar,'Status',self.filter_status,13)
        combo['values'] = ('Todos','PENDENTE','VALIDADO','PROCESSANDO','GRAVACAO_INICIADA','CONCLUIDO','EXISTENTE','ERRO','REVISAO','SIMULADO')
        combo.bind('<<ComboboxSelected>>', lambda _:self.render_rows())
        self.button(bar,'Usar linhas selecionadas',self.select_rows)
        self.button(bar,'Usar todas',self.clear_selection)
        ttk.Label(work,textvariable=self.metrics).pack(anchor='w',pady=6)
        self.progress = ttk.Progressbar(work, maximum=100)
        self.progress.pack(fill='x',pady=(0,5))
        self.preview = self.table(work,domain.HEADERS[:6],(54,110,225,115,335,65))
        self.preview.bind('<Double-1>', lambda _:self.attempt(self.edit_row))
        self.console = tk.Text(console, wrap='word', state='disabled', bg='#132747', fg='#eef5ff',
                               font=('Consolas',11))
        self.console.pack(fill='both',expand=True)

    def model(self):
        if self.profile.get() not in self.profiles:
            raise ValueError('Selecione um modelo em Automações.')
        return self.profiles[self.profile.get()]

    def environment(self):
        if self.env.get() not in self.names:
            raise ValueError('Configure um ambiente em Gestão.')
        return self.names[self.env.get()]

    def send(self, command, *args):
        if self.busy:
            raise ValueError('Aguarde a operação em andamento.')
        self.busy = True
        self.worker.commands.put((command,args))

    def connect(self):
        self.send('connect',self.environment())

    def choose_excel(self):
        path = filedialog.askopenfilename(filetypes=[('Excel','*.xlsx *.xlsm')])
        if path:
            sheets = domain.workbook_sheets(path)
            self.path = path
            self.sheet_combo['values'] = sheets
            self.sheet.set('Cadastro' if 'Cadastro' in sheets else sheets[0])
            self.source.set(Path(path).name)

    def import_excel(self):
        if self.busy or not getattr(self,'path',None):
            raise ValueError('Selecione uma planilha e aguarde o lote ativo.')
        digest = domain.hash_file(self.path)
        model = self.model()
        rows = domain.read_rows(self.path,self.sheet.get(),int(self.header.get()),int(self.start.get()),
                                int(self.end.get()) if self.end.get().strip() else None,model)
        if digest != domain.hash_file(self.path):
            raise ValueError('A planilha mudou durante a leitura. Importe novamente.')
        self.digest = digest
        self.import_model = model
        self.rows = rows
        self.selection = None
        self.batch = None
        self.render_rows()

    def select_rows(self):
        if self.batch:
            raise ValueError('Importe o Excel para criar uma nova seleção.')
        ids = self.preview.selection()
        if not ids:
            raise ValueError('Selecione as linhas na tabela.')
        self.selection = {int(item) for item in ids}
        self.log(f'{len(ids)} linhas selecionadas para o próximo lote.')

    def clear_selection(self):
        self.selection = None
        self.log('Todas as linhas serão consideradas no próximo lote.')

    def edit_row(self):
        if self.batch or self.busy or not self.preview.selection():
            return
        line = int(self.preview.selection()[0])
        row = next(row for row in self.rows if row['line']==line)
        data = self.form(f'Linha {line}', {key:row['data'].get(key,'') for key in self.model()['fields']})
        if data is not None:
            row.update(data=data, issues=[], status='PENDENTE',message='')

            self.render_rows()

    def validate(self):
        if self.batch or self.busy:
            raise ValueError('Importe a planilha para validar um novo lote.')
        if not self.rows:
            raise ValueError('Importe registros do Excel.')
        model = self.model()
        if model != self.import_model:
            raise ValueError('Importe a planilha novamente para usar o modelo selecionado.')
        selected = [row for row in self.rows if self.selection is None or row['line'] in self.selection]
        ordered = domain.validate(selected,model)
        self.render_rows()
        return ordered

    def start_batch(self, mode):
        if self.busy:
            raise ValueError('Já existe uma operação ativa.')
        rows = self.validate()
        env, model = self.environment(), self.model()
        check_ready(env,model,mode)
        if self.worker.env != env or not self.worker.page:
            raise ValueError('Conecte-se ao ambiente selecionado.')
        count = sum(row['status']=='VALIDADO' for row in rows)
        if not count:
            raise ValueError('Nenhum registro passou pela validação.')
        if mode == 'efetivo' and not messagebox.askyesno('Confirmar gravação SAP',
                    f'Cadastrar até {count} registros em {env["name"]} ({env["type"]})?\n{env["url"]}'):
            return
        self.batch = store.create_batch(env,model,self.digest,mode,rows)
        self.run_batch()
        self.render_rows()

    def run_batch(self, reconcile=False):
        if not self.batch:
            raise ValueError('Abra um lote no Histórico.')
        if self.busy:
            raise ValueError('Já existe uma operação ativa.')
        saved = store.run('select * from batches where id=?',(self.batch,))[0]
        env, model = json.loads(saved['snapshot'])
        if self.worker.env != env:
            raise ValueError('Conecte-se ao ambiente usado no lote.')
        check_ready(env,model,saved['mode'])
        self.worker.stop.clear()
        self.worker.pause.clear()
        self.send('execute',self.batch,reconcile)

    def pause(self):
        self.worker.pause.set()
        self.log('Pausa solicitada após o registro atual.')

    def resume(self):
        if self.busy and self.worker.pause.is_set():
            self.worker.pause.clear()
        elif not self.busy:
            if self.batch:
                saved = store.run('select mode,environment from batches where id=?',(self.batch,))[0]
                if saved['mode']=='efetivo' and not messagebox.askyesno('Retomar gravação',
                        f"Retomar os registros restantes em {saved['environment']}?"):
                    return
            self.run_batch()

    def stop(self):
        self.worker.stop.set()
        self.log('Parada solicitada após o registro atual.')

    def reprocess(self):
        if not self.batch or self.busy:
            raise ValueError('Selecione um lote e aguarde a operação atual.')
        saved = store.run('select * from batches where id=?',(self.batch,))[0]
        env, model = json.loads(saved['snapshot'])
        if self.worker.env != env:
            raise ValueError('Conecte-se ao ambiente registrado no lote.')
        check_ready(env,model,saved['mode'])
        if saved['mode']=='efetivo' and not messagebox.askyesno('Reprocessar lote',f'Retomar gravações elegíveis em {env["name"]}?'):
            return
        store.run("""update items set status='VALIDADO',message='' where batch=? and status='ERRO' and attempts>0""",(self.batch,))
        self.run_batch()

    def report_rows(self):
        if self.batch:
            return [tuple(row[key] for key in ('line','tag','descricao','status','message','duration','updated','attempts'))
                    for row in store.run("""select *,json_extract(data,'$.descricao') as descricao
                                           from items where batch=? order by line""",(self.batch,))]
        return [(r['line'],r['data'].get('tag',''),r['data'].get('descricao',''),r.get('status','PENDENTE'),
                 r.get('message',''),None,'',0) for r in self.rows]

    def render_rows(self):
        data = self.report_rows()
        self.preview.delete(*self.preview.get_children())
        counts = {}
        for row in data:
            counts[row[3]] = counts.get(row[3],0)+1
            if self.filter_status.get() in ('Todos',row[3]):
                self.preview.insert('', 'end', iid=str(row[0]), values=tuple('' if v is None else v for v in row[:6]))
        self.metrics.set(f'{len(data)} registros' + ''.join(f'   ·   {count} {state}' for state,count in counts.items()))
        finished = sum(counts.get(key,0) for key in ('CONCLUIDO','EXISTENTE','ERRO','REVISAO','SIMULADO'))
        self.progress['value'] = 100*finished/max(1,len(data))

    def export(self):
        rows = self.report_rows()
        if not rows:
            raise ValueError('Abra um lote para exportar os resultados.')
        file = filedialog.asksaveasfilename(defaultextension='.xlsx',filetypes=[('Excel','*.xlsx'),('CSV','*.csv')])
        if file:
            if getattr(self,'path',None) and Path(file).resolve()==Path(self.path).resolve():
                raise ValueError('Escolha outro nome para preservar a planilha original.')
            domain.export_rows(file,rows)
            self.log('Relatório exportado.')

    def build_automations(self):
        tabs = self.screen_base('Automações','Modelos versionados para o aplicativo Fiori')
        base = self.tab(tabs,'Modelos')
        edit = self.tab(tabs,'Gravador e ações')
        mapping = self.tab(tabs,'Mapeamento')
        tests = self.tab(tabs,'Testes')
        bar = self.panel(base)
        self.edit_profile = tk.StringVar()
        self.profile_picker = self.combo(bar,'Modelo',self.edit_profile,26)
        for label, func in [('Abrir',self.load_model),('Novo / duplicar',self.duplicate),('Salvar versão',self.save_model),
                            ('Excluir',self.delete_model),('Importar JSON',self.import_model_file),
                            ('Exportar JSON',self.export_model_file)]:
            self.button(bar,label,func)
        ttk.Label(base,text='Configuração completa do modelo').pack(anchor='w',pady=6)
        self.model_text = tk.Text(base, font=('Consolas',10), undo=True)
        self.model_text.pack(fill='both',expand=True)
        bar = self.panel(edit)
        phase = tk.StringVar(value='fill')
        self.phase = phase
        picker = self.combo(bar,'Etapa',phase,11)
        picker['values'] = domain.PHASES
        picker.bind('<<ComboboxSelected>>',lambda _:self.attempt(self.render_steps))
        for label, func in [('Gravar',lambda:self.record(True)),('Encerrar',lambda:self.record(False)),
                            ('Inserir captura',self.insert_capture),('Adicionar',self.edit_step),
                            ('Editar',lambda:self.edit_step(True)),('Subir',lambda:self.move_step(-1)),
                            ('Descer',lambda:self.move_step(1)),('Remover',self.remove_step),
                            ('Indicadores SAP',self.edit_markers)]:
            self.button(bar,label,func)
        self.step_table = self.table(edit,('Ação','Seletor','Campo','Valor fixo','Condição'),(90,360,145,148,150))
        bar = self.panel(mapping)
        for label, func in [('Atualizar',self.render_fields),('Adicionar campo',self.edit_field),
                            ('Editar campo',lambda:self.edit_field(True))]:
            self.button(bar,label,func)
        self.field_table = self.table(mapping,('Campo','Coluna','Cabeçalho','Valor fixo','Obrigatório','Formato'),(140,65,230,145,90,125))
        bar = self.panel(tests)
        self.test_tag = tk.StringVar()
        self.entry(bar,'TAG de teste',self.test_tag,22)
        self.button(bar,'Testar consulta',lambda:self.send('test_lookup',self.draft(),self.test_tag.get()))
        ttk.Label(tests,text='Use o Console da Operação para ler o resultado da consulta.').pack(anchor='w',pady=8)

    def draft(self):
        return domain.check_model(json.loads(self.model_text.get('1.0','end')))

    def put_model(self, model):
        self.model_text.delete('1.0','end')
        self.model_text.insert('1.0',json.dumps(model,ensure_ascii=False,indent=2))
        self.render_steps()
        self.render_fields()

    def load_model(self):
        self.put_model(self.profiles[self.edit_profile.get()])

    def duplicate(self):
        name = simpledialog.askstring('Novo modelo','Nome do modelo',parent=self.root)
        if name and name.strip():
            model = self.draft() if self.model_text.get('1.0','end').strip() else json.loads((ASSETS/'models/il01.json').read_text(encoding='utf-8'))
            model.update(name=name.strip(),version=1)
            self.put_model(model)

    def save_model(self):
        model = self.draft()
        existing = store.run('select max(version) as version from models where name=?',(model['name'],))[0]['version']
        if existing is not None:
            model['version'] = max(model['version'],existing+1)
        store.run('insert into models values(?,?,?)',(model['name'],model['version'],json.dumps(model,ensure_ascii=False)))
        self.reload_settings()
        label = self.model_label(model)
        self.edit_profile.set(label)
        self.profile.set(label)
        self.put_model(model)

    def delete_model(self):
        model = self.profiles[self.edit_profile.get()]
        if messagebox.askyesno('Excluir versão',self.model_label(model)):
            store.run('delete from models where name=? and version=?',(model['name'],model['version']))
            self.reload_settings()
            if self.edit_profile.get():
                self.load_model()

    def import_model_file(self):
        filename = filedialog.askopenfilename(filetypes=[('Modelo JSON','*.json')])
        if filename:
            self.put_model(domain.check_model(json.loads(Path(filename).read_text(encoding='utf-8-sig'))))

    def export_model_file(self):
        model = self.draft()
        filename = filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('Modelo JSON','*.json')])
        if filename:
            Path(filename).write_text(json.dumps(model,ensure_ascii=False,indent=2),encoding='utf-8')

    def record(self, enabled):
        if enabled:
            self.captured.clear()
        self.send('set_recording',enabled,self.draft() if enabled else {})

    def render_steps(self):
        self.step_table.delete(*self.step_table.get_children())
        for index, step in enumerate(self.draft()['steps'][self.phase.get()]):
            self.step_table.insert('', 'end', iid=str(index), values=[step.get(key,'') for key in
                                    ('action','selector','field','literal','when')])

    def insert_capture(self):
        if self.worker.recording:
            raise ValueError('Encerre a captura primeiro.')
        model = self.draft()
        model['steps'][self.phase.get()].extend(self.captured)
        self.captured.clear()
        self.put_model(model)

    def edit_step(self, existing=False):
        model = self.draft()
        steps = model['steps'][self.phase.get()]
        index = self.step_index() if existing else len(steps)
        current = steps[index] if existing else {}
        values = self.form('Editar ação', {label:current.get(key,'') for label,key in
                           [('Ação','action'),('Seletor','selector'),('Campo','field'),('Valor fixo / tecla','literal'),('Se campo preenchido','when')]},
                           {'Ação':domain.ACTIONS})
        if values is None:
            return
        step = {key:value for key,value in zip(('action','selector','field','literal','when'),values.values()) if value}
        if existing:
            steps[index] = step
        else:
            steps.append(step)
        self.put_model(domain.check_model(model))

    def step_index(self):
        if not self.step_table.selection():
            raise ValueError('Selecione uma ação.')
        return int(self.step_table.selection()[0])

    def move_step(self, delta):
        model = self.draft()
        steps = model['steps'][self.phase.get()]
        index = self.step_index()
        target = index + delta
        if 0<=target<len(steps):
            steps[index],steps[target] = steps[target],steps[index]
            self.put_model(model)
            self.step_table.selection_set(str(target))

    def remove_step(self):
        model = self.draft()
        model['steps'][self.phase.get()].pop(self.step_index())
        self.put_model(model)

    def edit_markers(self):
        model = self.draft()
        keys = {'Sessão Fiori':'session','Ocupado':'busy','TAG encontrada':'found','Consulta vazia':'missing',
                'TAG exata do resultado':'result_tag','Comando Salvar':'save','Descarte confirmado':'discarded',
                'Sucesso após salvar':'success','Advertência':'warning'}
        values = self.form('Indicadores SAPUI5', {k:model.get(v,'') for k,v in keys.items()})
        if values is not None:
            model.update({value:values[key] for key,value in keys.items()})
            self.put_model(model)

    def render_fields(self):
        self.field_table.delete(*self.field_table.get_children())
        for key, rule in self.draft()['fields'].items():
            self.field_table.insert('','end',iid=key,values=(key,rule.get('column',''),rule.get('header',''),
                                    rule.get('fixed',''),'Sim' if rule.get('required') else 'Não',rule.get('pattern','')))

    def edit_field(self, existing=False):
        model = self.draft()
        if existing and not self.field_table.selection():
            raise ValueError('Selecione um campo.')
        key = self.field_table.selection()[0] if existing else ''
        rule = model['fields'].get(key,{})
        values = self.form('Mapear campo',{'Campo':key,'Coluna':rule.get('column',''),'Cabeçalho':rule.get('header',''),
                           'Valor fixo':rule.get('fixed',''),'Obrigatório':'Sim' if rule.get('required') else 'Não',
                           'Formato (expressão regular)':rule.get('pattern','')},{'Obrigatório':('Sim','Não')})
        if values is None:
            return
        name,column,header,fixed,required,pattern = values.values()
        if not name or (existing and name!=key) or (column and fixed):
            raise ValueError('Informe um campo e escolha coluna ou valor fixo.')
        new_rule = {'required':required=='Sim'}
        if column:
            new_rule.update(column=column.upper(),header=header)
        else:
            new_rule['fixed'] = fixed
        if pattern:
            new_rule['pattern'] = pattern
        model['fields'][name] = new_rule
        self.put_model(domain.check_model(model))

    def build_management(self):
        tabs = self.screen_base('Gestão','Histórico de execução e configuração local')
        history = self.tab(tabs,'Histórico e relatórios')
        envs = self.tab(tabs,'Ambientes e preferências')
        backups = self.tab(tabs,'Backup e versão')
        bar = self.panel(history)
        self.history_filter = tk.StringVar()
        self.entry(bar,'Lote, data, ambiente, TAG ou status',self.history_filter,22)
        for label, action in [('Filtrar',self.history),('Abrir lote',self.open_batch),('Detalhes',self.batch_logs),
                              ('Reconciliar revisão',self.reconcile),('Exportar lote',self.export_history)]:
            self.button(bar,label,action)
        self.history_table = self.table(history,('Lote','Data UTC','Ambiente','Modo','Registros','Concluídos','Revisão'),
                                        (60,160,225,110,90,90,90))
        self.history_table.bind('<Double-1>',lambda _:self.attempt(self.open_batch))
        bar = self.panel(envs)
        self.edit_env = tk.StringVar()
        self.env_picker = self.combo(bar,'Ambiente',self.edit_env)
        self.button(bar,'Novo',self.save_environment)
        self.button(bar,'Editar',lambda:self.save_environment(True))
        ttk.Label(envs,text='Navegador e tempo de espera são configuráveis por ambiente.').pack(anchor='w',pady=8)
        bar = self.panel(backups)
        self.button(bar,'Criar backup',self.make_backup)
        self.button(bar,'Restaurar backup',self.restore_backup)
        self.button(bar,'Sobre',self.about)
        ttk.Label(backups,text=f'Versão {VERSION} · Atualizações por instalador Windows versionado.').pack(anchor='w',pady=8)

    def model_label(self, model):
        return f"{model['name']} · v{model['version']}"

    def reload_settings(self):
        if not store.run('select name from models limit 1'):
            model = json.loads((ASSETS/'models/il01.json').read_text(encoding='utf-8'))
            store.run('insert into models values(?,?,?)',(model['name'],model['version'],json.dumps(model,ensure_ascii=False)))
        self.profiles = {}
        for row in store.run('select body from models order by name,version'):
            model = json.loads(row['body'])
            self.profiles[self.model_label(model)] = model
        self.names = {row['name']:json.loads(row['body']) for row in store.run('select * from environments order by name')}
        for control, var, values in [(self.env_combo,self.env,self.names),(self.env_picker,self.edit_env,self.names),
                                     (self.model_combo,self.profile,self.profiles),(self.profile_picker,self.edit_profile,self.profiles)]:
            control['values'] = tuple(values)
            if var.get() not in values:
                var.set(next(iter(values),''))
        if not self.model_text.get('1.0','end').strip() and self.edit_profile.get():
            self.load_model()

    def save_environment(self, existing=False):
        old = self.names[self.edit_env.get()] if existing else {}
        values = self.form('Configurar ambiente',{'Nome':old.get('name',''),'URL do app Fiori':old.get('url',''),
                           'Tipo':old.get('type','Qualidade'),'Navegador':old.get('browser','Chromium'),
                           'Espera em milissegundos':old.get('timeout',10000),'Idioma':old.get('language','PT'),
                           'Mandante':old.get('client','')},
                           {'Tipo':('Qualidade','Produção'),'Navegador':('Chromium','Edge')})
        if values is None:
            return
        name,url,kind,browser,timeout,language,client = values.values()
        env = check_environment(dict(name=name,url=url,type=kind,browser=browser,timeout=int(timeout),language=language,client=client))
        if not 1000<=env['timeout']<=60000:
            raise ValueError('A espera deve ficar entre 1000 e 60000 ms.')
        if existing and name!=old['name']:
            raise ValueError('Cadastre um novo ambiente para usar outro nome.')
        if not existing and name in self.names:
            raise ValueError('Já existe um ambiente com este nome.')
        store.run('insert into environments values(?,?) on conflict(name) do update set body=excluded.body',(name,json.dumps(env)))
        self.reload_settings()
        self.env.set(name)
        self.edit_env.set(name)

    def history(self):
        value = '%' + self.history_filter.get() + '%'
        data = store.run("""select b.id,b.created,b.environment,b.mode,count(i.id) as total,
                         sum(i.status='CONCLUIDO') as done,sum(i.status='REVISAO') as review
                         from batches b join items i on i.batch=b.id
                         where b.id in (select h.id from batches h join items t on t.batch=h.id
                           where cast(h.id as text) like ? or h.created like ? or h.environment like ?
                           or t.tag like ? or t.status like ?)
                         group by b.id order by b.id desc""",(value,)*5)
        if self.history_table.get_children():
            self.history_table.delete(*self.history_table.get_children())
        for batch in data:
            self.history_table.insert('','end',iid=str(batch['id']),values=tuple(batch.values()))

    def selected_batch(self):
        if not self.history_table.selection():
            raise ValueError('Selecione um lote no histórico.')
        return int(self.history_table.selection()[0])

    def open_batch(self):
        if self.busy:
            raise ValueError('Aguarde a operação atual.')
        self.batch = self.selected_batch()
        snapshot = json.loads(store.run('select snapshot from batches where id=?',(self.batch,))[0]['snapshot'])
        self.env.set(snapshot[0]['name'])
        self.profile.set(self.model_label(snapshot[1]))
        self.filter_status.set('Todos')
        self.render_rows()
        self.show('Operação',0)

    def reconcile(self):
        self.open_batch()
        self.run_batch(True)

    def export_history(self):
        self.open_batch()
        self.export()

    def batch_logs(self):
        batch = self.selected_batch()
        entries = store.run("""select l.created,i.line,l.status,l.message from logs l join items i on i.id=l.item
                            where i.batch=? order by l.id""",(batch,))
        window = tk.Toplevel(self.root)
        window.title(f'Eventos do lote {batch}')
        window.geometry('900x480')
        view = self.table(window,('Data UTC','Linha','Status','Mensagem'),(155,60,140,510))
        for row in entries:
            view.insert('','end',values=tuple(row.values()))

    def make_backup(self):
        path = filedialog.asksaveasfilename(defaultextension='.sqlite3',filetypes=[('Dados Ynova','*.sqlite3')])
        if path:
            store.backup(path)
            messagebox.showinfo('Backup','Backup concluído.')

    def restore_backup(self):
        if self.busy:
            raise ValueError('Aguarde a operação atual.')
        path = filedialog.askopenfilename(filetypes=[('Dados Ynova','*.sqlite3')])
        if path and messagebox.askyesno('Restaurar backup','Substituir os dados locais pelo backup selecionado?'):
            store.restore(path)
            self.batch = None
            self.rows = []
            self.reload_settings()
            self.load_model()
            self.history()
            self.render_rows()

    def form(self,title,fields, choices=None):
        popup = tk.Toplevel(self.root)
        popup.title(title)
        popup.transient(self.root)
        popup.grab_set()
        entries = {}
        result = None
        for index,(label,value) in enumerate(fields.items()):
            ttk.Label(popup,text=label).grid(row=index,column=0,sticky='w',padx=10,pady=4)
            var = tk.StringVar(master=popup,value=value)
            entries[label] = var
            values = (choices or {}).get(label)
            control = (ttk.Combobox(popup,textvariable=var,values=values,width=52,state='readonly') if values
                       else ttk.Entry(popup,textvariable=var,width=55))
            control.grid(row=index,column=1,padx=10,pady=4)

        def apply():
            nonlocal result
            result = {label:var.get().strip() for label,var in entries.items()}
            popup.destroy()

        ttk.Button(popup,text='Aplicar',command=apply).grid(row=len(fields),column=1,sticky='e',padx=10,pady=10)
        ttk.Button(popup,text='Cancelar',command=popup.destroy).grid(row=len(fields),column=0,sticky='w',padx=10,pady=10)
        self.root.wait_window(popup)
        return result

    def log(self, text):
        self.console.configure(state='normal')
        self.console.insert('end',text+'\n')
        self.console.see('end')
        self.console.configure(state='disabled')

    def poll(self):
        try:
            for _ in range(50):
                action,value = self.events.get_nowait()
                if action=='idle':
                    self.busy = False
                elif action=='session':
                    self.session.set(value)
                elif action=='error':
                    self.log(value)
                    messagebox.showerror('Operação interrompida',value)
                elif action=='refresh' and value==self.batch:
                    self.render_rows()
                elif action=='capture':
                    self.captured.append(value)
                    self.log(f'{len(self.captured)} ação(ões) capturada(s).')
                elif action=='log':
                    self.log(value)
        except queue.Empty:
            pass
        self.root.after(200,self.poll)

    def help(self):
        messagebox.showinfo('Ajuda','1. Configure o ambiente de Qualidade em Gestão.\n'
                            '2. Conecte e faça login no Fiori.\n'
                            '3. Configure o modelo e teste a consulta por TAG.\n'
                            '4. Importe, valide e simule a planilha.\n'
                            '5. Confirme o lote e acompanhe a execução.\n\n'
                            'Consulte o manual para configurar os seletores.')

    def about(self):
        messagebox.showinfo('Sobre',f'YNOVA SAP Automation Studio {VERSION}\n'
                            'Ynova Consultoria e Treinamentos\nDistribuição interna para homologação.')

    def close(self):
        if self.busy:
            self.stop()
            messagebox.showinfo('Encerrar','Aguarde o registro atual terminar e feche novamente.')
            return
        self.worker.commands.put(('close',()))
        self.root.destroy()


def main():
    import os
    root = tk.Tk()
    root.withdraw()
    store.ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(store.ROOT/'instancia.lock','a+b') as lock:
        lock.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            messagebox.showerror('YNOVA','Já existe uma instância em execução.')
            root.destroy()
            return
        store.init()
        app = Studio(root)
        root.deiconify()
        root.mainloop()
        app.worker.join(timeout=5)
