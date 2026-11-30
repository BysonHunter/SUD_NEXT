"""Index-first DICOM selection, independent of archive and UI transports."""
import os
import stat
from pathlib import Path
import pydicom
from .compat.imaging.dicom_source import discover,IndexedSeries,assess,load_indexed_series
from .compat.imaging.selection import prepare_stacks


class SeriesSelectionRequired(ValueError):
    def __init__(self,candidates):
        self.candidates=candidates
        super().__init__('Серия Native не найдена. Выберите серию КТ для обработки.')


class ImportCancelled(Exception):
    """The user cancelled before source files were copied or uploaded."""


def find_indexes(source):
    source=Path(source).resolve()
    if source.is_file():
        if source.name.upper()!='DICOMDIR':raise ValueError('Выберите папку DICOM или файл DICOMDIR.')
        return [source]
    if not source.is_dir():raise ValueError('Папка DICOM не найдена.')
    # Walk directory names, never open image files. Stop below an indexed root.
    indexes=[]
    for parent,dirs,files in os.walk(source,followlinks=False):
        dirs[:]=[d for d in dirs if not (Path(parent)/d).is_symlink()
                 and not bool(getattr((Path(parent)/d).lstat(),'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024))]
        found=[Path(parent)/f for f in files if f.upper()=='DICOMDIR']
        if any(p.is_symlink() or not p.resolve().is_relative_to(source) for p in found):
            raise ValueError('DICOMDIR находится за пределами выбранной папки.')
        if found:indexes.extend(found);dirs[:]=[]
    return sorted(indexes)


def inventory_source(source,progress=None):
    source=Path(source).resolve()
    indexes=find_indexes(source)
    if not indexes:return discover(source,progress)
    combined={};report=None
    for index in indexes:
        stacks,current=discover(index,progress)
        if report is None:report=current
        else:
            for key in ('missing_references','unsafe_references','index_conflicts','duplicate_copies','conflicts','skipped','rejected'):
                report[key].extend(current[key])
            report['stack_identity_sha256'].update(current['stack_identity_sha256'])
        for code,series in stacks.items():
            if code in combined:raise ValueError('Несколько DICOMDIR содержат одну серию. Выберите папку одного исследования.')
            combined[code]=series
    report.update(root=str(source.parent if source.is_file() else source),
                  indexes=[str(p) for p in indexes],stack_count=len(combined),image_headers_read=0)
    return combined,report


def candidate_catalog(stacks,report,native_only=True):
    eligible={};summaries=[]
    for code,series in stacks.items():
        status=assess(series)
        first=next(iter(series.references),None) if isinstance(series,IndexedSeries) else None
        available=bool(first and first.is_file()) if isinstance(series,IndexedSeries) else bool(series)
        if isinstance(series,IndexedSeries) and not str(getattr(series.header,'SeriesDescription','')).strip():
            # Some indexes omit the series description. One representative CT
            # header supplies it; do not scan/have pixels decoded for all series.
            if first and first.is_file():
                if first.is_symlink() or not first.resolve().is_relative_to(series.root.resolve()):
                    raise ValueError('Ссылка DICOMDIR выходит из выбранной папки.')
                ds=pydicom.dcmread(first,stop_before_pixels=True)
                report['metadata_header_probes']=report.get('metadata_header_probes',0)+1
                for key in ('SeriesDescription','ProtocolName','ContrastBolusAgent','ImageType'):
                    if hasattr(ds,key):setattr(series.header,key,getattr(ds,key))
                status=assess(series)
        native=available and status['native_name_hint'] and not status['bolus_tag_present'] and not status['excluded']
        allowed=available and not status['excluded'] and (native or not native_only)
        ds=series.header if isinstance(series,IndexedSeries) else series[0].header
        item=dict(code=code,status=status,slices=len(series),description=status['description'],
                  patient_id=str(getattr(ds,'PatientID','')),date=str(getattr(ds,'StudyDate','')),
                  source='DICOMDIR' if isinstance(series,IndexedSeries) else 'DICOM headers',
                  native=bool(native),eligible=allowed,available=available,
                  disabled_reason='Файлы серии отсутствуют' if not available else 'Специальная реконструкция / локализатор' if status['excluded'] else '')
        summaries.append(item)
        if allowed:eligible[code]=series
    fallback=not any(item['native'] for item in summaries)
    report['native_fallback']=fallback
    if fallback:
        # Include every CT series in the choice list. Special reconstructions
        # stay visible, with disabled processing instead of being hidden.
        for item in summaries:
            item['eligible']=item['available'] and not item['status']['excluded']
            item['native_fallback']=True
            if item['eligible']:eligible[item['code']]=stacks[item['code']]
    report['series_catalog']=summaries
    if not summaries or (not eligible and not fallback):raise ValueError('Не найдена пригодная CT-серия.')
    return eligible,summaries if fallback else [s for s in summaries if s['eligible']]


def source_files(source,native_only=True,progress=lambda _:None,choose=None):
    """Return only index + eligible series files, retaining original relative paths."""
    source=Path(source).resolve();base=source.parent if source.is_file() else source
    progress('Чтение DICOMDIR и выбор серий Native')
    stacks,report=inventory_source(source)
    if report['unsafe_references'] or report['index_conflicts'] or report['conflicts']:
        raise ValueError('DICOMDIR содержит небезопасные ссылки или конфликты идентификаторов.')
    eligible,catalog=candidate_catalog(stacks,report,native_only)
    if report['native_fallback']:
        if choose is None:raise SeriesSelectionRequired(catalog)
        code=choose(catalog)
        if not code:raise ImportCancelled()
        if code not in eligible:raise ValueError('Выбранная серия недоступна для обработки.')
        eligible={code:eligible[code]};report['selected_series_code']=code
    paths=set(Path(p) for p in report.get('indexes',[]))
    for series in eligible.values():
        paths.update(series.references if isinstance(series,IndexedSeries) else (f.path for f in series))
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(base):raise ValueError('Ссылка DICOMDIR выходит из выбранной папки.')
        if not path.is_file():raise ValueError('Не найден файл выбранной серии: '+path.name)
    selection='серия выбрана пользователем' if report['native_fallback'] else f'выбрано Native: {len(eligible)}'
    progress(f'DICOMDIR: {len(stacks)} серий; {selection}; файлов {len(paths)}'
             if report.get('has_dicomdir') else f'Выбрано CT-серий: {len(eligible)}')
    return base,sorted(paths),report


def prepare_choice(stacks,report,choice,progress=None,native_only=True):
    parent=choice.get('parent_code') or choice['code']
    series=stacks[parent]
    if isinstance(series,IndexedSeries):
        loaded=load_indexed_series(series,report,progress)
    else:loaded={parent:series}
    prepared=prepare_stacks(loaded,report,progress)
    if report['unsafe_references'] or report['index_conflicts'] or report['conflicts']:
        raise ValueError('Файлы выбранной серии не соответствуют DICOMDIR или содержат конфликт идентификаторов.')
    if native_only:
        prepared=[p for p in prepared if p[3]['native_name_hint'] and not p[3]['bolus_tag_present'] and not p[3]['excluded']]
    if len(prepared)==1:return prepared[0],None
    chosen=next((p for p in prepared if p[0]==choice['code']),None)
    if chosen:return chosen,None
    children=[dict(code=p[0],parent_code=parent,status=p[3],slices=len(p[1]),description=p[3]['description'],
                   patient_id=str(getattr(p[1][0].header,'PatientID','')),date=str(getattr(p[1][0].header,'StudyDate','')),
                   source='DICOM geometry',native=p[3]['native_name_hint']) for p in prepared]
    if not children:raise ValueError('Выбранная серия не содержит пригодных регулярных CT-слоёв.')
    return None,children
