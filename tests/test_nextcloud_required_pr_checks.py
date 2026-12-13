"""Check that the documented required statuses run on every PR to main."""
from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
REQUIRED_JOBS = {
    "nextcloud-preflight.yml": "unittest",
    "live-nextcloud-preflight.yml": "preflight-acceptance",
    "appapi-docker-deploy-e2e.yml": "docker-deploy",
    "bridge-package.yml": "package",
    "nextcloud-exapp-build.yml": "build-exapp",
}


class NextcloudRequiredPullRequestChecksTests(unittest.TestCase):
    def test_required_workflows_run_for_all_pull_requests_to_main(self):
        for workflow_name, job_id in REQUIRED_JOBS.items():
            with self.subTest(workflow=workflow_name, job=job_id):
                source = ROOT / ".github/workflows" / workflow_name
                # Preserve GitHub Actions' literal "on" key instead of the
                # YAML 1.1 boolean interpretation from SafeLoader.
                workflow = yaml.load(source.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
                pull_request = workflow["on"]["pull_request"]
                self.assertIn("main", pull_request["branches"])
                for filter_name in ("paths", "paths-ignore", "branches-ignore", "types"):
                    self.assertNotIn(filter_name, pull_request)
                job = workflow["jobs"][job_id]
                self.assertEqual(job.get("name", job_id), job_id)
                self.assertNotIn("if", job)

    def test_rollout_documents_every_required_status(self):
        rollout = (ROOT / "docs/protected-main-rollout.md").read_text(encoding="utf-8")
        for job_id in REQUIRED_JOBS.values():
            with self.subTest(job=job_id):
                self.assertIn(job_id, rollout)
