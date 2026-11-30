"""Validated, instance-owned settings; each analysis gets an immutable snapshot."""
import json
from pathlib import Path
from typing import Literal,Annotated
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
from . import storage
from .config import ROOT,MODEL,DEVICE


class Region(BaseModel):
    model_config=ConfigDict(extra='forbid')
    x_min: float=Field(ge=0,le=1)
    x_max: float=Field(ge=0,le=1)
    z_min: float=Field(ge=0,le=1)
    z_max: float=Field(ge=0,le=1)

    @model_validator(mode='after')
    def ordered(self):
        if self.x_min>=self.x_max or self.z_min>=self.z_max:
            raise ValueError('Минимальная координата должна быть меньше максимальной.')
        return self


class DetectionSettings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    confidence: dict[str,Annotated[float,Field(ge=0,le=1)]]=Field(default_factory=lambda:
        {'0':.3,'1':.3,'2':.3,'3':.3,'4':.3,'5':.6})
    right: Region=Region(x_min=.2109375,x_max=.44531255,z_min=.304348,z_max=.8105265)
    left: Region=Region(x_min=.5505955,x_max=.7738095,z_min=.3012425,z_max=.80817)

    @field_validator('confidence')
    @classmethod
    def six_classes(cls,value):
        if set(value)!=set('012345'):raise ValueError('Нужны уверенности для всех шести классов (0–5).')
        return value

    def regions(self):
        return {side:tuple(getattr(getattr(self,side),key) for key in ('x_min','x_max','z_min','z_max'))
                for side in ('right','left')}


class Preferences(BaseModel):
    model_config=ConfigDict(extra='forbid')
    language: Literal['ru','en']='ru'
    theme: Literal['dark','light']='dark'
    model_path: str=str(MODEL)
    dicom_input: str=''
    output_folder: str=str(ROOT/'output')
    image_count: int=Field(default=200,ge=1,le=100000)
    image_format: Literal['png','jpg']='png'
    native_only: bool=True
    device: str=DEVICE
    detection: DetectionSettings=Field(default_factory=DetectionSettings)

    @field_validator('device')
    @classmethod
    def valid_device(cls,value):
        import re
        if not re.fullmatch(r'cpu|mps|(?:cuda:)?[0-9]+',value):
            raise ValueError('Устройство: cpu, mps, 0 или cuda:0')
        return value


def read_preferences():
    path=storage.DATA/'settings.json'
    return Preferences.model_validate_json(path.read_text(encoding='utf-8')) if path.exists() else Preferences()


def save_preferences(value):
    model=Path(value.model_path).expanduser().resolve()
    if model.suffix.lower()!='.pt' or not model.is_file():
        raise ValueError('Укажите существующий файл весов YOLO26 (.pt).')
    if value.dicom_input and not Path(value.dicom_input).is_dir():
        raise ValueError('Входная папка DICOM не существует.')
    output=Path(value.output_folder).expanduser().resolve()
    if output.exists() and not output.is_dir():raise ValueError('Папка экспорта указывает на файл.')
    value=value.model_copy(update=dict(model_path=str(model),output_folder=str(output)))
    storage.write_json(storage.DATA/'settings.json',value.model_dump())
    return value


def job_preferences(root):
    path=root/'options.json'
    if not path.exists():storage.write_json(path,read_preferences().model_dump())
    return Preferences.model_validate_json(path.read_text(encoding='utf-8'))
