"""Parse a bounded sample from text PDF; consume a separately reviewed scanned key.

No official questions, answer numbers or image counts are embedded in this code.
The reviewed key and extracted materials must stay in database/generated.
"""
from pathlib import Path
import re


QUESTION = re.compile(r'^(\d+)\.\s*(.+)$')
OPTION = re.compile(r'^(\d+)\)\s*(.*)$')


def parse_lines(pages: list[dict], limit: int) -> tuple[dict, list[dict], list[dict]]:
    topic, current = None, None
    complete, boundaries = [], []
    for page in pages:
        for line in page['lines']:
            text, top = line['text'].strip(), line['top']
            if text.isdigit() and top < 55:
                continue  # Printed page numbers are not question identifiers.
            question = QUESTION.match(text)
            if question and question[2].isupper():
                if topic is not None:
                    raise ValueError('Sample crosses a topic boundary; inspect this layout first')
                topic = {'code': question[1], 'title': question[2]}
                continue
            if topic is None:
                continue
            if question:
                if current is not None:
                    complete.append(current)
                boundaries.append({'number': int(question[1]), 'page': page['page'], 'top': top})
                if len(complete) == limit:
                    return topic, complete, boundaries
                number = int(question[1])
                if number != len(complete)+1:
                    raise ValueError('Unexpected numbering: refusing to guess the question boundary')
                current = {'source_key': f'{topic["code"]}:{number}', 'topic_code': topic['code'],
                           'number': number, 'body': question[2], 'options': [],
                           'source_pages': [page['page']], 'images': []}
                continue
            if current is None:
                continue
            if page['page'] not in current['source_pages']:
                current['source_pages'].append(page['page'])
            option = OPTION.match(text)
            if option:
                ordinal = int(option[1])
                if ordinal != len(current['options'])+1:
                    raise ValueError('Unexpected option numbering')
                current['options'].append({'ordinal': ordinal, 'body': option[2]})
            elif current['options']:
                current['options'][-1]['body'] += ' ' + text
            else:
                current['body'] += ' ' + text
    raise ValueError('Need the next question boundary to prove the last sample question is complete')


