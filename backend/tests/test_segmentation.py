import hashlib
from pathlib import Path
import unittest
from unittest.mock import patch
import base64
import numpy as np
from scipy import ndimage as ndi
from sudnext.segmentation import Parameters,segment_kidney
from sudnext.segmentation.display import kidney_volume_for,tissue_payload
from sudnext.core.models import KidneyROI
from sudnext.voxels import display_grid
import test_api as api_fixtures


def phantom(hu=45,spacing=(1,1,1)):
    shape=(48,56,52);z,y,x=np.ogrid[:48,:56,:52]
    truth=((z-24)/15)**2+((y-28)/15)**2+((x-26)/11)**2<1
    volume=np.full(shape,-100,dtype=np.int16);volume[truth]=hu
    return volume,truth


class SegmentationTests(unittest.TestCase):
    def test_only_detector_roi_is_read_and_segmented(self):
        crop,_=phantom()
        shape=(80,90,90);lo=(17,13,11);hi=tuple(a+b for a,b in zip(lo,crop.shape[::-1]))
        region=tuple(slice(a,b) for a,b in zip(lo[::-1],hi[::-1]))
        first=np.full(shape,-100,dtype=float);first[region]=crop
        second=np.full(shape,np.nan,dtype=float);second[region]=crop
        # Even invalid HU outside the detection ROI must not enter smoothing,
        # histogram statistics, component selection or boundary checks.
        a=segment_kidney(first,lo,hi,(1,1,1))
        b=segment_kidney(second,lo,hi,(1,1,1))
        self.assertEqual(a.status,'available')
        self.assertEqual(a.metadata(),b.metadata())
        np.testing.assert_array_equal(a.mask,b.mask)
        expected=tuple((n+s-1)//s for n,s in zip(crop.shape,a.step_xyz[::-1]))
        self.assertEqual(a.mask.shape,expected)

    def test_synthetic_boundary_and_input_immutability(self):
        volume,truth=phantom();before=volume.copy()
        params=Parameters(target_mm=1,sigma_mm=.7,opening_mm=1)
        result=segment_kidney(volume,(0,0,0),volume.shape[::-1],(1,1,1),params)
        self.assertEqual(result.status,'available')
        dice=2*(result.mask&truth).sum()/(result.mask.sum()+truth.sum())
        self.assertGreater(dice,.9)
        self.assertEqual(ndi.label(result.mask)[1],1)
        np.testing.assert_array_equal(volume,before)
        np.testing.assert_array_equal(result.mask,segment_kidney(volume,(0,0,0),volume.shape[::-1],(1,1,1),params).mask)

    def test_uniform_roi_is_rejected_instead_of_generating_ellipsoid(self):
        for hu in (-100,45,210):
            result=segment_kidney(np.full((32,32,32),hu),(0,0,0),(32,32,32),(1,1,1))
            self.assertEqual(result.status,'rejected');self.assertFalse(result.mask.any())

    def test_contrast_tissue_within_configured_range(self):
        volume,_=phantom(210)
        result=segment_kidney(volume,(0,0,0),volume.shape[::-1],(1,1,1))
        self.assertEqual(result.status,'available')

    def test_thin_rois_nonfinite_data_and_invalid_geometry(self):
        result=segment_kidney(np.ones((4,40,40))*45,(0,0,0),(40,40,4),(1,1,1))
        self.assertEqual(result.status,'rejected')
        volume,_=phantom();volume=volume.astype(float);volume[::2,::2,::2]=np.nan
        self.assertEqual(segment_kidney(volume,(0,0,0),volume.shape[::-1],(1,1,1)).status,'rejected')
        for lo,hi,spacing in (((0,0,0),(60,50,40),(1,1,1)),((0.2,0,0),(20,20,20),(1,1,1)),((0,0,0),(20,20,20),(0,1,1))):
            with self.assertRaises(ValueError):segment_kidney(volume,lo,hi,spacing)
        with self.assertRaises(ValueError):Parameters(target_mm=float('nan'))

    def test_grid_budget_and_axes_are_bounded(self):
        volume,_=phantom()
        result=segment_kidney(volume,(0,0,0),volume.shape[::-1],(.1,.2,2),Parameters(target_mm=.2,max_voxels=1000,max_axis=12))
        self.assertLessEqual(result.mask.size,1000);self.assertLessEqual(max(result.mask.shape),12)

    def test_tissue_zero_hu_and_original_physical_extent(self):
        crop=np.zeros((8,9,10),dtype=float);mask=np.zeros_like(crop,dtype=bool);mask[2:6,2:7,2:8]=True
        roi=KidneyROI(side='right',lower_xyz=(12,13,14),upper_xyz=(42,40,38),detected_layers=1)
        affine=((.8,0,0,10),(0,.9,0,-20),(0,0,2,30),(0,0,0,1))
        data=tissue_payload(crop,mask,roi,affine)
        raw=np.frombuffer(base64.b64decode(data['hu']),dtype='<f4').reshape(data['shape_zyx'])
        self.assertTrue(np.all(raw[mask]==0));self.assertTrue(np.all(raw[~mask]<=data['threshold_hu']))
        np.testing.assert_allclose(data['extent_xyz_mm'],[24,24.3,48])
        self.assertEqual(data['lower_xyz'],list(roi.lower_xyz))
        self.assertNotEqual(data['palette_rgba'][:3],data['palette_rgba'][-4:-1])
        sampled,_=display_grid(np.where(mask,0,-1000),budget=200,threshold_hu=-30.1)
        self.assertTrue(np.any(sampled==0));self.assertTrue(np.any(sampled<=-30.1))


class SegmentationAPITests(unittest.TestCase):
    setUp=api_fixtures.APITests.setUp
    def tearDown(self):
        # A mocked MemoryError retains its traceback and mmap argument on Windows.
        # Close our fixture mapping explicitly before removing the temporary tree.
        from sudnext.viewer import volume_for
        if volume_for.cache_info().currsize:
            volume_for(self.identity)[1]._mmap.close()
        api_fixtures.APITests.tearDown(self)

    def test_default_is_voxel_context_and_does_not_run_experiment(self):
        with patch('sudnext.segmentation.display.segment_kidney') as segment:
            response=self.client.get(self.base+'/kidneys/right/volume')
        self.assertEqual(response.status_code,200);segment.assert_not_called()
        data=response.json();self.assertEqual(data['status'],'disabled')
        self.assertTrue(data['tissue']['pink_tissue']);self.assertTrue(data['dense'])
        self.assertEqual(self.client.get(self.base+'/kidneys/unknown/volume').status_code,404)

    def test_experiment_fallback_and_separate_cache_leave_results_unchanged(self):
        from sudnext import storage
        root=storage.study_dir(self.identity)
        paths=[root/'run/result.json',*list((root/'run/masks').glob('*.npy'))]
        def hashes():return [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
        before=hashes()
        self.client.get(self.base+'/kidneys/right')
        baseline=(root/'run/kidney-v1-right.json').read_bytes()
        response=self.client.get(self.base+'/kidneys/right/volume?experimental=true')
        self.assertEqual(response.status_code,200)
        self.assertIn(response.json()['status'],('available','rejected'))
        self.assertEqual(hashes(),before)
        self.assertEqual((root/'run/kidney-v1-right.json').read_bytes(),baseline)
        with patch('sudnext.segmentation.display.segment_kidney',side_effect=AssertionError('cache should be used')):
            self.assertEqual(self.client.get(self.base+'/kidneys/right/volume?experimental=true').json(),response.json())

    def test_failure_falls_back_and_can_be_retried(self):
        with patch('sudnext.segmentation.display.segment_kidney',side_effect=MemoryError):
            response=self.client.get(self.base+'/kidneys/right/volume?experimental=true')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['status'],'failed');self.assertIsNotNone(response.json()['tissue'])
        self.assertNotEqual(self.client.get(self.base+'/kidneys/right/volume?experimental=true').json()['status'],'failed')

    def test_permissions_are_enforced_for_new_endpoint(self):
        from fastapi.testclient import TestClient
        from sudnext.server import app
        from sudnext import accounts
        accounts.add_account('other','other@example.org','other-test-password')
        with TestClient(app) as client:
            self.assertEqual(client.get(self.base+'/kidneys/right/volume?experimental=true').status_code,401)
            self.assertEqual(client.get(self.base+'/kidneys/right/surface?experimental=true').status_code,401)
            client.post('/api/login',json=dict(username='other',password='other-test-password'))
            self.assertEqual(client.get(self.base+'/kidneys/right/volume?experimental=true').status_code,404)
            self.assertEqual(client.get(self.base+'/kidneys/right/surface?experimental=true').status_code,404)

    def test_smooth_shell_cache_and_source_result_are_immutable(self):
        from sudnext import storage
        root=storage.study_dir(self.identity)
        before=(root/'run/result.json').read_bytes()
        response=self.client.get(self.base+'/kidneys/right/surface?experimental=true')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['coordinate_frame'],'display_grid_xyz')
        with patch('sudnext.segmentation.surface.smooth_tissue_surface',side_effect=AssertionError('cached')):
            self.assertEqual(self.client.get(self.base+'/kidneys/right/surface?experimental=true').json(),response.json())
        self.assertEqual((root/'run/result.json').read_bytes(),before)
