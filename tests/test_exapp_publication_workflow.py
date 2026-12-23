"""Static CI contract: only accepted main source can publish GHCR ExApp images."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/publish-exapp-commit-image.yml"


class ExAppPublicationWorkflowTests(unittest.TestCase):
    def test_publisher_requires_green_real_main_appapi_acceptance(self):
        workflow = WORKFLOW.read_text()
        for required in (
            "workflow_run:",
            "Disposable AppAPI Docker ExApp deployment acceptance",
            "types: [completed]",
            "branches: [main]",
            "github.event.workflow_run.conclusion == 'success'",
            "github.event.workflow_run.event == 'push'",
            "github.event.workflow_run.event == 'workflow_dispatch'",
            "github.event.workflow_run.head_branch == 'main'",
            "github.event.workflow_run.head_repository.full_name == github.repository",
            "github.event.workflow_run.head_sha",
            "git merge-base --is-ancestor",
        ):
            with self.subTest(required=required):
                self.assertIn(required, workflow)
        self.assertNotIn("pull_request:", workflow)
        self.assertIn("contents: write", workflow)
        self.assertIn("packages: write", workflow)
        self.assertIn("persist-credentials: false", workflow)

    def test_tag_replacement_is_blocked_and_pulled_digest_is_verified(self):
        workflow = WORKFLOW.read_text()
        for required in (
            'tag="sha-$SOURCE_SHA"',
            "registry_tag_exists",
            "verify_published_identity",
            "refusing to overwrite it",
            'docker push "$image"',
            'docker pull "$IMAGE_REPO:$IMAGE_TAG"',
            'docker pull "$digest_ref"',
            'IMAGE_REPO"] + "@" + os.environ["PUBLISHED_DIGEST"]',
            "org.opencontainers.image.revision",
            "--source-sha",
            "scripts/exapp_build_inputs.py",
            "exapp-release/build-inputs.json",
            "io.github.neup123.exapp.python-lock-sha256",
            "io.github.neup123.exapp.npm-lock-sha256",
            "--digest",
            "actions/upload-artifact@v4",
        ):
            with self.subTest(required=required):
                self.assertIn(required, workflow)

    def test_publisher_attests_exact_pulled_digest_and_immutable_native_bridge(self):
        workflow = WORKFLOW.read_text()
        for required in (
            "id-token: write",
            "attestations: write",
            "artifact-metadata: write",
            "uses: actions/attest@v4",
            "subject-name: ${{ env.IMAGE_REPO }}",
            "subject-digest: ${{ env.PUBLISHED_DIGEST }}",
            "push-to-registry: true",
            "create-storage-record: false",
            "npm ci --no-audit --no-fund && npm test && npm run build",
            "bridge/templates bridge/l10n bridge/img bundle/downloader_bridge/",
        ):
            with self.subTest(required=required):
                self.assertIn(required, workflow)
        self.assertNotIn("npm install", workflow)
        self.assertLess(workflow.index('echo "PUBLISHED_DIGEST=$digest"'),
                        workflow.index("uses: actions/attest@v4"))
        self.assertLess(workflow.index("uses: actions/attest@v4"),
                        workflow.index("gh release create"))

    def test_source_bundle_is_uploaded_before_versioned_release_guard(self):
        workflow = WORKFLOW.read_text()
        package = workflow.index("name: Package matching source-SHA deployment bundle")
        upload = workflow.index("uses: actions/upload-artifact@v4")
        guard = workflow.index('gh release view "v$version"')
        self.assertLess(workflow.index("name: Build native bridge from the same accepted source"), package)
        self.assertLess(package, upload)
        self.assertLess(upload, guard)
        self.assertIn("appinfo/info.xml exapp-release/downloader-bridge-0.5.5.zip", workflow)
        self.assertEqual(workflow.count("zip -q -r"), 1)

    def test_source_bundle_packaging_shell_includes_matching_bridge_and_checksums(self):
        workflow = WORKFLOW.read_text()
        step = workflow.split("name: Package matching source-SHA deployment bundle", 1)[1]
        shell = step.split("          set -euo pipefail\n", 1)[1].split("\n      - uses:", 1)[0]
        shell = "set -euo pipefail\n" + "\n".join(line[10:] for line in shell.splitlines())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in (
                "bridge/appinfo/info.xml", "bridge/lib/AppInfo/Application.php",
                "bridge/js/bridge.js", "bridge/templates/example.php",
                "bridge/l10n/he.json", "bridge/img/app.svg", "bridge/README.md", "bridge/LICENSE",
                "exapp-release/info.xml", "exapp-release/image-provenance.json",
                "exapp-release/build-inputs.json",
            ):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(relative, encoding="utf-8")
            subprocess.run(["bash", "-c", shell], cwd=root, check=True, capture_output=True)
            out = root / "exapp-release"
            archive = out / "downloader-bridge-0.5.5.zip"
            with zipfile.ZipFile(archive) as bridge:
                for relative in ("appinfo/info.xml", "lib/AppInfo/Application.php", "js/bridge.js",
                                 "templates/example.php", "l10n/he.json", "img/app.svg", "README.md", "LICENSE"):
                    self.assertEqual(bridge.read("downloader_bridge/" + relative),
                                     ("bridge/" + relative).encode())
            subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=out, check=True, capture_output=True)
            archive.write_bytes(b"corrupted")
            self.assertNotEqual(subprocess.run(["sha256sum", "-c", "SHA256SUMS"],
                                               cwd=out, capture_output=True).returncode, 0)

    def test_synchronized_main_requires_successful_explicit_appapi_gate(self):
        publisher = WORKFLOW.read_text()
        sync = (ROOT / ".github/workflows/bootstrap-upstream.yml").read_text()
        self.assertIn("github.event.workflow_run.conclusion == 'success'", publisher)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", publisher)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", publisher)
        self.assertIn("github.event.workflow_run.event == 'workflow_dispatch'", publisher)
        self.assertIn("git merge-base --is-ancestor", publisher)
        self.assertIn('gh workflow run appapi-docker-deploy-e2e.yml --repo "$GITHUB_REPOSITORY" --ref main', sync)
        self.assertIn('gh workflow view appapi-docker-deploy-e2e.yml --repo "$GITHUB_REPOSITORY"', sync)
        self.assertIn('if [[ "${GITHUB_REPOSITORY:-}" != "Neup123/downloader-server-nextcloud" ]]', sync)
        self.assertNotIn("gh workflow run appapi-docker-deploy-e2e.yml --ref main", sync)
        self.assertIn("git ls-remote origin refs/heads/main", sync)
        self.assertNotIn("pull_request:", publisher)

    def test_release_changes_retrigger_disposable_ci_acceptance(self):
        workflow = (ROOT / ".github/workflows/appapi-docker-deploy-e2e.yml").read_text()
        build = (ROOT / ".github/workflows/nextcloud-exapp-build.yml").read_text()
        # The real AppAPI gate is intentionally unfiltered on main; the
        # independent build/security workflow retains its explicit paths.
        push = workflow.split("\n  push:\n", 1)[1].split("\n  pull_request:\n", 1)[0]
        self.assertIn("branches: [main]", push)
        self.assertNotIn("paths:", push)
        self.assertNotIn("paths-ignore:", push)
        for source in (build,):
            self.assertIn('"scripts/exapp_registry_guard.sh"', source)
            self.assertIn('"tests/test_nextcloud_registry_guard.py"', source)
            self.assertIn('"scripts/exapp_build_inputs.py"', source)
            self.assertIn('"tests/test_exapp_build_inputs.py"', source)
            self.assertIn('".github/workflows/publish-exapp-commit-image.yml"', source)
            self.assertIn('"scripts/exapp_release_manifest.py"', source)
            self.assertIn('"tests/test_exapp_publication_workflow.py"', source)


if __name__ == "__main__":
    unittest.main()
