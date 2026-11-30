"""Lossless internal images; PNG/JPEG is an explicit user export preference."""
from io import BytesIO
from pathlib import Path
import tempfile
import threading
import zipfile
from PIL import Image
from . import storage
from .pipeline import export_root
from .viewer import result_for

lock=threading.Lock()


def images_archive(identity,format):
    if format not in ('png','jpg'):raise ValueError('Формат: png или jpg')
    root=storage.study_dir(identity)
    target=root/'run'/f'images-{format}.zip'
    with lock:
        if target.exists():return target
        export=export_root(root);result=result_for(identity)
        with tempfile.NamedTemporaryFile(dir=root/'run',prefix='images-',suffix='.tmp',delete=False) as file:
            temporary=Path(file.name)
        try:
            with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_STORED) as archive:
                prefix=f'{identity}/'
                archive.writestr(prefix+'result.json',result.model_dump_json(indent=2))
                for plane in ('axial','coronal'):
                    for path in sorted((export/'images'/plane).glob('*.png')):
                        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                            raise ValueError('Image outside managed study')
                        name=prefix+'images/'+plane+'/'+path.stem+'.'+format
                        if format=='png':archive.write(path,name)
                        else:
                            buffer=BytesIO()
                            with Image.open(path) as image:image.convert('RGB').save(buffer,'JPEG',quality=95)
                            archive.writestr(name,buffer.getvalue())
            temporary.replace(target)
        finally:temporary.unlink(missing_ok=True)
    return target
