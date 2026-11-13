"""Isolated PostgreSQL test instance using existing binaries; never touches the main service."""
from __future__ import annotations
import argparse,json,os,re,socket,subprocess,uuid
from pathlib import Path
from import_official import LOCAL,write_json


class LocalTestCluster:
    def __init__(self,bin_dir:Path):
        self.bin=bin_dir.resolve();self.tag=uuid.uuid4().hex
        self.root=(LOCAL/'postgres-tests'/self.tag).resolve();self.data=self.root/'data';self.started=False
        if not self.root.is_relative_to(LOCAL.resolve()):raise ValueError('Test cluster must remain in ignored generated storage')
        self.root.mkdir(parents=True,exist_ok=False);(self.root/'owner.txt').write_text(self.tag)
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));self.port=sock.getsockname()[1]
    def run(self,exe,*args):
        with (self.root/'commands.log').open('a',encoding='utf-8') as log:
            log.write(exe+'\n');log.flush()
            # A Windows postmaster can inherit pipe handles from pg_ctl. Use a
            # file, otherwise communicate() waits until the server itself exits.
            result=subprocess.run([str(self.bin/exe),*map(str,args)],stdout=log,stderr=subprocess.STDOUT,
                                  timeout=60,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            log.write('exit '+str(result.returncode)+'\n')
        if result.returncode:raise RuntimeError(f'{exe} failed; see local test commands.log')
        return result
    def __enter__(self):
        try:
            if os.name=='nt':
                # PostgreSQL drops Administrators-group rights on Windows. Give
                # only the current user Modify on this newly created UUID folder.
                identity=subprocess.check_output(['whoami.exe','/user','/fo','csv','/nh'],text=True)
                sid=re.search(r'S-1-\d+(?:-\d+)+',identity).group()
                acl=subprocess.run(['icacls.exe',str(self.root),'/grant',f'*{sid}:(OI)(CI)M'],capture_output=True)
                if acl.returncode:raise RuntimeError('Cannot grant current user access to owned test directory')
            self.run('initdb.exe','-D',self.data,'-U','pdr_import_test','-A','trust','--encoding=UTF8','--locale=C','--no-sync')
            self.run('pg_ctl.exe','-D',self.data,'-l',self.root/'server.log','-o',
                     f'-h 127.0.0.1 -p {self.port} -c shared_buffers=32MB -c max_connections=10 -c fsync=off',
                     '-w','-t','30','start')
            self.started=True
            return self
        except Exception:
            self.stop();raise
    def connect_args(self):return {'host':'127.0.0.1','port':self.port,'user':'pdr_import_test','dbname':'postgres','connect_timeout':5}
    def stop(self):
        if (self.data/'postmaster.pid').exists():
            if not self.root.is_relative_to(LOCAL.resolve()) or (self.root/'owner.txt').read_text()!=self.tag:
                raise ValueError('Refuse to stop an unowned PostgreSQL instance')
            self.run('pg_ctl.exe','-D',self.data,'-m','fast','-w','-t','30','stop')
        self.started=False
    def __exit__(self,*args):self.stop()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--bin',type=Path,required=True);args=parser.parse_args()
    import psycopg
    with LocalTestCluster(args.bin) as cluster:
        with psycopg.connect(**cluster.connect_args()) as conn:
            version=conn.execute('SHOW server_version').fetchone()[0]
            actual=Path(conn.execute('SHOW data_directory').fetchone()[0]).resolve()
            if actual!=cluster.data.resolve():raise ValueError('Unexpected test server data directory')
        print(json.dumps({'isolated_cluster_ready':True,'version':version,'port':cluster.port,'logs':str(cluster.root)}))
    print('Isolated instance stopped; main service was not accessed')
