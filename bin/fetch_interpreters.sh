#!/usr/bin/env bash
# Fetch the bundled interpreter binaries from an OmniPython GitHub Release.
# They are release assets, not git content (modernization Gate 3 decision):
# the repo carries only this script and the Python launchers.
#
# Requires the gh CLI (https://cli.github.com/), authenticated against
# github.com with at least read access to PyDevices/omnipython releases
# (gh auth login), and python3 to read the release's interpreters.json.
#
#   ./bin/fetch_interpreters.sh                    # newest release with interpreter assets
#   ./bin/fetch_interpreters.sh v0.3.8.dev1        # that release's set
#   ./bin/fetch_interpreters.sh --dir /tmp/interp  # somewhere other than bin/
#
# Every file is checked before anything in the destination changes: its size
# and sha256 must match the release asset, and interpreters.json must agree.
# Files download into a temporary folder first, so a failed or interrupted
# run leaves the destination as it was.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=PyDevices/omnipython
DEST=$HERE
TAG=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --dir) [[ $# -ge 2 ]] || { echo "error: --dir needs a folder." >&2; exit 2; }
               DEST=$2; shift 2 ;;
        -h|--help) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        -*) echo "error: unknown option $1" >&2; exit 2 ;;
        *) [[ -z "$TAG" ]] || { echo "error: give one tag, not '$TAG' and '$1'." >&2; exit 2; }
           TAG=$1; shift ;;
    esac
done
FILES=(micropython micropython.exe circuitpython circuitpython.exe micropython.mjs micropython.wasm)
# Releases before v0.8.2.dev8 have no circuitpython.exe; a fetch of one skips
# it and says so. Every other file must be on the release.
OPTIONAL=(circuitpython.exe)
MANIFEST=interpreters.json
SCAN_LIMIT=100

for tool in gh python3; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "error: $tool is required and was not found on PATH." >&2
        exit 1
    fi
done
if ! gh auth status >/dev/null 2>&1; then
    echo "error: gh is not authenticated. Run 'gh auth login' first." >&2
    exit 1
fi
if command -v sha256sum >/dev/null 2>&1; then
    sha256() { sha256sum "$1" | awk '{print $1}'; }
elif command -v shasum >/dev/null 2>&1; then
    sha256() { shasum -a 256 "$1" | awk '{print $1}'; }
else
    echo "error: sha256sum or shasum is required to check the downloads." >&2
    exit 1
fi
mkdir -p "$DEST"
DEST=$(cd "$DEST" && pwd)

# Native binaries (micropython, micropython.exe, circuitpython, circuitpython.exe) only run on
# the platform/arch they were built for; wasm and the Windows binary are the
# portable fallbacks. Warn rather than fail, since a mismatch just means some
# of the fetched files won't run here, not that the fetch itself is wrong.
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) ;;
    *)
        echo "warning: this looks like $(uname -s)-$(uname -m), not linux-x86_64." >&2
        echo "         micropython, micropython.exe, circuitpython and circuitpython.exe are native" >&2
        echo "         binaries built for linux-x86_64 / windows-amd64 and won't run here." >&2
        echo "         Use micropython.wasm (+ micropython.mjs) in Node or a browser instead," >&2
        echo "         or micropython.exe and circuitpython.exe under Windows/Wine." >&2
        ;;
esac

if [[ -z "$TAG" ]]; then
    TAG=$(gh release list --repo "$REPO" --limit "$SCAN_LIMIT" --json tagName \
        --jq '.[].tagName' | while read -r t; do
            gh release view "$t" --repo "$REPO" --json assets \
                --jq '.assets[].name' | grep -qx micropython && { echo "$t"; break; }
        done)
    [[ -n "$TAG" ]] || {
        echo "error: no release among the last $SCAN_LIMIT with a 'micropython' asset was found" \
             "in $REPO. Pass a tag explicitly: ./bin/fetch_interpreters.sh vX.Y.Z" >&2
        exit 1
    }
fi
echo "Fetching interpreters from $REPO $TAG into $DEST"

# The release's own record of each asset: name, size in bytes, and the sha256
# GitHub computed when it was uploaded.
ASSETS=$(gh release view "$TAG" --repo "$REPO" --json assets \
    --jq '.assets[] | "\(.name) \(.size) \(.digest // "")"')
