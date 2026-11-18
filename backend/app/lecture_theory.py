"""Select existing normative blocks using explicit lecture maps and verified references.

No source text, editorial approval or timestamp is created here. Chapter numbers
only identify an already-declared section/group; free-text similarity is unused.
"""
import re


def lecture_topics(video, sections, groups):
    topics = []
    covered = set()
    segments = video.get('segments', [])
    chapters = video.get('chapters', [])

    def watches(ids):
        return [s for s in segments if any(r['block_id'] in ids for r in s['references'])]

    for index, mapping in enumerate(video['mappings']):
        number = mapping['section_number']
        blocks = sections.get(number, [])
        group = mapping.get('group_code') or None
        selected = [b for b in blocks if not group or b['group_code'] == group]
        if not selected:
            continue
        ids = [b['id'] for b in selected]
        covered.update(ids)
        # A verified chapter explicitly naming this numbered normative unit
        # may provide its start. Similar words alone never provide a timestamp.
        chapter = next((c for c in chapters if (
            re.match(r'^Розділ\s+' + str(number) + r'(?!\d|\.\d)', c['title'], re.I)
            if not group else re.match(r'^Група\s+' + re.escape(group.split('.')[-1]) + r'(?!\d)', c['title'], re.I)
        )), None)
        linked = watches(ids)
        title = f'{group or number}. ' + (groups.get(group, mapping['section_title']) if group else mapping['section_title'])
        topics.append({'id': f'group-{group}' if group else f'section-{number}',
                       'section_number': number, 'title': title, 'block_ids': ids,
                       'group_code': group, 'start_seconds': chapter['start_seconds'] if chapter else None,
                       'basis': 'declared_unit_and_verified_chapter' if chapter else 'declared_unit_and_verified_references' if linked else 'declared_unit',
                       '_order': chapter['start_seconds'] if chapter else min((s['start_seconds'] for s in linked), default=100000 + index)})

    # Supplementary references (including mechanics and first aid) expose only
    # the complete referenced clause, never an unrelated whole PDR section.
    for segment in segments:
        for ref in segment['references']:
            if ref['block_id'] in covered:
                continue
            blocks = sections.get(ref['section_number'], [])
            at = next((i for i, b in enumerate(blocks) if b['id'] == ref['block_id']), None)
            if at is None:
                continue
            first = at
            while first > 0 and blocks[first]['kind'] not in ('clause', 'group'):
                first -= 1
            last = first + 1
            while last < len(blocks) and blocks[last]['kind'] not in ('clause', 'group'):
                last += 1
            selected = blocks[first:last]
            ids = [b['id'] for b in selected]
            covered.update(ids)
            number = blocks[first]['number'] or ref['locator']
            topics.append({'id': f'clause-{blocks[first]["id"]}', 'section_number': ref['section_number'],
                           'title': f'{number}. {segment["title"]}', 'block_ids': ids,
                           'group_code': None, 'start_seconds': segment['start_seconds'],
                           'basis': 'verified_exact_block_reference', '_order': segment['start_seconds']})
    topics.sort(key=lambda t: t['_order'])
    for topic in topics:
        topic.pop('_order')
    return topics
