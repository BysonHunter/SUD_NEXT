import hashlib
import unittest
from unittest.mock import patch
import numpy as np
from sudnext.stone_surface import smooth_stone_surface
import test_api as fixtures


class StoneSurfaceTests(unittest.TestCase):
    def test_smoothing_simplification_and_anisotropic_affine(self):
        z,y,x=np.ogrid[:28,:24,:30]
        mask=((x-10)**2/64+(y-12)**2/81+(z-10)**2/49<1) | ((x-20)**2/49+(y-12)**2/64+(z-19)**2/49<1)
        values=np.where(mask,900,0).astype(np.int16);before=values.copy()
        affine=np.array([[0,-1.3,0,40],[-.7,0,0,-80],[0,0,2.1,12],[0,0,0,1]])
        lo=np.array([7,13,22])
        data=smooth_stone_surface(values,lo,affine)
        points=np.asarray(data['vertices']);faces=np.asarray(data['triangles'])
        np.testing.assert_array_equal(values,before)
        self.assertEqual(data['method'],'marching-cubes-taubin-v1')
        self.assertLess(data['simplified_faces'],data['source_faces'])
        local=(points-affine[:3,3])@np.linalg.inv(affine[:3,:3]).T-lo+.5
        self.assertTrue(np.all(local>=-.0001));self.assertTrue(np.all(local<=np.array(mask.shape[::-1])+.0001))
        # A reflected affine must still give outward-facing triangles.
        a,b,c=points[faces[:,0]],points[faces[:,1]],points[faces[:,2]]
        self.assertGreater(np.einsum('ij,ij->i',a,np.cross(b,c)).sum()/6,0)
        self.assert_closed(faces)

    def assert_closed(self,faces):
        edges=np.sort(np.concatenate([faces[:,[0,1]],faces[:,[1,2]],faces[:,[2,0]]]),axis=1)
        _,counts=np.unique(edges,axis=0,return_counts=True)
        self.assertTrue(np.all(counts==2))

    def test_cut_has_closed_flat_caps_matching_original_voxel_grid(self):
        values=np.full((20,16,24),1000,dtype=np.int16)
        affine=np.diag([.8,1.3,2.5,1.]);lo=np.array([3,5,7])
        data=smooth_stone_surface(values,lo,affine,True)
        points=np.asarray(data['vertices']);faces=np.asarray(data['triangles'])
        local=points/np.diag(affine)[:3]-lo+.5
        upper=np.array([20,13,17])
        np.testing.assert_allclose(local.max(axis=0),upper,atol=.00002)
        self.assertTrue((local>=-.00002).all());self.assert_closed(faces)
        self.assertEqual(data['cut_upper_xyz'],upper.tolist())
        self.assertEqual(data['cut_fraction'],.15)

    def test_disconnected_stones_and_thin_axis_survive(self):
        values=np.zeros((1,20,20));values[:,2:7,2:7]=600;values[:,12:17,12:17]=800
        import pyvista as pv
        for cut in (False,True):
            data=smooth_stone_surface(values,(0,0,0),np.eye(4),cut)
            faces=np.asarray(data['triangles']);self.assert_closed(faces)
            mesh=pv.PolyData(data['vertices'],np.column_stack([np.full(len(faces),3),faces]).ravel())
            self.assertEqual(mesh.connectivity().point_data['RegionId'].max(),1)


class StoneSurfaceAPITests(unittest.TestCase):
    setUp=fixtures.APITests.setUp
    tearDown=fixtures.APITests.tearDown

    def test_cached_surface_does_not_change_source_mask_or_results(self):
        from sudnext import storage
        root=storage.study_dir(self.identity)/'run';stone=self.result.stones[0]
        paths=[root/'result.json',root/stone.mask_file]
        before=[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
        url=self.base+'/stone-surfaces/'+stone.id
        for suffix in ('','?cut=true'):
            response=self.client.get(url+suffix);self.assertEqual(response.status_code,200)
            self.assertTrue(response.json()['display_only'])
            with patch('sudnext.stone_surface.smooth_stone_surface',side_effect=AssertionError('cached')):
                self.assertEqual(self.client.get(url+suffix).json(),response.json())
        self.assertEqual(before,[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths])
        self.assertEqual(self.client.get(self.base+'/stone-surfaces/unknown').status_code,404)

    def test_surface_requires_study_permission(self):
        from fastapi.testclient import TestClient
        from sudnext.server import app
        from sudnext import accounts
        accounts.add_account('other','other@example.org','other-test-password')
        with TestClient(app) as client:
            path=self.base+'/stone-surfaces/'+self.result.stones[0].id
            self.assertEqual(client.get(path).status_code,401)
            client.post('/api/login',json=dict(username='other',password='other-test-password'))
            self.assertEqual(client.get(path).status_code,404)
