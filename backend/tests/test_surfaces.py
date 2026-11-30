import tempfile
from pathlib import Path
import unittest
import numpy as np
from sudnext.surfaces import surface


class SurfaceTests(unittest.TestCase):
    def test_surface_respects_oblique_affine_and_budget(self):
        mask=np.zeros((30,40,35),bool);mask[2:-2,2:-2,2:-2]=True
        matrix=np.array([[0,-2,0,40],[1,0,0,-80],[0,0,3,12],[0,0,0,1]],float)
        mesh=surface(mask,[10,20,30],matrix,budget=500)
        points=np.asarray(mesh['vertices'])
        self.assertLessEqual(len(mesh['triangles']),510)
        self.assertEqual(mesh['coordinate_frame'],'patient_LPS_mm')
        self.assertTrue(np.isfinite(points).all())
        self.assertLess(points[:,1].max(),-30)

    def test_empty_mask_has_no_invented_surface(self):
        self.assertEqual(surface(np.zeros((3,4,5)),[0,0,0],np.eye(4))['vertices'],[])
