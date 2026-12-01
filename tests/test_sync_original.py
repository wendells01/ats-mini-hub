import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('sync_original', ROOT / 'scripts/sync-original.py')
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'firmware-api').mkdir()
        self.catalog = {'items': [{'fid': 'ats-mini-original', 'version': 'v2.47', 'file': 'old'}],
                        'details': {'ats-mini-original': {'versions': [{'version': 'v2.47'}]}}}
        (self.root / 'ats-mini-ota.json').write_text(json.dumps(self.catalog))
        self.data = (ROOT / 'firmware-api/ats-mini-v2.48-ospi-ota.bin').read_bytes()
        self.release = {'tag_name': 'v2.48', 'draft': False, 'prerelease': False,
                        'published_at': '2026-11-30T08:32:08Z', 'assets': [{
                            'name': 'ats-mini-v2.48-ospi-ota.bin', 'size': len(self.data),
                            'state': 'uploaded', 'digest': 'sha256:52f29ea49c5d1bbab7a7b49de7c894f8e6520a9f345aa3a16e304fe4625d3706',
                            'browser_download_url': 'https://github.com/esp32-si4732/ats-mini/releases/download/v2.48/ats-mini-v2.48-ospi-ota.bin'}]}

    def run_sync(self):
        def download(args, **kwargs):
            (Path(args[args.index('-D') + 1]) / self.release['assets'][0]['name']).write_bytes(self.data)
        with patch.object(sync, 'ROOT', self.root), patch.object(sync.subprocess, 'check_output', return_value=json.dumps(self.release).encode()), patch.object(sync.subprocess, 'run', side_effect=download):
            sync.main()

    def test_update_and_idempotency(self):
        self.run_sync()
        cat = json.loads((self.root / 'ats-mini-ota.json').read_text())
        versions = cat['details']['ats-mini-original']['versions']
        self.assertEqual([x['version'] for x in versions], ['v2.48', 'v2.47'])
        self.assertEqual((versions[0]['app_offset'], versions[0]['app_size']), (0, len(self.data)))
        self.assertTrue(versions[0]['direct_file'].endswith('fbef5cdc9d617e279039154471563721a2528e8c'))
        before = (self.root / 'ats-mini-ota.json').read_bytes()
        self.run_sync()
        self.assertEqual(before, (self.root / 'ats-mini-ota.json').read_bytes())

    def test_bad_digest_never_changes_catalog(self):
        self.release['assets'][0]['digest'] = 'sha256:' + '0' * 64
        with self.assertRaises(ValueError):
            self.run_sync()
        self.assertEqual(json.loads((self.root / 'ats-mini-ota.json').read_text()), self.catalog)
        self.assertEqual(list((self.root / 'firmware-api').iterdir()), [])

    def test_corrupt_image_and_wrong_variant_are_rejected(self):
        bad = bytearray(self.data)
        bad[100] ^= 1
        with self.assertRaises(ValueError):
            sync.validate_image(bad)
        self.release['assets'][0]['name'] = 'ats-mini-v2.48-qspi-ota.bin'
        with self.assertRaises(ValueError):
            self.run_sync()
        self.assertEqual(json.loads((self.root / 'ats-mini-ota.json').read_text()), self.catalog)

    def test_prevents_downgrade(self):
        self.catalog['items'][0]['version'] = 'v2.49'
        self.catalog['details']['ats-mini-original']['versions'][0]['version'] = 'v2.49'
        (self.root / 'ats-mini-ota.json').write_text(json.dumps(self.catalog))
        self.run_sync()
        self.assertEqual(json.loads((self.root / 'ats-mini-ota.json').read_text()), self.catalog)


if __name__ == '__main__':
    unittest.main()
