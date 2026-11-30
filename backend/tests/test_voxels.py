import base64
from types import SimpleNamespace
import unittest
import numpy as np
from sudnext.voxels import display_grid,voxel_payload


class VoxelTests(unittest.TestCase):
    def test_exact_native_hu_layout_and_original_mask_are_preserved(self):
        values=np.arange(24,dtype=np.float32).reshape(2,3,4)*70
        values[0,0,0]=np.nan;before=values.copy()
        affine=[[0,-2,0,40],[1,0,0,-80],[0,0,3,12],[0,0,0,1]]
        stone=SimpleNamespace(lower_xyz=(10,20,30),upper_xyz=(14,23,32))
        result=voxel_payload(values,stone,affine)
        decoded=np.frombuffer(base64.b64decode(result['hu']),dtype='<f4').reshape(2,3,4)
        np.testing.assert_array_equal(decoded,np.where(np.isfinite(values)&(values>160),values,0))
        np.testing.assert_array_equal(values,before)
        self.assertFalse(result['resampled']);self.assertEqual(result['index_xyz_to_lps'],affine)
        self.assertEqual(result['extent_xyz_mm'],[4,6,6])
        self.assertEqual(result['display_step_xyz'],[1,1,1])
        self.assertEqual(len(result['palette_rgba']),1024)
        self.assertEqual(result['encoding'],'base64-float32-le-zyx')

    def test_large_display_is_bounded_without_changing_roi_or_source(self):
        values=np.arange(11*9*13,dtype=np.float32).reshape(11,9,13)+161
        before=values.copy();stone=SimpleNamespace(lower_xyz=(5,6,7),upper_xyz=(18,15,18))
        result=voxel_payload(values,stone,np.diag([.5,2,3,1]).tolist(),budget=24,max_axis=4)
        self.assertLessEqual(np.prod(result['shape_zyx']),24)
        self.assertLessEqual(max(result['shape_zyx']),4)
        self.assertTrue(result['resampled'])
        self.assertEqual(result['source_voxel_count'],values.size)
        self.assertEqual(result['extent_xyz_mm'],[6.5,18,33])
        np.testing.assert_allclose(np.array(result['shape_zyx'][::-1])*result['voxel_size_mm'],[6.5,18,33])
        np.testing.assert_array_equal(values,before)
        decoded=np.frombuffer(base64.b64decode(result['hu']),dtype='<f4')
        self.assertTrue(np.isfinite(decoded).all());self.assertTrue((decoded>160).all())
        self.assertEqual(result['hu_max'],float(values.max()))

    def test_cut_rounding_keeps_thin_axis_and_does_not_change_full_volume(self):
        values=np.full((1,20,10),600,dtype=np.float32)
        stone=SimpleNamespace(lower_xyz=(0,0,0),upper_xyz=(10,20,1))
        result=voxel_payload(values,stone,np.eye(4).tolist())
        self.assertEqual(result['cut_upper_xyz'],[8,17,1])
        self.assertEqual(result['source_voxel_count'],200)
        np.testing.assert_array_equal(values,600)

    def test_empty_or_non_hu_cells_do_not_create_a_stone(self):
        with self.assertRaises(ValueError):display_grid(np.full((3,4,5),160))
        with self.assertRaises(ValueError):display_grid(np.full((3,4,5),np.inf))
