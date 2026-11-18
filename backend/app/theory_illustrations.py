"""Serve permission-cleared, source-bound artwork; never proxy a remote URL."""
import hashlib,re,struct
from fractions import Fraction
from pathlib import Path,PureWindowsPath
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from .config import PROJECT_ROOT
from .media import ImageStore,ImageUnavailable

ASSET_ROOT=PROJECT_ROOT/'database/generated/theory-illustrations'

def safe_source(url):
    try:
        p=urlsplit(url)
        return p.scheme=='https' and bool(p.hostname) and not p.username and not p.password and p.port in (None,443)
    except (ValueError,TypeError):return False

def svg_dimensions(data):
    # SVG remains byte-identical. Reject active/external content rather than
    # "cleaning" an original or trusting its filename and content type.
    if re.search(br'<!\s*(DOCTYPE|ENTITY)',data,re.I):raise ImageUnavailable()
    try:root=ET.fromstring(data)
    except ET.ParseError as e:raise ImageUnavailable() from e
    ns='{http://www.w3.org/2000/svg}'
    allowed={'svg','g','path','rect','circle','ellipse','line','polyline','polygon','text','tspan','defs','clipPath','linearGradient','radialGradient','stop','title','desc','use','style'}
    if root.tag!=ns+'svg':raise ImageUnavailable()
    for el in root.iter():
        if el.tag not in {ns+t for t in allowed}:raise ImageUnavailable()
        if el.tag==ns+'style':
            css=el.text or ''
            # Publisher vectors use local class rules. Preserve original bytes,
            # but reject imports, escapes, external resources and active CSS.
            if re.search(r'[@\\<>]|https?:|data:|javascript:|expression\s*\(',css,re.I):raise ImageUnavailable()
            for ref in re.findall(r'url\((.*?)\)',css,re.I):
                if not ref.strip(' \t\'"').startswith('#'):raise ImageUnavailable()
        for key,value in el.attrib.items():
            name=key.split('}')[-1].casefold()
            if name.startswith('on') or (name=='href' and not value.startswith('#')):raise ImageUnavailable()
            if re.search(r'(?:https?:|data:|javascript:|@import|expression\s*\()',value,re.I):raise ImageUnavailable()
            for ref in re.findall(r'url\((.*?)\)',value,re.I):
                if not ref.strip(' \t\'"').startswith('#'):raise ImageUnavailable()
    try:
        w=float(re.fullmatch(r'([\d.]+)(?:px)?',root.attrib['width'])[1]);h=float(re.fullmatch(r'([\d.]+)(?:px)?',root.attrib['height'])[1])
    except (KeyError,TypeError,ValueError):
        try:_,_,w,h=map(float,root.attrib['viewBox'].split())
        except (KeyError,ValueError):raise ImageUnavailable()
    if not (0<w<=50000 and 0<h<=50000):raise ImageUnavailable()
    if w.is_integer() and h.is_integer():return round(w),round(h)
    # Fractional vector viewBoxes must retain their exact aspect ratio in
    # integer metadata; rounding each side independently would distort them.
    ratio=Fraction(str(w))/Fraction(str(h))
    if max(ratio.numerator,ratio.denominator)>50000:raise ImageUnavailable()
    scale=max(1,(128+max(ratio.numerator,ratio.denominator)-1)//max(ratio.numerator,ratio.denominator))
    return ratio.numerator*scale,ratio.denominator*scale

class TheoryImageStore(ImageStore):
    def __init__(self,root=ASSET_ROOT,project_root=PROJECT_ROOT):super().__init__(root,project_root)
    def read(self,asset):
        if asset.get('status')!='approved':raise ImageUnavailable()
        name=asset.get('local_path')
        if not isinstance(name,str) or not name or Path(name).is_absolute() or PureWindowsPath(name).drive:raise ImageUnavailable()
        if Path(name).suffix.lower()!='.svg':
            data,kind=super().read(asset)
            if kind=='image/png' and (len(data)<33 or data[12:16]!=b'IHDR' or struct.unpack('>II',data[16:24])!=(asset['width'],asset['height'])):raise ImageUnavailable()
            return data,kind
        try:
            path=(self.project/name).resolve(strict=True)
            if not path.is_relative_to(self.root) or not path.is_file() or path.stat().st_size>1024*1024:raise ImageUnavailable()
            data=path.read_bytes()
            if hashlib.sha256(data).hexdigest()!=asset['sha256']:raise ImageUnavailable()
            if svg_dimensions(data)!=(asset['width'],asset['height']):raise ImageUnavailable()
            return data,'image/svg+xml'
        except (OSError,ValueError,KeyError,TypeError) as e:raise ImageUnavailable() from e

def public_illustrations(rows,image_store=None):
    image_store=image_store or TheoryImageStore();result={}
    # These are source alternatives for the same five statutory signs, not
    # additional teaching illustrations. Keep all 178 records in the ledger.
    canonical={(row.get('code'),row['block_id']) for row in rows if row['status']=='approved'}
    for row in rows:
        if row['status']=='conflict':continue
        code=row.get('code','')
        if code.startswith('commons-ua-sign-') and ('statutory-sign-'+code.removeprefix('commons-ua-sign-'),row['block_id']) in canonical:continue
        if not safe_source(row['source_url']):continue
        item={k:row[k] for k in ('id','point_code','title','source_url','copyright_holder','usage_permission','status')}
        item['permission_url']=row['permission_url'] if safe_source(row['permission_url']) else None
        item['url']=None
        if row['status']=='approved':
            try:image_store.read(row)
            except ImageUnavailable:
                item['status']='unavailable'
            else:item.update(url=f'/api/theory/illustrations/{row["id"]}',width=row['width'],height=row['height'])
        result.setdefault(row['block_id'],[]).append(item)
    return result
