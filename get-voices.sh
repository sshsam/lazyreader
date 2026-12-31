#!/bin/sh
# Downloads the Piper speech engine and English voices. Needed once; reading stays offline.
#   sh get-voices.sh                       the default English voices
#   sh get-voices.sh en_GB-alba-medium     any English voice from the list at
#                                         https://rhasspy.github.io/piper-samples/
set -eu
engine=https://github.com/rhasspy/piper/releases/download/2023.11.14-2
voices=https://huggingface.co/rhasspy/piper-voices/resolve
# Many voices were later rebuilt for newer engines and crash this one, so prefer
# release 1.0.0 of the collection, then the newer edition for voices added since.
release=375a0fe641dea077c2a47b4e9a056d6da521eed3
newer=8d2c956a41f53fda9e69322732b123196795ab29
home="${XDG_DATA_HOME:-$HOME/.local/share}/lazyreader/piper"
[ $# -gt 0 ] || set -- en_US-kristin-medium en_US-john-medium en_GB-cori-high \
    en_GB-vctk-medium

mkdir -p "$home/voices"
work=$(mktemp -d "$home/download.XXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' INT TERM

fetch() { curl --fail --silent --show-error --location --retry 3 -o "$2" "$1"; }

get_engine() {
    case $(uname -m) in
        x86_64) file=piper_linux_x86_64.tar.gz sum=a50cb45f355b7af1f6d758c1b360717877ba0a398cc8cbe6d2a7a3a26e225992 ;;
        aarch64) file=piper_linux_aarch64.tar.gz sum=fea0fd2d87c54dbc7078d0f878289f404bd4d6eea6e7444a77835d1537ab88eb ;;
        *) echo "Piper has no build for $(uname -m)" >&2; return 1 ;;
    esac
    fetch "$engine/$file" "$work/engine.tar.gz"
    echo "$sum  $work/engine.tar.gz" | sha256sum --check --quiet
    mkdir "$work/engine"
    tar -xzf "$work/engine.tar.gz" -C "$work/engine" --no-same-owner
    # Leave out what reading English never uses: extra programs and other languages.
    (cd "$work/engine/piper" && rm -rf espeak-ng piper_phonemize pkgconfig \
        libtashkeel_model.ort libespeak-ng.so libonnxruntime.so libpiper_phonemize.so)
    data="$work/engine/piper/espeak-ng-data"
    find "$data" -maxdepth 1 -name '*_dict' ! -name en_dict -delete
    find "$data/lang" -type f ! -path '*/gmw/en*' -delete
    find "$data/lang" -type d -empty -delete
    mv "$work/engine/piper" "$home/engine"
    echo "Piper engine ready"
}

get_voice() {
    # en_US-kristin-medium lives in en/en_US/kristin/medium/
    rest=${1#*-}
    path="${1%%_*}/${1%%-*}/${rest%-*}/${rest##*-}/$1.onnx"
    url="$voices/$release/$path"
    if ! fetch "$url.json" "$work/$1.onnx.json" 2>/dev/null; then
        url="$voices/$newer/$path"
        fetch "$url.json" "$work/$1.onnx.json" 2>/dev/null ||
            { echo "Voice $1 was not found" >&2; return 1; }
    fi
    # This engine only accepts sounds written as a single character.
    python3 -c 'import json, sys
sys.exit(any(len(p) != 1 for p in json.load(open(sys.argv[1]))["phoneme_id_map"]))' \
        "$work/$1.onnx.json" ||
        { echo "Voice $1 needs a newer Piper engine than this app uses" >&2; return 1; }
    sum=$(curl --fail --silent --show-error --head "$url" | tr -d '\r"' |
          awk 'tolower($1) == "x-linked-etag:" { print $2 }')
    [ -n "$sum" ] || { echo "No checksum for $1" >&2; return 1; }
    fetch "$url" "$work/$1.onnx"
    echo "$sum  $work/$1.onnx" | sha256sum --check --quiet
    # The app looks for .onnx files, so that one goes last.
    mv "$work/$1.onnx.json" "$work/$1.onnx" "$home/voices/"
    echo "$1 ready"
}

echo "Downloading. Voices are 60 to 120 MB each…"
jobs=
# Use "if", not "||": the shell ignores set -e inside "a || b".
if [ ! -x "$home/engine/piper" ]; then
    get_engine &
    jobs=$!
fi
for voice in "$@"; do
    case $voice in
        *[!A-Za-z0-9_-]*) echo "Not a voice name: $voice" >&2; exit 1 ;;
        en_*-*-*) ;;
        *_*-*-*) echo "Only English voices are supported: $voice" >&2; exit 1 ;;
        *) echo "Not a voice name: $voice" >&2; exit 1 ;;
    esac
    if [ ! -f "$home/voices/$voice.onnx" ]; then
        get_voice "$voice" &
        jobs="$jobs $!"
    fi
done
failed=0
for job in $jobs; do wait "$job" || failed=1; done
[ $failed = 0 ] || { echo "Some downloads failed. Run this again to retry." >&2; exit 1; }
echo "Done. Restart Lazy Reader to see the new voices."