def make_sample(args, helper):
    import pdfplumber
    review_path = helper.local_path(args.review)
    review = helper.json.loads(review_path.read_text(encoding='utf-8'))
    for kind in ('questions', 'answers'):
        if helper.sha(Path(getattr(args, kind))) != review['document_hashes'][kind]:
            raise ValueError(f'{kind} PDF changed since visual review')
    if review.get('questions_visually_reviewed') is not True:
        raise ValueError('Visual question review required')
    if review.get('key_visually_reviewed') is not True:
        raise ValueError('Visual scanned-key review required')
    source = helper.json.loads((helper.ROOT/'database/sources.json').read_text(encoding='utf-8'))
    out = helper.local_path(args.out)
    out.mkdir(parents=True, exist_ok=False)
    inventory = {'edition': source['edition'], 'documents': {}}
    with pdfplumber.open(args.questions) as pdf:
        pages = []
        for i in range(review['question_pages_reviewed']):
            page = pdf.pages[i]
            pages.append({'page': i+1, 'text': page.extract_text() or '',
                          'width': page.width, 'height': page.height,
                          'raster_image_count': len(page.images),
                          'vector_count': len(page.curves)+len(page.rects),
                          'lines': page.extract_text_lines(),
                          'images': [{k: im[k] for k in ('x0','top','x1','bottom')} for im in page.images]})
        topic, questions, boundaries = parse_lines(pages, args.count)
        for q in questions:
            start, end = boundaries[q['number']-1:q['number']+1]
            for page_data in pages:
                page_number = page_data['page']
                for im in page_data['images']:
                    position = (page_number, im['top'])
                    if (start['page'],start['top']) <= position < (end['page'],end['top']):
                        if (page_number,im['bottom']) > (end['page'],end['top']):
                            raise ValueError('Image overlaps a question boundary')
                        target = out/'assets'/f'{q["topic_code"]}-{q["number"]}-{len(q["images"])+1}.png'
                        target.parent.mkdir(exist_ok=True)
                        pdf.pages[page_number-1].crop(tuple(im[k] for k in ('x0','top','x1','bottom'))).to_image(resolution=180).save(target,format='PNG')
                        q['images'].append({'path': str(target.relative_to(out)).replace('\\','/'),
                                            'sha256': helper.sha(target), 'source_page': page_number,
                                            'source_bbox': [im[k] for k in ('x0','top','x1','bottom')]})
            expected = review['expected_image_counts'].get(q['source_key'])
            if type(expected) is not int or expected != len(q['images']):
                raise ValueError(f'Visual image count mismatch for {q["source_key"]}')
            q.update({'reviewed': True, 'source_quote': q['body'],
                      'categories_status': 'reviewed', 'categories': [],
                      'category_note': 'No explicit per-question category label on the reviewed pages; applicability not inferred.',
                      'images_status': 'reviewed', 'expected_image_count': expected})
        inventory['documents']['questions'] = {
            'path': str(Path(args.questions).resolve()), 'url': source['questions_url'],
            'sha256': helper.sha(Path(args.questions)), 'page_count': len(pdf.pages),
            'pages': [{k:v for k,v in p.items() if k not in ('lines','images')} for p in pages],
            'inventory_scope': 'reviewed_sample_pages', 'metadata': pdf.metadata}
    with pdfplumber.open(args.answers) as pdf:
        answer_pages = [{'page': i+1, 'text': pdf.pages[i].extract_text() or '',
                         'width': pdf.pages[i].width, 'height': pdf.pages[i].height,
                         'visual_cells': []} for i in range(review['answer_page'])]
        # Render the actual scanned page; do not manufacture searchable PDF text.
        target = out/'evidence'/'answer-page.png'
        target.parent.mkdir(exist_ok=True)
        pdf.pages[review['answer_page']-1].to_image(resolution=180).save(target,format='PNG')
        answers = []
        cells = {}
        for row in review['rows']:
            if len(row['question_numbers']) != len(row['correct_ordinals']):
                raise ValueError('Reviewed question/answer row length mismatch')
            for number, ordinal in zip(row['question_numbers'], row['correct_ordinals']):
                key = f'{review["topic_code"]}:{number}'
                if key in cells:
                    raise ValueError('Duplicate key in reviewed scan')
                cells[key] = {'source_key': key, 'question_number': number,
                              'topic_code': review['topic_code'], 'correct_ordinal': ordinal,
                              'source_bbox': row['source_bbox'],
                              'page_image_path': str(target.relative_to(out)).replace('\\','/'),
                              'page_image_sha256': helper.sha(target)}
        for q in questions:
            cell = cells[q['source_key']]
            answer_pages[review['answer_page']-1]['visual_cells'].append(cell)
            answers.append({'source_key': q['source_key'], 'correct_ordinal': cell['correct_ordinal'],
                            'source_pages': [review['answer_page']], 'source_method': 'visual_table_cell',
                            'visual_evidence': cell, 'reviewed': True})
        inventory['documents']['answers'] = {
            'path': str(Path(args.answers).resolve()), 'url': source['answers_url'],
            'sha256': helper.sha(Path(args.answers)), 'page_count': len(pdf.pages),
            'pages': answer_pages, 'metadata': pdf.metadata,
            'inventory_scope': 'visually_reviewed_scan_cells'}
    bundle = {'edition': source['edition'], 'scope': 'sample',
              'edition_verification': review['edition_verification'],
              'expected_question_count': args.count, 'full_coverage_reviewed': False,
              'reviewer': review['reviewer'], 'reviewed_at': review['reviewed_at'],
              'document_hashes': review['document_hashes'],
              'topics': [topic], 'questions': questions, 'answer_key': answers}
    helper.write_json(out/'inventory.json', inventory)
    report = helper.validate(bundle, inventory, out)
    helper.write_json(out/'validation.json', report)
    helper.write_json(out/'reviewed.json', bundle)
    helper.write_json(out/'review-evidence.json', review)
    print(helper.json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report['valid'] else 1
