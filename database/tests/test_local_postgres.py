"""Local connection routing and importer snapshot tests without a database."""
import json,os,sys,tempfile,unittest,uuid,subprocess
import psycopg
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from import_official import ROOT
from local_postgres import ProjectPostgres,clean_environment,DATABASE,ADMIN,OWNER,PORT
from import_local_bank import rehash_sample
from postgres_importer import validate_bundle
from bank_adapter import fingerprint


class ConnectionGuardTests(unittest.TestCase):
    def setUp(self):
        parent=ROOT/'database/data';parent.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix='connection-test-',dir=parent)
        self.root=Path(self.temp.name).resolve();self.patch=patch('local_postgres.CLUSTER_ROOT',self.root);self.patch.start()
        self.db=ProjectPostgres();self.cfg={'instance_id':str(uuid.uuid4()),'bin':'synthetic-bin',
            'host':'127.0.0.1','port':PORT,'database':DATABASE,'admin':ADMIN,'owner':OWNER}
        self.save()
        (self.root/'owner.pgpass').write_text(f'127.0.0.1:{PORT}:{DATABASE}:{OWNER}:synthetic-password\n')
    def tearDown(self):self.patch.stop();self.temp.cleanup()
    def save(self):self.db.config.write_text(json.dumps(self.cfg))
    def test_inherited_pg_variables_are_not_used(self):
        with patch.dict(os.environ,{'PGHOST':'remote.invalid','PGPASSWORD':'wrong','PGDATABASE':'other','PGSERVICE':'remote'},clear=False):
            self.assertFalse(any(k.upper().startswith('PG') for k in clean_environment()))
            args=self.db.connection_args()
            self.assertEqual((args['host'],args['port'],args['dbname'],args['user']),('127.0.0.1',PORT,DATABASE,OWNER))
            self.assertEqual(args['password'],'synthetic-password')
    def test_wrong_port_database_and_role_are_rejected(self):
        for name,value in [('port',5432),('database','other'),('host','remote.invalid'),('owner','postgres')]:
            old=self.cfg[name];self.cfg[name]=value;self.save()
            with self.assertRaises(ValueError):self.db.settings()
            self.cfg[name]=old
    def test_wrong_passfile_target_is_rejected(self):
        (self.root/'owner.pgpass').write_text('127.0.0.1:5432:other:postgres:synthetic\n')
        with self.assertRaises(ValueError):self.db.connection_args()
    def test_absent_marker_prevents_management(self):
        self.db.config.unlink()
        with self.assertRaises(FileNotFoundError):self.db.settings()
    def test_subset_hash_remains_importer_compatible(self):
        b={'format':'degree-pdr-import/1','records':[],'expected_question_count':0,'global_errors':[],
           'input_bank':'synthetic.json','input_bank_sha256':'a'*64}
        rehash_sample(b);validate_bundle(b)
        self.assertEqual(b['bundle_sha256'],fingerprint({k:v for k,v in b.items() if k not in {'bundle_sha256','input_bank','input_bank_sha256'}}))
    def pid_file(self):
        self.db.data.mkdir();(self.db.data/'postmaster.pid').write_text('12345\n')
    def test_reachable_existing_server_is_not_started_again(self):
        self.pid_file()
        with patch.object(self.db,'identity',return_value={'running':True}),patch.object(self.db,'command') as command:
            self.assertEqual(self.db.start(),{'running':True});command.assert_not_called()
    def test_stale_pid_recovers_using_postgres_without_deleting_lock(self):
        self.pid_file()
        with patch.object(self.db,'identity',side_effect=[psycopg.OperationalError('timeout'),{'running':True}]), \
                patch('local_postgres.subprocess.run',return_value=subprocess.CompletedProcess([],3)), \
                patch('local_postgres.socket.socket') as sock,patch.object(self.db,'command') as command:
            self.assertEqual(self.db.start(),{'running':True})
            command.assert_called_once()
            self.assertTrue((self.db.data/'postmaster.pid').exists())
            sock.return_value.__enter__.return_value.bind.assert_called_once_with(('127.0.0.1',PORT))
    def test_unreachable_live_or_unknown_process_never_triggers_start(self):
        self.pid_file()
        for code in (0,1,2,4):
            with patch.object(self.db,'identity',side_effect=psycopg.OperationalError('timeout')), \
                    patch('local_postgres.subprocess.run',return_value=subprocess.CompletedProcess([],code)), \
                    patch.object(self.db,'command') as command:
                with self.assertRaises(RuntimeError):self.db.start()
                command.assert_not_called()
    def test_port_conflict_prevents_stale_cluster_start(self):
        self.pid_file()
        with patch.object(self.db,'identity',side_effect=psycopg.OperationalError('timeout')), \
                patch('local_postgres.subprocess.run',return_value=subprocess.CompletedProcess([],3)), \
                patch('local_postgres.socket.socket') as sock,patch.object(self.db,'command') as command:
            sock.return_value.__enter__.return_value.bind.side_effect=OSError('occupied')
            with self.assertRaises(OSError):self.db.start()
            command.assert_not_called()


if __name__=='__main__':unittest.main()