asset_field() {  # asset_field NAME COLUMN prints that column, or nothing
    awk -v n="$1" -v c="$2" '$1 == n { print $c }' <<<"$ASSETS"
}
is_optional() {
    local o
    for o in "${OPTIONAL[@]}"; do [[ "$o" == "$1" ]] && return 0; done
    return 1
}

STAGE=$(mktemp -d "$DEST/.fetch_interpreters.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT

# check NAME: the staged file must have the release asset's size and sha256.
check() {
    local f=$1 want_size want_digest got_size got_sha
    want_size=$(asset_field "$f" 2)
    want_digest=$(asset_field "$f" 3)
    if [[ "$want_digest" != sha256:* ]]; then
        echo "error: $TAG's $f asset has no sha256 digest on GitHub, so it can't be checked." >&2
        exit 1
    fi
    got_size=$(wc -c <"$STAGE/$f" | tr -d ' ')
    if [[ "$got_size" != "$want_size" ]]; then
        echo "error: $f is $got_size bytes, but the release asset is $want_size bytes." >&2
        echo "       The download didn't complete. Nothing in $DEST was changed; run again." >&2
        exit 1
    fi
    got_sha=$(sha256 "$STAGE/$f")
    if [[ "$got_sha" != "${want_digest#sha256:}" ]]; then
        echo "error: sha256 mismatch for $f" >&2
        echo "  release:    ${want_digest#sha256:}" >&2
        echo "  downloaded: $got_sha" >&2
        echo "  Nothing in $DEST was changed." >&2
        exit 1
    fi
}

download() {
    local f=$1
    gh release download "$TAG" --repo "$REPO" --pattern "$f" --dir "$STAGE" || {
        echo "error: downloading $f from $TAG failed. Nothing in $DEST was changed." >&2
        exit 1
    }
    [[ -f "$STAGE/$f" ]] || {
        echo "error: gh reported success but $f is not in the download folder." >&2
        exit 1
    }
    check "$f"
}

if [[ -z "$(asset_field "$MANIFEST" 1)" ]]; then
    echo "error: $TAG has no $MANIFEST, so its interpreters can't be checked." >&2
    echo "       Every release that carries interpreters has one; pick another tag." >&2
    exit 1
fi
download "$MANIFEST"

GOT=()
for f in "${FILES[@]}"; do
    if [[ -z "$(asset_field "$f" 1)" ]]; then
        if is_optional "$f"; then
            echo "  skipping $f: $TAG doesn't carry it (it is attached from v0.8.2.dev8 on)."
            continue
        fi
        echo "error: $TAG has no $f asset, and every interpreter release should." >&2
        exit 1
    fi
    echo "  $f ($(asset_field "$f" 2) bytes)"
    download "$f"
    GOT+=("$f")
done

# interpreters.json is written by the build from the files it attaches; it has
# to agree with the assets, or one of them was replaced on its own.
python3 -I - "$STAGE/$MANIFEST" "$STAGE" "${GOT[@]}" <<'EOF'
import hashlib, json, os, sys

manifest, stage, names = sys.argv[1], sys.argv[2], sys.argv[3:]
with open(manifest) as fh:
    files = json.load(fh).get("files", {})
bad = []
for name in names:
    entry = files.get(name)
    if entry is None:
        bad.append("%s is not listed in interpreters.json" % name)
        continue
    path = os.path.join(stage, name)
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    if entry.get("size") != os.path.getsize(path):
        bad.append("%s: interpreters.json says %s bytes, the asset is %d"
                   % (name, entry.get("size"), os.path.getsize(path)))
    if entry.get("sha256") != h.hexdigest():
        bad.append("%s: interpreters.json says sha256 %s, the asset is %s"
                   % (name, entry.get("sha256"), h.hexdigest()))
for line in bad:
    print("error: " + line, file=sys.stderr)
sys.exit(1 if bad else 0)
EOF
echo "Every file matches the release's size and sha256, and $MANIFEST agrees."

# micropython.mjs is a JS module loaded by the browser/Node host (see
# tools/_browser_host.py, which serves it as application/javascript); nothing
# execs it directly, so it does not need the executable bit.
for f in micropython micropython.exe circuitpython circuitpython.exe; do
    if [[ -f "$STAGE/$f" ]]; then chmod +x "$STAGE/$f"; fi
done
for f in "$MANIFEST" "${GOT[@]}"; do
    mv -f "$STAGE/$f" "$DEST/$f"
done
echo "Done: ${GOT[*]} and $MANIFEST from $TAG in $DEST."
