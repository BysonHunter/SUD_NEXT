"""Real indexed Native/contrast selection, preserving the original archive paths."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import numpy as np
import pydicom
from pydicom.dataset import FileDataset,FileMetaDataset
from pydicom.fileset import FileSet
from pydicom.uid import generate_uid,CTImageStorage,ExplicitVRLittleEndian
from sudnext.dicom_import import inventory_source,candidate_catalog,source_files,prepare_choice,SeriesSelectionRequired,ImportCancelled


def indexed_fixture(root,descriptions=None):
    files=FileSet();study_uid,frame_uid=generate_uid(),generate_uid()
    for number,description,contrast in [(1,'Native synthetic',''),(2,'Venous synthetic','Iodine'),(3,'Native conflict','Iodine')]:
        if descriptions:description=descriptions[number-1]
        series_uid=generate_uid()
        for i in range(6):
            uid=generate_uid();meta=FileMetaDataset()
            meta.TransferSyntaxUID=ExplicitVRLittleEndian
            meta.MediaStorageSOPClassUID=CTImageStorage;meta.MediaStorageSOPInstanceUID=uid
            ds=FileDataset(None,{},file_meta=meta,preamble=b'\0'*128)
            for key,value in dict(SOPClassUID=CTImageStorage,SOPInstanceUID=uid,
                StudyInstanceUID=study_uid,SeriesInstanceUID=series_uid,FrameOfReferenceUID=frame_uid,
                PatientID='SYNTHETIC',PatientName='SYNTHETIC^TEST',PatientBirthDate='20000101',PatientSex='O',
                StudyDate='20261129',StudyTime='120000',StudyID='TEST',AccessionNumber='TEST',Modality='CT',
                SeriesDescription=description,SeriesNumber=number,InstanceNumber=i+1,ContrastBolusAgent=contrast,
                ImageType=['ORIGINAL','PRIMARY','AXIAL'],ImageOrientationPatient=[1,0,0,0,1,0],
                ImagePositionPatient=[0,0,10-i*2],PixelSpacing=[1,1],SliceThickness=2,Rows=16,Columns=16,
                SamplesPerPixel=1,PhotometricInterpretation='MONOCHROME2',BitsAllocated=16,BitsStored=16,
                HighBit=15,PixelRepresentation=1,RescaleSlope=1,RescaleIntercept=0,RescaleType='HU',
                WindowCenter=40,WindowWidth=350).items():setattr(ds,key,value)
            ds.PixelData=np.full((16,16),i+number*100,dtype=np.int16).tobytes()
            path=root/f'{number}-{i}.dcm';ds.save_as(path,enforce_file_format=True);files.add(path)
    source=root/'source';files.write(source);return source


class NativeSelectionTests(unittest.TestCase):
    def test_index_first_native_only_and_unselected_files_not_packed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);source=indexed_fixture(root)
            original=pydicom.dcmread
            with patch('pydicom.dcmread',wraps=original) as read:
                stacks,report=inventory_source(source)
                self.assertEqual(len(stacks),3)
                self.assertEqual(report['image_headers_read'],0)
                self.assertEqual([Path(c.args[0]).name for c in read.call_args_list],['DICOMDIR'])
            eligible,catalog=candidate_catalog(stacks,report)
            self.assertEqual(len(eligible),1);self.assertEqual(catalog[0]['description'],'Native synthetic')
            self.assertLessEqual(report.get('metadata_header_probes',0),3)
            expected=set(next(iter(eligible.values())).references)
            base,paths,_=source_files(source)
            self.assertEqual(set(paths),expected|{source/'DICOMDIR'})
            try:
                from sudnext.desktop import pack_folder
            except ImportError:return  # selection still runs in the server-only installation
            output=root/'native.zip';pack_folder(base,output,selected_files=paths)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(set(archive.namelist()),{p.relative_to(source).as_posix() for p in paths})
                for p in paths:self.assertEqual(archive.read(p.relative_to(source).as_posix()),p.read_bytes())
            before=report['image_headers_read']
            selected,children=prepare_choice(eligible,report,{'code':next(iter(eligible))})
            self.assertIsNone(children);self.assertEqual(len(selected[1]),6)
            self.assertEqual(report['image_headers_read']-before,6)
            self.assertTrue(all(str(f.header.SeriesNumber)=='1' for f in selected[1]))

    def test_nested_dicomdir_and_explicit_index_give_same_native_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);source=indexed_fixture(root)
            base,paths,_=source_files(root)
            _,explicit,_=source_files(source/'DICOMDIR')
            self.assertEqual(paths,explicit);self.assertEqual(base,root)

    def test_no_native_does_not_silently_process_another_series(self):
        with tempfile.TemporaryDirectory() as temporary:
            source=indexed_fixture(Path(temporary));stacks,report=inventory_source(source)
            eligible,_=candidate_catalog(stacks,report,native_only=False)
            other={k:v for k,v in eligible.items() if str(v.header.SeriesNumber)!='1'}
            eligible,candidates=candidate_catalog(other,report)
            self.assertTrue(report['native_fallback'])
            self.assertEqual(len(candidates),2)
            self.assertEqual(set(eligible),set(other))

    def test_folder_without_native_requires_explicit_choice_and_copies_only_chosen(self):
        with tempfile.TemporaryDirectory() as temporary:
            source=indexed_fixture(Path(temporary),descriptions=['Plain abdomen','Venous abdomen','Arterial abdomen'])
            with self.assertRaises(SeriesSelectionRequired) as error:source_files(source)
            candidates=error.exception.candidates
            self.assertEqual(len(candidates),3)
            self.assertTrue(all(c['native_fallback'] for c in candidates))
            chosen=candidates[1]['code']
            base,paths,report=source_files(source,choose=lambda rows:chosen)
            self.assertTrue(report['native_fallback']);self.assertEqual(report['selected_series_code'],chosen)
            self.assertEqual(len(paths),7)
            with self.assertRaises(ImportCancelled):source_files(source,choose=lambda rows:None)
            with self.assertRaises(ValueError):source_files(source,choose=lambda rows:'unknown')

    def test_no_native_list_keeps_special_reconstructions_visible_but_disabled(self):
        with tempfile.TemporaryDirectory() as temporary:
            source=indexed_fixture(Path(temporary),descriptions=['Scout localizer','Venous abdomen','Arterial abdomen'])
            stacks,report=inventory_source(source);eligible,candidates=candidate_catalog(stacks,report)
            self.assertEqual(len(candidates),3)
            excluded=next(c for c in candidates if c['description']=='Scout localizer')
            self.assertFalse(excluded['eligible']);self.assertNotIn(excluded['code'],eligible)
