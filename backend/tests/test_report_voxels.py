import unittest
import numpy as np
from sudnext.report_voxels import density_classes,voxel_faces,voxel_figure


class ReportVoxelTests(unittest.TestCase):
    def test_density_classes_preserve_empty_cells_and_legacy_thresholds(self):
        hu=np.array([0,160,161,500,1000,2000],dtype=float)
        np.testing.assert_allclose(density_classes(hu),[0,0,1.7,1.8,2.,2.4])
        self.assertAlmostEqual(float(density_classes(np.array([(1.85-1.539)/.000485]))[0]),1.9)

    def test_adjacent_voxels_have_no_shared_external_face(self):
        values=np.full((2,1,1),700.);occupied=values>160
        points,intensity=voxel_faces(values,occupied,np.array([2.,3.,5.]),occupied)
        self.assertEqual(len(points),10)
        np.testing.assert_allclose(points.min(axis=(0,1)),[0,0,0])
        np.testing.assert_allclose(points.max(axis=(0,1)),[4,3,5])
        self.assertTrue(np.all(intensity==700))

    def test_thin_anisotropic_stone_has_same_extent_in_both_views(self):
        mask=np.full((1,2,3),900.);before=mask.copy()
        figure=voxel_figure(mask,np.array([.7,1.1,2.5]))
        for ax in figure.axes[:2]:
            np.testing.assert_allclose([ax.get_xlim()[1],ax.get_ylim()[1],ax.get_zlim()[1]],[2.1,2.2,2.5])
            self.assertTrue(ax.collections)
        np.testing.assert_array_equal(mask,before)
        figure.clear()
