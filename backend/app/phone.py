"""UA mobile structure from the national numbering plan; ownership still requires SMS.

The same rules are consumed by the frontend. Prefixes do not identify the current
operator because subscribers can port their numbers.
"""
import json
import re
from pathlib import Path

RULES = json.loads((Path(__file__).resolve().parents[2] / 'shared/ukrainian-phone.json').read_text(encoding='utf-8'))


def normalize_phone(value: str, *, optional=False):
    value = value.strip()
    if not value:
        if optional:
            return ''
        raise ValueError(RULES['errors']['required'])
    if len(value)>64 or not re.fullmatch(RULES['allowedCharacters'],value):
        raise ValueError(RULES['errors']['characters'])
    compact = re.sub(RULES['separators'],'',value)
    if compact.startswith('+380'):
        digits=compact[1:]
    elif compact.startswith('380'):
        digits=compact
    elif compact.startswith('0'):
        digits='38'+compact
    else:
        raise ValueError(RULES['errors']['format'])
    if not re.fullmatch(r'[0-9]+',digits):
        raise ValueError(RULES['errors']['format'])
    if len(digits)!=12:
        raise ValueError(RULES['errors']['length'])
    if not re.fullmatch(RULES['mobilePattern'],digits[3:]):
        raise ValueError(RULES['errors']['mobile'])
    return '+'+digits
