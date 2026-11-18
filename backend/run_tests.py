"""Run unittest with per-test timings and hard limits for this process only.

No migrations, schema cleanup or database termination is performed by this
runner. PDR_RUN_DB_TESTS=1 explicitly opts into the existing integration tests.
Reports must be stored in ignored database/generated/. A timeout writes all
Python thread stacks and exits only this runner with code 124.
"""
import argparse,faulthandler,json,os,sys,threading,time,unittest
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tests',nargs='*',help='Optional unittest module/class/test names')
    parser.add_argument('--report-dir',type=Path,required=True)
    parser.add_argument('--test-timeout',type=float,default=180)
    parser.add_argument('--fixture-timeout',type=float,default=90)
    parser.add_argument('--suite-timeout',type=float,default=900)
    args=parser.parse_args()
    if min(args.test_timeout,args.fixture_timeout,args.suite_timeout)<=0:parser.error('Timeouts must be positive')
    out=args.report_dir.resolve()
    if not out.is_relative_to(ROOT/'database/generated'):parser.error('Reports must stay under database/generated/')
    out.mkdir(parents=True,exist_ok=True)
    started=time.monotonic();records=[];lock=threading.RLock();generation=0;timer=None
    events=(out/'events.jsonl').open('x',encoding='utf8',buffering=1)
    stacks=(out/'timeout-stacks.log').open('x',encoding='utf8',buffering=1)
    def emit(event,**fields):
        with lock:events.write(json.dumps({'event':event,'at':datetime.now(timezone.utc).isoformat(),'elapsed_seconds':round(time.monotonic()-started,3),**fields})+'\n')
    phase='discovery / initial class setup'
    def timeout(reason):
        with lock:
            emit('timeout',reason=reason,phase=phase,pid=os.getpid())
            print(f'\nTIMEOUT: {reason}; {phase}; runner PID {os.getpid()}',file=sys.stderr,flush=True)
            faulthandler.dump_traceback(file=stacks,all_threads=True);stacks.flush();events.flush()
        os._exit(124)  # Only this exact process; never PostgreSQL or the live app.
    def arm(seconds,label):
        nonlocal generation,timer,phase
        with lock:
            generation+=1;version=generation;phase=label
            if timer:timer.cancel()
            def expired():
                with lock:
                    if version!=generation:return
                    timeout(f'No completion within {seconds:g}s')
            timer=threading.Timer(seconds,expired);timer.daemon=True;timer.start()
    overall=threading.Timer(args.suite_timeout,lambda:timeout(f'Suite exceeded {args.suite_timeout:g}s'));overall.daemon=True;overall.start()
    class TimedResult(unittest.TextTestResult):
        def startTest(self,test):
            super().startTest(test);self.case_started=time.monotonic();self.case_status='running'
            arm(args.test_timeout,test.id());emit('test_started',test=test.id())
        def addSuccess(self,test):self.case_status='passed';super().addSuccess(test)
        def addSkip(self,test,reason):self.case_status='skipped';super().addSkip(test,reason)
        def addFailure(self,test,err):self.case_status='failed';super().addFailure(test,err)
        def addError(self,test,err):self.case_status='error';super().addError(test,err)
        def addSubTest(self,test,subtest,err):
            if err:self.case_status='failed'
            super().addSubTest(test,subtest,err)
        def stopTest(self,test):
            row={'test':test.id(),'seconds':round(time.monotonic()-self.case_started,3),'status':self.case_status};records.append(row)
            emit('test_finished',**row);super().stopTest(test)
            arm(args.fixture_timeout,'between tests / class fixtures after '+test.id())
    emit('suite_started',pid=os.getpid(),test_timeout=args.test_timeout,fixture_timeout=args.fixture_timeout,suite_timeout=args.suite_timeout,integration_enabled=os.getenv('PDR_RUN_DB_TESTS')=='1')
    arm(args.fixture_timeout,phase)
    try:
        loader=unittest.TestLoader()
        suite=loader.loadTestsFromNames(args.tests) if args.tests else loader.discover(str(ROOT/'backend/tests'),top_level_dir=str(ROOT))
        result=unittest.TextTestRunner(verbosity=2,resultclass=TimedResult).run(suite)
        report={'pid':os.getpid(),'tests_run':result.testsRun,'passed':sum(r['status']=='passed' for r in records),'skipped':len(result.skipped),
            'failures':len(result.failures),'errors':len(result.errors),'seconds':round(time.monotonic()-started,3),'timed_out':False,
            'test_timeout':args.test_timeout,'fixture_timeout':args.fixture_timeout,'suite_timeout':args.suite_timeout,
            'tests':records,'slowest':sorted(records,key=lambda r:r['seconds'],reverse=True)[:10]}
        with (out/'summary.json').open('x',encoding='utf8') as f:json.dump(report,f,indent=2)
        emit('suite_finished',**{k:v for k,v in report.items() if k not in ('tests','slowest')})
        print(json.dumps({k:v for k,v in report.items() if k!='tests'}),flush=True)
        return 0 if result.wasSuccessful() else 1
    finally:
        with lock:
            generation+=1
            if timer:timer.cancel()
            overall.cancel();events.close();stacks.close()


if __name__=='__main__':
    exit_code=main()
    # Python can otherwise wait indefinitely for a leaked non-daemon worker
    # after unittest has already printed OK. This guard dies with normal exit.
    def shutdown_timeout():
        print('TIMEOUT: runner interpreter shutdown exceeded 15s',file=sys.stderr,flush=True)
        faulthandler.dump_traceback(file=sys.stderr,all_threads=True)
        os._exit(124)
    shutdown_guard=threading.Timer(15,shutdown_timeout);shutdown_guard.daemon=True;shutdown_guard.start()
    raise SystemExit(exit_code)
