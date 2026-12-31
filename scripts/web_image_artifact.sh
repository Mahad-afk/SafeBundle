#!/usr/bin/env bash
# Export or restore a trusted, SHA-tagged web image on an isolated Docker host.
set -euo pipefail
if [[ $# != 3 ]]; then
  echo 'Usage: web_image_artifact.sh export|restore IMAGE OUTPUT_DIR' >&2
  exit 2
fi
mode=$1
image=$2
folder=$3
if [[ ! "$image" =~ ^safebundle-web:[0-9a-f]{40}$ ]]; then
  echo 'Expected a commit-SHA-tagged SafeBundle web image' >&2
  exit 2
fi
check_archive() {
  local recorded actual identity
  recorded=$(cat -- "$folder/image.sha256")
  actual=$(cd -- "$folder" && sha256sum image.tar.gz)
  if [[ "$recorded" != "$actual" ]]; then
    echo 'Image archive checksum mismatch' >&2
    return 1
  fi
  identity=$(cat -- "$folder/image-id")
  if [[ ! "$identity" =~ ^sha256:[0-9a-f]{64}$ ]]; then
    echo 'Invalid recorded image identity' >&2
    return 1
  fi
}
case "$mode" in
  export)
    # Never overwrite a previous recovery artifact.
    mkdir -- "$folder"
    docker image inspect --format '{{.Id}}' "$image" > "$folder/image-id"
    docker save "$image" | gzip -1 > "$folder/image.tar.gz"
    (cd -- "$folder" && sha256sum image.tar.gz > image.sha256)
    check_archive
    ;;
  restore)
    check_archive
    if docker image inspect "$image" >/dev/null 2>&1; then
      echo 'Refusing to replace an existing image tag' >&2
      exit 1
    fi
    gzip -dc -- "$folder/image.tar.gz" | docker load
    if [[ "$(docker image inspect --format '{{.Id}}' "$image")" != "$(cat -- "$folder/image-id")" ]]; then
      echo 'Restored image identity mismatch' >&2
      exit 1
    fi
    ;;
  *) echo 'Expected export or restore' >&2; exit 2 ;;
esac
