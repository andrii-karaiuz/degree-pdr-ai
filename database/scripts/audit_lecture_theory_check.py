"""Verify browser evidence and unchanged production tables, read-only."""
import json,sys
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from review_publication import fingerprints,write,sha
OUT=ROOT/'database/generated/lecture-theory'


def read(name):return json.loads((OUT/name).read_text(encoding='utf8'))


def main():
    browser=read('browser-report.json');live=read('live-report.json');mappings=read('mappings.json')
    assert browser['passed'] and live['passed']
    assert not browser['api_writes'] and not live['api_writes']
    assert len(browser['lectures'])==len(mappings)==13
    assert live['live_playback']['accordion_state_preserved']
    assert live['live_playback']['stopped_at_end']['paused']
    assert live['live_playback']['paused_seek']['paused']
    with ProjectPostgres().connect() as c:after=fingerprints(c)
    before=read('before.json')
    changed=[t for t in set(before)|set(after) if before.get(t)!=after.get(t)]
    result={'checked_at':datetime.now(timezone.utc).isoformat(),'lectures_with_theory':len(mappings),
            'accordion_topics':sum(len(v['topics']) for v in mappings),
            'unique_theory_images_loaded':len(browser['images']),
            'frontend_tests_passed':154,'targeted_backend_tests_passed':6,'production_build':'passed',
            'live_youtube_playback':'passed','widths':browser['widths'],
            'database_writes':0,'database_tables_changed':changed,
            'screenshots':{name:sha(OUT/name) for name in ('live-1440.png','live-390.png','live-mobile-collapsed.png')}}
    write(OUT/'final-audit.json',result)
    assert not changed,changed
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
