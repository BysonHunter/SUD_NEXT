"""Local CLI adapters; imported data is copied and all output stays in SUD Next."""
import argparse
import json
import shutil
from pathlib import Path
from . import storage


def main():
    parser = argparse.ArgumentParser(prog='sudnext')
    sub = parser.add_subparsers(dest='command',required=True)
    prepared = sub.add_parser('import-export',help='Copy a prepared canonical export and run fresh analysis')
    prepared.add_argument('path',type=Path)
    prepared.add_argument('--queue',action='store_true',help='Queue for the running server instead of processing synchronously')
    run = sub.add_parser('run')
    run.add_argument('id')
    args = parser.parse_args()
    if args.command=='import-export':
        source = args.path.resolve()
        if not (source/'geometry/geometry.json').is_file() or not (source/'selection.json').is_file():
            parser.error('Expected a prepared canonical export root')
        identity,root = storage.create_study('Локальный импорт')
        target = root/'export'
        target.mkdir()
        storage.write_json(root/'progress.json',dict(percent=1,stage='Копирование канонического HU-объёма'))
        raw_geometry=json.loads((source/'geometry/geometry.json').read_text(encoding='utf-8'))
        canonical=raw_geometry['canonical_volume']
        (target/'geometry').mkdir()
        shutil.copy2(source/'geometry/geometry.json',target/'geometry/geometry.json')
        # The native volume and old PNGs of axial slices are not used by the new viewer.
        for key in ('path','valid_path'):
            if key not in canonical: continue
            relative=Path(canonical[key])
            original=(source/relative).resolve()
            if relative.is_absolute() or not original.is_relative_to(source):
                raise ValueError('Volume path outside source export')
            destination=target/relative
            destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(original,destination)
        shutil.copytree(source/'images/coronal',target/'images/coronal',
                        ignore=shutil.ignore_patterns('detect','detect.backup_*','stones','.detect-*'))
        for name in ('selection.json','window.json','checksums.sha256'):
            if (source/name).exists(): shutil.copy2(source/name,target/name)
        storage.write_json(root/'export.json',dict(path='export'))
        if args.queue:
            storage.state(identity,'queued')
            print(identity)
            return
    else: identity = args.id
    storage.state(identity,'running')
    try:
        from .pipeline import run
        result = run(identity)
        storage.state(identity,'complete')
        print(json.dumps(dict(id=identity,stones=len(result.stones),kidneys=len(result.kidneys))))
    except BaseException:
        storage.state(identity,'failed','CLI analysis failed')
        raise


if __name__=='__main__': main()
