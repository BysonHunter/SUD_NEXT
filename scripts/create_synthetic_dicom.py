"""Generate a labelled synthetic DICOMDIR fixture, never a patient example."""
from pathlib import Path
from tempfile import TemporaryDirectory
import zipfile
import numpy as np
from pydicom.dataset import Dataset,FileDataset,FileMetaDataset
from pydicom.uid import generate_uid,CTImageStorage,ExplicitVRLittleEndian
from pydicom.fileset import FileSet

target=Path(__file__).resolve().parents[1]/'data/verification/synthetic_dicom.zip'
target.parent.mkdir(parents=True,exist_ok=True)
study,series,frame=[generate_uid() for _ in range(3)]
files=FileSet()
with TemporaryDirectory() as temporary:
    root=Path(temporary)
    for i in range(32):
        uid=generate_uid()
        meta=FileMetaDataset();meta.TransferSyntaxUID=ExplicitVRLittleEndian
        meta.MediaStorageSOPClassUID=CTImageStorage;meta.MediaStorageSOPInstanceUID=uid
        ds=FileDataset(None,{},file_meta=meta,preamble=b'\0'*128)
        ds.SOPClassUID=CTImageStorage;ds.SOPInstanceUID=uid;ds.StudyInstanceUID=study;ds.SeriesInstanceUID=series;ds.FrameOfReferenceUID=frame
        ds.PatientID='SYNTHETIC';ds.PatientName='SYNTHETIC^PHANTOM';ds.PatientBirthDate='20000101';ds.PatientSex='O'
        ds.StudyDate='20261128';ds.StudyTime='120000';ds.StudyID='PHANTOM';ds.AccessionNumber='TEST'
        ds.Modality='CT';ds.SeriesDescription='Native synthetic phantom';ds.SeriesNumber=1;ds.InstanceNumber=i+1
        ds.ImageType=['ORIGINAL','PRIMARY','AXIAL'];ds.ImageOrientationPatient=[1,0,0,0,1,0]
        ds.ImagePositionPatient=[-52.8,-52.8,48-i*1.5];ds.PixelSpacing=[1.1,1.1];ds.SliceThickness=1.5
        ds.Rows=96;ds.Columns=96;ds.SamplesPerPixel=1;ds.PhotometricInterpretation='MONOCHROME2'
        ds.BitsAllocated=16;ds.BitsStored=16;ds.HighBit=15;ds.PixelRepresentation=1
        ds.RescaleSlope=1;ds.RescaleIntercept=0;ds.RescaleType='HU';ds.WindowCenter=40;ds.WindowWidth=350
        image=np.full((96,96),-1000,dtype=np.int16)
        yy,xx=np.ogrid[:96,:96];body=(xx-48)**2/35**2+(yy-48)**2/30**2<1
        image[body]=30
        ds.PixelData=image.tobytes()
        path=root/f'{i}.dcm';ds.save_as(path,enforce_file_format=True);files.add(path)
    dicom=root/'indexed';files.write(dicom)
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as archive:
        for path in dicom.rglob('*'):
            if path.is_file():archive.write(path,path.relative_to(dicom).as_posix())
print(target)
