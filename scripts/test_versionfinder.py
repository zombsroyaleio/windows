import io
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import versionfinder as vf


class VersionFinderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_selects_settings_layout(self):
        for profile in vf.settings_profiles():
            engine = ".".join(map(str, profile["version"])) + "f1"
            with self.subTest(engine=engine):
                self.assertEqual(vf.settings_profile(engine), profile)

    def test_rejects_unknown_engine(self):
        for engine in ("invalid", "9999.1.0f1"):
            with self.subTest(engine=engine), self.assertRaises(vf.FormatError):
                vf.settings_profile(engine)

    def test_reads_package_metadata(self):
        path = self.root / "game.ipa"
        info = {"CFBundleShortVersionString": "6.0.7", "CFBundleVersion": "72"}
        with zipfile.ZipFile(path, "w") as package:
            package.writestr("Payload/Game.app/Info.plist", plistlib.dumps(info))
        with zipfile.ZipFile(path) as package:
            self.assertEqual(vf.package_metadata(package), {
                "version": "6.0.7", "build": "72", "source": "Payload/Game.app/Info.plist",
            })

    def test_rejects_ambiguous_package_metadata(self):
        path = self.root / "game.ipa"
        with zipfile.ZipFile(path, "w") as package:
            for name in ("Game", "Other"):
                package.writestr(f"Payload/{name}.app/Info.plist", plistlib.dumps({}))
        with zipfile.ZipFile(path) as package:
            with self.assertRaisesRegex(vf.FormatError, "multiple application"):
                vf.package_metadata(package)

    def test_closes_asset_after_metadata_error(self):
        path = self.root / "game.ipa"
        with zipfile.ZipFile(path, "w") as package:
            package.writestr("data.unity3d", b"fixture")
            package.writestr("Payload/Game.app/Info.plist", plistlib.dumps({}))
        container = io.BytesIO()
        with patch.object(vf, "asset_reader", return_value=container):
            with self.assertRaisesRegex(vf.FormatError, "no package version"):
                with vf.open_asset(path):
                    self.fail("Invalid package should not yield an asset")
        self.assertTrue(container.closed)

    def test_finds_asset_in_nested_apk(self):
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as package:
            package.writestr("assets/bin/Data/data.unity3d", b"fixture")
        path = self.root / "game.xapk"
        with zipfile.ZipFile(path, "w") as package:
            package.writestr("base.apk", inner.getvalue())
        with zipfile.ZipFile(path) as package:
            with vf.archive_asset(package) as (stream, size, member):
                self.assertEqual(stream.read(), b"fixture")
                self.assertEqual(size, 7)
                self.assertEqual(member, "base.apk!assets/bin/Data/data.unity3d")


if __name__ == "__main__":
    unittest.main()
