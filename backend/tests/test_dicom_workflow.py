"""Exercise real DICOMDIR import and explicit series choice, with inference mocked."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import numpy as np
from pydicom.dataset import FileDataset,FileMetaDataset
from pydicom.fileset import FileSet
from pydicom.uid import generate_uid,CTImageStorage,ExplicitVRLittleEndian
from sudnext import storage,accounts
from sudnext.pipeline import run,SeriesChoiceRequired,load_volume
from fastapi.testclient import TestClient
from sudnext.server import app
from test_dicom_selection import indexed_fixture


class DicomWorkflowTests(unittest.TestCase):
    def test_reanalysis_keeps_explicit_series_when_native_preference_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            with patch.object(storage,'DATA',root/'data'):
                storage.initialize();accounts.initialize()
                source=indexed_fixture(root)
                from sudnext.dicom_import import inventory_source,candidate_catalog
                stacks,inventory=inventory_source(source)
                _,catalog=candidate_catalog(stacks,inventory,native_only=False)
                chosen=next(s for s in catalog if s['description']=='Venous synthetic')
                identity,study=storage.create_study('Replay selected Venous')
                with zipfile.ZipFile(study/'input.zip','w') as archive:
                    for path in source.rglob('*'):
                        if path.is_file():archive.write(path,path.relative_to(source).as_posix())
                storage.write_json(study/'selected_series.json',dict(code=chosen['code'],source='reanalysis'))
                with patch('sudnext.inference.detect',return_value=()):result=run(identity)
                self.assertEqual(result.series,'Venous synthetic')

    def test_no_native_waits_for_user_then_processes_only_selected_series(self):
        for kind in ('indexed','raw','single'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary)
                with patch.object(storage,'DATA',root/'data'):
                    storage.initialize();accounts.initialize()
                    accounts.add_account('admin',None,'synthetic-test-password',admin=True)
                    identity,study=storage.create_study('No Native '+kind)
                    source=indexed_fixture(root,descriptions=['Plain abdomen','Venous abdomen','Arterial abdomen'])
                    with zipfile.ZipFile(study/'input.zip','w') as archive:
                        paths=source.rglob('*') if kind=='indexed' else root.glob('2-*.dcm' if kind=='single' else '*.dcm')
                        for path in paths:
                            if path.is_file():archive.write(path,path.relative_to(source if kind=='indexed' else root).as_posix())
                    with patch('sudnext.inference.detect') as detect:
                        with self.assertRaises(SeriesChoiceRequired):run(identity)
                        detect.assert_not_called()
                    self.assertFalse((study/'export.json').exists())
                    storage.state(identity,'awaiting_series')
                    client=TestClient(app)
                    try:
                        client.post('/api/login',json={'username':'admin','password':'synthetic-test-password'})
                        candidates=client.get(f'/api/studies/{identity}/series').json()
                        self.assertEqual(len(candidates),1 if kind=='single' else 3)
                        self.assertTrue(all(c['native_fallback'] for c in candidates))
                        chosen=next(c for c in candidates if c['description']=='Venous abdomen')
                        # The regular series endpoint checks the list and records
                        # the explicit choice, even when only one CT series exists.
                        self.assertEqual(client.post(f'/api/studies/{identity}/series',json={'code':chosen['code']}).status_code,202)
                    finally:client.close()
                    with patch('sudnext.inference.detect',return_value=()):result=run(identity)
                    self.assertEqual(result.series,'Venous abdomen')
                    import json
                    selection=json.loads((study/'run/provenance.json').read_text())['dicom_selection']
                    self.assertEqual(selection['code'],chosen['code']);self.assertEqual(selection['source'],'series_dialog')
                    inventory=json.loads((study/'dicom_inventory.json').read_text())
                    if kind=='indexed':self.assertEqual(inventory['image_headers_read'],6)

    def test_multiple_series_pause_then_import_selected_and_reprocess_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            with patch.object(storage,'DATA',root/'data'):
                storage.initialize();accounts.initialize()
                identity,study=storage.create_study('Synthetic two-series DICOMDIR')
                files=FileSet();study_uid,frame_uid=generate_uid(),generate_uid()
                for series_number in (1,2):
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
                            SeriesDescription='Native synthetic',SeriesNumber=series_number,InstanceNumber=i+1,
                            ImageType=['ORIGINAL','PRIMARY','AXIAL'],ImageOrientationPatient=[1,0,0,0,1,0],
                            ImagePositionPatient=[0,0,10-i*2],PixelSpacing=[1,1],SliceThickness=2,Rows=16,Columns=16,
                            SamplesPerPixel=1,PhotometricInterpretation='MONOCHROME2',BitsAllocated=16,BitsStored=16,
                            HighBit=15,PixelRepresentation=1,RescaleSlope=1,RescaleIntercept=0,RescaleType='HU',
                            WindowCenter=40,WindowWidth=350).items():setattr(ds,key,value)
                        ds.PixelData=np.full((16,16),i+series_number*100,dtype=np.int16).tobytes()
                        path=root/f'{series_number}-{i}.dcm';ds.save_as(path,enforce_file_format=True);files.add(path)
                source=root/'source';files.write(source)
                with zipfile.ZipFile(study/'input.zip','w') as archive:
                    for path in source.rglob('*'):
                        if path.is_file():archive.write(path,path.relative_to(source).as_posix())
                with self.assertRaises(SeriesChoiceRequired):run(identity)
                import json
                candidates=json.loads((study/'series_candidates.json').read_text())
                self.assertEqual(len(candidates),2)
                self.assertFalse((study/'export.json').exists())
                storage.write_json(study/'selected_series.json',dict(code=candidates[0]['code']))
                with patch('sudnext.inference.detect',return_value=()):result=run(identity)
                self.assertEqual(result.patient_id,'SYNTHETIC')
                _,volume,geometry=load_volume(study)
                self.assertEqual(volume.shape,(6,16,16))
                # Positions descend while InstanceNumber runs in the opposite
                # direction to array indexing. Sorting must follow geometry.
                self.assertEqual(float(volume[0,0,0])-float(volume[-1,0,0]),5)
                self.assertEqual(geometry.spacing_xyz[2],2)
                self.assertFalse(result.stones)
                volume._mmap.close()
                # Imported HU studies also remain repeatable after archiving,
                # even when the original DICOM ZIP was not part of the import.
                (study/'input.zip').unlink()
                from sudnext.archiving import retain_source
                saved=retain_source(identity)
                again,other=storage.create_study('Prepared archive replay')
                import shutil
                shutil.copyfile(saved,other/'input.zip')
                with patch('sudnext.inference.detect',return_value=()):replayed=run(again)
                self.assertEqual(replayed.patient_id,result.patient_id)
                self.assertEqual(replayed.index_xyz_to_lps,result.index_xyz_to_lps)
