"""Check saved batch artifacts against PDFs, visual review and preservation snapshot."""
import argparse
from pathlib import Path
import json

from import_official import local_path, norm, sha, write_json


def main():
    import pdfplumber
    from PIL import Image
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch',required=True)
    parser.add_argument('--questions',type=Path,required=True)
    parser.add_argument('--answers',type=Path,required=True)
    parser.add_argument('--preserved-snapshot',required=True)
    parser.add_argument('--preserved-folder',required=True)
    parser.add_argument('--report',required=True)
    args=parser.parse_args()
    base=local_path(args.batch)
    summary=json.loads((base/'report.json').read_text(encoding='utf-8'))
    visual=json.loads((base/'visual-review.json').read_text(encoding='utf-8'))
    checks=[]
    def check(name,ok,section=None):
        checks.append({'name':name,'section':section,'passed':bool(ok)})
    hashes={'questions':sha(args.questions),'answers':sha(args.answers)}
    check('Source PDFs unchanged',hashes==summary['document_hashes']==visual['document_hashes'])
    check('All requested sections present',not summary['missing_sections'])
    with pdfplumber.open(args.questions) as pdf:
        for result in summary['sections']:
            number=result['section_number'];folder=base/f'section-{number}'
            data=json.loads((folder/'questions.json').read_text(encoding='utf-8'))
            questions=data['questions'];review=visual['sections'][str(number)]
            check('Numbers equal visually verified key numbers',[q['question_number'] for q in questions]==sorted(map(int,review)),number)
            check('Section start/end proven',bool(data.get('start')) and bool(data.get('end_exclusive')),number)
            check('No recorded structure problems',not data['issues'],number)
            check('Full records including images unique',len({json.dumps([q['body'],q['options'],[im['sha256'] for im in q['images']]],sort_keys=True,ensure_ascii=False) for q in questions})==len(questions),number)
            page_ids=sorted({p for q in questions for p in q['source_pages']})
            original_lines={p:pdf.pages[p-1].extract_text_lines() for p in page_ids}
            valid_blocks=True;valid_options=True;valid_answers=True;valid_media=True
            seen=[]
            for qi,q in enumerate(questions):
                start=q['start'];end=questions[qi+1]['start'] if qi+1<len(questions) else data['end_exclusive']
                source=' '.join(b['text'] for b in q['source_blocks'])
                valid_blocks &= all(norm(t) in norm(source) for t in [q['body']]+[o['body'] for o in q['options']])
                for block in q['source_blocks']:
                    bbox=block['bbox']
                    valid_blocks &= any(line['text']==block['text'] and all(abs(a-b)<.001 for a,b in zip(bbox,[line[k] for k in ('x0','top','x1','bottom')])) for line in original_lines[block['page']])
                    valid_blocks &= (start['page'],start['top']) <= (block['page'],bbox[1]) < (end['page'],end['top'])
                ordinals=[o['ordinal'] for o in q['options']]
                valid_options &= 2<=len(ordinals)<=5 and ordinals==list(range(1,len(ordinals)+1))
                valid_options &= len({norm(o['body']) for o in q['options']})==len(ordinals)
                cell=review[str(q['question_number'])]
                valid_answers &= q['correct_ordinal']==cell['correct_ordinal'] and cell['confirmed'] is True
                valid_answers &= q['correct_ordinal'] in ordinals
                valid_answers &= q['correct_answer']==q['options'][q['correct_ordinal']-1]['body']
                evidence=q['answer_evidence']
                image_path=(folder/evidence['key_page_image']).resolve()
                valid_answers &= image_path.is_file() and sha(image_path)==evidence['key_page_sha256']
                check(f'{q["source_key"]}: image count matches visual page review',len(q['images'])==visual['expected_image_counts'][q['source_key']],number)
                for asset in q['images']:
                    image=(folder/asset['path']).resolve();bbox=asset['source_bbox'];p=asset['source_page']
                    valid_media &= image.is_relative_to(folder.resolve()) and image.is_file() and sha(image)==asset['sha256']
                    valid_media &= p in q['source_pages']
                    matches=[i for i,im in enumerate(pdf.pages[p-1].images) if all(abs(a-b)<.001 for a,b in zip(bbox,[im[k] for k in ('x0','top','x1','bottom')]))]
                    valid_media &= len(matches)==1 and (start['page'],start['top']) <= (p,bbox[1]) and (p,bbox[3]) <= (end['page'],end['top'])
                    seen += [(p,i) for i in matches]
                    with Image.open(image) as png:
                        valid_media &= png.format=='PNG' and min(png.size)>0
                        png.verify()
            source_images=[]
            for p in range(data['start']['page'],data['end_exclusive']['page']+1):
                for i,im in enumerate(pdf.pages[p-1].images):
                    if (data['start']['page'],data['start']['top']) <= (p,im['top']) < (data['end_exclusive']['page'],data['end_exclusive']['top']):source_images.append((p,i))
            check('All text and coordinates match original PDF within question bounds',valid_blocks,number)
            check('Valid contiguous answer options',valid_options,number)
            check('All answers match scan review and evidence hashes',valid_answers,number)
            check('PNG files, hashes, source objects and associations valid',valid_media,number)
            check('All source images assigned exactly once',sorted(source_images)==sorted(seen) and len(seen)==len(set(seen)),number)
            check('No unresolved records',not any(q['needs_manual_review'] for q in questions),number)
    preserved=local_path(args.preserved_folder)
    before=json.loads(local_path(args.preserved_snapshot).read_text(encoding='utf-8'))
    after={str(p.relative_to(preserved)):sha(p) for p in preserved.rglob('*') if p.is_file()}
    check('Verified section 1 unchanged byte for byte',before==after)
    report={'passed':sum(c['passed'] for c in checks),'failed':sum(not c['passed'] for c in checks),'checks':checks}
    write_json(local_path(args.report),report)
    print(json.dumps({'passed':report['passed'],'failed':report['failed'],
                      'failures':[c for c in checks if not c['passed']]},ensure_ascii=False,indent=2))
    return int(report['failed']>0)


if __name__=='__main__':
    raise SystemExit(main())
