"""Manage only this project's private loopback PostgreSQL instance and database."""
from __future__ import annotations
import argparse,json,os,re,secrets,socket,subprocess,uuid
from pathlib import Path
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from import_official import ROOT,write_json

CLUSTER_ROOT=ROOT/'database/data/degree-pdr-ai-local'
DATABASE='degree_pdr_ai'
ADMIN='degree_pdr_local_admin'
OWNER='degree_pdr_owner'
PORT=55432


def clean_environment():
    return {k:v for k,v in os.environ.items() if not k.upper().startswith('PG')}


class ProjectPostgres:
    def __init__(self):
        self.root=CLUSTER_ROOT.resolve();self.data=self.root/'pgdata';self.config=self.root/'cluster.json'
        if not self.root.is_relative_to((ROOT/'database/data').resolve()) or not self.data.resolve().is_relative_to(self.root):
            raise ValueError('Project cluster path escapes its local storage')

    def settings(self):
        c=json.loads(self.config.read_text(encoding='utf-8'))
        if c['database']!=DATABASE or c['host']!='127.0.0.1' or c['port']!=PORT or c['admin']!=ADMIN or c['owner']!=OWNER:
            raise ValueError('Unexpected project cluster identity')
        uuid.UUID(c['instance_id'])
        return c

    def command(self,exe,*args):
        c=self.settings();binary=Path(c['bin'])/exe
        with (self.root/'commands.log').open('a',encoding='utf-8') as log:
            log.write(exe+'\n');log.flush()
            p=subprocess.run([str(binary),*map(str,args)],stdout=log,stderr=subprocess.STDOUT,env=clean_environment(),
                             timeout=60,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if p.returncode:raise RuntimeError(exe+' failed; inspect the private commands.log')

    def connection_args(self,admin=False):
        self.settings()
        # Explicit connection fields and password prevent inherited PG* variables
        # from redirecting a database operation to another server or account.
        user=ADMIN if admin else OWNER;dbname='postgres' if admin else DATABASE
        filename='admin.pgpass' if admin else 'owner.pgpass'
        fields=(self.root/filename).read_text(encoding='utf-8').strip().split(':')
        if fields[:4]!=['127.0.0.1',str(PORT),'*' if admin else DATABASE,user]:raise ValueError('Unexpected private passfile')
        return dict(host='127.0.0.1',port=PORT,user=user,dbname=dbname,password=fields[4],
                    connect_timeout=5,sslmode='disable',gssencmode='disable',options='',application_name='degree-pdr-local-setup')

    def identity(self):
        with psycopg.connect(**self.connection_args(admin=True),autocommit=True,row_factory=dict_row) as conn:
            actual=Path(conn.execute('SHOW data_directory').fetchone()['data_directory']).resolve()
            if actual!=self.data.resolve():raise ValueError('Refuse to access another PostgreSQL instance')
            return {'host':'127.0.0.1','port':PORT,'data_directory':str(actual),
                    'version':conn.execute('SHOW server_version').fetchone()['server_version'],
                    'system_identifier':conn.execute('SELECT system_identifier::text AS id FROM pg_control_system()').fetchone()['id']}

    def connect(self):
        self.identity()
        conn=psycopg.connect(**self.connection_args(),autocommit=True,row_factory=dict_row)
        row=conn.execute('SELECT current_database() AS db,current_user AS usr').fetchone()
        if row!={'db':DATABASE,'usr':OWNER}:conn.close();raise ValueError('Unexpected target database or role')
        return conn

    def start(self):
        self.settings()
        if (self.data/'postmaster.pid').exists():
            try:return self.identity()
            except psycopg.OperationalError as error:
                # An unclean shutdown can leave a PID file behind. Let pg_ctl
                # and postgres validate/recover it; never delete a live lock.
                status=subprocess.run([str(Path(self.settings()['bin'])/'pg_ctl.exe'),'-D',str(self.data),'status'],
                    capture_output=True,env=clean_environment(),timeout=10,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if status.returncode!=3:
                    raise RuntimeError('Project PostgreSQL is running or its process state is uncertain, but cannot be reached; inspect server.log') from error
        with socket.socket() as sock:sock.bind(('127.0.0.1',PORT))
        self.command('pg_ctl.exe','-D',self.data,'-l',self.root/'server.log','-w','-t','30','start')
        return self.identity()

    def stop(self):
        self.settings()
        if not (self.data/'postmaster.pid').exists():return {'running':False}
        self.identity()
        self.command('pg_ctl.exe','-D',self.data,'-m','fast','-w','-t','30','stop')
        return {'running':False,'other_instances_touched':False}

    def init(self,bin_dir):
        if self.config.exists():
            self.start()
            return {'already_initialized':True,**self.ensure_database(),**self.identity()}
        binary=Path(bin_dir).resolve()
        if not all((binary/n).is_file() for n in ['initdb.exe','pg_ctl.exe','psql.exe']):raise ValueError('PostgreSQL binaries are missing')
        ignored=subprocess.run(['git','check-ignore','--quiet',str(self.root/'cluster.json')],cwd=ROOT,capture_output=True)
        tracked=subprocess.run(['git','ls-files','--',str(self.root)],cwd=ROOT,capture_output=True)
        if ignored.returncode or tracked.stdout.strip():raise ValueError('Private database storage must be ignored and untracked')
        self.root.mkdir(parents=True,exist_ok=False)
        if os.name=='nt':
            identity=subprocess.check_output(['whoami.exe','/user','/fo','csv','/nh'],text=True)
            sid=re.search(r'S-1-\d+(?:-\d+)+',identity).group()
            p=subprocess.run(['icacls.exe',str(self.root),'/inheritance:r','/grant:r',f'*{sid}:(OI)(CI)F','*S-1-5-18:(OI)(CI)F'],capture_output=True)
            if p.returncode:raise RuntimeError('Cannot restrict access to project database storage')
        else:self.root.chmod(0o700)
        admin_password=secrets.token_urlsafe(36);owner_password=secrets.token_urlsafe(36)
        for name,content in [('admin.pgpass',f'127.0.0.1:{PORT}:*:{ADMIN}:{admin_password}\n'),
                             ('owner.pgpass',f'127.0.0.1:{PORT}:{DATABASE}:{OWNER}:{owner_password}\n'),
                             ('initdb.secret',admin_password+'\n')]:
            path=self.root/name
            with path.open('x',encoding='utf-8') as stream:stream.write(content)
            if os.name!='nt':path.chmod(0o600)
        write_json(self.config,{'instance_id':str(uuid.uuid4()),'bin':str(binary),'host':'127.0.0.1','port':PORT,
                               'database':DATABASE,'admin':ADMIN,'owner':OWNER})
        self.command('initdb.exe','-D',self.data,'-U',ADMIN,'--pwfile',self.root/'initdb.secret',
                     '--auth=scram-sha-256','--encoding=UTF8','--locale=C')
        with (self.data/'postgresql.conf').open('a',encoding='utf-8') as stream:
            stream.write("\n# degree-pdr-ai private local instance\nlisten_addresses = '127.0.0.1'\nport = 55432\nshared_buffers = '64MB'\nmax_connections = 20\ncluster_name = 'degree-pdr-ai-local'\npassword_encryption = 'scram-sha-256'\n")
        (self.data/'pg_hba.conf').write_text(f'host all {ADMIN} 127.0.0.1/32 scram-sha-256\nhost {DATABASE} {OWNER} 127.0.0.1/32 scram-sha-256\n',encoding='utf-8')
        self.start()
        return {'created':True,**self.ensure_database(),**self.identity()}

    def ensure_database(self):
        """Resume our own interrupted initialization without resetting any password/data."""
        self.identity();owner_password=self.connection_args()['password']
        with psycopg.connect(**self.connection_args(admin=True),autocommit=True,row_factory=dict_row) as conn:
            role=conn.execute('SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication FROM pg_roles WHERE rolname=%s',(OWNER,)).fetchone()
            if role is None:
                conn.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}').format(sql.Identifier(OWNER),sql.Literal(owner_password)))
            elif any(role.values()):raise ValueError('Project owner has unexpected administrative privileges')
            existing=conn.execute('SELECT pg_get_userbyid(datdba) AS owner FROM pg_database WHERE datname=%s',(DATABASE,)).fetchone()
            if existing is None:
                conn.execute(sql.SQL('CREATE DATABASE {} OWNER {} TEMPLATE template0 ENCODING {}').format(sql.Identifier(DATABASE),sql.Identifier(OWNER),sql.Literal('UTF8')))
            elif existing['owner']!=OWNER:raise ValueError('Existing project database has a different owner')
        with self.connect() as conn:assert conn.info.dbname==DATABASE
        return {'database':DATABASE,'role':OWNER,'authentication':'scram-sha-256','other_instances_touched':False}

    def psql(self,file=None,query=None):
        self.identity();c=self.settings();env=clean_environment();env['PGPASSFILE']=str(self.root/'owner.pgpass')
        args=[str(Path(c['bin'])/'psql.exe'),'-X','-h','127.0.0.1','-p',str(PORT),'-U',OWNER,'-d',DATABASE,'-v','ON_ERROR_STOP=1']
        if file:args+=['-f',str(Path(file).resolve())]
        if query:args+=['-c',query]
        return subprocess.call(args,env=env)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['init','start','stop','status','psql'])
    p.add_argument('--bin',default='C:/Study/Proga/sql/bin');p.add_argument('--file');p.add_argument('--query');a=p.parse_args();db=ProjectPostgres()
    if a.action=='init':result=db.init(a.bin)
    elif a.action=='start':result=db.start()
    elif a.action=='stop':result=db.stop()
    elif a.action=='psql':raise SystemExit(db.psql(a.file,a.query))
    else:result={'running':(db.data/'postmaster.pid').exists(),**(db.identity() if (db.data/'postmaster.pid').exists() else {})}
    print(json.dumps(result,ensure_ascii=False,indent=2))
