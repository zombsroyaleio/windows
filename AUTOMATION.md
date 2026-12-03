# Automation

`Archive Windows game` checks the launcher manifest twice an hour. Push the workflow
to the default branch and add these Actions secrets from your
[Internet Archive account](https://archive.org/account/s3.php):

- `IA_ACCESS_KEY`
- `IA_SECRET_KEY`

GitHub releases and commits use `GITHUB_TOKEN`. The Actions bot needs permission
to push to the default branch.

Run the workflow manually with `dry_run` checked to test downloads without
publishing or submitting Wayback captures. `manifest` accepts `current` or a
launcher manifest number for backfills.

For each new build, the script:

1. Saves both manifest URLs and each unique encrypted `/asset/content/<Sha1>`
   URL to Wayback, waiting for each capture to finish.
2. Downloads and decodes the files, verifies sizes and hashes, and reads the game
   version with `versionfinder.py`.
3. Publishes a ZIP, `manifest.json`, and `SHA256SUMS` as a GitHub release.
4. Commits the README and root `manifest.json` under the release tag, e.g. `v6.0.7`.

The root manifest tracks the latest archived build; older backfills leave it
alone. Git history retains previous manifests. Repeated game versions get `-2`,
`-3`, etc. Old manual releases have no manifest fingerprint, so the first run may
create a suffixed release for a version already listed.

Failures stop the run without advancing the root manifest. Reruns retry Wayback
captures, resume draft uploads, and repair the README if publication succeeded
but the commit failed. Capture links appear in the logs. `/current` reflects the
build live when Wayback fetches it, including during backfills.

Content URLs with a successful Wayback capture are skipped. The script checks
its saved capture record first, then Wayback's CDX index for successful captures. GitHub Actions
caches confirmed captures even after a failed run, so retries keep their progress.
Lookup errors fail the run rather than submitting possible duplicate captures.
Both manifest URLs are still submitted for each new build.

Wayback requests time out after 30 seconds and retry after 15, 30, then 60 seconds.
Status polls wait 30 seconds; rate limits can request a longer pause. The job has
a 45-minute limit. Retry messages and skipped URLs appear in the logs.

Local checks use Python 3.12 or later:

```sh
python -m unittest discover -b -s scripts -p 'test_*.py'
python scripts/archive.py --dry-run
```
