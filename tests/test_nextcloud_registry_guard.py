"""Exercise the actual publisher guard with fake CLI responses; no registry writes."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "scripts/exapp_registry_guard.sh"
REPO = "ghcr.io/neup123/downloader-server-nextcloud"
SOURCE = "a" * 40
IMAGE = REPO + ":sha-" + SOURCE
CONFIG = "sha256:" + "b" * 64
DIGEST = "sha256:" + "c" * 64
REF = REPO + "@" + DIGEST
OTHER = "sha256:" + "d" * 64


class RegistryGuardTests(unittest.TestCase):
    def run_guard(self, command, **overrides):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            docker = root / "docker"
            docker.write_text("""#!/bin/bash
case "$1 $2" in
  'manifest inspect')
    if [[ "$EXISTS" == yes ]]; then exit 0; fi
    printf '%s\\n' "$REGISTRY_ERROR" >&2
    exit 1 ;;
  'image inspect')
    if [[ "${*: -1}" == *"@"* ]]; then echo "$DIGEST_ID"; else echo "$TAG_ID"; fi ;;
  'buildx imagetools')
    printf '{"digest":"%s"}\\n' "$REMOTE_DIGEST" ;;
  *) exit 88 ;;
esac
""")
            gh = root / "gh"
            gh.write_text("""#!/bin/bash
printf '%s\\n' "$*" >> "$CALLS"
exit "$GH_EXIT"
""")
            for path in (docker, gh):
                path.chmod(0o755)
            calls = root / "calls"
            env = dict(os.environ, PATH=str(root)+os.pathsep+os.environ["PATH"],
                       IMAGE_REPO=REPO, GITHUB_REPOSITORY="Neup123/downloader-server-nextcloud",
                       IMAGE=IMAGE, REF=REF, CONFIG=CONFIG, SOURCE=SOURCE, CREATED="true",
                       TAG_ID=CONFIG, DIGEST_ID=CONFIG, REMOTE_DIGEST=DIGEST,
                       EXISTS="yes", REGISTRY_ERROR="", GH_EXIT="0", CALLS=str(calls))
            env.update(overrides)
            result = subprocess.run(
                ["bash", "-ec", 'source "$1"; ' + command, "guard", str(GUARD)],
                env=env, text=True, capture_output=True, check=False,
            )
            return result, calls.read_text() if calls.exists() else ""

    def test_existing_missing_and_unknown_tag_results(self):
        command = 'if registry_tag_exists "$IMAGE"; then echo present; else echo absent; fi'
        self.assertIn("present", self.run_guard(command)[0].stdout)
        missing, _ = self.run_guard(command, EXISTS="no", REGISTRY_ERROR="no such manifest: " + IMAGE)
        self.assertEqual(missing.returncode, 0)
        self.assertIn("absent", missing.stdout)
        for error in ("unauthorized", "connection reset", "rate limited", ""):
            failure, _ = self.run_guard(command, EXISTS="no", REGISTRY_ERROR=error)
            self.assertNotEqual(failure.returncode, 0)
            self.assertNotIn("absent", failure.stdout)

    def test_new_publication_requires_exact_local_and_remote_identity(self):
        command = 'verify_published_identity "$IMAGE" "$REF" "$CONFIG" "$CREATED" "$SOURCE"'
        good, calls = self.run_guard(command)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(calls, "")
        for override in ({"TAG_ID": OTHER}, {"DIGEST_ID": OTHER},
                         {"TAG_ID": OTHER, "DIGEST_ID": OTHER}, {"REMOTE_DIGEST": OTHER}):
            self.assertNotEqual(self.run_guard(command, **override)[0].returncode, 0)

    def test_existing_image_requires_prior_attestation_never_fresh_build_labels(self):
        command = 'verify_published_identity "$IMAGE" "$REF" "$CONFIG" "$CREATED" "$SOURCE"'
        result, calls = self.run_guard(command, CREATED="false", TAG_ID=OTHER, DIGEST_ID=OTHER)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--signer-workflow Neup123/downloader-server-nextcloud/.github/workflows/publish-exapp-commit-image.yml", calls)
        self.assertIn("--source-digest " + SOURCE, calls)
        self.assertIn("--source-ref refs/heads/main", calls)
        self.assertIn("oci://" + REF, calls)
        self.assertNotEqual(self.run_guard(command, CREATED="false", GH_EXIT="1")[0].returncode, 0)

    def test_version_tag_compares_registry_digest(self):
        command = 'require_registry_digest "$IMAGE" "$REF"'
        self.assertEqual(self.run_guard(command)[0].returncode, 0)
        self.assertNotEqual(self.run_guard(command, REMOTE_DIGEST=OTHER)[0].returncode, 0)

    def test_workflow_attestation_only_for_new_verified_publication(self):
        workflow = (ROOT / ".github/workflows/publish-exapp-commit-image.yml").read_text()
        self.assertLess(workflow.index("verify_published_identity"), workflow.index("uses: actions/attest@v4"))
        self.assertIn("if: env.PUBLISH_CREATED == 'true'", workflow)
        self.assertIn("github.event.workflow_run.head_sha == github.sha", workflow)
        self.assertIn('test "$SOURCE_SHA" = "$GITHUB_SHA"', workflow)
        self.assertIn('require_registry_digest "$IMAGE_REPO:$version" "$IMAGE_REPO@$PUBLISHED_DIGEST"', workflow)
        self.assertIn('docker tag "$IMAGE_REPO@$PUBLISHED_DIGEST"', workflow)


if __name__ == "__main__":
    unittest.main()
