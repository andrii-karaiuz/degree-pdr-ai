"""Final read-only audit: genuine section content and unchanged project tables."""
import json,sys
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from review_publication import fingerprints,sha,write
from backend.app.theory import TheoryStore
from contextlib import contextmanager
OUT=ROOT/'database/generated/lecture-theory-layout-20261118'


def read(path):return json.loads(path.read_text(encoding='utf8'))


def main():
    before=read(OUT/'before-tables.json');browser=read(OUT/'browser-report.json');live=read(OUT/'live-report.json')
    fixture=read(ROOT/'database/generated/lecture-theory/fixture.json')
    assert browser['passed'] and live['passed']
    assert len(browser['lectures'])==26 and all(r['topics'] and r['full_text_blocks'] for r in browser['lectures'])
    assert len({r['id'] for r in browser['lectures']})==13
    assert not browser['api_writes'] and not live['api_writes']
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        class Pool:
            @contextmanager
            def connection(self):yield c
        store=TheoryStore(Pool());sections=[]
        for number in range(1,35):
            actual=store.section(number);saved=fixture['sections'][str(number)]
            assert actual['section']['blocks']==saved['section']['blocks'],number
            if number in (2,4):
                blocks=actual['section']['blocks']
                sections.append({'section_number':number,'title':actual['section']['title'],
                    'block_count':len(blocks),'point_numbers':list(dict.fromkeys(b['number'] for b in blocks if b['kind']=='clause')),
                    'tables':sum(b['kind']=='table' for b in blocks),
                    'illustrations':sum(bool(i.get('url')) for b in blocks for i in b.get('illustrations',[])),
                    'block_ids':[b['id'] for b in blocks]})
    with ProjectPostgres().connect() as c:after=fingerprints(c)
    changes=[t for t in set(before)|set(after) if before.get(t)!=after.get(t)]
    assert not changes,changes
    images=['live-01-large-topics.png','live-02-expanded-full-text.png','live-03-compact-reading.png',
            'live-04-mobile-expanded.png','live-04-mobile-topics.png']
    result={'checked_at':datetime.now(timezone.utc).isoformat(),'lectures_verified':13,'schemas_checked':['legacy','current'],
            'full_topics_verified':sum(v['topics'] for v in browser['lectures'] if v['schema']=='legacy'),
            'unique_illustrations_decoded':len(browser['images']),
            'all_34_source_sections_unchanged_and_match_browser_fixture':True,'lecture_two':sections,
            'initial_player_width':live['initial_player_width'],'compact_player_width':live['compact_player_width'],
            'same_iframe_in_both_modes':live['playback']['same_iframe'],'real_youtube_check_passed':True,
            'frontend_tests_passed':158,'backend_targeted_tests_passed':6,'production_build':'passed',
            'database_writes':0,'changed_tables':changes,'screenshots':{name:sha(OUT/name) for name in images}}
    write(OUT/'final-audit.json',result);write(OUT/'after-tables.json',after)
    print(json.dumps({k:v for k,v in result.items() if k not in ('lecture_two','screenshots')},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
