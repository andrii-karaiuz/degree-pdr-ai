"""Read-only normative content, cookie-owned reading state and verified references."""
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter,Depends,HTTPException,Query,Path,Request
from pydantic import BaseModel,ConfigDict,Field
from fastapi.responses import Response
from .theory_illustrations import TheoryImageStore,public_illustrations
from .media import ImageUnavailable

class ProgressWrite(BaseModel):
    model_config=ConfigDict(extra='forbid')
    block_id:int=Field(gt=0,le=9223372036854775807,strict=True)
class FontWrite(BaseModel):
    model_config=ConfigDict(extra='forbid')
    font_size:int=Field(ge=14,le=28,strict=True)

class TheoryStore:
    def __init__(self,pool):self.pool=pool
    @staticmethod
    def revision(conn):
        row=conn.execute("SELECT * FROM regulation_revision WHERE document_code='1306-2001-п' AND is_current").fetchone()
        if not row:raise HTTPException(503,'Нормативний текст ще не підготовлено')
        return row
    def catalogue(self):
        with self.pool.connection() as c:
            rev=self.revision(c)
            sections=c.execute('''SELECT s.*,count(b.id) AS block_count FROM regulation_section s
                LEFT JOIN regulation_block b ON b.section_id=s.id WHERE s.revision_id=%s GROUP BY s.id ORDER BY number''',(rev['id'],)).fetchall()
        return {'revision':rev,'sections':sections}
    @staticmethod
    def videos_in(conn,section=None):
        rows=conn.execute('''SELECT v.* FROM video_lecture v WHERE metadata_status IN ('youtube','needs_review')
            AND (%s::integer IS NULL OR EXISTS(SELECT 1 FROM lecture_regulation m JOIN regulation_section s ON s.id=m.section_id
            JOIN regulation_revision r ON r.id=s.revision_id WHERE m.video_id=v.id AND s.number=%s AND r.is_current)) ORDER BY v.id''',(section,section)).fetchall()
        maps=conn.execute('''SELECT m.*,s.number AS section_number,s.title AS section_title FROM lecture_regulation m
            JOIN regulation_section s ON s.id=m.section_id JOIN regulation_revision r ON r.id=s.revision_id
            WHERE r.is_current ORDER BY s.number,m.group_code''').fetchall()
        for v in rows:
            v['mappings']=[m for m in maps if m['video_id']==v['id']]
            v['mapping_status']='declared_title' if v['mappings'] else 'needs_review'
            v['watch_url']=f"https://www.youtube.com/watch?v={v['youtube_id']}"
        return rows
    def videos(self):
        with self.pool.connection() as c:return self.videos_in(c)
    def section(self,number,*,with_video_links=True,with_lectures=True,with_presentation=False):
        with self.pool.connection() as c:
            rev=self.revision(c)
            s=c.execute('SELECT * FROM regulation_section WHERE revision_id=%s AND number=%s',(rev['id'],number)).fetchone()
            if not s:raise HTTPException(404,'Розділ не знайдено')
            s['groups']=c.execute('SELECT code,title FROM regulation_group WHERE section_id=%s ORDER BY code',(s['id'],)).fetchall()
            s['blocks']=c.execute('SELECT * FROM regulation_block WHERE section_id=%s ORDER BY position',(s['id'],)).fetchall()
            if 1<=number<=34:
                rows=c.execute('''SELECT i.* FROM regulation_illustration i JOIN regulation_block b ON b.id=i.block_id
                    WHERE b.section_id=%s AND i.revision_id=%s ORDER BY i.id''',(s['id'],rev['id'])).fetchall()
                illustrations=public_illustrations(rows)
                for block in s['blocks']:block['illustrations']=illustrations.get(block['id'],[])
            s['videos']=self.videos_in(c,number) if with_lectures else []
            from .video_explanations import block_videos
            links=block_videos(c,s['id']) if with_video_links else {}
            for block in s['blocks']:block['video_explanations']=links.get(block['id'],[])
            if with_presentation:
                from .review_regulation_context import CURATED_SOURCE_SHA, SHARED_SIGN_TEXT, contexts, outline
                blocks=[{**block,'section_number':number} for block in s['blocks']]
                by_locator={block['locator']:block['id'] for block in blocks}
                curated=rev['source_sha256']==CURATED_SOURCE_SHA
                _,labels=contexts(blocks,(block['id'] for block in blocks),source_lists=curated)
                allowed=c.execute('''SELECT i.id FROM regulation_illustration i
                    JOIN regulation_block b ON b.id=i.block_id
                    JOIN explanation_artwork_permission p ON p.illustration_id=i.id AND p.allowed AND p.illustration_sha256=i.sha256
                    WHERE b.section_id=%s AND i.status='approved'
                    AND i.body_sha256=encode(sha256(convert_to(b.body,'UTF8')),'hex') ORDER BY i.id''',(s['id'],)).fetchall()
                s['presentation']={'parents':outline(blocks,source_lists=curated),'labels':labels,
                    'learning_illustrations':[item['id'] for item in allowed],
                    'shared':{by_locator[locator]:[by_locator[ref] for ref in refs if ref in by_locator]
                              for locator,refs in SHARED_SIGN_TEXT.items() if locator in by_locator}}
        return {'revision':rev,'section':s}
    def illustration(self,identity,if_none_match=None):
        with self.pool.connection() as c:
            row=c.execute('''SELECT i.* FROM regulation_illustration i
                JOIN regulation_revision r ON r.id=i.revision_id JOIN regulation_block b ON b.id=i.block_id
                JOIN regulation_section s ON s.id=b.section_id
                WHERE i.id=%s AND i.status='approved' AND r.is_current AND s.number BETWEEN 1 AND 34''',(identity,)).fetchone()
        if row is None:raise HTTPException(404,'Ілюстрація недоступна')
        try:data,kind=TheoryImageStore().read(row)
        except ImageUnavailable:raise HTTPException(404,'Ілюстрація недоступна')
        headers={'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; sandbox",
                 'ETag':'"'+row['sha256']+'"','Cache-Control':'private, max-age=0, must-revalidate'}
        # Recheck approval and file integrity before every 304, including after
        # a permission withdrawal. The browser can then reuse the decoded image.
        if if_none_match and headers['ETag'] in [tag.strip().removeprefix('W/') for tag in if_none_match.split(',')]:
            return Response(status_code=304,headers=headers)
        return Response(content=data,media_type=kind,headers=headers)
    def search(self,query,page,size):
        if not query.strip():raise HTTPException(422,'Введіть текст або номер пункту')
        # This private cluster uses the C locale, whose ILIKE does not fold
        # Ukrainian case. Fold the small public normative document in Python;
        # no source text is rewritten and wildcard characters remain literal.
        needle=query.strip().casefold()
        with self.pool.connection() as c:
            rev=self.revision(c)
            rows=c.execute('''SELECT b.id,b.locator,b.number,b.kind,b.group_code,b.body,b.position,
                s.number AS section_number,s.title AS section_title FROM regulation_block b
                JOIN regulation_section s ON s.id=b.section_id WHERE b.revision_id=%s ORDER BY s.number,b.position''',(rev['id'],)).fetchall()
        matches=[r for r in rows if needle in r['body'].casefold() or needle in (r['number'] or '').casefold()]
        matches.sort(key=lambda r:((r['number'] or '').casefold()!=needle,r['section_number'],r['position']))
        items=[]
        for row in matches[(page-1)*size:page*size]:
            hit=row['body'].casefold().find(needle);start=max(0,hit-90)
            excerpt=('…' if start else '')+row['body'][start:start+450]+('…' if start+450<len(row['body']) else '')
            items.append({**{k:v for k,v in row.items() if k not in ('body','position')},'excerpt':excerpt})
        return {'items':items,'total':len(matches),'page':page,'page_size':size,'revision':rev}
    def video(self,identity,start,end=None,*,with_video_links=True):
        with self.pool.connection() as c:
            video=next((v for v in self.videos_in(c) if v['id']==identity),None)
            if video is None:raise HTTPException(404,'Відеолекцію не знайдено')
            if video['duration_seconds'] is not None and start>=video['duration_seconds']:raise HTTPException(422,'Таймкод поза тривалістю відео')
            if end is not None and (end<=start or video['duration_seconds'] is not None and end>video['duration_seconds']):raise HTTPException(422,'Некоректні межі відеофрагмента')
            video['segments']=c.execute('''SELECT v.id,v.start_seconds,v.end_seconds,v.title,v.summary,
                coalesce(jsonb_agg(jsonb_build_object('block_id',b.id,'locator',b.locator,'number',b.number,'section_number',s.number)) FILTER(WHERE b.id IS NOT NULL),'[]') AS references
                FROM video_segment v LEFT JOIN regulation_video_segment m ON m.segment_id=v.id
                LEFT JOIN regulation_block b ON b.id=m.block_id LEFT JOIN regulation_section s ON s.id=b.section_id
                WHERE v.video_id=%s AND v.review_status='verified' GROUP BY v.id ORDER BY v.start_seconds''',(identity,)).fetchall()
            video['start_seconds']=start
            video['end_seconds']=end
            video['chapters']=c.execute('''SELECT id,start_seconds,end_seconds,title FROM lecture_chapter
                WHERE video_id=%s AND review_status='verified' ORDER BY start_seconds''',(identity,)).fetchall() if with_video_links else []
            if not with_video_links:video['segments']=[]
            from .lecture_theory import lecture_topics
            blocks=c.execute('''SELECT b.id,b.locator,b.number,b.kind,b.group_code,b.position,s.number AS section_number
                FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id
                JOIN regulation_revision r ON r.id=b.revision_id WHERE r.is_current ORDER BY s.number,b.position''').fetchall()
            groups=c.execute('''SELECT g.code,g.title FROM regulation_group g
                JOIN regulation_section s ON s.id=g.section_id JOIN regulation_revision r ON r.id=s.revision_id WHERE r.is_current''').fetchall()
            sections={}
            for block in blocks:sections.setdefault(block['section_number'],[]).append(block)
            video['theory_topics']=lecture_topics(video,sections,{g['code']:g['title'] for g in groups})
            video['embed_url']=f"https://www.youtube-nocookie.com/embed/{video['youtube_id']}?start={start}&enablejsapi=1"
            video['watch_url']+=f'&t={start}s'
        return video
    def state(self,profile):
        with self.pool.connection() as c:
            rev=self.revision(c)
            bookmarks=c.execute('''SELECT b.id,b.locator,b.number,left(b.body,220) AS excerpt,s.number AS section_number,s.title AS section_title
                FROM regulation_bookmark m JOIN regulation_block b ON b.id=m.block_id JOIN regulation_section s ON s.id=b.section_id
                WHERE m.profile_id=%s AND b.revision_id=%s ORDER BY m.created_at DESC''',(profile,rev['id'])).fetchall()
            progress=c.execute('''SELECT p.revision_id,p.block_id,p.updated_at,b.locator,s.number AS section_number FROM regulation_progress p
                JOIN regulation_block b ON b.id=p.block_id JOIN regulation_section s ON s.id=b.section_id
                WHERE p.profile_id=%s AND p.revision_id=%s''',(profile,rev['id'])).fetchone()
            font=c.execute('SELECT font_size FROM regulation_preference WHERE profile_id=%s',(profile,)).fetchone()
        return {'bookmarks':bookmarks,'progress':progress,'font_size':font['font_size'] if font else 18}
    def bookmark(self,profile,identity,saved):
        with self.pool.connection() as c,c.transaction():
            c.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
            if not c.execute('SELECT 1 FROM regulation_block WHERE id=%s',(identity,)).fetchone():raise HTTPException(404,'Пункт не знайдено')
            if saved:c.execute('INSERT INTO regulation_bookmark(profile_id,block_id) VALUES(%s,%s) ON CONFLICT DO NOTHING',(profile,identity))
            else:c.execute('DELETE FROM regulation_bookmark WHERE profile_id=%s AND block_id=%s',(profile,identity))
        return {'block_id':identity,'saved':saved}
    def progress(self,profile,identity):
        with self.pool.connection() as c,c.transaction():
            c.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
            b=c.execute('SELECT revision_id FROM regulation_block WHERE id=%s',(identity,)).fetchone()
            if not b:raise HTTPException(404,'Пункт не знайдено')
            c.execute('''INSERT INTO regulation_progress(profile_id,revision_id,block_id) VALUES(%s,%s,%s)
                ON CONFLICT(profile_id,revision_id) DO UPDATE SET block_id=excluded.block_id,updated_at=clock_timestamp()''',(profile,b['revision_id'],identity))
        return {'saved':True}
    def font(self,profile,size):
        with self.pool.connection() as c,c.transaction():
            c.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
            c.execute('''INSERT INTO regulation_preference(profile_id,font_size) VALUES(%s,%s)
                ON CONFLICT(profile_id) DO UPDATE SET font_size=excluded.font_size''',(profile,size))
        return {'font_size':size}
    def question_links(self,identity):
        with self.pool.connection() as c:
            refs=c.execute('''SELECT b.locator,b.number,s.number AS section_number,b.id AS block_id FROM regulation_question q
                JOIN regulation_block b ON b.id=q.block_id JOIN regulation_section s ON s.id=b.section_id
                JOIN regulation_revision r ON r.id=b.revision_id WHERE q.question_id=%s AND q.review_status='verified' AND r.is_current''',(identity,)).fetchall()
            for ref in refs:
                ref['segments']=c.execute('''SELECT v.id AS video_id,v.youtube_id,g.start_seconds,g.end_seconds FROM regulation_video_segment m
                    JOIN video_segment g ON g.id=m.segment_id JOIN video_lecture v ON v.id=g.video_id
                    WHERE m.block_id=%s AND g.review_status='verified' ORDER BY g.start_seconds''',(ref['block_id'],)).fetchall()
        return refs

