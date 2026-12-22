"""Read-only target report composes existing checks without claiming ExApp readiness."""
from __future__ import annotations

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from scripts.appapi_readiness import ReadinessError
from scripts.target_readiness import collect_target_report, main


APPAPI = {
    "nextcloud": {"version": "35.0.2", "maintenance": False},
    "appapi": {"enabled": True, "version": "4.0"},
    "deploy_daemon": {
        "list_command": "succeeded",
        "registration": "present (1 entries; details withheld)",
        "test_deploy": "not tested; requires an administrator",
    },
}
WEBDAV = {
    "nextcloud": {"version": "35.0.2", "maintenance": False},
    "webdav_read": "passed",
    "destination_folder": "Downloader",
    "webdav_write": "not tested",
}


class CombinedTargetReadinessTests(unittest.TestCase):
    @patch("scripts.target_readiness.run_preflight", return_value=WEBDAV)
    @patch("scripts.target_readiness.run_readiness", return_value=APPAPI)
    def test_readonly_default_never_requests_upload_or_test_deploy(self, appapi, dav):
        report = collect_target_report(["docker", "exec", "nc", "php", "occ"], object(), folder="Downloader")
        dav.assert_called_once()
        self.assertFalse(dav.call_args.kwargs["write_test"])
        appapi.assert_called_once()
        self.assertIn("not verified", report["release_gate"]["webdav_delivery"])
        self.assertIn("unverified", report["release_gate"]["exapp_ready"])
        self.assertNotIn("password", json.dumps(report).lower().replace("app_password", ""))
        self.assertEqual(report["webdav"]["destination_folder"], "Downloader")

    @patch("scripts.target_readiness.run_preflight")
    @patch("scripts.target_readiness.run_readiness", return_value=APPAPI)
    def test_explicit_write_test_reports_verified_readback_but_no_exapp_approval(self, appapi, dav):
        dav.return_value = WEBDAV
        client = Mock()
        client.verify_read_access.return_value = "https://cloud.example/dav/Downloader"
        client.verify_write.return_value = {"sha256_verified": True, "cleaned_up": True, "size_bytes": 32}
        report = collect_target_report(["php", "occ"], client, write_test=True)
        self.assertFalse(dav.call_args.kwargs["write_test"])
        client.verify_write.assert_called_once_with(client.verify_read_access.return_value)
        self.assertEqual(report["release_gate"]["webdav_delivery"], "verified on actual target")
        self.assertIn("not verified", report["release_gate"]["appapi_test_deploy"])

    @patch("scripts.target_readiness.run_preflight")
    @patch("scripts.target_readiness.run_readiness", return_value=APPAPI)
    def test_mismatched_webdav_origin_fails_closed(self, appapi, dav):
        dav.return_value = {
            **WEBDAV,
            "nextcloud": {"version": "34.0.0", "maintenance": False},
        }
        client = Mock()
        with self.assertRaisesRegex(ReadinessError, "different Nextcloud versions"):
            collect_target_report(["php", "occ"], client, write_test=True)
        self.assertFalse(dav.call_args.kwargs["write_test"])
        client.verify_write.assert_not_called()

    @patch("scripts.target_readiness.run_preflight")
    @patch("scripts.target_readiness.run_readiness")
    def test_unknown_versions_cannot_establish_target_consistency(self, appapi, dav):
        for version in ("unknown", "", None):
            with self.subTest(version=version):
                appapi.return_value = {**APPAPI, "nextcloud": {"version": version, "maintenance": False}}
                dav.return_value = {**WEBDAV, "nextcloud": {"version": version, "maintenance": False}}
                with self.assertRaisesRegex(ReadinessError, "version consistency"):
                    collect_target_report(["php", "occ"], object())

    @patch("scripts.target_readiness.run_preflight")
    @patch("scripts.target_readiness.run_readiness", return_value=APPAPI)
    def test_http_maintenance_is_not_hidden_by_occ_report(self, appapi, dav):
        dav.return_value = {**WEBDAV, "nextcloud": {"version": "35.0.2", "maintenance": True}}
        report = collect_target_report(["php", "occ"], object())
        self.assertTrue(report["nextcloud"]["maintenance"])
        self.assertTrue(report["release_gate"]["production_maintenance"])

    @patch("scripts.target_readiness.run_preflight")
    @patch("scripts.target_readiness.run_readiness")
    def test_either_maintenance_signal_prevents_write(self, appapi, dav):
        for occ_maintenance, http_maintenance in ((True, False), (False, True)):
            with self.subTest(occ=occ_maintenance, http=http_maintenance):
                appapi.return_value = {**APPAPI, "nextcloud": {"version": "35.0.2", "maintenance": occ_maintenance}}
                dav.return_value = {**WEBDAV, "nextcloud": {"version": "35.0.2", "maintenance": http_maintenance}}
                client = Mock()
                with self.assertRaisesRegex(ReadinessError, "maintenance"):
                    collect_target_report(["php", "occ"], client, write_test=True)
                self.assertFalse(dav.call_args.kwargs["write_test"])
                client.verify_write.assert_not_called()

    @patch.dict(os.environ, {"NEXTCLOUD_APP_PASSWORD": "very-secret-app-password"})
    @patch("scripts.target_readiness.PreflightClient")
    @patch("scripts.target_readiness.collect_target_report")
    def test_cli_never_echoes_app_password(self, collect, client):
        collect.return_value = {
            "release_gate": {"exapp_ready": "unverified"},
            "nextcloud": {"version": "35.0.2"},
        }
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = main([
                "--container", "nextcloud-aio-nextcloud",
                "--url", "https://cloud.example",
                "--username", "operator",
                "--folder", "Downloader",
            ])
        self.assertEqual(code, 0)
        self.assertNotIn("very-secret-app-password", stream.getvalue())
        client.assert_called_once_with("https://cloud.example", "operator", "very-secret-app-password", allow_http=False)
        self.assertFalse(collect.call_args.kwargs["write_test"])


if __name__ == "__main__":
    unittest.main()
