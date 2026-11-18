"""Offline audit fingerprints and annotations. No public answer-key endpoint."""
import hashlib,json
from functools import lru_cache
from pathlib import Path


def content_fingerprint(body,options,images):
    value={'body':body,'options':[(o['ordinal'],o['body']) for o in options],
           'images':[(i['ordinal'],i['sha256']) for i in images]}
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


@lru_cache(maxsize=1)
def audit_catalog():
    return json.loads(Path(__file__).with_name('data').joinpath('answer-key-review.json').read_text(encoding='utf8'))['cases']