def theory_router(profile,writer,learning,settings=None):
    router=APIRouter(prefix='/api/theory',tags=['Теорія'])
    def store(learning_store=Depends(learning)):return TheoryStore(learning_store.pool)
    @router.get('')
    def catalogue(s=Depends(store)):return s.catalogue()
    @router.get('/sections/{number}')
    def section(number:Annotated[int,Path(ge=1,le=34)],request:Request,s=Depends(store),learning_store=Depends(learning)):
        from .video_explanations import hints_allowed
        from .identity import school_access
        allowed=school_access(request,learning_store)
        return s.section(number,with_lectures=allowed,with_video_links=allowed and hints_allowed(s.pool,request,learning_store))
    @router.get('/illustrations/{identity}')
    def illustration(identity:Annotated[int,Path(gt=0)],request:Request,s=Depends(store)):return s.illustration(identity,request.headers.get('if-none-match'))
    @router.get('/search')
    def search(q:Annotated[str,Query(min_length=1,max_length=200)],page:Annotated[int,Query(ge=1,le=100000)]=1,page_size:Annotated[int,Query(ge=1,le=100)]=20,s=Depends(store)):return s.search(q,page,page_size)
    @router.get('/videos')
    def videos(request:Request,s=Depends(store),learning_store=Depends(learning)):
        from .identity import require_school_access
        require_school_access(request,learning_store)
        return s.videos()
    @router.get('/videos/{identity}')
    def video(identity:Annotated[int,Path(gt=0)],request:Request,start:Annotated[int,Query(ge=0,le=86400)]=0,end:Annotated[int|None,Query(ge=1,le=86400)]=None,s=Depends(store),learning_store=Depends(learning)):
        from .video_explanations import hints_allowed
        from .identity import require_school_access
        require_school_access(request,learning_store)
        allowed=hints_allowed(s.pool,request,learning_store)
        if not allowed and (start>0 or end is not None):raise HTTPException(403,'Відеопояснення доступні після завершення іспиту')
        return s.video(identity,start,end,with_video_links=allowed)
    @router.get('/state')
    def state(identity=Depends(profile),s=Depends(store)):return s.state(identity)
    @router.put('/bookmarks/{block_id}')
    def bookmark(block_id:Annotated[int,Path(gt=0)],identity=Depends(writer),s=Depends(store)):return s.bookmark(identity,block_id,True)
    @router.delete('/bookmarks/{block_id}')
    def unbookmark(block_id:Annotated[int,Path(gt=0)],identity=Depends(writer),s=Depends(store)):return s.bookmark(identity,block_id,False)
    @router.put('/progress')
    def progress(body:ProgressWrite,identity=Depends(writer),s=Depends(store)):return s.progress(identity,body.block_id)
    @router.put('/font')
    def font(body:FontWrite,identity=Depends(writer),s=Depends(store)):return s.font(identity,body.font_size)
    @router.get('/question-links/{question_id}')
    def question_links(question_id:Annotated[int,Path(gt=0)],run_id:UUID,request:Request,identity=Depends(profile),learning_store=Depends(learning),s=Depends(store)):
        from .explanations import ExplanationStore
        from .identity import require_school_access
        require_school_access(request,learning_store)
        # The legacy link route must obey the same gate as full explanations.
        payload=ExplanationStore(learning_store,settings).read(identity,run_id,question_id)
        return payload['rules']
    return router
