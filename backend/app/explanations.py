"""Reviewed normative explanations, released only for an owned eligible run."""
import hashlib,json,re
from datetime import datetime
from urllib.parse import urlsplit
from fastapi import HTTPException
from .learning import RunNotFound


def text_sha(text):return hashlib.sha256(text.encode('utf8')).hexdigest()

def reviewed_author_note(evidence,question,explanation_sha256):
    """Optional, individually checked exception; never infer one from a batch/status.

    The enclosing explanation must already have passed its publication proof.
    Anchor the note to the exact question and learner text so it cannot outlive
    a correction. Editorial interpretation without a confirmed defect is not
    a reason to add this label.
    """
    note=evidence.get('author_note')
    if not isinstance(note,dict):return {}
    if (note.get('status')!='verified'
        or note.get('kind') not in ('outdated_rule','test_inaccuracy','key_source_conflict')
        or note.get('question_sha256')!=question['sha256']
        or note.get('explanation_sha256')!=explanation_sha256
        or not isinstance(note.get('text'),str) or not note['text'].strip()
        or note.get('text_sha256')!=text_sha(note['text'])
        or not isinstance(note.get('reviewed_by'),str) or not note['reviewed_by'].strip()
        or not isinstance(note.get('source_title'),str) or not note['source_title'].strip()
        or not isinstance(note.get('source_url'),str)):return {}
    try:
        date=datetime.fromisoformat(note.get('reviewed_at',''))
        url=urlsplit(note.get('source_url',''))
        if date.tzinfo is None or url.scheme!='https' or not url.hostname or url.username or url.password:return {}
    except (TypeError,ValueError):return {}
    return {'author_note':{key:note[key] for key in ('text','source_title','source_url')}}

EXTERNAL_PUBLIC_FIELDS=('explanation_type','explanation_text','source_title','source_url','source_section','source_date')
def external_publication_sha(row):
    public={k:str(row[k]) if k=='source_date' and row.get(k) is not None else row.get(k) for k in EXTERNAL_PUBLIC_FIELDS}
    return text_sha(json.dumps(public,sort_keys=True,ensure_ascii=False))
def reference_code(section,number,body,inherited):
    # The appendices contain shared scope/exception paragraphs between signs.
    # Their previous numbered neighbour is not their normative identifier.
    if section==33:
        if re.match(r'^[0-9]+(?:\.[0-9]+)+(?:[.,\d\s–—-])*[«“"]',body):return number or ''
        return ''
    if section==34:return number or ''
    return inherited or ''
def question_snapshots(c,identities):
    if not identities:
        return {}
    rows=c.execute('''SELECT q.id,q.source_key,q.body,
        coalesce((SELECT jsonb_agg(jsonb_build_object('ordinal',o.ordinal,'body',o.body,'is_correct',o.is_correct)
            ORDER BY o.ordinal) FROM practice_answer_option o WHERE o.question_id=q.id),'[]'::jsonb) AS options,
        coalesce((SELECT jsonb_agg(jsonb_build_object('id',a.id,'sha256',a.sha256) ORDER BY m.ordinal,a.id)
            FROM question_media m JOIN media_asset a ON a.id=m.media_id WHERE m.question_id=q.id),'[]'::jsonb) AS images
        FROM practice_question q WHERE q.id=ANY(%s)''',(list(identities),)).fetchall()
    for q in rows:
        q['sha256']=text_sha(json.dumps(q,sort_keys=True,ensure_ascii=False,default=str))
    return {q['id']:q for q in rows}


def question_snapshot(c,identity):
    result=question_snapshots(c,[identity]).get(identity)
    if result is None:
        raise ValueError('Unknown practice question')
    return result


