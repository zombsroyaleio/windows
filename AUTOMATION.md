# Automation

`Archive Windows game` checks the launcher manifest twice an hour. Push the workflow
to the default branch and add these Actions secrets from your
[Internet Archive account](https://archive.org/account/s3.php):

- `IA_ACCESS_KEY`
- `IA_SECRET_KEY`

To publish releases as `zombsroyaleio`, add an `ARCHIVE_TOKEN` Actions secret with
a fine-grained personal access token from that account. Limit it to this repository
with **Contents: read and write**. The workflow checks the token's account before
using it. Without this secret, releases use `GITHUB_TOKEN` and appear under the
Actions bot. Repository commits use the configured `zombsroyaleio` identity;
the Actions token needs permission to push to the default branch.

Run the workflow manually with `dry_run` checked to test downloads without
publishing or submitting Wayback captures. `manifest` accepts `current` or a
launcher manifest number for backfills.

For each new build, the script:

1. Saves `/asset/manifest/current` and `/asset/manifest/<version>` to Wayback,
   waiting for both captures to finish.
2. Downloads and decodes the files, verifies sizes and hashes, and reads the game
   version with `versionfinder.py`.
3. Publishes a ZIP, `manifest.json`, and `SHA256SUMS` as a GitHub release.
4. Commits the README and root `manifest.json` under the release tag, e.g. `v6.0.7`.

The root manifest tracks the latest archived build; older backfills leave it
alone. Git history retains previous manifests. Repeated game versions get `-2`,
`-3`, etc. Old manual releases have no manifest fingerprint, so the first run may
create a suffixed release for a version already listed.

Release notes use `Release Date: DD/MM/YYYY`, taken from the numbered manifest's
HTTP `Last-Modified` header in UTC. A hidden manifest fingerprint supports retries.

Failures stop the run without advancing the root manifest. Reruns retry Wayback
captures, resume draft uploads, and repair the README if publication succeeded
but the commit failed. Capture links appear in the logs. `/current` reflects the
build live when Wayback fetches it, including during backfills.

Individual encrypted-file captures are commented out in `archive.py`.
The capture-reuse helpers and cache remain available if file captures are enabled again.

Wayback requests time out after 30 seconds and retry after 15, 30, then 60 seconds.
Status polls wait 30 seconds; rate limits can request a longer pause. The job has
a 45-minute limit. Retry messages and skipped URLs appear in the logs.

Local checks use Python 3.12 or later:

```sh
python -m unittest discover -b -s scripts -p 'test_*.py'
python scripts/archive.py --dry-run
```
