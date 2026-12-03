"""Archive Windows builds from the Zombs Royale launcher."""

from __future__ import annotations

import argparse
from datetime import timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
import zipfile

from versionfinder import find_version

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://zombsroyale.io/asset"
WAYBACK_RETRIES = (15, 30, 60)
XOR_KEY = bytes((0xAC, 0x42, 0x88, 0x6F))
TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)(?:-(\d+))?$")
LINK = re.compile(
    r"^\[`[^`]+`\]\(https://github\.com/[^\s)]+/releases/download/"
    r"(v\d+\.\d+\.\d+(?:-\d+)?)/[^\s)]+\)$",
    re.M,
)


def request(url, *, github=False, data=None, extra_headers=None, retry_delays=(2, 4, 8), timeout=120, method=None):
    headers = {"User-Agent": "zombsroyale-windows-archive"}
    headers.update(extra_headers or {})
    if github:
        headers["Accept"] = "application/vnd.github+json"
        if os.environ.get("GH_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    for attempt in range(len(retry_delays) + 1):
        try:
            return urlopen(Request(url, data=data, headers=headers, method=method), timeout=timeout)
        except (URLError, TimeoutError) as error:
            if isinstance(error, HTTPError) and error.code not in (429, 500, 502, 503, 504):
                raise
            if attempt == len(retry_delays):
                raise
            delay = retry_delays[attempt]
            if isinstance(error, HTTPError) and error.code == 429:
                retry_after = error.headers.get("Retry-After", "30")
                if retry_after.isdigit():
                    delay = max(delay, int(retry_after))
            print(f"Request failed: {url}: {error}; retrying in {delay}s", flush=True)
            time.sleep(delay)


def get_json(url, *, github=False):
    with request(url, github=github) as response:
        return json.load(response)


def releases(repo):
    result = []
    page = 1
    while True:
        batch = get_json(
            f"https://api.github.com/repos/{repo}/releases?per_page=100&page={page}", github=True
        )
        result.extend(batch)
        if len(batch) < 100:
            return result
        page += 1


def validated_files(manifest):
    files = manifest.get("Files")
    if not isinstance(files, list) or not files:
        raise ValueError("Manifest has no files")
    seen = set()
    for entry in files:
        name = entry["FilePath"].replace("\\", "/")
        path = PurePosixPath(name)
        if (
            path.is_absolute()
            or not name
            or any(part in ("", ".", "..") for part in name.split("/"))
            or any(c in name for c in ":\0\r\n")
            or name.casefold() in seen
        ):
            raise ValueError(f"Unsafe or duplicate manifest path: {name!r}")
        seen.add(name.casefold())
        for field, length in (("Sha1", 40), ("Sha256", 64)):
            if not re.fullmatch(rf"[0-9a-fA-F]{{{length}}}", entry[field]):
                raise ValueError(f"Invalid {field} for {name}")
        if type(entry["FileSize"]) is not int or entry["FileSize"] < 0:
            raise ValueError(f"Invalid size for {name}")
        yield path, entry


def download(manifest, directory):
    for path, entry in validated_files(manifest):
        target = directory.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        sha1, sha256 = hashlib.sha1(), hashlib.sha256()
        size = 0
        print(f"Downloading {path}", flush=True)
        with request(f"{ORIGIN}/content/{entry['Sha1']}") as source, target.open("wb") as output:
            while chunk := source.read(1024 * 1024):
                decoded = bytes(
                    value ^ XOR_KEY[(size + index) % 4] for index, value in enumerate(chunk)
                )
                size += len(decoded)
                if size > entry["FileSize"]:
                    raise ValueError(f"Download exceeds declared size: {path}")
                sha1.update(decoded)
                sha256.update(decoded)
                output.write(decoded)
        if (
            size != entry["FileSize"]
            or sha1.hexdigest() != entry["Sha1"].lower()
            or sha256.hexdigest() != entry["Sha256"].lower()
        ):
            raise ValueError(f"Download checksum/size mismatch: {path}")


def next_tag(version, existing):
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"Unexpected game version: {version!r}")
    base = "v" + version
    revisions = [
        int(match[1] or 1)
        for tag in existing
        if (match := re.fullmatch(re.escape(base) + r"(?:-(\d+))?", tag))
    ]
    return base if not revisions else f"{base}-{max(revisions) + 1}"


def update_readme(text, tag, url):
    links = {match[1]: match[0] for match in LINK.finditer(text)}
    label = tag if "-" not in tag else tag.split("-")[0] + "*"
    links[tag] = f"[`{label}`]({url})"
    first = re.search(r"^## Download links for v\d+\s*$", text, re.M)
    if not first:
        raise ValueError("README download section not found")
    footer = text.find("\\* _Silent Update_", first.start())
    if footer == -1:
        raise ValueError("README silent update footer not found")
    groups = {}
    for version, link in links.items():
        parts = tuple(int(n or 1) for n in TAG.fullmatch(version).groups())
        groups.setdefault(parts[0], []).append((parts, link))
    sections = []
    for major, entries in sorted(groups.items()):
        section = "\n".join(link for _, link in sorted(entries))
        sections.append(f"## Download links for v{major}\n\n{section}")
    return text[: first.start()] + "\n\n".join(sections) + "\n\n" + text[footer:]


