"""Bounded PDF batch parser and conservative scanned-key matching; no DB or Git writes."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from import_official import LOCAL, ROOT, local_path, norm, sha, write_json
from pdf_text_cleanup import without_page_counter,join_pdf_lines

QUESTION = re.compile(r'^(\d+)\.\s*(.+)$')
OPTION = re.compile(r'^(\d+)\)\s*(.*)$')


def heading(text):
    match = QUESTION.match(text)
    return match if match and match[2].isupper() and len(match[2].split()) >= 3 else None


def consensus(reads, threshold=.90):
    """Two preprocessing passes must independently return the same strict integer.

    Agreement from the same model is a screening rule, not proof of correctness.
    Never substitute I/l/O or fill missing cells from expected sequence numbers.
    """
    if len(reads) < 2 or any(not re.fullmatch(r'[0-9]+', r['text']) or r['score'] < threshold for r in reads):
        return None
    numbers = {int(r['text']) for r in reads}
    return numbers.pop() if len(numbers) == 1 else None


def key_label_id(text):
    match = re.search(r'(?<![0-9.])([0-9]+(?:\.[0-9]+)*)\s*$', text)
    return match[1] if match else None


def split_sections(page_lines, selected):
    sections = {}
    active = None
    current = None
    for page_number, lines in page_lines:
        for line in lines:
            text = line['text'].strip()
            if text.isdigit() and line['top'] < 55:
                continue
            marker = heading(text)
            if marker:
                number = int(marker[1])
                if active:
                    active['end_exclusive'] = {'page': page_number, 'top': line['top']}
                active, current = None, None
                if number in selected:
                    if number in sections:
                        raise ValueError(f'Duplicate section marker {number}')
                    active = {'section_number': number, 'title': marker[2],
                              'start': {'page': page_number, 'top': line['top']},
                              'questions': [], 'issues': []}
                    sections[number] = active
                elif number > max(selected):
                    return sections
                continue
            if active is None:
                continue
            if current is None and text.isupper():
                active['title'] += ' ' + text  # Wrapped section title.
                continue
            match = QUESTION.match(text)
            if match:
                n = int(match[1])
                current = {'section_number': active['section_number'], 'question_number': n,
                           'source_key': f'{active["section_number"]}:{n}', 'body': match[2],
                           'options': [], 'images': [], 'source_pages': [], 'source_blocks': [],
                           'start': {'page': page_number, 'top': line['top']}, 'review_reasons': []}
                active['questions'].append(current)
            elif current:
                option = OPTION.match(text)
                if option:
                    current['options'].append({'ordinal': int(option[1]), 'body': option[2]})
                elif current['options']:
                    current['options'][-1]['body'] = join_pdf_lines(current['options'][-1]['body'],text)
                else:
                    current['body'] = join_pdf_lines(current['body'],text)
            else:
                active['issues'].append({'code': 'unassigned_text', 'page': page_number, 'text': text})
                continue
            if page_number not in current['source_pages']:
                current['source_pages'].append(page_number)
            current['source_blocks'].append({'page': page_number, 'text': text,
                                            'bbox': [line[k] for k in ('x0', 'top', 'x1', 'bottom')]})
    for section in sections.values():
        if 'end_exclusive' not in section:
            section['issues'].append({'code': 'section_end_not_proven'})
    return sections


def read_sections(path, selected, out):
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        def lines():
            for i, page in enumerate(pdf.pages):
                yield i+1, without_page_counter(page).extract_text_lines()
                page.close()
        sections = split_sections(lines(), selected)
    # Re-open only bounded pages; close pages after extracting all selected sections.
    with pdfplumber.open(path) as pdf:
        for section in sections.values():
            folder = out / f'section-{section["section_number"]}'
            (folder/'assets').mkdir(parents=True)
            (folder/'evidence').mkdir()
            if 'end_exclusive' not in section:
                continue
            questions = section['questions']
            starts = [q['start'] for q in questions] + [section['end_exclusive']]
            assigned = []
            unassigned = []
            for number in range(section['start']['page'], section['end_exclusive']['page']+1):
                page = pdf.pages[number-1]
                top = section['start']['top'] if number == section['start']['page'] else 0
                bottom = section['end_exclusive']['top'] if number == section['end_exclusive']['page'] else page.height
                page.crop((0, top, page.width, bottom)).to_image(resolution=125).save(folder/'evidence'/f'page-{number:03}.png')
                if any(top <= shape.get('top', -1) < bottom for shape in page.curves + page.rects):
                    section['issues'].append({'code': 'vector_objects_need_review', 'page': number})
                for index, im in enumerate(page.images):
                    if not top <= im['top'] < bottom:
                        continue
                    position = (number, im['top'])
                    owners = [q for q, start, end in zip(questions, starts, starts[1:])
                              if (start['page'], start['top']) <= position < (end['page'], end['top'])
                              and (number, im['bottom']) <= (end['page'], end['top'])]
                    if len(owners) != 1:
                        unassigned.append({'page': number, 'image_index': index})
                        continue
                    q = owners[0]
                    target = folder/'assets'/f'{q["source_key"].replace(":", "-")}-{len(q["images"])+1}.png'
                    bbox = [im[k] for k in ('x0', 'top', 'x1', 'bottom')]
                    page.crop(tuple(bbox)).to_image(resolution=180).save(target, format='PNG')
                    q['images'].append({'path': str(target.relative_to(folder)).replace('\\', '/'),
                                        'sha256': sha(target), 'source_page': number, 'source_bbox': bbox})
                    # A question's image may occupy an otherwise text-free page.
                    q['source_pages'] = sorted(set(q['source_pages']) | {number})
                    assigned.append((number, index))
            section['image_accounting'] = {'assigned': len(assigned), 'unassigned': unassigned}
            if unassigned:
                section['issues'].append({'code': 'unassigned_images', 'items': unassigned})
    return sections


def peaks(values, threshold, gap=3):
    import numpy as np
    groups = []
    for i in np.where(values > threshold)[0]:
        if not groups or i > groups[-1][-1]+gap:
            groups.append([int(i)])
        else:
            groups[-1].append(int(i))
    return [round(sum(g)/len(g)) for g in groups]


def recognize_cell(ocr, image):
    import cv2
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]
    reads = []
    for variant in (image, cv2.cvtColor(bw, cv2.COLOR_GRAY2BGR)):
        result, _ = ocr.text_recognizer([variant])
        text, raw_score = result[0]
        # Pinned RapidOCR 1.2.3 CTCLabelDecode averages conf_list + [1e-50].
        # Undo this extra denominator, preserving the raw score for audit.
        # This is mean character confidence, NOT a calibrated probability.
        score = float(raw_score)*(len(text)+1)/len(text) if text else 0.0
        reads.append({'text': text, 'score': min(score, 1.0), 'raw_score': float(raw_score)})
    return {'reads': reads, 'value': consensus(reads)}


def add_key_fragment(found, block, diagnostics):
    section = block['section_number']
    fragment = {k:v for k,v in block.items() if k not in ('rows', 'issues')}
    if section in found:
        diagnostics.append({'code': 'merged_section_fragment', 'section': section, 'page': block['page']})
        found[section]['rows'].extend(block['rows'])
        found[section]['issues'].extend(block['issues'])
        found[section]['fragments'].append(fragment)
    else:
        block['fragments'] = [fragment]
        found[section] = block


def scan_key(path, selected, out, max_pages=None):
    import cv2
    import numpy as np
    import pdfplumber
    from rapidocr_onnxruntime import RapidOCR
    ocr = RapidOCR()
    found = {}
    diagnostics = []
    with pdfplumber.open(path) as pdf:
        for page_index, page in enumerate(pdf.pages):
            if max_pages and page_index >= max_pages:
                break
            target = out/'evidence'/f'key-page-{page_index+1:02}.png'
            page.to_image(resolution=240).save(target)
            im = cv2.imread(str(target))
            h, w = im.shape[:2]
            binary = cv2.threshold(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), 180, 255, cv2.THRESH_BINARY_INV)[1]
            horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (150, 1)))
            rows = peaks(np.count_nonzero(horizontal[:, int(w*.21):int(w*.65)], axis=1), w*.20)
            sections = peaks(np.count_nonzero(horizontal[:, int(w*.04):int(w*.11)], axis=1), w*.05)
            # A merged section cell can be clipped at a page edge. Numeric grid
            # lines still prove the bounds of its visible rows; never invent a row.
            if rows and sections:
                if rows[0] < sections[0]-8:
                    sections.insert(0, rows[0])
                if rows[-1] > sections[-1]+8:
                    sections.append(rows[-1])
            for y0, y1 in zip(sections, sections[1:]):
                vertical = cv2.morphologyEx(binary[y0:y1], cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 25)))
                xs = peaks(np.count_nonzero(vertical, axis=0), (y1-y0)*.2, gap=5)
                if len(xs) != 11:
                    diagnostics.append({'code': 'unexpected_table_columns', 'page': page_index+1, 'top': y0, 'columns': xs})
                    continue
                label_top = max(0, y0-55) if y0 == rows[0] else y0+5
                label_bottom = min(h, y1+25) if y1 == rows[-1] else y1-5
                label = im[label_top:label_bottom, xs[0]+8:xs[1]-8]
                result, _ = ocr(label, text_score=.1)
                label_text = ' '.join(r[1] for r in (result or []))
                # OCR may transliterate the letter з inside the label as 3.
                # Read only the terminal numeric identifier in this merged cell.
                label_number = key_label_id(label_text)
                if label_number is None:
                    diagnostics.append({'code': 'section_label_unreadable', 'page': page_index+1, 'label': label_text})
                    continue
                if '.' in label_number:
                    diagnostics.append({'code': 'unsupported_key_subsection', 'page': page_index+1, 'label': label_text})
                    continue
                section = int(label_number)
                if section not in selected:
                    continue
                yy = sorted({y0, y1} | {v for v in rows if y0+4 < v < y1-4})
                block = {'section_number': section, 'page': page_index+1, 'label_ocr': label_text,
                         'bbox': [xs[0], y0, xs[-1], y1], 'rows': [], 'issues': [],
                         'page_image': str(target.relative_to(out)).replace('\\', '/'), 'page_sha256': sha(target),
                         'pixel_size': [w, h], 'pdf_size': [page.width, page.height]}
                if (len(yy)-1) % 2:
                    block['issues'].append('odd_number_of_table_rows')
                for row_index in range(0, len(yy)-2, 2):
                    cells = []
                    for col in range(2, len(xs)-1):
                        number_bbox = [xs[col]+5, yy[row_index]+5, xs[col+1]-5, yy[row_index+1]-5]
                        answer_bbox = [xs[col]+5, yy[row_index+1]+5, xs[col+1]-5, yy[row_index+2]-5]
                        def read(box):
                            x0, a, x1, b = box
                            crop = im[a:b, x0:x1]
                            return recognize_cell(ocr, crop)
                        cells.append({'question': read(number_bbox), 'answer': read(answer_bbox),
                                      'key_page': page_index+1, 'page_image': block['page_image'],
                                      'page_sha256': block['page_sha256'],
                                      'question_bbox_px': number_bbox, 'answer_bbox_px': answer_bbox})
                    block['rows'].append(cells)
                add_key_fragment(found, block, diagnostics)
            # Do not stop on first occurrence: later pages may continue a section.
    return found, diagnostics


def match_answers(questions, block, review=None):
    cells = [c for row in block.get('rows', []) for c in row]
    lookup = {}
    for cell in cells:
        n = cell['question']['value']
        if n is not None:
            lookup.setdefault(n, []).append(cell)
    issues = list(block.get('issues', []))
    expected = [q['question_number'] for q in questions]
    observed = sorted(lookup)
    if observed != expected:
        issues.append('key_number_coverage_not_proven_by_ocr')
    for q in questions:
        reasons = q['review_reasons']
        matches = lookup.get(q['question_number'], [])
        cell = matches[0] if len(matches) == 1 else None
        candidate = cell['answer']['value'] if cell else None
        q['correct_ordinal'] = None
        q['answer_status'] = 'needs_manual_review'
        q['answer_evidence'] = {'key_page': block.get('page'), 'ocr_cell': cell,
                                'key_page_image': block.get('page_image'), 'key_page_sha256': block.get('page_sha256')}
        if cell and 'key_page' in cell:
            q['answer_evidence'].update({'key_page': cell['key_page'], 'key_page_image': cell['page_image'],
                                         'key_page_sha256': cell['page_sha256']})
        if len(matches) > 1:
            reasons.append('duplicate_key_number')
        blocking_issues = [i for i in issues if i != 'key_number_coverage_not_proven_by_ocr']
        if blocking_issues:
            reasons.append('key_structure_needs_review')
        if candidate is not None and candidate in [o['ordinal'] for o in q['options']] and not blocking_issues and not reasons:
            q['correct_ordinal'] = candidate
            q['answer_status'] = 'confirmed_ocr_consensus'
        else:
            reasons.append('key_ocr_ambiguous_or_incomplete')
        q['ocr_confirmed_before_visual_review'] = q['correct_ordinal'] is not None
        # Explicit external visual review may confirm a scan cell; no hidden fallback.
        reviewed = (review or {}).get(str(q['question_number']))
        if reviewed:
            ordinal = reviewed.get('correct_ordinal')
            if reviewed.get('confirmed') is True and type(ordinal) is int and ordinal in [o['ordinal'] for o in q['options']]:
                q['correct_ordinal'] = ordinal
                q['answer_status'] = 'confirmed_visual_scan'
                q['answer_evidence']['visual_review'] = reviewed
                if reviewed.get('scan_image_path') and reviewed.get('scan_sha256'):
                    q['answer_evidence'].update({'key_page': reviewed['source_page'],
                                                 'key_page_image': reviewed['scan_image_path'],
                                                 'key_page_sha256': reviewed['scan_sha256']})
                q['review_reasons'] = [r for r in reasons if r != 'key_ocr_ambiguous_or_incomplete']
                if candidate is not None and candidate != ordinal:
                    q['answer_evidence']['ocr_disagreed_with_visual_review'] = True
            else:
                q['review_reasons'].append('visual_review_unconfirmed')
    return issues


def verify_section(section, root):
    questions = section['questions']
    numbers = [q['question_number'] for q in questions]
    signatures = {}
    for q in questions:
        reasons = q['review_reasons']
        opts = q['options']
        if not q['body'].strip() or any(not o['body'].strip() for o in opts):
            reasons.append('empty_text')
        if not 2 <= len(opts) <= 5 or [o['ordinal'] for o in opts] != list(range(1, len(opts)+1)):
            reasons.append('invalid_options')
        if len({norm(o['body']) for o in opts}) != len(opts):
            reasons.append('duplicate_options')
        source = norm(' '.join(b['text'] for b in q['source_blocks']))
        if any(norm(t) not in source for t in [q['body']] + [o['body'] for o in opts]):
            reasons.append('text_not_in_source')
        # Different diagrams can define different questions with identical text/options.
        signature = json.dumps([norm(q['body']), [norm(o['body']) for o in opts],
                                [im['sha256'] for im in q['images']]], ensure_ascii=False)
        signatures.setdefault(signature, []).append(q)
        for im in q['images']:
            path = (root/im['path']).resolve()
            if not path.is_relative_to(root.resolve()) or not path.is_file() or sha(path) != im['sha256']:
                reasons.append('missing_or_changed_image')
            if im['source_page'] not in q['source_pages']:
                reasons.append('image_page_missing')
        q['review_reasons'] = sorted(set(reasons))
    if numbers != list(range(1, len(numbers)+1)):
        section['issues'].append({'code': 'invalid_question_sequence', 'numbers': numbers})
        for q in questions:
            q['review_reasons'].append('invalid_question_sequence')
    if section['issues']:
        for q in questions:
            q['review_reasons'].append('section_structure_needs_review')
    for group in signatures.values():
        if len(group) > 1:
            for q in group:
                q['review_reasons'].append('duplicate_full_record')
    return section


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--questions', type=Path, required=True)
    parser.add_argument('--answers', type=Path, required=True)
    parser.add_argument('--sections', nargs='+', type=int, required=True)
    parser.add_argument('--out', required=True, help='New subdirectory within database/generated')
    parser.add_argument('--visual-review', help='Optional explicitly verified key records inside database/generated')
    parser.add_argument('--key-pages', type=int, help='Optional upper bound on scanned key pages')
    args = parser.parse_args()
    selected = set(args.sections)
    if not selected or min(selected) < 1:
        parser.error('Section numbers must be positive')
    out = local_path(args.out)
    out.mkdir(parents=True, exist_ok=False)
    (out/'evidence').mkdir()
    hashes = {'questions': sha(args.questions), 'answers': sha(args.answers)}
    review = {}
    if args.visual_review:
        review = json.loads(local_path(args.visual_review).read_text(encoding='utf-8'))
        if review.get('document_hashes') != hashes:
            raise ValueError('Visual review does not match source PDFs')
    sections = read_sections(args.questions, selected, out)
    blocks, diagnostics = scan_key(args.answers, selected, out, args.key_pages)
    write_json(out/'ocr-evidence.json', {'blocks': blocks, 'diagnostics': diagnostics})
    summary = {'created_at': datetime.now(timezone.utc).isoformat(), 'document_hashes': hashes,
               'requested_sections': sorted(selected), 'sections': [], 'diagnostics': diagnostics,
               'missing_sections': sorted(selected-sections.keys()), 'ocr_engine': 'rapidocr-onnxruntime==1.2.3',
               'edition_compatibility': 'Structural correspondence must be checked per section; no full-bank identity claim'}
    for number, section in sorted(sections.items()):
        folder = out/f'section-{number}'
        verify_section(section, folder)
        if review:
            for q in section['questions']:
                expected_images = review.get('expected_image_counts', {}).get(q['source_key'])
                if expected_images is not None and expected_images != len(q['images']):
                    q['review_reasons'].append('visual_image_count_mismatch')
        issues = match_answers(section['questions'], blocks.get(number, {}), review.get('sections', {}).get(str(number)))
        section['key_issues'] = issues
        section['source_hashes'] = hashes
        for q in section['questions']:
            if q['answer_evidence'].get('key_page_image'):
                q['answer_evidence']['key_page_image'] = '../' + q['answer_evidence']['key_page_image']
            q['needs_manual_review'] = bool(q['review_reasons']) or q['correct_ordinal'] is None
            if q['needs_manual_review']:
                q['correct_ordinal'] = None
                q['answer_status'] = 'needs_manual_review'
            q['correct_answer'] = next((o['body'] for o in q['options'] if o['ordinal'] == q['correct_ordinal']), None)
        questions = section['questions']
        result = {'section_number': number, 'question_count': len(questions),
                  'option_count': sum(len(q['options']) for q in questions),
                  'questions_with_images': sum(bool(q['images']) for q in questions),
                  'image_count': sum(len(q['images']) for q in questions),
                  'confirmed_answers': sum(q['correct_ordinal'] is not None for q in questions),
                  'confirmed_by_ocr_only': sum(q['answer_status'] == 'confirmed_ocr_consensus' for q in questions),
                  'visually_confirmed': sum(q['answer_status'] == 'confirmed_visual_scan' for q in questions),
                  'ocr_confirmed_before_visual_review': sum(q['ocr_confirmed_before_visual_review'] for q in questions),
                  'visual_review_resolved': sum(q['answer_status'] == 'confirmed_visual_scan' and not q['ocr_confirmed_before_visual_review'] for q in questions),
                  'manual_review_count': sum(q['needs_manual_review'] for q in questions),
                  'manual_review': [{'source_key': q['source_key'], 'reasons': q['review_reasons']} for q in questions if q['needs_manual_review']],
                  'structure_issues': section['issues'], 'key_issues': issues,
                  'numbering': {'missing': sorted(set(range(1, max([q['question_number'] for q in questions], default=0)+1))-{q['question_number'] for q in questions}),
                               'duplicates': [k for k,v in Counter(q['question_number'] for q in questions).items() if v>1]},
                  'start': section['start'], 'end_exclusive': section.get('end_exclusive')}
        write_json(folder/'questions.json', section)
        write_json(folder/'validation.json', result)
        preview = [f'# {number}. {section["title"]}', '']
        for q in questions:
            preview += [f'## {q["source_key"]}. {q["body"]}', '']
            for asset in q['images']:
                preview += [f'![Ілюстрація]({asset["path"]})', '']
            for option in q['options']:
                label = f'{option["ordinal"]}) {option["body"]}'
                preview += [('**'+label+' ✓**') if option['ordinal'] == q['correct_ordinal'] else label, '']
            preview += [f'Сторінки: {q["source_pages"]}. Статус: {q["answer_status"]}.', '']
        with (folder/'preview.md').open('x', encoding='utf-8') as stream:
            stream.write('\n'.join(preview))
        summary['sections'].append(result)
    if review:
        write_json(out/'visual-review.json', review)
    write_json(out/'report.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(bool(summary['missing_sections']))


if __name__ == '__main__':
    raise SystemExit(main())
