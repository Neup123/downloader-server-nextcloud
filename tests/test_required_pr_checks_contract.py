"""Static contract for the required PR check contexts documented by issue #195.

This verifies workflow wiring only. It does not create or prove a GitHub ruleset.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    ".github/workflows/nextcloud-preflight.yml": "unittest",
    ".github/workflows/live-nextcloud-preflight.yml": "preflight-acceptance",
    ".github/workflows/appapi-docker-deploy-e2e.yml": "docker-deploy",
    ".github/workflows/bridge-package.yml": "package",
    ".github/workflows/nextcloud-exapp-build.yml": "build-exapp",
}


class RequiredPullRequestChecksContract(unittest.TestCase):
    def test_each_required_context_is_a_job_on_pull_requests_to_main(self):
        for relative, context in REQUIRED.items():
            with self.subTest(workflow=relative, context=context):
                source = (ROOT / relative).read_text(encoding="utf-8")
                self.assertRegex(source, rf"(?m)^  {re.escape(context)}:\s*$")
                trigger = re.search(
                    r"(?ms)^  pull_request:\s*\n(?P<body>(?:^    .*\n|^\n)*)",
                    source,
                )
                self.assertIsNotNone(trigger, "missing pull_request trigger")
                branch_line = re.search(r"(?m)^    branches:\\s*\\[([^]]+)\\]\\s*$", trigger.group("body"))
                self.assertIsNotNone(branch_line, "missing pull_request branch filter")
                branches = {value.strip().strip("\\\"'") for value in branch_line.group(1).split(",")}
                self.assertIn("main", branches, "pull_request trigger must include main")

    def test_required_context_names_match_the_rollout_document(self):
        rollout = (ROOT / "docs/protected-main-rollout.md").read_text(encoding="utf-8")
        for context in REQUIRED.values():
            with self.subTest(context=context):
                self.assertIn(context, rollout)


if __name__ == "__main__":
    unittest.main()
