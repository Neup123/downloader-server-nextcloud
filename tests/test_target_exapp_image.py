"""Release manifest, OCI digest and running-container reconciliation tests."""
from __future__ import annotations

import json
import io
import tempfile
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from scripts.verify_deployed_exapp import (
    ImageVerificationError, image_from_manifest, publisher_digest, reconciliation, main,
)

ROOT = Path(__file__).resolve().parents[1]
RELEASE = (ROOT / "appinfo/info.xml").read_bytes()
SHA = "a" * 40
IMAGE_ID = "sha256:" + "b" * 64
DIGEST = "sha256:" + "c" * 64
REF = "ghcr.io/neup123/downloader-server-nextcloud@" + DIGEST


class TargetExappImageTests(unittest.TestCase):
    def test_manifest_is_from_expected_registry(self):
        image, version, tag = image_from_manifest(RELEASE)
        self.assertEqual(image, "ghcr.io/neup123/downloader-server-nextcloud:0.5.3")
        self.assertEqual(version, "0.5.3")
        self.assertEqual(tag, "0.5.3")
        for invalid in (
            RELEASE.replace(b"ghcr.io", b"badreg", 1),
            RELEASE.replace(b"neup123/downloader-server-nextcloud",
                            b"someone-else/my-container", 1),
            RELEASE.replace(b"<image-tag>0.5.3</image-tag>",
                            b"<image-tag>latest</image-tag>"),
        ):
            with self.subTest(invalid=invalid[:90]), self.assertRaises(ImageVerificationError):
                image_from_manifest(invalid)

    def test_running_image_digest_and_source_must_all_match(self):
        calls = []
        def docker_mock(args):
            calls.append(args)
            arguments = " ".join(args)
            if "{{.Id}}" in arguments:
                return IMAGE_ID
            if "{{.Image}}" in arguments:
                return IMAGE_ID
            if "org.opencontainers.image.revision" in arguments:
                return SHA
            if "RepoDigests" in arguments:
                return json.dumps([REF])
            raise AssertionError(args)

        with patch("scripts.verify_deployed_exapp.docker_field", side_effect=docker_mock):
            result = reconciliation(RELEASE, "nc_app_downloader-server-nextcloud", SHA, REF)
        self.assertTrue(result["matches_expected_publisher_digest"])
        self.assertEqual(result["deployed_image_digest"], REF)
        self.assertTrue(result["target_image_reconciled"])
        self.assertFalse(result["appapi_native_digest_pinned"])
        self.assertEqual(len(calls), 4)
        # Once the tag is resolved, all identity evidence must come from the
        # immutable image ID rather than a potentially reassigned tag.
        self.assertEqual(calls[2][2], IMAGE_ID)
        self.assertEqual(calls[3][2], IMAGE_ID)

    def test_wrong_image_or_source_fails_closed(self):
        for payloads in (
            [IMAGE_ID, "sha256:" + "1" * 64, SHA, json.dumps([REF])],
            ["sha256:invalid", "sha256:invalid", SHA, json.dumps([REF])],
            [IMAGE_ID, IMAGE_ID, "d" * 40, json.dumps([REF])],
            [IMAGE_ID, IMAGE_ID, SHA, json.dumps([])],
        ):
            with self.subTest(payloads=payloads), patch(
                "scripts.verify_deployed_exapp.docker_field", side_effect=payloads
            ):
                with self.assertRaises(ImageVerificationError):
                    reconciliation(RELEASE, "nc_app_downloader-server-nextcloud", SHA)

    def test_publisher_digest_mismatch_fails_closed(self):
        with patch("scripts.verify_deployed_exapp.docker_field",
                   side_effect=[IMAGE_ID, IMAGE_ID, SHA, json.dumps([REF])]):
            with self.assertRaisesRegex(ImageVerificationError, "differs from"):
                reconciliation(RELEASE, "nc_app_downloader-server-nextcloud", SHA,
                               "ghcr.io/neup123/downloader-server-nextcloud@sha256:" + "f" * 64)

    def test_publisher_provenance_binds_exact_manifest(self):
        from scripts.exapp_release_manifest import render_release
        manifest, record = render_release(RELEASE, SHA, DIGEST)
        self.assertEqual(publisher_digest(manifest, json.dumps(record).encode(), SHA), REF)
        for key, value in (
            ("source_commit", "f" * 40),
            ("container_image_tag", "wrong"),
            ("appapi_manifest_image_tag", "wrong"),
            ("appapi_manifest_sha256", "0" * 64),
            ("appapi_manifest_digest_pinned", True),
            ("container_image_digest", "sha256:" + "c" * 64),
        ):
            with self.subTest(key=key), self.assertRaises(ImageVerificationError):
                publisher_digest(manifest, json.dumps({**record, key: value}).encode(), SHA)
        with self.assertRaises(ImageVerificationError):
            publisher_digest(manifest + b"\n", json.dumps(record).encode(), SHA)
        with self.assertRaises(ImageVerificationError):
            publisher_digest(manifest, b"[]", SHA)

    def test_cli_provenance_validates_before_docker_inspection(self):
        from scripts.exapp_release_manifest import render_release
        manifest, record = render_release(RELEASE, SHA, DIGEST)
        with tempfile.TemporaryDirectory() as directory:
            xml = Path(directory) / "info.xml"
            provenance = Path(directory) / "image-provenance.json"
            xml.write_bytes(manifest)
            provenance.write_text(json.dumps(record), encoding="utf-8")
            args = ["--manifest", str(xml), "--expected-source", SHA,
                    "--provenance", str(provenance)]
            with patch("scripts.verify_deployed_exapp.docker_field",
                       side_effect=[IMAGE_ID, IMAGE_ID, SHA, json.dumps([REF])]), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(args), 0)
                self.assertTrue(json.loads(output.getvalue())["matches_expected_publisher_digest"])
            xml.write_bytes(manifest + b"\n")
            with patch("scripts.verify_deployed_exapp.docker_field") as docker, redirect_stderr(io.StringIO()):
                self.assertEqual(main(args), 1)
                docker.assert_not_called()

    def test_source_sha_and_container_name_are_strict(self):
        for invalid in ("abc", "A" * 40, "a" * 41, "a" * 40 + "\n"):
            with self.subTest(invalid=invalid), self.assertRaises(ImageVerificationError):
                reconciliation(RELEASE, "nc_app_downloader-server-nextcloud", invalid)
        with self.assertRaises(ImageVerificationError):
            reconciliation(RELEASE, "../other-container", SHA)


if __name__ == "__main__":
    unittest.main()
