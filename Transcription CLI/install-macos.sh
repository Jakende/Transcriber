#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
target="${1:-$HOME/.local/lib/transcription}"
src="../Transcription macOS App/Sources/TranscriptionMacOSApp"
mkdir -p "$target"
swiftc -target "$(uname -m)-apple-macosx13.0" -O main.swift "$src/Models/TranscriptionModels.swift" "$src/Services/PodcastPersistence.swift" -o "$target/mac-preferences"
install -m 644 ./*.py "../Transcription Windows/windows_services.py" "$target/"
install -m 755 transcription "$target/transcription"
if [[ $# -eq 0 ]]; then
    mkdir -p "$HOME/.local/bin"
    entry="$HOME/.local/bin/transcription"
    if [[ -e "$entry" ]] && ! grep -q '^# Transcription CLI launcher$' "$entry"; then
        echo "Existing launcher at $entry. Use $target/transcription directly." >&2
        exit 1
    fi
    printf '%s\n' '#!/bin/bash' '# Transcription CLI launcher' 'exec "$HOME/.local/lib/transcription/transcription" "$@"' > "$entry"
    chmod +x "$entry"
fi
