"""Immutable contracts shared by CLI, API and reports. No UI or process state."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

Side = Literal['right', 'left']


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')


class Finding(Contract):
    layer: int = Field(ge=0)
    class_id: int = Field(ge=0, le=5)
    x: FiniteFloat = Field(ge=0, le=1)
    y: FiniteFloat = Field(ge=0, le=1)
    width: FiniteFloat = Field(gt=0, le=1)
    height: FiniteFloat = Field(gt=0, le=1)
    confidence: FiniteFloat = Field(ge=0, le=1)


class Metrics(Contract):
    dimensions_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    voxel_count: int = Field(gt=0)
    volume_mm3: FiniteFloat = Field(gt=0)
    mass_g: FiniteFloat = Field(gt=0)
    density_g_cm3: FiniteFloat = Field(gt=0)
    hu_min: FiniteFloat
    hu_max: FiniteFloat
    hu_mean: FiniteFloat


class Stone(Contract):
    id: str
    side: Side
    layer: int
    center_xyz: tuple[int, int, int]
    center_lps_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    lower_xyz: tuple[int, int, int]
    upper_xyz: tuple[int, int, int]
    confidence: FiniteFloat
    metrics: Metrics
    mask_file: str
    warnings: tuple[str, ...] = ()


class KidneyROI(Contract):
    side: Side
    lower_xyz: tuple[int, int, int]
    upper_xyz: tuple[int, int, int]
    detected_layers: int
    representation: Literal['detection_roi_not_segmentation'] = 'detection_roi_not_segmentation'


class AnalysisResult(Contract):
    schema_version: Literal['1.0'] = '1.0'
    algorithm_version: str = 'sudnext-seeded-components-1'
    study_id: str
    patient_id: str
    study_date: str
    series: str
    shape_zyx: tuple[int, int, int]
    spacing_xyz_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    index_xyz_to_lps: tuple[tuple[FiniteFloat, ...], ...]
    source_digest: str
    model_sha256: str
    findings: tuple[Finding, ...]
    kidneys: tuple[KidneyROI, ...]
    stones: tuple[Stone, ...]
    warnings: tuple[str, ...]
    timings_seconds: dict[str, FiniteFloat]
