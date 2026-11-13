"""Conservative layout cleanup: prove page-counter glyphs before excluding them."""
import re


def page_counter_chars(page):
    chars=[c for c in page.chars if c.get('text','').isdigit() and 'Calibri' in c.get('fontname','')
           and c.get('size',100)<=12 and c['top']<70 and page.width*.45<c['x0']<page.width*.65]
    chars.sort(key=lambda c:(round(c['top'],1),c['x0']))
    return chars if ''.join(c['text'] for c in chars)==str(page.page_number) else []


def without_page_counter(page):
    chars=page_counter_chars(page)
    signatures={(c['text'],c['x0'],c['top'],c['fontname']) for c in chars}
    return page.filter(lambda c:c.get('object_type')!='char' or
                      (c.get('text'),c.get('x0'),c.get('top'),c.get('fontname')) not in signatures)


def join_pdf_lines(previous,following):
    """Retain a visible compound-word hyphen, avoid adding a layout-only space.

    No removal of hyphens and no dictionary-based guessing. Enumerations such
    as 'quad- and ...' and numeric ranges retain their original whitespace.
    """
    tail=re.search(r'([а-яіїєґa-z]+)-\s*$',previous,re.I)
    head=re.match(r'^\s*([а-яіїєґa-z]+)',following,re.I)
    conjunctions={'і','й','та','або','чи','and','or'}
    if tail and head and head[1].casefold() not in conjunctions:
        return previous.rstrip()+following.lstrip()
    return previous+' '+following
