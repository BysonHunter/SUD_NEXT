"""Reviewed analysis plans and independent, reproducible result versions."""
import hashlib
import json
from pathlib import Path
import shutil

from . import storage
from .archiving import archive_path,source_path,source_lock
from .pipeline import export_root
from .preferences import read_preferences


class PlanChanged(RuntimeError):pass


def saved_selection(identity):
    path=storage.study_dir(identity)/'selected_series.json'
    if path.is_file():return json.loads(path.read_text(encoding='utf-8'))
    return None


def source_kind(identity):
    if archive_path(identity).is_file():
        metadata=archive_path(identity).parent/'source.json'
        kind=json.loads(metadata.read_text(encoding='utf-8')).get('kind','') if metadata.is_file() else ''
        return 'prepared_HU' if kind=='prepared_HU_export_no_original_DICOM' else 'DICOM'
    root=storage.study_dir(identity)
    if (root/'input.zip').is_file():
        metadata=root/'reanalysis.json'
        return json.loads(metadata.read_text(encoding='utf-8'))['source_kind'] if metadata.is_file() else 'DICOM'
    if (root/'export.json').is_file() and export_root(root).is_dir():return 'prepared_HU'
    raise FileNotFoundError('Исходные данные исследования отсутствуют.')


def analysis_plan(identity):
    study=storage.get_study(identity)
    if study['state'] not in ('complete','failed','cancelled','archived'):
        raise RuntimeError('Дождитесь завершения текущего анализа.')
    options=read_preferences()
    model=Path(options.model_path).expanduser().resolve()
    if not model.is_file() or model.suffix.lower()!='.pt':
        raise ValueError('Файл модели недоступен. Администратору необходимо проверить настройки детекции.')
    settings={name:getattr(options,name) for name in ('device','image_count','native_only')}
    settings['detection']=options.detection.model_dump()
    plan=dict(study_id=identity,name=study['name'],parent_version=study['analysis_version'],
              next_version=storage.next_analysis_version(study),model_name=model.name,
              model_sha256=storage.digest_file(model),settings=settings,source_kind=source_kind(identity),
              selected_series=saved_selection(identity))
    token_data=dict(plan,model_path=str(model))
    plan['plan_token']=hashlib.sha256(json.dumps(token_data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return plan,options


def start_analysis(identity,actor,token):
    with source_lock:
        plan,options=analysis_plan(identity)
        if token!=plan['plan_token']:
            raise PlanChanged('Модель, параметры или список версий изменились. Обновите параметры перед запуском.')
        archive=source_path(identity)
        if not archive.is_file():raise FileNotFoundError('Исходные данные исследования отсутствуют.')
        created,root=storage.reserve_analysis_version(identity,actor,plan['next_version'])
        try:
            shutil.copyfile(archive,root/'input.zip')
            # A queued run uses the reviewed checkpoint even if global weights
            # or settings are replaced before its worker starts.
            pinned=root/'model.pt';shutil.copyfile(options.model_path,pinned)
            if storage.digest_file(pinned)!=plan['model_sha256']:
                raise PlanChanged('Файл модели изменился при подготовке. Обновите параметры и повторите запуск.')
            storage.write_json(root/'options.json',options.model_copy(update={'model_path':str(pinned)}).model_dump())
            if plan['selected_series']:
                storage.write_json(root/'selected_series.json',dict(plan['selected_series'],source='reanalysis'))
            storage.write_json(root/'reanalysis.json',dict(plan,requested_by=actor['username'],
                created=storage.now(),parent_id=identity,input_archive_sha256=storage.digest_file(root/'input.zip')))
            storage.state(created,'queued')
        except BaseException:
            storage.state(created,'failed','Не удалось подготовить новую версию анализа. Предыдущая версия сохранена.')
            raise
        return dict(id=created,analysis_version=plan['next_version'],parent_id=identity)
