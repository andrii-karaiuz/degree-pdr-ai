import hashlib
from pathlib import Path,PureWindowsPath
from .config import PROJECT_ROOT


class ImageUnavailable(Exception):pass


class ImageStore:
    def __init__(self,root:Path,project_root:Path=PROJECT_ROOT):
        self.root=root.resolve();self.project=project_root.resolve()

    def read(self,asset):
        try:
            name=asset['local_path']
            # Database paths are project-relative. Refuse absolute/drive/UNC paths
            # on every OS, then resolve junctions/symlinks before bounding access.
            if not isinstance(name,str) or not name or Path(name).is_absolute() or PureWindowsPath(name).drive:
                raise ImageUnavailable()
            path=(self.project/name).resolve(strict=True)
            if not path.is_relative_to(self.root) or not path.is_file():raise ImageUnavailable()
            if path.stat().st_size>20*1024*1024:raise ImageUnavailable()
            data=path.read_bytes()
            if hashlib.sha256(data).hexdigest()!=asset['sha256']:raise ImageUnavailable()
            if path.suffix.lower()=='.png' and data.startswith(b'\x89PNG\r\n\x1a\n'):kind='image/png'
            elif path.suffix.lower() in {'.jpg','.jpeg'} and data.startswith(b'\xff\xd8\xff'):kind='image/jpeg'
            elif path.suffix.lower()=='.webp' and data[:4]==b'RIFF' and data[8:12]==b'WEBP':kind='image/webp'
            else:raise ImageUnavailable()
            return data,kind
        except (OSError,ValueError,KeyError,TypeError) as exc:raise ImageUnavailable() from exc