class ExplanationStore:
    def __init__(self,learning,settings=None):self.pool=learning.pool;self.settings=settings
    def authorize(self,c,profile,run_id,question_id):
        c.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
        run=c.execute('''SELECT r.* FROM learning_run r JOIN learning_run_question q ON q.run_id=r.id
            WHERE r.id=%s AND r.profile_id=%s AND q.question_id=%s FOR UPDATE OF r''',(run_id,profile,question_id)).fetchone()
        if not run:raise RunNotFound()
        research=c.execute('SELECT protocol_version,phase FROM study_pilot_run WHERE run_id=%s',(run_id,)).fetchone()
        if research:
            from .study_pilot import WEB_VERSIONS, current_protocol, participant
            if research['protocol_version'] in WEB_VERSIONS:
                if self.settings is None:
                    raise RunNotFound()
                participant(c,{'id':profile},self.settings,
                            ready=current_protocol(self.settings)==research['protocol_version'])
            elif research['phase']!='review':
                raise RunNotFound()
        if c.execute("SELECT 1 FROM exam_attempt WHERE profile_id=%s AND status='active'",(profile,)).fetchone():
            raise HTTPException(403,'Пояснення доступні лише після завершення іспиту')
        if run['mode']=='exam':
            exam=c.execute('SELECT status FROM exam_attempt WHERE run_id=%s',(run_id,)).fetchone()
            if not exam or exam['status']=='active' or not run['finished_at']:raise HTTPException(403,'Спочатку завершіть іспит')
        elif not run['finished_at'] and not c.execute(
                'SELECT 1 FROM learning_attempt WHERE run_id=%s AND profile_id=%s AND question_id=%s',
                (run_id,profile,question_id)).fetchone():
            raise HTTPException(403,'Спочатку дайте відповідь на це запитання')
    def read(self,profile,run_id,question_id):
        with self.pool.connection() as c,c.transaction():
            return self._read(c,profile,run_id,question_id)

    def _read(self,c,profile,run_id,question_id,*,with_normative_context=True):
        self.authorize(c,profile,run_id,question_id)
        question=question_snapshot(c,question_id)
        payload=self._approved_content(c,question,self._read_existing(c,question,run_id))
        if with_normative_context and payload['rules'] and not c.execute('SELECT 1 FROM study_pilot_run WHERE run_id=%s',(run_id,)).fetchone():
            from .review_regulation_context import resolve_regulation_context
            revision=c.execute("SELECT id FROM regulation_revision WHERE document_code='1306-2001-п' AND is_current").fetchone()
            if revision:
                # Keep the published proof and question-specific artwork separate.
                # The normative reader may supply additional approved artwork.
                payload['normative_context']=resolve_regulation_context(
                    c,[rule['block_id'] for rule in payload['rules']],revision['id'])
        return payload

    @staticmethod
    def reviewed_content(c,question,run_id):
        return ExplanationStore._approved_content(c,question,ExplanationStore._read_existing(c,question,run_id))

    @staticmethod
    def _approved_content(c,question,payload):
        question_id=question['id']
        # Analysis walkthroughs are never part of question explanation payloads.
        payload.pop('video_sources',None)
        approved=c.execute("SELECT * FROM question_explanation WHERE question_id=%s AND question_sha256=%s AND review_status='editor_approved'",
                           (question_id,question['sha256'])).fetchone()
        if approved:
            revision=c.execute('SELECT id,source_sha256 FROM regulation_revision WHERE is_current').fetchone()
            proof=approved['evidence']
            valid=(proof.get('method')=='owner_authorized_editorial_approval'
                and proof.get('approval_kind') in ('manual_export','authorized_automatic_no_image')
                and proof.get('publication_blocked') is False and proof.get('independent_expert_review') is False
                and proof.get('explanation_sha256')==text_sha(approved['explanation_text'])
                and proof.get('public_sha256')==external_publication_sha(approved)
                and revision and proof.get('revision_id')==revision['id'] and proof.get('revision_sha256')==revision['source_sha256']
                and all(re.fullmatch('[a-f0-9]{64}',str(proof.get(k,''))) for k in ('decision_file_sha256','decision_sha256','source_bundle_sha256'))
                and (proof['approval_kind']!='authorized_automatic_no_image' or not question['images'] and proof.get('has_images') is False))
            if valid:
                # Preserve existing verified theory/artwork/video links, but the learner
                # explanation must be the approved final text, never an older draft.
                payload.pop('author_note',None)
                return {**payload,**reviewed_author_note(proof,question,text_sha(approved['explanation_text'])),
                    'status':'ready','external':{k:approved[k] for k in EXTERNAL_PUBLIC_FIELDS},
                    'rules':[{**r,'application_text':''} for r in payload['rules']]}
        return payload

    @staticmethod
    def _read_existing(c,question,run_id):
        question_id=question['id']
        review=c.execute('''SELECT a.*,r.edition_date FROM question_rule_review a JOIN regulation_revision r ON r.id=a.revision_id
            WHERE a.question_id=%s AND r.is_current AND a.question_sha256=%s''',(question_id,question['sha256'])).fetchone()
        payload={'question_id':question_id,'status':'pending','rules':[]}
        if not review:return payload
        if review['status']=='no_direct_rule':
            external=c.execute('''SELECT * FROM question_explanation WHERE question_id=%s
                AND question_sha256=%s AND review_status='verified' AND reviewed_at IS NOT NULL''',
                (question_id,question['sha256'])).fetchone()
            if not external:return {**payload,'status':'no_direct_rule'}
            proof=external['evidence']
            if (proof.get('explanation_sha256')!=text_sha(external['explanation_text'])
                or proof.get('public_sha256')!=external_publication_sha(external)
                or proof.get('method')!='content_review' or proof.get('key_matches') is not True
                or proof.get('question_and_all_options_read') is not True
                or (external['expert_required'] and not external['expert_reviewed_by'])):return {**payload,'status':'no_direct_rule'}
            # Return only public editorial fields. Drafts, reviewer evidence,
            # local paths and answer keys are never part of this response.
            return {**payload,**reviewed_author_note(proof,question,text_sha(external['explanation_text'])),
                'status':'ready','external':{k:external[k] for k in EXTERNAL_PUBLIC_FIELDS}}
        if review['status']!='verified':return payload
        rows=c.execute('''SELECT b.id AS block_id,b.locator,b.number,b.body,s.number AS section_number,
            coalesce((SELECT x.number FROM regulation_block x WHERE x.section_id=b.section_id AND x.position<=b.position
                AND x.number ~ '^[0-9]+[.][0-9]+' ORDER BY x.position DESC LIMIT 1),b.number) AS point_code,
            q.priority,q.application_text,q.block_sha256,q.source_url,r.edition_date
            FROM regulation_question q JOIN regulation_block b ON b.id=q.block_id AND b.revision_id=q.revision_id
            JOIN regulation_revision r ON r.id=q.revision_id JOIN regulation_section s ON s.id=b.section_id
            WHERE q.question_id=%s AND q.revision_id=%s AND q.review_status='verified' AND q.reviewed_at IS NOT NULL
            AND q.question_sha256=%s ORDER BY q.priority,b.position''',(question_id,review['revision_id'],question['sha256'])).fetchall()
        # A stale or partially edited proof never becomes a partial explanation.
        actual=[{'locator':r['locator'],'sha256':r['block_sha256'],'priority':r['priority'],'application_sha256':text_sha(r['application_text'])} for r in rows]
        if not rows or actual!=review['evidence'].get('links') or any(text_sha(r['body'])!=r['block_sha256'] for r in rows):return payload
        for row in rows:
            row.pop('block_sha256')
            row['point_code']=reference_code(row['section_number'],row['number'],row['body'],row['point_code'])
        from .explanation_illustrations import selected_artwork
        images=selected_artwork(c,question,review,rows,run_id)
        from .video_explanations import selected_videos
        videos=selected_videos(c,question,rows)
        return {**payload,**reviewed_author_note(review['evidence'],question,text_sha('\n\n'.join(r['application_text'] for r in rows))),
            'status':'ready','rules':rows,'illustrations':images,'videos':videos}
    def illustration(self,profile,run_id,question_id,selection_id,if_none_match=None):
        from .theory_illustrations import TheoryImageStore
        from .media import ImageUnavailable
        from fastapi.responses import Response
        # The byte endpoint uses the same authorization and freshness proof;
        # knowing or guessing an image ID never reveals a question's hint.
        with self.pool.connection() as c,c.transaction():
            payload=self._read(c,profile,run_id,question_id,with_normative_context=False)
            if not any(i['id']==selection_id for i in payload.get('illustrations',[])):
                raise HTTPException(404,'Ілюстрація пояснення недоступна')
            row=c.execute('''SELECT i.* FROM explanation_illustration m
                JOIN regulation_illustration i ON i.id=m.illustration_id
                JOIN explanation_artwork_permission p ON p.illustration_id=i.id
                WHERE m.id=%s AND m.question_id=%s AND m.review_status='verified'
                  AND p.allowed AND p.illustration_sha256=i.sha256''',(selection_id,question_id)).fetchone()
            if not row:raise HTTPException(404,'Ілюстрація пояснення недоступна')
            try:data,kind=TheoryImageStore().read(row)
            except ImageUnavailable:raise HTTPException(404,'Ілюстрація пояснення недоступна')
            headers={'ETag':'"'+row['sha256']+'"','Cache-Control':'private, no-cache, must-revalidate',
                'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; sandbox"}
            if if_none_match and headers['ETag'] in [x.strip().removeprefix('W/') for x in if_none_match.split(',')]:
                return Response(status_code=304,headers=headers)
            return Response(content=data,media_type=kind,headers=headers)


def explanation_router(profile,learning,settings=None):
    from typing import Annotated
    from uuid import UUID
    from fastapi import APIRouter,Depends,Path,Request
    router=APIRouter(tags=['Пояснення'])
    @router.get('/api/runs/{run_id}/questions/{question_id}/explanation')
    def read(run_id:UUID,question_id:Annotated[int,Path(gt=0)],request:Request,identity=Depends(profile),store=Depends(learning)):
        from .identity import require_school_access
        require_school_access(request,store)
        return ExplanationStore(store,settings).read(identity,run_id,question_id)
    @router.get('/api/runs/{run_id}/questions/{question_id}/explanation/illustrations/{selection_id}')
    def illustration(run_id:UUID,question_id:Annotated[int,Path(gt=0)],selection_id:Annotated[int,Path(gt=0)],request:Request,identity=Depends(profile),store=Depends(learning)):
        from .identity import require_school_access
        require_school_access(request,store)
        return ExplanationStore(store,settings).illustration(identity,run_id,question_id,selection_id,request.headers.get('if-none-match'))
    return router
