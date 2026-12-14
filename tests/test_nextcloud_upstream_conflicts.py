"""Safety contract for the fail-closed upstream merge conflict policy."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from scripts.resolve_upstream_conflicts import (
    CORE_TEST_ONLY, DOWNSTREAM, UPSTREAM, main, plan_conflicts,
)


class ResolverPolicyTests(unittest.TestCase):
    def test_only_exact_audited_paths_are_allowed(self):
        paths = sorted(DOWNSTREAM | CORE_TEST_ONLY | UPSTREAM)
        result = plan_conflicts(paths)
        self.assertEqual(result.keys(), set(paths))
        self.assertTrue(all(result[p] == "ours" for p in DOWNSTREAM))
        self.assertTrue(all(result[p] == "theirs" for p in CORE_TEST_ONLY))
        self.assertTrue(all(result[p] == "theirs" for p in UPSTREAM))
        self.assertIn(".github/workflows/pinned-engine-updates.yml", CORE_TEST_ONLY)
        self.assertIn(".github/workflows/release-v0.3.1.yml", CORE_TEST_ONLY)
        self.assertIn(".github/workflows/egress-guard-e2e.yml", CORE_TEST_ONLY)
        self.assertIn(".github/workflows/manual-p2-site-webdav.yml", CORE_TEST_ONLY)
        self.assertEqual(plan_conflicts([".github/workflows/manual-commons-webdav.yml"]),
                         {".github/workflows/manual-commons-webdav.yml": "theirs"})
        with self.assertRaises(ValueError):
            plan_conflicts([".github/workflows/manual-commons-webdav-copy.yml"])
        self.assertEqual(plan_conflicts([".github/workflows/pyload-candidate.yml"]),
                         {".github/workflows/pyload-candidate.yml": "theirs"})
        with self.assertRaises(ValueError):
            plan_conflicts([".github/workflows/pyload-candidate-copy.yml"])
        self.assertNotIn(".github/workflows/pinned-engine-updates-copy.yml", CORE_TEST_ONLY)
        self.assertEqual(UPSTREAM, frozenset({
            "web/package-lock.json",
        }))

    def test_new_conflict_classes_have_audited_resolution_sides(self):
        # Temporary upstream workflow checkout is removed again by the
        # sync workflow before commit; deleted Nextcloud-owned files stay deleted.
        self.assertEqual(plan_conflicts([
            ".github/workflows/release-v0.3.1.yml",
            ".github/workflows/pinned-engine-updates.yml",
            "web/package.json", "web/package-lock.json", "web/vite.config.ts",
            "README.md", "web/src/App.tsx", "docs/protected-main-rollout.md",
        ]), {
            ".github/workflows/release-v0.3.1.yml": "theirs",
            ".github/workflows/pinned-engine-updates.yml": "theirs",
            "web/package.json": "ours",
            "web/package-lock.json": "theirs",
            "web/vite.config.ts": "ours",
            "README.md": "ours",
            "docs/protected-main-rollout.md": "ours",
            "web/src/App.tsx": "ours",
        })

    def test_unknown_conflicts_are_rejected_without_partial_resolution(self):
        for path in (
            "app/main.py",
            "web/other-build-file.ts",
            ".github/workflows/release-v0.3.1-copy.yml",
            ".github/workflows/pinned-engine-updates-copy.yml",
            "scripts/cleanup_merged_branches.py.bak",
            "../README.md",
            "README.md/extra",
            "docs/protected-main-rollout-copy.md",
            "tests/test_cleanup_equivalent_branches.py ",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                plan_conflicts(["README.md", path])

    def test_empty_and_unexpected_conflict_sets_fail_closed(self):
        with self.assertRaises(ValueError):
            plan_conflicts([])
        with self.assertRaisesRegex(ValueError, "Unexpected upstream"):
            plan_conflicts(["some-new-file.txt"])

    def test_unexpected_conflicts_cause_zero_writes(self):
        # Mock Git output only: an unexpected path must be rejected before
        # checkout, rm, or add is invoked.
        with patch("scripts.resolve_upstream_conflicts.git", side_effect=[
            b"upstream-sha\n", b"app/main.py\0README.md\0",
        ]), patch("scripts.resolve_upstream_conflicts.subprocess.check_call") as writer:
            with self.assertRaises(ValueError):
                main()
            writer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
