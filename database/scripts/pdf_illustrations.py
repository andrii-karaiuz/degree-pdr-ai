"""Preserve numeric captions outside raster objects in a rendered PDF figure."""


def captioned_figure_specs(question):
    result=[]
    annotations=[a for a in question.get('source_annotations',[]) if a['kind']=='numeric_illustration_label']
    for page in sorted({a['page'] for a in annotations}):
        labels=[a for a in annotations if a['page']==page]
        blocks=[b for b in question['source_blocks'] if b['page']==page and any(b['text']==a['text'] for a in labels)]
        images=[a for a in question['images'] if a['source_page']==page and a.get('role','illustration')=='illustration']
        if len(blocks)!=len(labels) or not images:raise ValueError('Caption requires visual review')
        boxes=[a['source_bbox'] for a in images]+[b['bbox'] for b in blocks]
        box=[min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)]
        result.append({'page':page,'bbox':box,'labels':labels,'component_paths':[a['path'] for a in images]})
    return result
