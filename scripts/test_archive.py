import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs

import archive

README = (archive.ROOT / "README.md").read_text(encoding="utf-8")


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(archive, "ROOT", self.root))
        self.enterContext(patch.dict("os.environ", {"GITHUB_OUTPUT": str(self.root / "output")}))
        self.readme = self.root / "README.md"
        self.readme.write_text(README, encoding="utf-8")
        self.payload = b"test launcher file\x00" * 10
        self.entry = {
            "FilePath": "zombsroyale_Data/data.unity3d",
            "FileSize": len(self.payload),
            "Sha1": hashlib.sha1(self.payload).hexdigest(),
            "Sha256": hashlib.sha256(self.payload).hexdigest(),
        }
        self.manifest = {"Version": 72, "Files": [self.entry]}

    def mock_run(self, *, draft=False, dry_run=False):
        fingerprint = hashlib.sha256(
            (json.dumps(self.manifest, sort_keys=True, indent=2) + "\n").encode()
        ).hexdigest()
        tag = "v6.0.7-2" if draft else "v6.0.7"
        self.release = {
            "tag_name": tag,
            "draft": draft,
            "body": f"<!-- launcher-manifest-sha256:{fingerprint} -->",
            "assets": [
                {"name": name, "state": "uploaded", "browser_download_url": "https://example.com/" + name}
                for name in (f"ZombsRoyaleio_{tag}.zip", "manifest.json", "SHA256SUMS")
            ],
        }
        argv = ["archive.py"] + (["--dry-run"] if dry_run else [])
        self.enterContext(patch.object(sys, "argv", argv))
        self.enterContext(patch.object(archive, "get_json", return_value=self.manifest))
        self.enterContext(patch.object(archive, "manifest_date", return_value="03/11/2026"))
        self.releases = self.enterContext(patch.object(archive, "releases", return_value=[self.release]))
        self.wayback = self.enterContext(patch.object(archive, "save_wayback"))
        self.gh = self.enterContext(patch.object(archive, "gh"))
        self.download = self.enterContext(patch.object(archive, "download", side_effect=self.fake_download))
        info = {"gameVersion": "6.0.7", "productName": "Zombs Royale", "unityVersion": "2022.3"}
        self.enterContext(patch.object(archive, "find_version", return_value=(info, {})))

    @staticmethod
    def fake_download(manifest, directory):
        directory.mkdir()
        (directory / "game.exe").write_bytes(b"fixture")

    def mock_wayback(self, responses):
        self.enterContext(patch.dict("os.environ", {"IA_ACCESS_KEY": "access", "IA_SECRET_KEY": "secret"}))
        self.sleep = self.enterContext(patch.object(archive.time, "sleep"))
        self.lookup = self.enterContext(patch.object(archive, "archived_content", return_value=None))
        return self.enterContext(patch.object(
            archive, "request", side_effect=[io.BytesIO(json.dumps(r).encode()) for r in responses]
        ))

    @staticmethod
    def capture(url):
        return {"status": "success", "original_url": url, "http_status": 200, "timestamp": "20261203123456"}

    def test_decodes_and_verifies_download(self):
        encoded = bytes(v ^ archive.XOR_KEY[i % 4] for i, v in enumerate(self.payload))
        with patch.object(archive, "request", return_value=io.BytesIO(encoded)):
            archive.download(self.manifest, self.root)
        self.assertEqual((self.root / self.entry["FilePath"]).read_bytes(), self.payload)

    def test_release_assets_contain_game_manifest_and_checksums(self):
        game = self.root / "ZombsRoyaleio"
        game.mkdir()
        (game / "game.exe").write_bytes(self.payload)
        manifest_bytes = json.dumps(self.manifest).encode()
        archive_path, manifest_path, sums = archive.build_assets(game, "v6.0.7", manifest_bytes)
        with zipfile.ZipFile(archive_path) as package:
            self.assertEqual(package.namelist(), ["ZombsRoyaleio/game.exe"])
            self.assertEqual(package.read("ZombsRoyaleio/game.exe"), self.payload)
        self.assertEqual(manifest_path.read_bytes(), manifest_bytes)
        for line in sums.read_text().splitlines():
            digest, name = line.split("  ")
            self.assertEqual(digest, hashlib.sha256((self.root / name).read_bytes()).hexdigest())

    def test_rejects_bad_download(self):
        with patch.object(archive, "request", return_value=io.BytesIO(b"bad")):
            with self.assertRaisesRegex(ValueError, "checksum/size"):
                archive.download(self.manifest, self.root)

    def test_rejects_unsafe_paths(self):
        for name in ("../escape", "/absolute", "C:/escape", "a/../b", "a//b", "a/./b", "a\\..\\b"):
            with self.subTest(name=name):
                manifest = copy.deepcopy(self.manifest)
                manifest["Files"][0]["FilePath"] = name
                with self.assertRaises(ValueError):
                    list(archive.validated_files(manifest))

    def test_rejects_duplicate_paths(self):
        self.manifest["Files"].append(dict(self.entry, FilePath=self.entry["FilePath"].upper()))
        with self.assertRaises(ValueError):
            list(archive.validated_files(self.manifest))

    def test_silent_update_numbering(self):
        self.assertEqual(archive.next_tag("6.0.7", {"v6.0.70"}), "v6.0.7")
        self.assertEqual(archive.next_tag("6.0.7", {"v6.0.7", "v6.0.7-3"}), "v6.0.7-4")

    def test_readme_preserves_history(self):
        tag = archive.next_tag("6.0.7", {match[1] for match in archive.LINK.finditer(README)})
        url = f"https://github.com/zombsroyaleio/windows/releases/download/{tag}/game.zip"
        updated = archive.update_readme(README, tag, url)
        for match in archive.LINK.finditer(README):
            self.assertIn(match[0], updated)
        self.assertIn("[`v6.0.7*`]", updated)
        self.assertEqual(archive.update_readme(updated, tag, url), updated)
        self.assertTrue(updated.startswith(README.split("## Download links")[0]))

    def test_readme_sorts_versions(self):
        text = "Intro\n\n## Download links for v6\n\n\\* _Silent Update_\n"
        for tag in ("v10.0.0", "v6.10.0", "v6.2.0"):
            text = archive.update_readme(text, tag, f"https://github.com/a/b/releases/download/{tag}/game.zip")
        self.assertLess(text.index("v6.2.0"), text.index("v6.10.0"))
        self.assertLess(text.index("## Download links for v6"), text.index("## Download links for v10"))

    def test_published_release_repairs_repository(self):
        self.mock_run()
        archive.main()
        self.assertIn("https://example.com/ZombsRoyaleio_v6.0.7.zip", self.readme.read_text())
        self.assertEqual(json.loads((self.root / "manifest.json").read_bytes()), self.manifest)
        self.download.assert_not_called()
        self.gh.assert_not_called()

    def test_published_release_requires_all_assets(self):
        self.mock_run()
        self.release["assets"].pop()
        with self.assertRaisesRegex(ValueError, "missing assets"):
            archive.main()
        self.assertFalse((self.root / "manifest.json").exists())

    def test_resumes_draft(self):
        self.mock_run(draft=True)
        archive.main()
        self.wayback.assert_called_once_with(72, [])
        self.assertEqual([call.args[:2] for call in self.gh.call_args_list],
                         [("release", "upload"), ("release", "edit")])
        self.assertIn("--draft=false", self.gh.call_args_list[-1].args)
        self.assertIn("v6.0.7-2", self.readme.read_text())
        self.assertEqual(json.loads((self.root / "manifest.json").read_bytes()), self.manifest)

    def test_dry_run_changes_nothing(self):
        self.mock_run(draft=True, dry_run=True)
        archive.main()
        self.wayback.assert_not_called()
        self.gh.assert_not_called()
        self.assertEqual(self.readme.read_text(encoding="utf-8"), README)
        self.assertFalse((self.root / "manifest.json").exists())

    def test_failed_upload_changes_nothing(self):
        self.mock_run(draft=True)
        self.gh.side_effect = RuntimeError("Upload failed")
        with self.assertRaisesRegex(RuntimeError, "Upload failed"):
            archive.main()
        self.assertEqual(self.readme.read_text(encoding="utf-8"), README)
        self.assertFalse((self.root / "manifest.json").exists())

    def test_unchanged_or_older_version_skips_work(self):
        self.mock_run()
        path = self.root / "manifest.json"
        path.write_text(json.dumps({"Version": 73}))
        for version in (72, 73):
            with self.subTest(version=version):
                self.manifest["Version"] = version
                archive.main()
                self.releases.assert_not_called()
                self.wayback.assert_not_called()
                self.download.assert_not_called()
                self.assertEqual(json.loads(path.read_bytes())["Version"], 73)

    def test_newer_version_proceeds(self):
        self.mock_run()
        path = self.root / "manifest.json"
        path.write_text(json.dumps({"Version": 71}))
        archive.main()
        self.releases.assert_called_once()
        self.assertEqual(json.loads(path.read_bytes())["Version"], 72)

    def test_backfill_preserves_latest_manifest(self):
        path = self.root / "manifest.json"
        path.write_text(json.dumps({"Version": 73}))
        archive.record_archive(self.manifest, json.dumps(self.manifest).encode(), "v6.0.6")
        self.assertEqual(json.loads(path.read_bytes())["Version"], 73)
        self.assertEqual((self.root / "output").read_text(), "tag=v6.0.6\n")

    def test_rejects_invalid_manifest_version(self):
        for version in (None, "72", True, -1):
            with self.subTest(version=version), self.assertRaises(ValueError):
                archive.manifest_version({"Version": version})

    def test_release_date_uses_numbered_manifest_last_modified(self):
        response = io.BytesIO()
        response.headers = {"Last-Modified": "Tue, 03 Nov 2026 03:20:07 GMT"}
        with patch.object(archive, "request", return_value=response) as request:
            self.assertEqual(archive.manifest_date(72), "03/11/2026")
            request.assert_called_once_with(f"{archive.ORIGIN}/manifest/72", method="HEAD")

    def test_release_date_normalizes_timezone(self):
        response = io.BytesIO()
        response.headers = {"Last-Modified": "Wed, 04 Nov 2026 01:20:07 +0200"}
        with patch.object(archive, "request", return_value=response):
            self.assertEqual(archive.manifest_date(72), "03/11/2026")

    def test_missing_release_date_fails_instead_of_using_archive_date(self):
        response = io.BytesIO()
        response.headers = {}
        with patch.object(archive, "request", return_value=response):
            with self.assertRaisesRegex(ValueError, "Last-Modified"):
                archive.manifest_date(72)

    def test_release_notes_match_existing_format(self):
        self.mock_run(draft=True)
        with patch.object(archive, "publish_release") as publish:
            def check_notes(repo, tag, assets, notes, **kwargs):
                body = notes.read_text()
                self.assertTrue(body.startswith("Release Date: 03/11/2026\n\n"))
                self.assertIn("<!-- launcher-manifest-sha256:", body)
                self.assertEqual(body.count("\n"), 3)
            publish.side_effect = check_notes
            archive.main()
            publish.assert_called_once()

    def test_wayback_captures_unique_urls_in_order(self):
        other = dict(self.entry, Sha1="a" * 40)
        files = [self.entry, other, dict(other, Sha1="A" * 40)]
        urls = [f"{archive.ORIGIN}/manifest/current", f"{archive.ORIGIN}/manifest/72",
                f"{archive.ORIGIN}/content/{self.entry['Sha1']}", f"{archive.ORIGIN}/content/" + "a" * 40]
        responses = []
        for index, url in enumerate(urls):
            responses.append({"job_id": str(index)})
            if index == 2:
                responses.append({"status": "pending"})
            responses.append(self.capture(url))
        request = self.mock_wayback(responses)
        archive.save_wayback(72, files)
        submitted = [parse_qs(call.kwargs["data"].decode())["url"][0]
                     for call in request.call_args_list if "data" in call.kwargs]
        self.assertEqual(submitted, urls)
        self.assertEqual(["data" in call.kwargs for call in request.call_args_list],
                         [True, False, True, False, True, False, False, True, False])
        self.assertEqual(request.call_args_list[0].kwargs["extra_headers"]["Authorization"], "LOW access:secret")
        self.sleep.assert_called_once_with(30)
        for call in request.call_args_list:
            self.assertEqual(call.kwargs["retry_delays"], archive.WAYBACK_RETRIES)

    def test_wayback_rejects_failed_or_invalid_capture(self):
        for result in ({"status": "error", "status_ext": "error:blocked"},
                       {"status": "success", "http_status": 404, "timestamp": "20261203123456"},
                       {"status": "success", "http_status": 200, "timestamp": "bad"}):
            with self.subTest(result=result):
                self.mock_wayback([{"job_id": "one"}, result])
                with self.assertRaises(RuntimeError):
                    archive.save_wayback(72)

    def test_wayback_requires_credentials(self):
        with patch.dict("os.environ", {"IA_ACCESS_KEY": "", "IA_SECRET_KEY": ""}):
            with patch.object(archive, "request") as request:
                with self.assertRaisesRegex(ValueError, "IA_ACCESS_KEY"):
                    archive.save_wayback(72)
                request.assert_not_called()

    def test_wayback_requires_job_id(self):
        self.mock_wayback([{}])
        with self.assertRaisesRegex(RuntimeError, "did not accept"):
            archive.save_wayback(72)

    def test_wayback_times_out(self):
        self.mock_wayback([{"job_id": "one"}] + [{"status": "pending"}] * 30)
        with self.assertRaisesRegex(TimeoutError, "still pending"):
            archive.save_wayback(72)

    def test_failed_content_capture_stops_remaining_jobs(self):
        responses = []
        for url in archive.wayback_urls(72, [])[:2]:
            responses.extend([{"job_id": "manifest"}, self.capture(url)])
        responses.extend([{"job_id": "content"}, {"status": "error", "status_ext": "error:download-failed"}])
        request = self.mock_wayback(responses)
        with self.assertRaisesRegex(RuntimeError, "/content/.*download-failed"):
            archive.save_wayback(72, [self.entry, dict(self.entry, Sha1="a" * 40)])
        self.assertEqual(request.call_count, 6)

    def test_wayback_rejects_invalid_hash(self):
        with self.assertRaisesRegex(ValueError, "Invalid content SHA-1"):
            archive.wayback_urls(72, [dict(self.entry, Sha1="../invalid")])

    def test_wayback_failure_leaves_manifest_unchanged(self):
        self.mock_run()
        path = self.root / "manifest.json"
        path.write_text(json.dumps({"Version": 71}))
        self.wayback.side_effect = RuntimeError("capture failed")
        with self.assertRaisesRegex(RuntimeError, "capture failed"):
            archive.main()
        self.assertEqual(json.loads(path.read_bytes())["Version"], 71)
        self.releases.assert_not_called()
        self.gh.assert_not_called()

    def test_rate_limit_respects_retry_after(self):
        error = HTTPError("https://web.archive.org/save", 429, "Too many requests", {"Retry-After": "45"}, None)
        with patch.object(archive, "urlopen", side_effect=[error, io.BytesIO(b"ok")]):
            with patch.object(archive.time, "sleep") as sleep:
                with archive.request("https://web.archive.org/save") as response:
                    self.assertEqual(response.read(), b"ok")
                sleep.assert_called_once_with(45)

    def test_wayback_retries_connection_refusals(self):
        refused = URLError(ConnectionRefusedError("Connection refused"))
        with patch.object(archive, "urlopen", side_effect=[refused, refused, io.BytesIO(b"ok")]):
            with patch.object(archive.time, "sleep") as sleep:
                with archive.request("https://web.archive.org/save/status/job", retry_delays=archive.WAYBACK_RETRIES) as response:
                    self.assertEqual(response.read(), b"ok")
                self.assertEqual([call.args[0] for call in sleep.call_args_list], [15, 30])

    def test_rate_limit_does_not_shorten_requested_delay(self):
        error = HTTPError("https://web.archive.org/save", 429, "Too many requests", {"Retry-After": "180"}, None)
        with patch.object(archive, "urlopen", side_effect=[error, io.BytesIO(b"ok")]):
            with patch.object(archive.time, "sleep") as sleep:
                with archive.request("https://web.archive.org/save", retry_delays=archive.WAYBACK_RETRIES):
                    pass
                sleep.assert_called_once_with(180)

    def test_wayback_stops_after_retry_budget(self):
        refused = URLError(ConnectionRefusedError("Connection refused"))
        with patch.object(archive, "urlopen", side_effect=refused) as urlopen:
            with patch.object(archive.time, "sleep") as sleep:
                with self.assertRaises(URLError):
                    archive.request("https://web.archive.org/save/status/job", retry_delays=archive.WAYBACK_RETRIES)
                self.assertEqual(urlopen.call_count, 4)
                self.assertEqual([call.args[0] for call in sleep.call_args_list], [15, 30, 60])

    def test_authentication_errors_are_not_retried(self):
        error = HTTPError("https://web.archive.org/save", 401, "Unauthorized", {}, None)
        with patch.object(archive, "urlopen", side_effect=error):
            with patch.object(archive.time, "sleep") as sleep:
                with self.assertRaises(HTTPError):
                    archive.request("https://web.archive.org/save", retry_delays=archive.WAYBACK_RETRIES)
                sleep.assert_not_called()

    def test_existing_content_capture_skips_save_request(self):
        urls = archive.wayback_urls(72, [self.entry])
        responses = []
        for url in urls[:2]:
            responses.extend([{"job_id": "manifest"}, self.capture(url)])
        request = self.mock_wayback(responses)
        saved = f"https://web.archive.org/web/20261203123456/{urls[2]}"
        self.lookup.return_value = saved
        archive.save_wayback(72, [self.entry])
        self.assertEqual(request.call_count, 4)
        self.lookup.assert_called_once_with(urls[2])
        self.assertEqual(json.loads((self.root / ".wayback.json").read_bytes()), {urls[2]: saved})

    def test_saved_content_receipt_skips_lookup_and_save(self):
        urls = archive.wayback_urls(72, [self.entry])
        (self.root / ".wayback.json").write_text(json.dumps({urls[2]: "snapshot"}))
        responses = []
        for url in urls[:2]:
            responses.extend([{"job_id": "manifest"}, self.capture(url)])
        request = self.mock_wayback(responses)
        archive.save_wayback(72, [self.entry])
        self.lookup.assert_not_called()
        self.assertEqual(request.call_count, 4)

    def test_successful_content_is_saved_before_later_failure(self):
        urls = archive.wayback_urls(72, [self.entry, dict(self.entry, Sha1="a" * 40)])
        responses = []
        for url in urls[:3]:
            responses.extend([{"job_id": "job"}, self.capture(url)])
        responses.extend([{"job_id": "failed"}, {"status": "error"}])
        self.mock_wayback(responses)
        with self.assertRaises(RuntimeError):
            archive.save_wayback(72, [self.entry, dict(self.entry, Sha1="a" * 40)])
        captures = json.loads((self.root / ".wayback.json").read_bytes())
        self.assertEqual(list(captures), [urls[2]])
        self.assertIn("20261203123456", captures[urls[2]])

    def test_index_lookup_finds_successful_capture(self):
        url = archive.wayback_urls(72, [self.entry])[2]
        saved = f"https://web.archive.org/web/20261203123456/{url}"
        for rows, expected in (
            ([["original", "timestamp"], [url, "20261203123456"]], saved),
            ([["original", "timestamp"]], None),
            ([], None),
        ):
            with self.subTest(rows=rows):
                data = json.dumps(rows).encode()
                with patch.object(archive, "request", return_value=io.BytesIO(data)) as request:
                    self.assertEqual(archive.archived_content(url), expected)
                    query = parse_qs(request.call_args.args[0].split("?", 1)[1])
                    self.assertEqual(query["filter"], ["statuscode:200"])
                    self.assertEqual(query["url"], [url])

    def test_index_lookup_error_is_not_a_cache_miss(self):
        data = b'{"error": {"code": "timeout"}}'
        with patch.object(archive, "request", return_value=io.BytesIO(data)):
            with self.assertRaisesRegex(RuntimeError, "lookup failed"):
                archive.archived_content(archive.wayback_urls(72, [self.entry])[2])

    def test_index_lookup_rejects_different_url(self):
        data = json.dumps([["original", "timestamp"], ["https://example.com/", "20261203123456"]]).encode()
        with patch.object(archive, "request", return_value=io.BytesIO(data)):
            with self.assertRaisesRegex(RuntimeError, "invalid capture"):
                archive.archived_content(archive.wayback_urls(72, [self.entry])[2])


if __name__ == "__main__":
    unittest.main()
