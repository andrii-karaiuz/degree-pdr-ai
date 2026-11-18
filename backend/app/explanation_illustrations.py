"""Explicitly reviewed question/block/artwork selections, never a section gallery."""
import hashlib
import json
from .theory_illustrations import TheoryImageStore, safe_source
from .media import ImageUnavailable


def proof_sha(evidence):
    return hashlib.sha256(json.dumps(evidence,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def selected_artwork(c,question,review,rules,run_id):
    """Called only after owned-answer authorization and the complete rule proof."""
    from .explanations import text_sha
    by_block={r['block_id']:r for r in rules}
    rows=c.execute('''SELECT m.id AS selection_id,m.block_id AS selected_block,m.caption,
        m.question_sha256 AS selected_question_sha,m.review_sha256,m.block_sha256 AS selected_block_sha,
        m.application_sha256,m.illustration_sha256,i.*,p.allowed,p.usage_scope,
        p.illustration_sha256 AS permitted_sha
        FROM explanation_illustration m JOIN regulation_illustration i ON i.id=m.illustration_id
        JOIN explanation_artwork_permission p ON p.illustration_id=i.id
        WHERE m.question_id=%s AND m.revision_id=%s AND m.review_status='verified'
        ORDER BY m.position,m.id''',(question['id'],review['revision_id'])).fetchall()
    images=[];seen={r['sha256'] for r in question['images']}
    for row in rows:
        rule=by_block.get(row['selected_block'])
        if (not rule or row['block_id']!=rule['block_id'] or not row['allowed']
            or row['usage_scope']!='test_explanations' or row['permitted_sha']!=row['sha256']
            or row['status']!='approved' or row['selected_question_sha']!=question['sha256']
            or row['review_sha256']!=proof_sha(review['evidence'])
            or row['selected_block_sha']!=text_sha(rule['body'])
            or row['body_sha256']!=row['selected_block_sha']
            or row['application_sha256']!=text_sha(rule['application_text'])
            or row['illustration_sha256']!=row['sha256'] or row['sha256'] in seen
            or not safe_source(row['source_url'])):continue
        try:TheoryImageStore().read(row)
        except ImageUnavailable:continue
        seen.add(row['sha256'])
        images.append({**{k:row[k] for k in ('width','height','source_url','copyright_holder','usage_permission','status','point_code')},
            'id':row['selection_id'],'block_id':rule['block_id'],'title':row['caption'],
            'permission_url':row['permission_url'] if safe_source(row['permission_url']) else None,
            'url':f"/api/runs/{run_id}/questions/{question['id']}/explanation/illustrations/{row['selection_id']}"})
        if len(images)==3:break
    return images
