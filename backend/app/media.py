import hashlib
from pathlib import Path,PureWindowsPath
from fastapi import HTTPException
from .config import PROJECT_ROOT


class ImageUnavailable(Exception):pass


def public_images(request,items):
    for question in items:
        links=[]
        for asset in question['images']:
            try:
                request.app.state.images.read(asset)
            except ImageUnavailable:
                raise HTTPException(503,'Ілюстрація запитання тимчасово недоступна') from None
            links.append({'id':asset['id'],'ordinal':asset['ordinal'],'url':f'/api/images/{asset["id"]}'})
        question['images']=links
    return items


class ImageStore:
    def __init__(self,root:Path,project_root:Path=PROJECT_ROOT):
        self.root=root.resolve();self.project=project_root.resolve()

    def asset_path(self,asset):
        name=asset['local_path']
        if not isinstance(name,str) or not name or Path(name).is_absolute() or PureWindowsPath(name).drive:
            raise ImageUnavailable()
        path=(self.project/name).resolve(strict=True)
        if not path.is_relative_to(self.root) or not path.is_file():raise ImageUnavailable()
        if path.stat().st_size>20*1024*1024:raise ImageUnavailable()
        return path

    def size(self,asset):
        try:
            return self.asset_path(asset).stat().st_size
        except (OSError,ValueError,KeyError,TypeError) as exc:raise ImageUnavailable() from exc

    def read(self,asset):
        try:
            path=self.asset_path(asset)
            data=path.read_bytes()
            if hashlib.sha256(data).hexdigest()!=asset['sha256']:raise ImageUnavailable()
            if path.suffix.lower()=='.png' and data.startswith(b'\x89PNG\r\n\x1a\n'):kind='image/png'
            elif path.suffix.lower() in {'.jpg','.jpeg'} and data.startswith(b'\xff\xd8\xff'):kind='image/jpeg'
            elif path.suffix.lower()=='.webp' and data[:4]==b'RIFF' and data[8:12]==b'WEBP':kind='image/webp'
            else:raise ImageUnavailable()
            return data,kind
        except (OSError,ValueError,KeyError,TypeError) as exc:raise ImageUnavailable() from exc
