import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

ROOT = Path(os.environ.get('LOCALAPPDATA', Path.home() / '.local' / 'share')) / 'Ynova' / 'SAP Automation Studio'
DB = ROOT / 'studio.sqlite3'
SCHEMA = """
create table if not exists settings (key text primary key, value text not null);
create table if not exists models (name text, version integer, body text not null, primary key(name, version));
create table if not exists environments (name text primary key, body text not null);
create table if not exists batches (id integer primary key, environment text not null, snapshot text not null, source_hash text not null, mode text not null, created text default current_timestamp);
create table if not exists items (id integer primary key, batch integer not null references batches(id), line integer not null, tag text not null, data text not null, status text not null, message text not null default '', duration real, updated text default current_timestamp, attempts integer not null default 0, unique(batch,line));
create index if not exists items_status on items(batch,status);
create index if not exists items_tag on items(tag);
create table if not exists logs (id integer primary key, item integer not null references items(id), status text not null, message text not null, created text default current_timestamp);
pragma user_version=1;
"""


def connect(path=None):
    db = sqlite3.connect(path or DB)
    db.row_factory = sqlite3.Row
    db.execute('pragma foreign_keys=on')
    return db


def init():
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(connect()) as db, db:
        db.executescript(SCHEMA)
        db.execute("update items set status='REVISAO', message='Gravação interrompida. Reconcilie pela consulta SAP.' where status='GRAVACAO_INICIADA'")
        db.execute("update items set status='REVISAO', message='Formulário interrompido. Confirme o estado do rascunho.' where status='PROCESSANDO' and message='FORMULARIO_EM_ANDAMENTO'")
        db.execute("update items set status='ERRO', message='Sessão interrompida antes da gravação.' where status='PROCESSANDO'")


def run(sql, params=()):
    with closing(connect()) as db, db:
        query = db.execute(sql, params)
        return [dict(row) for row in query.fetchall()]


def create_batch(environment, model, digest, mode, rows):
    with closing(connect()) as db, db:
        batch = db.execute('insert into batches(environment,snapshot,source_hash,mode) values(?,?,?,?)',
                           (environment['name'], json.dumps([environment, model]), digest, mode)).lastrowid
        db.executemany('insert into items(batch,line,tag,data,status,message) values(?,?,?,?,?,?)',
                       [(batch, r['line'], r['data'].get('tag', ''), json.dumps(r['data']), r['status'], r['message'])
                        for r in rows])
        return batch


def mark_form_open(item):
    run("update items set message='FORMULARIO_EM_ANDAMENTO' where id=?", (item,))


def status(item, state, message='', duration=None):
    with closing(connect()) as db, db:
        db.execute("""update items set status=?,message=?,duration=?,updated=current_timestamp,
                      attempts=attempts+(?='PROCESSANDO') where id=?""",
                   (state, message, duration, state, item))
        db.execute('insert into logs(item,status,message) values(?,?,?)', (item, state, message))


def backup(path):
    if Path(path).resolve() == DB.resolve():
        raise ValueError('Escolha um arquivo separado.')
    with closing(connect()) as db, closing(sqlite3.connect(path)) as destination:
        db.backup(destination)


def restore(path):
    if Path(path).resolve() == DB.resolve():
        raise ValueError('Selecione um backup separado.')
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)) as source:
        names = {row[0] for row in source.execute("select name from sqlite_master where type='table'")}
        if (source.execute('pragma integrity_check').fetchone()[0] != 'ok'
                or source.execute('pragma user_version').fetchone()[0] != 1
                or not {'settings','models','environments','batches','items','logs'} <= names):
            raise ValueError('Backup incompatível ou danificado.')
        expected = {'settings':2,'models':3,'environments':2,'batches':6,'items':10,'logs':5}
        for name, count in expected.items():
            if len(source.execute(f'pragma table_info({name})').fetchall()) != count:
                raise ValueError('Estrutura do backup inválida.')
        backup(ROOT / 'antes_da_restauracao.sqlite3')
        with closing(connect()) as destination:
            source.backup(destination)
    init()
