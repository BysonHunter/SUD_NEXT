import base64
import unittest
import numpy as np
from sudnext.segmentation.surface import smooth_tissue_surface


class KidneySurfaceTests(unittest.TestCase):
    def payload(self, values, spacing=(.7, 1.3, 2.5)):
        return dict(hu=base64.b64encode(values.astype('<f4').tobytes()).decode(),
                    shape_zyx=list(values.shape), threshold_hu=-30.1, voxel_size_mm=spacing)

    def test_anisotropic_grid_has_correct_extent_and_closed_surface(self):
        values=np.full((24, 20, 16), -1000., dtype=np.float32)
        values[3:21, 2:18, 2:14]=0
        data=self.payload(values);before=dict(data)
        mesh=smooth_tissue_surface(data)
        self.assertEqual(data,before)
        points=np.asarray(mesh['vertices']);faces=np.asarray(mesh['triangles'])
        self.assertEqual(mesh['coordinate_frame'],'display_grid_xyz')
        self.assertTrue(mesh['display_only']);self.assertGreater(len(faces),100)
        # Half-cell origin must not shift the displayed kidney from its HU grid.
        np.testing.assert_allclose(points.mean(axis=0),[8,10,12],atol=.05)
        np.testing.assert_allclose(points.min(axis=0),[2,2,3],atol=.35)
        np.testing.assert_allclose(points.max(axis=0),[14,18,21],atol=.35)
        edges=np.sort(np.concatenate([faces[:,[0,1]],faces[:,[1,2]],faces[:,[2,0]]]),axis=1)
        _,counts=np.unique(edges,axis=0,return_counts=True)
        self.assertTrue(np.all(counts==2))

    def test_threshold_sentinel_is_not_a_visible_tissue_voxel(self):
        values=np.full((5,6,7),np.float32(-30.1))
        self.assertEqual(smooth_tissue_surface(self.payload(values))['vertices'],[])


if __name__=='__main__':unittest.main()
