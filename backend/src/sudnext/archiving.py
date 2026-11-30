"""Retain source separately before deleting derived data in the managed UUID root."""
import json
import shutil
import zipfile
import threading
from . import storage
from .pipeline import export_root

# Copying the retained source and purging its working tree must not overlap.
source_lock=threading.RLock()


def archive_path(identity):
    # study_dir validates the UUID; never construct filesystem paths from names.
    storage.study_dir(identity)
    return storage.DATA/'archive'/identity/'source.zip'


def source_path(identity):
    saved = archive_path(identity)
    if saved.is_file(): return saved
    original = storage.study_dir(identity)/'input.zip'
    if original.is_file(): return original
    if (storage.study_dir(identity)/'export.json').is_file():
        return retain_source(identity)
    return original


def retain_source(identity):
    root = storage.study_dir(identity).resolve()
    destination = archive_path(identity)
    if destination.is_file(): return destination
    destination.parent.mkdir(parents=True,exist_ok=True)
    temporary = destination.with_suffix('.partial')
    try:
        if (root/'input.zip').is_file():
            shutil.copyfile(root/'input.zip',temporary)
            kind = 'original_DICOM_ZIP'
        else:
            # Migrated HU studies have no original ZIP. Preserve the complete
            # managed export explicitly as a prepared study, not a DICOM archive.
            export = export_root(root)
            with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
                archive.writestr('sudnext-export.json',json.dumps({'format':'sudnext-prepared-v1','path':'prepared'}))
                for path in sorted(export.rglob('*')):
                    if path.is_file():
                        if path.is_symlink() or not path.resolve().is_relative_to(root):
                            raise ValueError('Export contains an external path')
                        archive.write(path,'prepared/'+path.relative_to(export).as_posix())
            kind = 'prepared_HU_export_no_original_DICOM'
        temporary.replace(destination)
        storage.write_json(destination.parent/'source.json',dict(
            study=storage.get_study(identity),kind=kind,sha256=storage.digest_file(destination),saved=storage.now()))
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def purge_derived(identity):
    root = storage.study_dir(identity).resolve()
    expected = (storage.DATA/'studies').resolve()
    if root.parent!=expected or root.name!=identity or root.is_symlink():
        raise ValueError('Unsafe study directory')
    if not archive_path(identity).is_file():
        raise ValueError('Archive must exist before removal')
    # Retain SQLite metadata and review history, remove the whole UUID directory,
    # including nonstandard imported export paths. Never ignore removal failures.
    if root.exists(): shutil.rmtree(root)