def gh(*args):
    subprocess.run(["gh", *args], cwd=ROOT, check=True)


def sha256_file(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def manifest_version(manifest):
    version = manifest.get("Version")
    if type(version) is not int or version < 0:
        raise ValueError("Manifest Version must be a nonnegative integer")
    return version


def manifest_date(version):
    with request(f"{ORIGIN}/manifest/{version}", method="HEAD") as response:
        modified = response.headers.get("Last-Modified")
    if not modified:
        raise ValueError(f"Manifest {version} has no Last-Modified header")
    date = parsedate_to_datetime(modified)
    if date.tzinfo is None:
        raise ValueError(f"Manifest {version} has no timezone in Last-Modified")
    return date.astimezone(timezone.utc).strftime("%d/%m/%Y")


def wayback_urls(version, files):
    urls = [f"{ORIGIN}/manifest/current", f"{ORIGIN}/manifest/{version}"]
    hashes = dict.fromkeys(entry["Sha1"].lower() for entry in files)
    for digest in hashes:
        if not re.fullmatch(r"[0-9a-f]{40}", digest):
            raise ValueError("Invalid content SHA-1 for Wayback capture")
        urls.append(f"{ORIGIN}/content/{digest}")
    return urls


def archived_content(url):
    lookup = "https://web.archive.org/cdx/search/cdx?" + urlencode({
        "url": url, "output": "json", "filter": "statuscode:200",
        "fl": "original,timestamp", "limit": "1", "gzip": "false",
    })
    with request(lookup, timeout=20, retry_delays=(5,)) as response:
        result = json.load(response)
    if result == []:
        return None
    if not isinstance(result, list) or result[0] != ["original", "timestamp"]:
        raise RuntimeError(f"Wayback index lookup failed for {url}")
    if len(result) == 1:
        return None
    original, timestamp = result[1]
    if (original not in (url, url.replace("https://", "http://", 1))
            or not isinstance(timestamp, str) or not re.fullmatch(r"\d{14}", timestamp)):
        raise RuntimeError(f"Wayback index returned an invalid capture for {url}")
    return f"https://web.archive.org/web/{timestamp}/{original}"


def save_wayback(version, files=()):
    urls = wayback_urls(version, files)
    access = os.environ.get("IA_ACCESS_KEY")
    secret = os.environ.get("IA_SECRET_KEY")
    if not access or not secret:
        raise ValueError("Set IA_ACCESS_KEY and IA_SECRET_KEY for Wayback captures")
    headers = {
        "Accept": "application/json",
        "Authorization": f"LOW {access}:{secret}",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    cache_path = ROOT / ".wayback.json"
    captures = json.loads(cache_path.read_bytes()) if cache_path.exists() else {}
    for url in urls:
        content = url.startswith(f"{ORIGIN}/content/")
        if content:
            saved = captures.get(url) or archived_content(url)
            if saved:
                captures[url] = saved
                cache_path.write_text(json.dumps(captures, indent=2) + "\n", encoding="utf-8")
                print(f"Wayback: already archived {url}: {saved}", flush=True)
                continue
        with request(
            "https://web.archive.org/save",
            extra_headers=headers,
            data=urlencode({"url": url}).encode(),
            retry_delays=WAYBACK_RETRIES,
            timeout=30,
        ) as response:
            result = json.load(response)
        job = result.get("job_id")
        if not isinstance(job, str) or not job:
            raise RuntimeError(
                f"Wayback did not accept capture for {url}: {result.get('status_ext', 'no job ID')}"
            )
        print(f"Wayback: {url} (job {job})", flush=True)
        saved = wait_wayback(url, job, headers)
        if content:
            captures[url] = saved
            cache_path.write_text(json.dumps(captures, indent=2) + "\n", encoding="utf-8")


def wait_wayback(url, job, headers):
    status_url = f"https://web.archive.org/save/status/{quote(job, safe='')}"
    for attempt in range(30):
        with request(status_url, extra_headers=headers, retry_delays=WAYBACK_RETRIES, timeout=30) as response:
            result = json.load(response)
        if result.get("status") == "success":
            timestamp = result.get("timestamp", "")
            if (
                not isinstance(timestamp, str)
                or not re.fullmatch(r"\d{14}", timestamp)
                or result.get("http_status") != 200
                or result.get("original_url") != url
            ):
                raise RuntimeError(f"Wayback returned an invalid capture for {url}")
            saved = f"https://web.archive.org/web/{timestamp}/{url}"
            print(f"Wayback captured: {saved}", flush=True)
            return saved
        if result.get("status") != "pending":
            raise RuntimeError(
                f"Wayback capture failed for {url}: {result.get('status_ext', 'unknown status')}"
            )
        if attempt < 29:
            time.sleep(30)
    raise TimeoutError(f"Wayback capture still pending: {url}")


def build_assets(game, tag, manifest_bytes):
    work = game.parent
    archive = work / f"ZombsRoyaleio_{tag}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as output:
        for path in sorted(game.rglob("*")):
            if path.is_file():
                output.write(path, path.relative_to(work).as_posix())
    manifest = work / "manifest.json"
    manifest.write_bytes(manifest_bytes)
    checksums = work / "SHA256SUMS"
    checksums.write_text(
        "".join(f"{sha256_file(path)}  {path.name}\n" for path in (archive, manifest)),
        encoding="utf-8",
    )
    return [archive, manifest, checksums]


def publish_release(repo, tag, assets, notes, *, create, latest):
    if create:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        gh(
            "release",
            "create",
            tag,
            "--repo",
            repo,
            "--draft",
            "--title",
            tag,
            "--notes-file",
            str(notes),
            "--target",
            commit,
        )
    # Uploads only target new or resumed drafts.
    gh("release", "upload", tag, *(str(path) for path in assets), "--repo", repo, "--clobber")
    gh("release", "edit", tag, "--repo", repo, "--draft=false", f"--latest={str(latest).lower()}")


def record_archive(manifest, manifest_bytes, tag):
    # Backfills must not replace the latest manifest.
    path = ROOT / "manifest.json"
    if not path.exists() or manifest_version(manifest) >= manifest_version(
        json.loads(path.read_bytes())
    ):
        path.write_bytes(manifest_bytes)
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as stream:
            stream.write(f"tag={tag}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="current")
    parser.add_argument(
        "--repo", default=os.environ.get("GITHUB_REPOSITORY", "zombsroyaleio/windows")
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"current|\d+", args.manifest):
        parser.error("--manifest must be current or a manifest number")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo):
        parser.error("--repo must be owner/repository")
    manifest = get_json(f"{ORIGIN}/manifest/{args.manifest}")
    version = manifest_version(manifest)
    local_manifest = ROOT / "manifest.json"
    if local_manifest.exists():
        archived_version = manifest_version(json.loads(local_manifest.read_bytes()))
        if version == archived_version or (
            args.manifest == "current" and version < archived_version
        ):
            print(f"No update: remote manifest {version}, archived {archived_version}")
            return
    list(validated_files(manifest))
    release_date = manifest_date(version)
    wayback_files = []
    # wayback_files = manifest["Files"]  # Enable individual encrypted-file captures.
    if args.dry_run:
        for url in wayback_urls(version, wayback_files):
            print(f"Dry run: would capture {url} in Wayback")
    else:
        save_wayback(version, wayback_files)
    manifest_bytes = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
    fingerprint = hashlib.sha256(manifest_bytes).hexdigest()
    marker = f"<!-- launcher-manifest-sha256:{fingerprint} -->"
    remote = releases(args.repo)
    matching = [r for r in remote if marker in (r.get("body") or "")]
    if len(matching) > 1:
        raise ValueError("Multiple releases claim this manifest; manual repair required")
    release = matching[0] if matching else None
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    existing = {r["tag_name"] for r in remote} | {m[1] for m in LINK.finditer(text)}
    if release and not release["draft"]:
        tag = release["tag_name"]
        expected = {f"ZombsRoyaleio_{tag}.zip", "manifest.json", "SHA256SUMS"}
        assets = {a["name"]: a for a in release["assets"] if a.get("state") == "uploaded"}
        if not expected <= assets.keys():
            raise ValueError("Published archive is missing assets; manual repair required")
        url = assets[f"ZombsRoyaleio_{tag}.zip"]["browser_download_url"]
        print(f"Already published: {tag}")
        if not args.dry_run:
            readme.write_text(update_readme(text, tag, url), encoding="utf-8")
            record_archive(manifest, manifest_bytes, tag)
        return
    with tempfile.TemporaryDirectory(prefix="zr-archive-") as temporary:
        work = Path(temporary)
        game = work / "ZombsRoyaleio"
        download(manifest, game)
        info, _ = find_version(game)
        if str(info["productName"]).lower().replace(" ", "") not in (
            "zombsroyale",
            "zombsroyale.io",
        ):
            raise ValueError(f"Unexpected product: {info['productName']!r}")
        tag = release["tag_name"] if release else next_tag(info["gameVersion"], existing)
        if not TAG.fullmatch(tag) or tag.split("-")[0] != "v" + info["gameVersion"]:
            raise ValueError("Existing draft tag does not match the downloaded game version")
        asset_name = f"ZombsRoyaleio_{tag}.zip"
        url = f"https://github.com/{args.repo}/releases/download/{quote(tag)}/{asset_name}"
        updated = update_readme(text, tag, url)
        assets = build_assets(game, tag, manifest_bytes)
        print(
            f"Verified {tag}, launcher manifest {manifest['Version']}, Unity {info['unityVersion']}"
        )
        if args.dry_run:
            print("Dry run complete")
            return
        notes = work / "notes.md"
        notes.write_text(
            f"Release Date: {release_date}\n\n{marker}\n",
            encoding="utf-8",
        )
        publish_release(
            args.repo, tag, assets, notes, create=release is None, latest=args.manifest == "current"
        )
        readme.write_text(updated, encoding="utf-8")
        record_archive(manifest, manifest_bytes, tag)
        print(f"Published {url}")


if __name__ == "__main__":
    main()
