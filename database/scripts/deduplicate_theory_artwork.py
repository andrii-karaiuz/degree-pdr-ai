"""Reuse existing originals and pixel-identical display files in sections 12–33.

Existing sections 1–11 and their registry rows are never rewritten. Distinct
original encodings are retained even when their decoded pixels are identical.
"""
import hashlib
import argparse
import io
import json
from pathlib import Path

from PIL import Image
from manage_theory_artwork import BASE, DOC, ROOT, batch_run, finalize
from fetch_section1_artwork import write_json


def pixel_key(raw):
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        return hashlib.sha256(str(image.size).encode()+image.convert('RGBA').tobytes()).hexdigest()


def stage_section(section):
    """Deduplicate a not-yet-imported chapter without rewriting earlier reviews."""
    bytes_seen={};pixels_seen={};changed=[];candidates=set()
    for n in range(1,section):
        path=BASE/f'section-{n}/catalog.json'
        if not path.exists():continue
        for row in json.loads(path.read_text(encoding='utf8'))['items']:
            for key in ('local_path','original_path'):
                if not row.get(key):continue
                raw=(ROOT/row[key]).read_bytes()
                bytes_seen.setdefault(hashlib.sha256(raw).hexdigest(),row[key])
            if row.get('local_path') and not row['local_path'].endswith('.svg'):
                pixels_seen.setdefault(pixel_key((ROOT/row['local_path']).read_bytes()),row['local_path'])
    path=BASE/f'section-{section}/downloaded-artwork.json'
    data=json.loads(path.read_text(encoding='utf8'))
    for row in data['items']:
        if not row.get('decoded'):continue
        for entry in [row,*row.get('downloads',[])]:
            for key in ('original_path','local_path'):
                if not entry.get(key):continue
                old=entry[key];raw=(ROOT/old).read_bytes();sha=hashlib.sha256(raw).hexdigest()
                selected=bytes_seen.setdefault(sha,old)
                if key=='local_path' and not old.endswith('.svg'):
                    selected=pixels_seen.setdefault(pixel_key(raw),selected)
                if old!=selected:
                    entry[key]=selected;candidates.add(old)
                    changed.append({'code':row['code'],'field':key,'from':old,'to':selected})
                if key=='local_path':
                    raw=(ROOT/selected).read_bytes();entry.update(sha256=hashlib.sha256(raw).hexdigest(),served_bytes=len(raw))
    write_json(path,data)
    references=set()
    for path in BASE.glob('section-*/*.json'):
        payload=json.loads(path.read_text(encoding='utf8'))
        if not isinstance(payload,dict):continue
        for row in payload.get('items',[]):
            for entry in [row,*row.get('downloads',[])]:
                references.update(entry.get(k) for k in ('local_path','original_path'))
    removed=[]
    for old in sorted(candidates-references):
        target=(ROOT/old).resolve()
        if not target.is_relative_to((BASE/'assets').resolve()):raise ValueError('Cleanup outside shared artwork assets')
        if target.is_file():target.unlink();removed.append(old)
    write_json(batch_run(section)/'deduplication.json',{'changes':changed,'removed_exact_copies':removed,'original_encodings_retained':True})
    print(json.dumps({'section':section,'reused_references':len(changed),'removed_exact_copies':len(removed)}))


def normalize_download_evidence(changes=None):
    if changes is None:
        changes=json.loads((batch_run(12)/'deduplication.json').read_text(encoding='utf8'))['changes']
    maps={key:{entry['from']:entry['to'] for entry in changes if entry['field']==key} for key in ('original_path','local_path')}
    for section in range(12,34):
        for path in (BASE/f'section-{section}/downloaded-artwork.json',BASE/f'section-{section}/catalog.json',DOC/f'section-{section}/registry.json'):
            data=json.loads(path.read_text(encoding='utf8'))
            for row in data['items']:
                for entry in row.get('downloads',[]):
                    for key,mapping in maps.items():
                        if entry.get(key) in mapping:
                            entry[key]=mapping[entry[key]]
                            if key=='local_path':
                                raw=(ROOT/entry[key]).read_bytes()
                                entry.update(sha256=hashlib.sha256(raw).hexdigest(),served_bytes=len(raw))
            write_json(path,data)


def main():
    byte_files={};pixel_files={};changes=[];candidates=set()
    catalogs=[(n,json.loads((BASE/f'section-{n}/catalog.json').read_text(encoding='utf8'))) for n in range(1,34)]
    for _,catalog in catalogs:
        for row in catalog['items']:
            for key in ('local_path','original_path'):
                if not row.get(key):continue
                path=row[key];raw=(ROOT/path).read_bytes()
                byte_files.setdefault(hashlib.sha256(raw).hexdigest(),path)
            if row.get('local_path') and not row['local_path'].endswith('.svg'):
                raw=(ROOT/row['local_path']).read_bytes()
                pixel_files.setdefault(pixel_key(raw),byte_files[hashlib.sha256(raw).hexdigest()])
    for section in range(12,34):
        path=BASE/f'section-{section}/downloaded-artwork.json'
        data=json.loads(path.read_text(encoding='utf8'))
        for row in data['items']:
            if not row.get('decoded'):continue
            for key in ('original_path','local_path'):
                old=row[key];raw=(ROOT/old).read_bytes()
                selected=byte_files[hashlib.sha256(raw).hexdigest()]
                if key=='local_path' and not old.endswith('.svg'):
                    selected=pixel_files[pixel_key(raw)]
                if old!=selected:
                    candidates.add(old);row[key]=selected
                    changes.append({'section':section,'code':row['code'],'field':key,'from':old,'to':selected})
                if key=='local_path':
                    row.update(sha256=hashlib.sha256((ROOT/selected).read_bytes()).hexdigest(),served_bytes=(ROOT/selected).stat().st_size)
        write_json(path,data)
        finalize(section)
    referenced=set()
    for _,catalog in catalogs[:11]:
        for row in catalog['items']:
            referenced.update(row.get(key) for key in ('original_path','local_path'))
    for path in BASE.glob('section-*/downloaded-artwork.json'):
        for row in json.loads(path.read_text(encoding='utf8'))['items']:
            referenced.update(row.get(key) for key in ('original_path','local_path'))
    removed=[]
    for path in sorted(candidates-referenced):
        target=(ROOT/path).resolve()
        if not target.is_relative_to((BASE/'assets').resolve()):raise ValueError('Cleanup outside new artwork assets')
        if target.is_file():target.unlink();removed.append(path)
    write_json(batch_run(12)/'deduplication.json',{'changes':changes,'removed_unreferenced_exact_copies':removed,'original_encodings_retained':True})
    normalize_download_evidence(changes)
    print(json.dumps({'reused_references':len(changes),'removed_exact_copies':len(removed)}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--section',type=int,choices=range(2,35))
    args=parser.parse_args()
    if args.section:stage_section(args.section)
    else:main()
