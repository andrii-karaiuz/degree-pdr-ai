"""Local connection routing and importer snapshot tests without a database."""
import json,os,sys,tempfile,unittest,uuid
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


if __name__=='__main__':unittest.main()
