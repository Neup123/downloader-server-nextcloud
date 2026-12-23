# Downloader Server Nextcloud ExApp — image provenance

The released AppAPI manifest uses the pullable image `ghcr.io/neup123/downloader-server-nextcloud:0.1.0`. The separately published `sha-<commit>` tags remain available for per-commit diagnostics. Release v0.1.0 is a first installable baseline; real-target installation is not asserted without operator checks.

## How images are published

A successful **push to `main`** which triggers
`Disposable AppAPI Docker ExApp deployment acceptance` can publish a Docker
image *only after that workflow succeeds*. The publishing workflow checks that
the triggering event was a push to this same repository's `main` branch,
checks out the exact accepted source commit, verifies that commit is still
reachable from `main`, builds the standalone ExApp image, and verifies its
importable bridge and frontend assets.

The image reference is `ghcr.io/neup123/downloader-server-nextcloud:sha-<40-char-commit>`.
The publisher never overwrites a pre-existing SHA tag. It pulls the tagged
image back from GHCR, validates its source-revision label, resolves the
registry OCI digest, then pulls that digest to verify the actual published
binary's source identity. The workflow artifact named
`downloader-exapp-provenance-<commit>` contains:

- `info.xml`: an AppAPI manifest targeting the exact source-commit tag;
- `image-provenance.json`: the source SHA, tag, digest-addressed OCI image
  reference and XML SHA-256 checksum.

The GitHub Actions `GITHUB_TOKEN` needs `packages: write` access to the
repository's GHCR package. If an existing GHCR package is unlinked from this
repository, GitHub may reject the upload; **do not bypass** it by inserting a
personal access token into source code. Use GitHub package access settings.

The two ExApp base images are **OCI digest-pinned** and runtime Python
dependencies are exact-version pinned with a separately reviewed SHA-256 wheel
hash allowlist. Production image builds fail if pip downloads a wheel whose
hash is absent or altered. Node packages use the checked-in npm lock.
The release provenance records both exact Python lock digests plus the npm
lock digest. This does **not** establish bit-for-bit reproducible images
across hosts, architectures or external package-index changes; apt and
compiler/build inputs still need platform-specific verification. Use the
published OCI digest to identify and independently inspect the artifact.

To change Python dependencies, update `requirements.lock`, run
`scripts/exapp_wheel_hashes.py` (or the review candidate workflow), inspect
its official PyPI artifact SHA-256 results, and commit the new
`requirements.hashed.lock` in the same reviewed PR. Production Docker builds
never fetch new hashes dynamically.

## Important AppAPI limitation

The standard AppAPI Docker install path currently constructs image references
as `registry/image:tag` (see
[Nextcloud AppAPI DockerActions.php](https://github.com/nextcloud/app_api/blob/3f0ef8ed2823be8b50982aa7c5e2d70e3c9b7d03/lib/DeployActions/DockerActions.php#L434-L437)).
The `info.xml` tag is source-addressed, but **is not a digest pin**. The
provenance JSON supplies a separate pull-by-digest reference, for example:

```sh
docker pull ghcr.io/neup123/downloader-server-nextcloud@sha256:<64-hex-digest>
```

Do not substitute `@sha256` into `<image-tag>` and claim that AppAPI will
interpret it as an OCI digest. Native digest-addressed ExApp deployment would
require documented Nextcloud AppAPI support or a separately verified deploy
mechanism.

Upstream source rechecked on 2026-12-15 against
[AppAPI main DockerActions.php](https://github.com/nextcloud/app_api/blob/main/lib/DeployActions/DockerActions.php)
(Git blob `dbc009bf1292439546e0293d5ceebff893abd9e2`).
`buildDeployParams` (lines 646–657) consumes only registry, image and
image-tag; `buildBaseImageName` (229–232) unconditionally joins the image
and tag with a colon, and `buildExtendedImageName` (234–241) appends a
compute-device suffix. No native digest field is consumed by these paths.
Do not attempt to encode a digest in the tag or assume a future upstream
release supports it. Recheck the installed AppAPI version and its actual
deployment path before changing the manifest format.

For current installations, use `scripts/verify_deployed_exapp.py` with
`--expected-source` and `--expected-digest` from the independent publisher
attestation. The verifier resolves the manifest tag once, checks the
running container image ID, and inspects labels and repository digests by
that immutable ID, not by the mutable tag again. This is post-deployment
identity reconciliation, not native digest-pinned installation.

## Real target deployment and follow-up

This workflow does not install the ExApp on the user's Nextcloud server. The
actual Nextcloud version, AppAPI/HaRP Deploy Daemon, administrator Test Deploy,
Docker registry authentication, service origin/TLS and WebDAV delivery must
first be checked as tracked by issue #19. The core downloader is not approved
for untrusted users until network egress restrictions have been proven
(`Media-Downloader-server` issue #72). ExApp routes are limited to Nextcloud
administrators, and core API tokens must remain server-side.

If digest publication fails, preserve the previous image by digest; never
silently republish a different binary under a previously issued SHA tag.


## Independent repeat-build acceptance

The opt-in `exapp-repeat-build.yml` workflow uses native GitHub-hosted
amd64 and arm64 Linux runners, builds the same checkout twice per platform
with `--no-cache --pull`, then inspects each actual image without network
access or a writable root filesystem. The existing build-input audit
records the source and OCI/Python/npm lock digests. The additional
fingerprint covers the ExApp Python source, built frontend assets and
installed Python site-packages: relative names, file modes, symlink
targets, content SHA-256, installed distribution names/versions and the
two retained Python locks. Generated Python bytecode and timestamps are
excluded. Local image configuration IDs are recorded independently;
payload equality does not imply equality of OCI image IDs or layers.
The comparison also records ordered Docker RootFS DiffIDs and the zero-based
index of the first differing layer (null when identical). DiffIDs identify
uncompressed layer content, not compressed registry blobs or OCI manifests.
Differences are diagnostic evidence, not silently counted as reproducibility.

Download the per-architecture `exapp-rebuild-evidence-*` artifacts to
compare results. This check is not a registry publication, cross-platform
byte equality, native AppAPI digest support, whole-rootfs reproducibility
or verification of the deployed target. Use the existing publisher digest
attestation and target acceptance procedures separately.

## Disposable AppAPI source-tag readback

The installed AppAPI acceptance uses `render_commit_manifest`, the same
renderer as the publisher, to deploy the checkout's source-SHA tag via
the existing disposable local-registry mapping. It records Nextcloud and
AppAPI versions, exact manifest SHA-256, source-revision label and the
running container's local image configuration ID. The latter must equal
the ID built from that checkout. These are local install/readback facts,
not a remote registry OCI manifest digest or a production target readback.
The artifact explicitly records that neither native digest addressing nor
registry digest verification has been established by this test.
