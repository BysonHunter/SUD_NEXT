import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
import numpy as np
from sudnext.core.geometry import Geometry,plane_array
from sudnext.core.measure import measure
from sudnext.core.models import Finding
from sudnext.core.analysis import analyze
from sudnext.inference import accepted
from sudnext.compat.archive import unpack_zip
from sudnext import storage
from sudnext.core.lithotripsy import laser_table


def geometry():
    return Geometry((72,32,64),((1.,0.,0.,100.),(0.,2.,0.,-200.),(0.,0.,3.,-300.),(0.,0.,0.,1.)))


def fixture():
    volume = np.zeros((72,32,64),dtype=np.int16)
    volume[25:28,14:18,18:22]=1000
    findings=[]
    for layer in range(12,20):
        findings.append(Finding(layer=layer,class_id=2,x=.32,y=.6,width=.4,height=.5,confidence=.9))
    for layer in range(14,18):
        findings.append(Finding(layer=layer,class_id=1,x=20/64,y=1-26.5/72,
                                width=4/64,height=3/72,confidence=.8))
    return volume,tuple(findings)


class CoreTests(unittest.TestCase):
    def test_affine_round_trip_and_voxel_volume(self):
        g=geometry()
        point=np.array([17.25,5.5,61.125])
        np.testing.assert_allclose(g.to_xyz(g.to_lps(point)),point,atol=1e-12)
        self.assertEqual(g.voxel_mm3,6)

    def test_anisotropic_dimensions_and_mass(self):
        values=np.full((3,4,4),1000)
        m=measure(values,geometry())
        np.testing.assert_allclose(m.dimensions_mm,[4,8,9])
        self.assertEqual(m.voxel_count,48)
        self.assertEqual(m.volume_mm3,288)
        self.assertAlmostEqual(m.mass_g,2.024*.288)

    def test_three_plane_correspondence_and_pixel_centers(self):
        volume=np.arange(3*4*5).reshape(3,4,5)
        x,y,z=2,1,2
        self.assertEqual(plane_array(volume,'coronal',y)[0,x],volume[z,y,x])
        self.assertEqual(plane_array(volume,'sagittal',x)[0,y],volume[z,y,x])
        self.assertEqual(plane_array(volume,'axial',z)[y,x],volume[z,y,x])
        g=Geometry(volume.shape,tuple(map(tuple,np.eye(4))))
        np.testing.assert_allclose(g.plane_to_xyz('coronal',y,(x+.5)/5,(3-z-.5)/3),[x,y,z])

    def test_invalid_geometry_and_outside_layer(self):
        with self.assertRaises(ValueError): Geometry((1,2,3),tuple(map(tuple,np.zeros((4,4)))))
        with self.assertRaises(ValueError): plane_array(np.zeros((3,4,5)),'axial',3)

    def test_bridge_restores_canonical_z_and_preserves_source(self):
        volume,findings=fixture()
        before=volume.copy()
        kidneys,stones,masks,warnings=analyze(volume,geometry(),findings)
        self.assertEqual(len(stones),1)
        self.assertEqual(stones[0].lower_xyz,(18,14,25))
        self.assertEqual(stones[0].upper_xyz,(22,18,28))
        self.assertEqual(stones[0].metrics.volume_mm3,288)
        np.testing.assert_array_equal(volume,before)
        np.testing.assert_array_equal(masks[stones[0].id],volume[25:28,14:18,18:22])
        np.testing.assert_allclose(stones[0].center_lps_mm,geometry().to_lps(stones[0].center_xyz))

    def test_missing_kidney_does_not_invent_a_negative_result(self):
        volume,findings=fixture()
        kidneys,stones,_,warnings=analyze(volume,geometry(),tuple(f for f in findings if f.class_id==1))
        self.assertFalse(stones)
        self.assertTrue(warnings)

    def test_center_gate_keeps_wide_box_but_rejects_wrong_center(self):
        d=Finding(layer=1,class_id=2,x=.3,y=.4,width=.6,height=.8,confidence=.9)
        self.assertTrue(accepted(d))
        self.assertFalse(accepted(d.model_copy(update={'x':.48})))

    def test_both_stone_thresholds_are_explicit(self):
        d=Finding(layer=1,class_id=1,x=.3,y=.4,width=.02,height=.02,confidence=.3)
        self.assertTrue(accepted(d))
        self.assertFalse(accepted(d.model_copy(update={'class_id':5})))

    def test_laser_model_and_zero_range_color_bands(self):
        table=laser_table(1.)
        self.assertEqual(table['cells'][0][0]['value'],round(1/(.4*.6*8),2))
        self.assertEqual(len(table['energies']),19)
        self.assertEqual(len(table['frequencies']),8)
        self.assertEqual(laser_table(.000001)['cells'][0][0]['value'],0.)
        with self.assertRaises(ValueError): laser_table(0.)

    def test_separate_stones_are_not_merged_by_only_kidney_roi(self):
        volume,findings=fixture()
        volume[25:28,14:18,29:33]=1000
        extra=tuple(f.model_copy(update={'x':31/64}) for f in findings if f.class_id==1)
        _,stones,_,_=analyze(volume,geometry(),findings+extra)
        self.assertEqual(len(stones),2)
        self.assertEqual(sum(s.metrics.voxel_count for s in stones),96)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.original=storage.DATA
        storage.DATA=Path(self.tmp.name);storage.initialize()
    def tearDown(self): storage.DATA=self.original;self.tmp.cleanup()
    def test_review_revision_conflict_and_history(self):
        identity,_=storage.create_study('test')
        self.assertEqual(storage.review(identity,'right-1','confirmed',0),1)
        with self.assertRaises(RuntimeError): storage.review(identity,'right-1','excluded',0)
        current,events=storage.decisions(identity)
        self.assertEqual(current,{'right-1':'confirmed'})
        self.assertEqual(len(events),1)
    def test_artifact_id_cannot_escape_storage(self):
        with self.assertRaises(ValueError): storage.study_dir('../other')
    def test_zip_traversal_is_rejected(self):
        path=Path(self.tmp.name)/'bad.zip'
        with zipfile.ZipFile(path,'w') as archive: archive.writestr('../outside.txt','bad')
        with self.assertRaises(ValueError): unpack_zip(path,Path(self.tmp.name)/'out',1000,100)
        self.assertFalse((Path(self.tmp.name)/'outside.txt').exists())
    def test_bounded_archive_preserves_dicomdir_layout(self):
        path=Path(self.tmp.name)/'good.zip'
        with zipfile.ZipFile(path,'w') as archive:
            archive.writestr('DICOMDIR','index');archive.writestr('DICOM/FILE01','frame')
        target=Path(self.tmp.name)/'out'
        unpack_zip(path,target,1000,100)
        self.assertTrue((target/'DICOM/FILE01').exists())


if __name__=='__main__': unittest.main()
