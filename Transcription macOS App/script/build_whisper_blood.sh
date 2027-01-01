#!/usr/bin/env bash
# Build the multilingual Metal backend locally. No runtime network access.
set -euo pipefail
resources="${1:?Expected bundle resources directory}"
cache="$(cd "$(dirname "$0")/.." && pwd)/.bundle-cache/blood"
revision=476e4628caf1554b76b6a3ce05e595ec07519fcb
compiler=blood-0.0.22-macos-arm64.tar.gz
mkdir -p "$cache" "$resources/bin"
work="$(mktemp -d)"
trap 'rm -r "$work"' EXIT

fetch() {
  local url="$1" file="$2" digest="$3"
  if [[ ! -f "$cache/$file" ]]; then
    curl -fsSL --retry 3 "$url" -o "$work/$file"
    echo "$digest  $work/$file" | shasum -a 256 -c -
    mv "$work/$file" "$cache/$file"
  fi
  echo "$digest  $cache/$file" | shasum -a 256 -c -
}

fetch "https://github.com/anomalyco/blood/releases/download/v0.0.22/$compiler" "$compiler" \
  c25990eff1787df0a1be04a66173f5f46c32d0c9c90766ec3b28a70d6f17d5c4
fetch "https://codeload.github.com/Heman10x-NGU/whisper.blood/tar.gz/$revision" "$revision.tar.gz" \
  ea4c0bc13aeb4753ade99e583af3a949fd5d687020b430d0233d27a17b3b521e
mkdir "$work/source"
tar -xzf "$cache/$compiler" -C "$work"
tar -xzf "$cache/$revision.tar.gz" -C "$work/source" --strip-components=1
(cd "$work/source" && ../blood build wb.main --release -o whisper-blood)
install -m 755 "$work/source/whisper-blood" "$resources/bin/whisper-blood"
codesign --force --sign - "$resources/bin/whisper-blood"
{
  echo "whisper.blood https://github.com/Heman10x-NGU/whisper.blood/pull/12 @ $revision"
  cat "$work/source/LICENSE" "$work/source/THIRD_PARTY.md"
  echo "Blood 0.0.22"
  cat "$work/LICENSE" "$work/THIRD-PARTY-NOTICES.md" "$work/UNICODE-LICENSE.txt"
} > "$resources/whisper-blood-notices.txt"
