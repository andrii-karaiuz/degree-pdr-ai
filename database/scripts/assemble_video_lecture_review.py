"""Render explicitly authored semantic plans; never infer links from keywords."""
import argparse
import json
from prepare_video_pilot import ROOT,OUTPUT
from transcribe_video_pilot import atomic_json
from video_lectures_2_3 import identity


def assemble(number):
    youtube=identity(number)
    folder=OUTPUT/youtube
    manifest=json.loads((folder/'analysis-manifest.json').read_text(encoding='utf8'))
    job=ROOT/manifest['canonical_job']
    transcript=json.loads((job/'transcript.json').read_text(encoding='utf8'))
    source=json.loads((job/'source.json').read_text(encoding='utf8'))
    plan=json.loads((folder/'editorial-plan.json').read_text(encoding='utf8'))
    fragments=[]
    for i,p in enumerate(plan['fragments'],1):
        start,end=round(p['start_seconds']*1000),round(p['end_seconds']*1000)
        selected=[s for s in transcript['segments'] if s['end_ms']>start and s['start_ms']<end]
        if not selected:
            raise ValueError('No actual ASR in authored interval: '+p['title'])
        item={**p,'id':p.get('id',f'p{number}-{i}'),'start_ms':start,'end_ms':end,
            'status':p.get('status','candidate'), 'question_ids':[int(x) for x in p.get('question_reviews',{})],
            'question_reviews':p.get('question_reviews',{}),
            'evidence_quote':p.get('evidence_quote',' '.join(s['text'] for s in selected[:2])),
            'review':p.get('review',{'method':None,'video_boundaries_checked':False,'audio_listened':False,
                                   'frames':[],'note':''})}
        item.pop('start_seconds',None);item.pop('end_seconds',None)
        fragments.append(item)
    chapters=[]
    for i,p in enumerate(plan['chapters']):
        start=round(p['start_seconds']*1000)
        end=round(plan['chapters'][i+1]['start_seconds']*1000) if i+1<len(plan['chapters']) else source['duration_ms']
        item={**p,'id':f'l{number}-chapter-{i+1}','start_ms':start,'end_ms':end,
              'status':p.get('status','candidate'), 'basis':p['basis']}
        item.pop('start_seconds',None)
        chapters.append(item)
    annotations={'schema_version':1,'youtube_id':youtube,'source_sha256':source['source_sha256'],
                 'fragments':fragments,'chapters':chapters,'conflicts':plan.get('conflicts',[])}
    atomic_json(folder/'review-annotations.json',annotations)
    print(json.dumps({'youtube_id':youtube,'fragments':len(fragments),'chapters':len(chapters)},ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--lecture',type=int,choices=(2,3),required=True)
    assemble(p.parse_args().lecture)
