"""Read-only snapshot for isolated browser checks; never starts the application API."""
import json,sys
from contextlib import contextmanager
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from review_publication import fingerprints,write
from backend.app.theory import TheoryStore
OUT=ROOT/'database/generated/lecture-theory'


class Pool:
    def __init__(self,c):self.c=c
    @contextmanager
    def connection(self):yield self.c


def main():
    with ProjectPostgres().connect() as c:
        if not (OUT/'before.json').exists():write(OUT/'before.json',fingerprints(c))
        with c.transaction():
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            store=TheoryStore(Pool(c));catalogue=store.catalogue();videos=store.videos()
            details={str(v['id']):store.video(v['id'],0) for v in videos}
            sections={str(s['number']):store.section(s['number']) for s in catalogue['sections']}
            guarded={str(v['id']):store.video(v['id'],0,with_video_links=False) for v in videos}
            assert all(not v['chapters'] and not v['segments'] and all(t['start_seconds'] is None for t in v['theory_topics']) for v in guarded.values())
            assets=c.execute("SELECT i.* FROM regulation_illustration i JOIN regulation_revision r ON r.id=i.revision_id WHERE r.is_current AND i.status='approved'").fetchall()
    fixture={'catalogue':catalogue,'videos':videos,'details':details,'sections':sections,
             'state':{'bookmarks':[],'progress':None,'font_size':18},'assets':assets}
    write(OUT/'fixture.json',json.loads(json.dumps(fixture,default=str)))
    report=[]
    for video in details.values():
        topics=video['theory_topics'];assert topics,video['title']
        report.append({'id':video['id'],'youtube_id':video['youtube_id'],'title':video['title'],
                       'topics':[{'title':t['title'],'section':t['section_number'],'blocks':len(t['block_ids']),
                                  'start':t['start_seconds'],'basis':t['basis']} for t in topics]})
    write(OUT/'mappings.json',report)
    print(json.dumps({'lectures':len(videos),'with_theory':len(report),'sections':len(sections),
                      'topics':[len(v['topics']) for v in report],'exam_timestamp_guard':True,'database_writes':0}))


if __name__=='__main__':main()
