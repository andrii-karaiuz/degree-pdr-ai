"""The same record-number grammar for inventory filtering and bulk previews."""
import re
from fastapi import HTTPException


def number_filter(value, column='number'):
    value=value.strip()
    if not value:
        return 'true',()
    if re.fullmatch(r'[0-9]{1,3}',value):
        return f"position(%s in lpad({column}::text,greatest(4,length({column}::text)),'0'))>0",(value,)
    numbers,starts,ends=[],[],[]
    for part in value.split(','):
        match=re.fullmatch(r'\s*([0-9]{1,19})(?:\s*[-–]\s*([0-9]{1,19}))?\s*',part)
        if not match:
            raise HTTPException(422,'Введіть номери записів і завершені діапазони, наприклад 0002, 0005-0010. Це поле номерів записів, а не кодів активації')
        start,end=int(match[1]),int(match[2] or match[1])
        if end<start or end>9223372036854775807:
            raise HTTPException(422,'Діапазон має йти від меншого номера до більшого')
        if match[2]:starts.append(start);ends.append(end)
        else:numbers.append(start)
    return f'''({column}=ANY(%s::bigint[]) OR EXISTS(
        SELECT 1 FROM unnest(%s::bigint[],%s::bigint[]) bounds(lo,hi) WHERE {column} BETWEEN lo AND hi))''',(numbers,starts,ends)


def inventory_filter(query):
    if query.strip() and re.fullmatch(r'[0-9\s,–-]+',query):
        return number_filter(query)
    from .account_admin import school_search
    return school_search(query.strip().lower())
