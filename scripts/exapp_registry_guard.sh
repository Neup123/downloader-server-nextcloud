#!/usr/bin/env bash
# Sourced only by trusted main publisher. Do not treat auth/network errors as
# evidence a tag is absent. Never print raw registry diagnostics or credentials.
registry_tag_exists() {
    local image="$1" error
    if error="$(docker manifest inspect "$image" 2>&1 >/dev/null)"; then
        return 0
    fi
    case "$error" in
        "no such manifest: $image"|"manifest unknown"|"manifest unknown: manifest unknown")
            return 1 ;;
        *)
            echo "Cannot establish whether the registry tag exists; refusing publication." >&2
            exit 1 ;;
    esac
}

require_registry_digest() {
    local image="$1" expected="$2" actual
    # Inspect the registry, not local RepoDigests: an image can retain old
    # digest aliases. Buildx returns the registry manifest's descriptor.
    actual="$(docker buildx imagetools inspect "$image" --format '{{json .Manifest}}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["digest"])')" || return 1
    [[ "$actual" =~ ^sha256:[0-9a-f]{64}$ ]] || return 1
    [[ "$expected" == "$IMAGE_REPO@$actual" ]] || {
        echo "Registry tag does not resolve to the verified digest." >&2
        return 1
    }
}

verify_published_identity() {
    local tag="$1" digest_ref="$2" built_id="$3" created="$4" source_sha="$5"
    local tag_id digest_id
    [[ "$built_id" =~ ^sha256:[0-9a-f]{64}$ ]] || return 1
    [[ "$source_sha" =~ ^[0-9a-f]{40}$ ]] || return 1
    tag_id="$(docker image inspect --format '{{.Id}}' "$tag")" || return 1
    digest_id="$(docker image inspect --format '{{.Id}}' "$digest_ref")" || return 1
    [[ "$tag_id" =~ ^sha256:[0-9a-f]{64}$ && "$tag_id" == "$digest_id" ]] || return 1
    require_registry_digest "$tag" "$digest_ref" || return 1
    case "$created" in
        true)
            # Fresh publication must be precisely the image we just built.
            [[ "$digest_id" == "$built_id" ]] || {
                echo "Registry image differs from the accepted local build." >&2
                return 1
            } ;;
        false)
            # A prior build can have a different image config timestamp. Never
            # sign it again based on forgeable labels. Require existing signed
            # provenance from the expected workflow and exact source commit.
            gh attestation verify "oci://$digest_ref" \
                --bundle-from-oci --repo "$GITHUB_REPOSITORY" \
                --signer-workflow "$GITHUB_REPOSITORY/.github/workflows/publish-exapp-commit-image.yml" \
                --source-ref refs/heads/main --source-digest "$source_sha" \
                --deny-self-hosted-runners || return 1 ;;
        *) return 1 ;;
    esac
}
