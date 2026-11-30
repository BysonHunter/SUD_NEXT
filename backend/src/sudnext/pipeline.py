"""Use cases: indexed DICOM -> canonical volume -> inference -> pure analysis."""
import json
from pathlib import Path
import time
import numpy as np
from .config import VERSION
from .storage import study_dir,write_json,digest_file,now
from .core.geometry import Geometry
from .core.models import AnalysisResult
from .core.analysis import analyze


class SeriesChoiceRequired(Exception):
    """Pause the job without turning an ambiguous study into a failed import."""


def safe_child(root,relative):
    path = (root/relative).resolve()
    if not path.is_relative_to(root.resolve()): raise ValueError('Artifact outside study')
    return path


def export_root(root):
    return safe_child(root,json.loads((root/'export.json').read_text(encoding='utf-8'))['path'])


def load_volume(root):
    export = export_root(root)
    raw = json.loads((export/'geometry/geometry.json').read_text(encoding='utf-8'))['canonical_volume']
    volume = np.load(safe_child(export,raw['path']),mmap_mode='r',allow_pickle=False)
    geometry = Geometry(tuple(raw['shape_zyx']),tuple(tuple(r) for r in raw['index_xyz_to_lps']))
    if tuple(volume.shape)!=geometry.shape_zyx: raise ValueError('HU volume shape mismatch')
    return export,volume,geometry


def run(identity):
    root = study_dir(identity)
    from .preferences import job_preferences
    options=job_preferences(root)
    started = time.monotonic()
    def progress(percent,stage): write_json(root/'progress.json',dict(percent=percent,stage=stage))
    progress(1,'Подготовка исследования')
    if not (root/'export.json').exists():
        from .compat.archive import unpack_zip
        from .dicom_import import inventory_source,candidate_catalog,prepare_choice
        from .compat.imaging.pipeline import export_stack, ExportConfig
        progress(3,'Распаковка DICOM-архива')
        if not (root/'input').exists():
            unpack_zip(root/'input.zip',root/'input',8*1024**3,100000)
        manifest = root/'input/sudnext-export.json'
        if manifest.exists():
            saved = json.loads(manifest.read_text(encoding='utf-8'))
            if saved.get('format')!='sudnext-prepared-v1': raise ValueError('Unknown prepared archive format')
            prepared_export = safe_child(root/'input',saved['path'])
            write_json(root/'export.json',dict(path=prepared_export.relative_to(root).as_posix()))
    if not (root/'export.json').exists():
        progress(7,'DICOMDIR и геометрическая сортировка')
        stacks,inventory = inventory_source(root/'input')
        chosen=json.loads((root/'selected_series.json').read_text()) if (root/'selected_series.json').exists() else None
        prefer_native=options.native_only and not (chosen and chosen.get('source')=='reanalysis')
        try:eligible,candidates=candidate_catalog(stacks,inventory,prefer_native)
        finally:write_json(root/'dicom_inventory.json',inventory)
        if (inventory['native_fallback'] or len(eligible)!=1) and chosen is None:
            write_json(root/'series_candidates.json',candidates)
            progress(8,'Серия Native не найдена. Выберите серию КТ.' if inventory['native_fallback'] else 'Выберите серию DICOM для анализа')
            raise SeriesChoiceRequired()
        chosen=chosen or dict(code=next(iter(eligible)))
        if (chosen.get('parent_code') or chosen['code']) not in eligible:
            raise ValueError('Выбранная серия недоступна для обработки.')
        selected,children=prepare_choice(eligible,inventory,chosen,
            lambda i,n,*_:progress(9,'Чтение слоёв выбранной серии'),
            native_only=prefer_native and not inventory['native_fallback'])
        write_json(root/'dicom_inventory.json',inventory)
        if children:
            write_json(root/'series_candidates.json',children)
            progress(8,'Выберите реконструкцию КТ')
            raise SeriesChoiceRequired()
        code,frames,_,_ = selected
        # Preserve automatic as well as manual series choices for future replay.
        if not (root/'selected_series.json').exists():
            write_json(root/'selected_series.json',dict(chosen,source='automatic',selected_at=now()))
        output = export_stack(frames,root/'export',code,ExportConfig(max_voxels=300_000_000,coronal_image_count=options.image_count),inventory,
                              progress=lambda i,n,*_:progress(10+int(20*i/max(n,1)),'Построение HU-объёма'))
        write_json(root/'export.json',dict(path=output.relative_to(root).as_posix()))
    export,volume,geometry = load_volume(root)
    selection = json.loads((export/'selection.json').read_text(encoding='utf-8'))['identity']
    images = sorted((export/'images/coronal').glob('*.png'),key=lambda p:int(p.stem.rsplit('_',1)[1]))
    if not images: raise ValueError('Нет корональных изображений для модели')
    progress(34,'Загрузка обученной модели')
    from .inference import detect
    inference_start = time.monotonic()
    findings = detect(images,Path(options.model_path),options.device,progress,config=options.detection)
    inference_seconds = time.monotonic()-inference_start
    progress(78,'Сборка масок и физические измерения')
    analysis_start = time.monotonic()
    kidneys,stones,masks,warnings = analyze(volume,geometry,findings)
    run_dir = root/'run'
    (run_dir/'masks').mkdir(parents=True,exist_ok=False)
    for name,values in masks.items(): np.save(run_dir/'masks'/f'{name}.npy',values,allow_pickle=False)
    result = AnalysisResult(study_id=identity,patient_id=selection['patient_id'],
        study_date=selection['study_code'],series=selection.get('series_description',''),
        shape_zyx=geometry.shape_zyx,spacing_xyz_mm=tuple(geometry.spacing_xyz),
        index_xyz_to_lps=geometry.affine,source_digest=digest_file(export/'geometry/geometry.json'),
        model_sha256=digest_file(options.model_path),findings=findings,kidneys=kidneys,stones=stones,
        warnings=warnings+('Почки представлены ROI детектора, а не анатомической сегментацией.',
                           'Масса рассчитана по эмпирической HU-модели.',),
        timings_seconds=dict(inference=inference_seconds,analysis=time.monotonic()-analysis_start,
                             total=time.monotonic()-started))
    write_json(run_dir/'result.json',result.model_dump(mode='json'))
    from .storage import get_study
    study=get_study(identity)
    write_json(run_dir/'provenance.json',dict(application=VERSION,regions_xz=options.detection.regions(),settings=options.model_dump(),
        analysis=dict(root_id=study['analysis_root'] or identity,parent_id=study['parent_id'],
                      version=study['analysis_version'],requested_by=study['requested_by']),
        reanalysis=json.loads((root/'reanalysis.json').read_text(encoding='utf-8')) if (root/'reanalysis.json').exists() else None,
        hu_sha256=digest_file(safe_child(export,json.loads((export/'geometry/geometry.json').read_text(encoding='utf-8'))['canonical_volume']['path'])),
        geometry_sha256=result.source_digest,model_sha256=result.model_sha256,
        algorithm=result.algorithm_version,coordinate_frame='LPS mm, voxel centers; array ZYX',
        input_archive_sha256=digest_file(root/'input.zip') if (root/'input.zip').exists() else None,
        dicom_selection=json.loads((root/'selected_series.json').read_text(encoding='utf-8')) if (root/'selected_series.json').exists() else None))
    progress(100,'Анализ завершён')
    return result
