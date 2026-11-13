import contextlib,io,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from import_official import ROOT,sha,write_json
from visual_batch import process


class FakeStore:
    def __init__(self,source):
        self.records={f'99:{n}':{'section_id':'99','question_number':n} for n in [1,2]}
        self.saved={};self.calls=0;self.source=source
    def latest(self):return dict(self.saved)
    def stats(self):return {'total_confirmed':len(self.saved)}
    def confirm(self,payload):
        self.calls+=1;key=payload['source_key']
        event={'id':key,'correct_ordinal':payload['correct_ordinal'],'evidence':{'source_page':1},
               'scan_path':str(self.source.relative_to(ROOT)),'scan_sha256':sha(self.source)}
        self.saved[key]=event;return event


class VisualBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/'database/generated');self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.source=self.base/'fixture.txt';self.source.write_text('test fixture')
        write_json(self.base/'plan.json',{'batches':[{'id':1,'keys':['99:1','99:2']}]})
        self.store=FakeStore(self.source)
    def rows(self,keys):
        return {'source_scan':str(self.source.relative_to(ROOT)),'source_sha256':sha(self.source),
                'records':[{'source_key':k,'printed_section':'99','printed_number':int(k.split(':')[1]),
                            'correct_ordinal':1,'selection':{},'page':1,'reviewer':'fixture'} for k in keys]}
    def run_process(self):
        with contextlib.redirect_stdout(io.StringIO()):process(self.base,self.store)
    def test_incomplete_visual_batch_never_approves(self):
        write_json(self.base/'transcriptions/a.json',self.rows(['99:1']))
        with self.assertRaisesRegex(ValueError,'unreviewed'):self.run_process()
        self.assertEqual(self.store.calls,0)
    def test_duplicate_transcriptions_never_approve(self):
        write_json(self.base/'transcriptions/a.json',self.rows(['99:1','99:2']))
        write_json(self.base/'transcriptions/b.json',self.rows(['99:1']))
        with self.assertRaisesRegex(ValueError,'Duplicate transcription'):self.run_process()
        self.assertEqual(self.store.calls,0)
    def test_completed_batch_resumes_without_duplicate_events(self):
        write_json(self.base/'transcriptions/a.json',self.rows(['99:1','99:2']))
        self.run_process();self.assertEqual(self.store.calls,2)
        self.run_process();self.assertEqual(self.store.calls,2)
        report=json.loads((self.base/'batches/batch-01.json').read_text())
        self.assertTrue(report['checks']['all_planned_records_accounted'])
        self.assertEqual(report['confirmed'],2)

    def test_partial_batch_resumes_without_rewriting_existing_approval(self):
        write_json(self.base/'transcriptions/a.json',self.rows(['99:1','99:2']))
        first=self.store.confirm({'source_key':'99:1','correct_ordinal':1})
        self.run_process();self.assertEqual(self.store.calls,2)
        self.assertEqual(self.store.latest()['99:1'],first)
        report=json.loads((self.base/'batches/batch-01.json').read_text())
        self.assertEqual(report['confirmed'],2)
        self.assertEqual(report['newly_saved'],1)
        self.assertEqual(report['resumed_existing_events'],1)
        self.assertEqual(report['after']['total_confirmed']-report['before']['total_confirmed'],1)


if __name__=='__main__':unittest.main()
