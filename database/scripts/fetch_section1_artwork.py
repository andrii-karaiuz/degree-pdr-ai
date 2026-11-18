"""Download the authorized chapter-1 originals and audit their exact source bindings.

Uses the page's original data-src/srcset/link targets, never a thumbnail service.
Does not approve/import artwork; visual review is a separate, offline step.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import subprocess
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont
from prepare_theory_illustrations import ROOT, PAGE, inventory

OUT = ROOT / 'database/generated/theory-illustrations/section-1'


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def original_candidates(image):
    candidates = []
    for key in ('data-original', 'data-full', 'data-src', 'src'):
        value = image.get(key, '')
        if value and not value.startswith('data:'):
            candidates.append(urljoin(PAGE, value))
    for key in ('data-srcset', 'srcset'):
        candidates.extend(urljoin(PAGE, entry.strip().split()[0]) for entry in image.get(key, '').split(',') if entry.strip())
    link = image.find_parent('a', href=True)
    if link and Path(urlsplit(link['href']).path).suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp'):
        candidates.append(urljoin(PAGE, link['href']))
    return list(dict.fromkeys(url for url in candidates if urlsplit(url).hostname == 'green-way.com.ua'
                              and '/books/pdd-ukr/razdel1/' in url))


def download(row, images):
    result = {**row, 'downloads': []}
    best = None
    for url in original_candidates(images[row['source_url']]):
        filename = hashlib.sha256(url.encode()).hexdigest()[:16] + Path(urlsplit(url).path).suffix.lower()
        path = OUT / 'originals' / filename
        if not path.exists():
            process = subprocess.run(['curl.exe', '--fail', '--location', '--silent', '--show-error',
                                      '--retry', '2', '--retry-delay', '2', '--connect-timeout', '15',
                                      '--max-time', '60', url, '--output', str(path)], capture_output=True)
            if process.returncode:
                result['downloads'].append({'url': url, 'error': process.stderr.decode(errors='replace')[:400]})
                continue
        try:
            raw = path.read_bytes()
            with Image.open(io.BytesIO(raw)) as image:
                width, height = image.size
                kind = image.format
                image.verify()
            with Image.open(io.BytesIO(raw)) as image:
                image.load()  # verify compressed scan data, not just a valid header
            asset = {'url': url, 'original_path': path.relative_to(ROOT).as_posix(),
                     'original_sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw),
                     'width': width, 'height': height, 'format': kind}
            result['downloads'].append(asset)
            if best is None or width * height > best['width'] * best['height']:
                best = asset
        except (OSError, ValueError) as error:
            result['downloads'].append({'url': url, 'error': str(error)})
    if best:
        result.update(best)
        result['decoded'] = True
    else:
        result['decoded'] = False
    return result


def contact_sheets(rows):
    font = ImageFont.truetype('C:/Windows/Fonts/arial.ttf', 17)
    for page in range(0, len(rows), 12):
        sheet = Image.new('RGB', (1500, 1440), '#f5f5f5')
        draw = ImageDraw.Draw(sheet)
        for slot, row in enumerate(rows[page:page + 12]):
            x, y = slot % 3 * 500, slot // 3 * 360
            title = f"{page + slot + 1:03d} {row['point_code']} {row.get('term') or row['title']}"
            draw.text((x + 8, y + 5), title[:48], fill='black', font=font)
            draw.text((x + 8, y + 29), f"{row['locator']} / {row['width']}×{row['height']}", fill='black', font=font)
            with Image.open(ROOT / row['original_path']) as image:
                image.thumbnail((484, 298), Image.Resampling.LANCZOS)
                sheet.paste(image, (x + (500 - image.width) // 2, y + 57))
        sheet.save(OUT / 'evidence' / f'review-{page // 12 + 1:02d}.jpg', quality=93)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contact-sheets', action='store_true')
    args = parser.parse_args()
    if args.contact_sheets:
        rows = json.loads((OUT / 'downloaded-artwork.json').read_text(encoding='utf8'))['items']
        contact_sheets([row for row in rows if row['decoded']])
        return
    blocks = json.loads((OUT / 'source-blocks.json').read_text(encoding='utf8'))
    html = (OUT / 'greenway-current.html').read_text(encoding='utf8')
    rows = inventory(html, blocks)
    catalog = json.loads((OUT / 'catalog.json').read_text(encoding='utf8'))
    previous = {row['code']: row for row in catalog['items'] if row['code'].startswith('gw-')}
    if len(rows) != 168 or set(previous) != {row['code'] for row in rows}:
        raise ValueError('Chapter-1 inventory changed; inspect before downloading')
    for row in rows:
        old = previous[row['code']]
        if any(row[k] != old[k] for k in ('locator', 'body_sha256', 'source_url', 'point_code')):
            raise ValueError('Source binding changed: ' + row['code'])
    soup = BeautifulSoup(html, 'html.parser')
    images = {urljoin(PAGE, image.get('data-src') or image.get('src', '')): image for image in soup.select('img')}
    (OUT / 'originals').mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as executor:
        downloaded = []
        for row in executor.map(lambda r: download(r, images), rows):
            downloaded.append(row)
            print(json.dumps({'done': len(downloaded), 'code': row['code'], 'decoded': row['decoded'],
                              'size': [row.get('width'), row.get('height')] if row['decoded'] else row['downloads']}), flush=True)
    report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'source_page': PAGE,
              'page_sha256': hashlib.sha256(html.encode()).hexdigest(), 'items': downloaded,
              'complete': all(row['decoded'] for row in downloaded)}
    write_json(OUT / 'downloaded-artwork.json', report)
    if not report['complete']:
        raise SystemExit('Incomplete downloads: see downloaded-artwork.json')
    contact_sheets(downloaded)


if __name__ == '__main__':
    main()
