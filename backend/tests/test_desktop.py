import importlib.util
from pathlib import Path
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock,patch


@unittest.skipUnless(importlib.util.find_spec('PySide6'),'Qt tests apply to desktop installation')
class DesktopImportTests(unittest.TestCase):
    def test_legacy_admin_without_role_cannot_report_admin_login_success(self):
        from sudnext.desktop import Window
        window=SimpleNamespace(api=Mock(return_value={'exists':True,'available':False}),
                               refresh_preferences=Mock(),view=Mock(),statusBar=Mock())
        with patch('sudnext.desktop.QMessageBox.warning') as warning:
            Window.admin_login(window)
        warning.assert_called_once()
        window.api.assert_called_once_with('desktop/admin-state')
        window.refresh_preferences.assert_not_called()
        window.view.reload.assert_not_called()
        window.statusBar.assert_not_called()

    def test_folder_keeps_dicomdir_relative_paths_and_original_bytes(self):
        from sudnext.desktop import pack_folder
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);folder=root/'patient';(folder/'SERIES').mkdir(parents=True)
            (folder/'DICOMDIR').write_bytes(b'index-fixture')
            (folder/'SERIES/0001').write_bytes(b'image-fixture')
            output=root/'copy.zip';pack_folder(folder,output)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(set(archive.namelist()),{'DICOMDIR','SERIES/0001'})
                self.assertEqual(archive.read('SERIES/0001'),b'image-fixture')
            self.assertEqual((folder/'SERIES/0001').read_bytes(),b'image-fixture')
            with self.assertRaises(ValueError):pack_folder(folder,folder/'unsafe.zip')
