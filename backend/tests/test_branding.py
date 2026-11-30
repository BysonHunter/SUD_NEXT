"""The shared artwork and downloadable report name are part of the user flow."""
from datetime import datetime, timezone
from hashlib import sha256
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from fastapi.testclient import TestClient
from sudnext.config import ROOT
from sudnext.report import report_filename, report_disposition
from sudnext.server import app
import test_api as api_fixtures


class BrandingTests(unittest.TestCase):
    setUp = api_fixtures.APITests.setUp
    tearDown = api_fixtures.APITests.tearDown

    def test_original_logo_is_public_without_exposing_studies(self):
        with TestClient(app) as client:
            response = client.get('/branding/logo.png')
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['content-type'],'image/png')
            self.assertEqual(response.content,(ROOT/'resources/sud-next-logo.png').read_bytes())
            self.assertEqual(sha256(response.content).hexdigest(),
                             '1314b56bf313a52754618fceefb10fdd248e6bb3f33e9031303517db002beab9')
            self.assertEqual(client.get('/api/studies').status_code,401)

    def test_report_uses_patient_id_and_one_generation_timestamp(self):
        stamp = datetime(2026,11,30,12,34,56,tzinfo=timezone.utc)
        with patch('sudnext.report.report_time',return_value=stamp):
            response = self.client.get(self.base+'/report.pdf')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['content-disposition'],
                         report_disposition('SYNTHETIC',stamp))
        self.assertIn('SUD_Next_SYNTHETIC_2026-11-30_12-34-56.pdf',
                      response.headers['content-disposition'])
        self.assertTrue(response.content.startswith(b'%PDF'))
        # FPDF embeds the full-size source PNG, including its alpha mask.
        self.assertIn(b'/Width 2172',response.content)
        self.assertIn(b'/Height 724',response.content)
        self.assertIn(b'/SMask',response.content)

    def test_untrusted_patient_ids_produce_safe_unicode_download_names(self):
        stamp = datetime(2026,11,30,tzinfo=timezone.utc)
        for patient in ('4503/Иванов:А.А.','../bad\r\n"/ID','CON','', 'a'*500):
            with self.subTest(patient=patient):
                name = report_filename(patient,stamp)
                self.assertTrue(name.startswith('SUD_Next_'))
                self.assertTrue(name.endswith('_2026-11-30_00-00-00.pdf'))
                self.assertLess(len(name),130)
                self.assertFalse(any(c in name for c in '/\\:\r\n"<>|?*'))
                header = report_disposition(patient,stamp)
                header.encode('ascii')
                self.assertEqual(unquote(header.split("filename*=UTF-8''",1)[1]),name)
