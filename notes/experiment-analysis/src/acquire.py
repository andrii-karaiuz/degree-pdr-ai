"""Reproduce the deployed administrative export projection in one PostgreSQL read-only snapshot."""
import ast
import gzip
import json
import runpy
from pathlib import Path

HERE=Path(__file__).resolve().parents[1]
ROOT=HERE.parents[1]


def definitions(file, names):
    source=(ROOT/'backend/app'/file).read_text(encoding='utf-8')
    return '\n\n'.join(ast.get_source_segment(source,node) for node in ast.parse(source).body
                       if isinstance(node,ast.FunctionDef) and node.name in names)


def main():
    azure=runpy.run_path(str(ROOT/'notes/telemetry-verification/azure-telemetry-release.py'))
    route=ast.parse((ROOT/'backend/app/study_pilot.py').read_text(encoding='utf-8'))
    export=next(node for node in ast.walk(route) if isinstance(node,ast.FunctionDef) and node.name=='export')
    sql=next(node.value for node in ast.walk(export) if isinstance(node,ast.Constant) and
             isinstance(node.value,str) and 'pre_answer_active_ms' in node.value)
    protocol=runpy.run_path(str(ROOT/'backend/app/study_protocol.py'))
    expected={f'test{n}':{('1' if topic=='8.2' else topic):[i,algorithm] for i,(topic,algorithm) in enumerate(entries,1)}
              for n,entries in protocol['assignments']()}
    constants=('WINDOW','MIN_COMPARABLE','MIN_ACTIVE_MS','ACTIVE_RATIO','TEXT_BAND_SIZE','RECURRENCE_MINIMUM','GUIDED_IMAGE_THRESHOLD')
    state=ast.parse((ROOT/'backend/app/review_learning_state.py').read_text(encoding='utf-8'))
    intro='\n'.join(ast.unparse(node) for node in state.body if isinstance(node,ast.Assign) and
                    any(isinstance(t,ast.Name) and t.id in constants for t in node.targets))
    source='\n'.join((intro,f'ANSWERS_SQL={sql!r}',f'EXPECTED={expected!r}',
        definitions('study_protocol.py',{'research_scope'}),definitions('study_pilot.py',{'behavior_data','consent_events'}),
        definitions('review_learning_state.py',{'behavior_visits','behavior_context','retained_behavior'}),
        definitions('study_pilot_export.py',{'release_period','coverage','review_plans','research_export'}),
        (HERE/'src/export_snapshot.py').read_text(encoding='utf-8')))
    encoded=azure['remote'](source,timeout=150)
    import base64
    payload=gzip.decompress(base64.b64decode(encoded))
    data=json.loads(payload)
    day=data['snapshot']['captured_at'].replace(':','').replace('+','_')
    location=HERE/'input'/f'pilot-{day}.json'
    with location.open('xb') as target:
        target.write(payload)
    print(location)


if __name__=='__main__':
    main()
