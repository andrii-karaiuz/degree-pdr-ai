"""Local PDF staging and reviewed import. Never infers correct answers or downloads data."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / 'database' / 'generated'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def norm(value: str) -> str:
    return ' '.join(value.split()).casefold()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation protects reviewed work from accidental overwrites.
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def local_path(value: str) -> Path:
    path = (LOCAL / value).resolve()
    if not path.is_relative_to(LOCAL.resolve()):
        raise ValueError('Data paths must stay inside database/generated')
    return path


def extract(args: argparse.Namespace) -> None:
    import pdfplumber
    out = local_path(args.out)
    out.mkdir(parents=True, exist_ok=False)
    sources = json.loads((ROOT / 'database/sources.json').read_text(encoding='utf-8'))
    inventory = {'edition': sources['edition'], 'documents': {}}
    for kind in ('questions', 'answers'):
        path = Path(getattr(args, kind)).resolve()
        pages = []
        with pdfplumber.open(path) as pdf:
            for number, page in enumerate(pdf.pages, 1):
                # Coordinates retain the layout for a human-reviewed transcription.
                text = page.extract_text(layout=True) or ''
                pages.append({'page': number, 'text': text,
                              'width': page.width, 'height': page.height,
                              'raster_image_count': len(page.images),
                              'vector_count': len(page.curves) + len(page.rects),
                              'words': page.extract_words()})
            inventory['documents'][kind] = {
                'url': sources[f'{kind}_url'], 'sha256': sha(path),
                'path': str(path), 'page_count': len(pages), 'pages': pages,
            }
    write_json(out / 'inventory.json', inventory)
    print(f'Staged {out / "inventory.json"}; scanned PDFs require verified OCR.')


def crop(args: argparse.Namespace) -> None:
    import pdfplumber
    out = local_path(args.out)
    if out.exists():
        raise ValueError('Crop output already exists')
    with pdfplumber.open(args.pdf) as pdf:
        if not 1 <= args.page <= len(pdf.pages):
            raise ValueError('Invalid page number')
        page = pdf.pages[args.page-1]
        # Rasterize the reviewed rectangle, preserving vector drawings too.
        rendered = page.crop(tuple(args.bbox)).to_image(resolution=150)
        out.parent.mkdir(parents=True, exist_ok=True)
        rendered.save(out, format='PNG')
    print(json.dumps({'path': args.out, 'sha256': sha(out), 'source_page': args.page}))


def validate(bundle: dict, inventory: dict, base: Path) -> dict:
    errors, warnings = [], []
    def fail(code: str, key: str) -> None:
        errors.append({'code': code, 'key': key})
    if bundle.get('edition') != inventory.get('edition'):
        fail('edition_mismatch', 'release')
    for kind in ('questions', 'answers'):
        doc = inventory.get('documents', {}).get(kind, {})
        if bundle.get('document_hashes', {}).get(kind) != doc.get('sha256') or not doc.get('sha256'):
            fail('document_hash_mismatch', kind)
        path = Path(doc.get('path', ''))
        if not path.is_file() or sha(path) != doc.get('sha256'):
            fail('source_file_missing_or_changed', kind)
    questions = bundle.get('questions', [])
    answers = bundle.get('answer_key', [])
    if not questions:
        fail('empty_bank', 'release')
    if not bundle.get('reviewer') or not bundle.get('reviewed_at'):
        fail('review_required', 'release')
    else:
        from datetime import datetime
        try:
            if datetime.fromisoformat(bundle['reviewed_at']).tzinfo is None:
                fail('review_timestamp_requires_timezone', 'release')
        except (ValueError, TypeError):
            fail('invalid_review_timestamp', 'release')
    # Key can be composite (topic + local number); no assumption of global numbering.
    keys, signatures, key_map = set(), {}, {}
    for answer in answers:
        key = answer['source_key']
        if key in key_map:
            fail('duplicate_answer_key', key)
        key_map[key] = answer
    topic_codes = [t['code'] for t in bundle.get('topics', [])]
    if len(set(topic_codes)) != len(topic_codes):
        fail('duplicate_topic', 'release')
    for topic in bundle.get('topics', []):
        if not topic.get('code') or not topic.get('title', '').strip():
            fail('empty_topic', 'release')
    def evidence(item: dict, kind: str, key: str) -> str:
        pages = inventory.get('documents', {}).get(kind, {}).get('pages', [])
        refs = item.get('source_pages', [])
        if not refs or len(refs) != len(set(refs)) or any(type(p) is not int or p < 1 or p > len(pages) for p in refs):
            fail('invalid_source_pages', key)
            return ''
        text = norm(' '.join(pages[p-1]['text'] for p in refs))
        if kind == 'answers' and item.get('source_method') == 'visual_table_cell':
            visual = item.get('visual_evidence', {})
            cells = [cell for p in refs for cell in pages[p-1].get('visual_cells', [])]
            if visual not in cells or visual.get('source_key') != key or visual.get('correct_ordinal') != item.get('correct_ordinal'):
                fail('visual_key_mismatch', key)
            if key != f'{visual.get("topic_code")}:{visual.get("question_number")}':
                fail('visual_question_number_mismatch', key)
            image_path = (base / visual.get('page_image_path', '')).resolve()
            if not image_path.is_relative_to(base.resolve()) or not image_path.is_file():
                fail('visual_evidence_missing', key)
            elif sha(image_path) != visual.get('page_image_sha256'):
                fail('visual_evidence_hash_mismatch', key)
            bbox = visual.get('source_bbox', [])
            page = pages[refs[0]-1]
            if len(bbox) != 4 or not (0 <= bbox[0] < bbox[2] <= page.get('width', 0) and 0 <= bbox[1] < bbox[3] <= page.get('height', 0)):
                fail('invalid_visual_bbox', key)
            if item.get('reviewed') is not True:
                fail('record_not_reviewed', key)
            return text
        quote = norm(item.get('source_quote', ''))
        if not quote or quote not in text:
            fail('source_quote_not_found', key)
        if item.get('reviewed') is not True:
            fail('record_not_reviewed', key)
        return text
    image_count = 0
    for q in questions:
        key = q['source_key']
        if not key or key in keys:
            fail('duplicate_or_empty_question_key', key)
        keys.add(key)
        if q.get('topic_code') not in topic_codes:
            fail('unknown_topic', key)
        if not q.get('body', '').strip():
            fail('empty_question', key)
        source = evidence(q, 'questions', key)
        if norm(q.get('body', '')) not in source:
            fail('question_text_not_in_pdf', key)
        options = q.get('options', [])
        if not 2 <= len(options) <= 5:
            fail('option_count_out_of_range', key)
        if any(type(o.get('ordinal')) is not int for o in options) or [o.get('ordinal') for o in options] != list(range(1, len(options)+1)):
            fail('non_contiguous_options', key)
        option_texts = [norm(o.get('body', '')) for o in options]
        if len(set(option_texts)) != len(option_texts):
            fail('duplicate_options', key)
        for body in option_texts:
            if not body or body not in source:
                fail('option_text_not_in_pdf', key)
        signature = hashlib.sha256(json.dumps([norm(q.get('body', '')), option_texts], ensure_ascii=False).encode()).hexdigest()
        if signature in signatures:
            warnings.append({'code': 'duplicate_content', 'keys': [signatures[signature], key]})
        signatures[signature] = key
        answer = key_map.get(key)
        if answer is None:
            fail('missing_answer', key)
        else:
            evidence(answer, 'answers', key)
            correct = answer.get('correct_ordinal')
            if type(correct) is not int or correct not in [o.get('ordinal') for o in options]:
                fail('invalid_correct_option', key)
            # Full semantic association is signed off by the reviewer, never guessed.
            if answer.get('source_method') != 'visual_table_cell' and str(correct) not in re.findall(r'\d+', answer.get('source_quote', '')):
                fail('answer_number_not_in_quote', key)
        if q.get('categories_status') != 'reviewed' or not isinstance(q.get('categories'), list):
            fail('category_review_required', key)
        if len(q.get('categories', [])) != len(set(q.get('categories', []))):
            fail('duplicate_category', key)
        if any(not re.fullmatch(r'(A1?|B1?|C1?E?|D1?E?|BE|T)', c) for c in q.get('categories', [])):
            fail('invalid_category', key)
        if q.get('images_status') != 'reviewed':
            fail('image_review_required', key)
        images = q.get('images', [])
        if type(q.get('expected_image_count')) is not int or q['expected_image_count'] != len(images):
            fail('missing_image_mapping', key)
        for asset in images:
            image_count += 1
            path = (base / asset['path']).resolve()
            if not path.is_relative_to(base.resolve()) or not path.is_file():
                fail('missing_or_unsafe_image', key)
            elif sha(path) != asset.get('sha256'):
                fail('image_hash_mismatch', key)
            if asset.get('source_page') not in q.get('source_pages', []):
                fail('image_page_mismatch', key)
    for key in key_map.keys() - keys:
        fail('answer_without_question', key)
    expected = bundle.get('expected_question_count')
    if type(expected) is not int or expected != len(questions):
        fail('question_count_mismatch', 'release')
    if bundle.get('scope') not in ('sample', 'full'):
        fail('scope_required', 'release')
    if bundle.get('scope') == 'full' and not bundle.get('full_coverage_reviewed'):
        fail('full_coverage_review_required', 'release')
    return {'valid': not errors, 'question_count': len(questions), 'answer_count': len(answers),
            'image_count': image_count, 'errors': errors, 'warnings': warnings}


def load(bundle: dict, inventory: dict, base: Path) -> None:
    import psycopg
    sources = json.loads((ROOT / 'database/sources.json').read_text(encoding='utf-8'))
    if bundle['edition'] != sources['edition']:
        raise ValueError('Load only supports the researched edition in sources.json')
    for kind in ('questions', 'answers'):
        if inventory['documents'][kind]['url'] != sources[f'{kind}_url']:
            raise ValueError('Document provenance does not match sources.json')
    # PG* environment variables or a local .pgpass; no credential arguments/logging.
    with psycopg.connect('') as conn:
        with conn.cursor() as cur:
            cur.execute('INSERT INTO bank_release(edition,source_url,order_date,order_number,rights_status,scope,reviewer,reviewed_at) '
                        'VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id',
                        (bundle['edition'], sources['landing_url'], sources['order_date'],
                         sources['order_number'], sources['rights_status'], bundle['scope'],
                         bundle['reviewer'], bundle['reviewed_at']))
            release_id = cur.fetchone()[0]
            for kind, doc in inventory['documents'].items():
                cur.execute('INSERT INTO source_document(release_id,kind,url,sha256,page_count) VALUES (%s,%s,%s,%s,%s)',
                            (release_id, kind, doc['url'], doc['sha256'], doc['page_count']))
            topics = {}
            for topic in bundle['topics']:
                cur.execute('INSERT INTO topic(release_id,code,title) VALUES (%s,%s,%s) RETURNING id',
                            (release_id, topic['code'], topic['title']))
                topics[topic['code']] = cur.fetchone()[0]
            answers = {a['source_key']: a for a in bundle['answer_key']}
            for q in bundle['questions']:
                content_hash = hashlib.sha256(json.dumps([q['body'], q['options']], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
                cur.execute('INSERT INTO question(release_id,topic_id,source_key,body,source_pages,content_sha256,reviewed_at) '
                            'VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id',
                            (release_id, topics[q['topic_code']], q['source_key'], q['body'], q['source_pages'],
                             content_hash, bundle['reviewed_at']))
                qid = cur.fetchone()[0]
                answer = answers[q['source_key']]
                for option in q['options']:
                    correct = option['ordinal'] == answer['correct_ordinal']
                    cur.execute('INSERT INTO answer_option VALUES (%s,%s,%s,%s,%s)',
                                (qid, option['ordinal'], option['body'], correct,
                                 answer['source_pages'][0] if correct else None))
                for category in q['categories']:
                    cur.execute('INSERT INTO vehicle_category VALUES (%s) ON CONFLICT DO NOTHING', (category,))
                    cur.execute('INSERT INTO question_category VALUES (%s,%s)', (qid, category))
                for ordinal, asset in enumerate(q['images'], 1):
                    cur.execute('INSERT INTO media_asset(release_id,local_path,sha256,source_page,rights_status) '
                                'VALUES (%s,%s,%s,%s,%s) ON CONFLICT(release_id,sha256,source_page) '
                                'DO UPDATE SET sha256=EXCLUDED.sha256 RETURNING id',
                                (release_id, str((base/asset['path']).resolve().relative_to(ROOT)),
                                 asset['sha256'], asset['source_page'], sources['rights_status']))
                    cur.execute('INSERT INTO question_media VALUES (%s,%s,%s,%s)',
                                (qid, release_id, cur.fetchone()[0], ordinal))
    print('Transaction committed. Existing releases are never overwritten.')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    stage = commands.add_parser('extract')
    stage.add_argument('--questions', required=True, type=Path)
    stage.add_argument('--answers', required=True, type=Path)
    stage.add_argument('--out', required=True, help='New subdirectory inside database/generated')
    image = commands.add_parser('crop')
    image.add_argument('--pdf', type=Path, required=True)
    image.add_argument('--page', type=int, required=True)
    image.add_argument('--bbox', nargs=4, type=float, required=True,
                       metavar=('X0', 'TOP', 'X1', 'BOTTOM'))
    image.add_argument('--out', required=True)
    sample = commands.add_parser('sample', help='Parse a bounded sample using a visually reviewed scanned key')
    sample.add_argument('--questions', type=Path, required=True)
    sample.add_argument('--answers', type=Path, required=True)
    sample.add_argument('--review', required=True, help='Review JSON inside database/generated')
    sample.add_argument('--out', required=True)
    sample.add_argument('--count', type=int, default=10)
    for name in ('validate', 'load'):
        cmd = commands.add_parser(name)
        cmd.add_argument('--inventory', required=True)
        cmd.add_argument('--bundle', required=True)
        cmd.add_argument('--report', required=True)
    args = parser.parse_args()
    try:
        if args.command == 'extract':
            extract(args)
            return 0
        if args.command == 'crop':
            crop(args)
            return 0
        if args.command == 'sample':
            if args.count < 1:
                raise ValueError('Count must be positive')
            from official_sample import make_sample
            return make_sample(args, sys.modules[__name__])
        inventory = json.loads(local_path(args.inventory).read_text(encoding='utf-8'))
        bundle_path = local_path(args.bundle)
        bundle = json.loads(bundle_path.read_text(encoding='utf-8'))
        report = validate(bundle, inventory, bundle_path.parent)
        write_json(local_path(args.report), report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not report['valid']:
            return 1
        if args.command == 'load':
            if report['warnings']:
                raise ValueError('Resolve duplicate content before database import')
            load(bundle, inventory, bundle_path.parent)
        return 0
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(f'Import stopped: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
