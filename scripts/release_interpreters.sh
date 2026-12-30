#!/usr/bin/env bash
# The interpreters attached to a release: how they are built, and when.
# .github/workflows/release-interpreters.yml calls this; every step also runs
# by hand on Linux or WSL.
#
#   release_interpreters.sh gate <event> <ref> <attach> [<mpp-ref> <lvgl-ref>]
#       Decide what a run does. <event> is "release", "workflow_dispatch" or
#       "pull_request";
#       <ref> is the release tag, or for a dispatch the branch or tag to
#       build; <attach> is "true" when a dispatch asks to attach (a release
#       event always attaches). Prints build=, attach= and tag= lines for
#       $GITHUB_OUTPUT. Only a release tag is ever attached, a final (vX.Y.Z)
#       or a pre-release (vX.Y.Z.devN, vX.Y.ZaN, vX.Y.ZbN, vX.Y.ZrcN); a
#       branch is only ever built.
#       The optional refs override the commits release_interpreters/sources.lock
#       pins for omnipython-builds and omnipython-lvgl; a run that
#       overrides one never attaches. Also prints mpp= and lvgl=, the pins.
#
#   release_interpreters.sh fetch <name> <dir> [<ref>]
#       Check out omnipython-lvgl (or another source in sources.lock) into
#       <dir> at its pinned commit, or at <ref> when one is given, with its
#       submodules (omnipython-lvgl's LVGL).
#
#   release_interpreters.sh build <target> <out-dir>
#       Build one interpreter with omnipython-builds' build_mp.py and put
#       the files it makes in <out-dir>. Targets:
#         mp-unix     micropython              (linux-x86_64)
#         mp-windows  micropython.exe          (windows-amd64, MinGW cross build)
#         mp-linux-aarch64  micropython-linux-aarch64  (linux-aarch64, on an Arm64 runner)
#         mp-macos-arm64    micropython-macos-arm64    (macos-arm64, on an Arm64 Mac)
#         mp-wasm     micropython.mjs, micropython.wasm
#         cp-unix     circuitpython            (linux-x86_64)
#         cp-windows  circuitpython.exe        (windows-amd64, MinGW cross build)
#       Environment:
#         MPP_DIR  a omnipython-builds checkout (required)
#         PYD_DIR  the OmniPython tree to build into the interpreters
#                  (default: the one this script lives in)
#         WS_DIR   cp-* only: a directory holding a checkout of
#                  omnipython-lvgl
#         JOBS     make parallelism (default: nproc)
#
# Every interpreter carries every module, the way the desktop builds are
# documented to be made: download one and run your code with nothing installed.
# All five take one list, MODULES: "all", and pdwidgets, which "all" leaves
# out to save a board's flash and a desktop has room for. On CircuitPython, build_mp.py leaves out a
# module that declares it doesn't build there yet (its MICROPYTHON_ONLY file),
# with a line saying why, so a module joins these builds the day it does.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
MODULES="all,pdwidgets"
SOURCES="$HERE/release_interpreters/sources.py"
RELEASE_TAG='^v[0-9]+\.[0-9]+\.[0-9]+((\.dev|a|b|rc)[0-9]+)?$'

gate() {
    local event="${1:?event}" ref="${2:-}" attach="${3:-false}" mpp_ref="${4:-}" lvgl_ref="${5:-}"
    local build=false do_attach=false tag=""
    case "$event" in
        release)
            tag="$ref"
            # A final and a pre-release (.devN, aN, bN, rcN) both get them.
            if [[ "$tag" =~ $RELEASE_TAG ]]; then build=true; do_attach=true; fi
            ;;
        workflow_dispatch|pull_request)
            build=true
            if [[ "$attach" == "true" && "$ref" =~ $RELEASE_TAG ]]; then
                do_attach=true
                tag="$ref"
            fi
            if [[ "$attach" == "true" && "$do_attach" == "false" ]]; then
                echo "error: will not attach interpreters to '$ref': only a release tag (vX.Y.Z, vX.Y.Z.devN or vX.Y.ZrcN) gets them" >&2
                return 1
            fi
            ;;
        *)
            echo "error: unknown event '$event'" >&2
            return 1
            ;;
    esac
    if [[ "$do_attach" == "true" && ( -n "$mpp_ref" || -n "$lvgl_ref" ) ]]; then
        echo "error: will not attach interpreters built from another omnipython-builds or omnipython-lvgl than sources.lock pins" >&2
        return 1
    fi
    echo "build=$build"
    echo "attach=$do_attach"
    echo "tag=$tag"
    python3 "$SOURCES" pins
}

# A shallow checkout of one source at its pin, or at <ref> (a branch, a tag or
# any commit). A pin is checked after the checkout, so a moved or missing
# commit fails here and not in the middle of a build.
fetch() {
    local name="${1:?name}" dir="${2:?dir}" ref="${3:-}"
    local url commit
    read -r _ url commit < <(grep "^$name[[:space:]]" "$HERE/release_interpreters/sources.lock")
    git init --quiet "$dir"
    if [[ -z "$ref" ]]; then
        git -C "$dir" fetch --quiet --depth 1 "$url" "$commit"
        git -C "$dir" checkout --quiet FETCH_HEAD
        python3 "$SOURCES" verify "$name" "$dir"
    elif git -C "$dir" fetch --quiet --depth 1 "$url" "$ref" 2>/dev/null; then
        git -C "$dir" checkout --quiet FETCH_HEAD
    else
        # A short commit hash: GitHub only serves a fetch by the whole hash.
        git -C "$dir" fetch --quiet "$url" '+refs/heads/*:refs/remotes/origin/*' '+refs/tags/*:refs/tags/*'
        git -C "$dir" checkout --quiet "$ref"
    fi
    if [[ -f "$dir/.gitmodules" ]]; then
        git -C "$dir" submodule update --quiet --init --depth 1
    fi
}

# The modules a build went in with, from the record build_mp.py writes beside it.
modules_built() {
    python3 -c 'import json, sys; r = json.load(open(sys.argv[1])); print("modules built in:", ", ".join(r["module_set"]))' \
        "$1/omnipython-build.json"
}

build() {
    local target="${1:?target}" out="${2:?out-dir}"
    : "${MPP_DIR:?set MPP_DIR to a omnipython-builds checkout}"
    local pyd="${PYD_DIR:-$(cd "$HERE/.." && pwd)}"
    local jobs="${JOBS:-$(nproc 2>/dev/null || sysctl -n hw.ncpu)}"
    local mpp
    mpp=$(cd "$MPP_DIR" && pwd)
    mkdir -p "$out"
    out=$(cd "$out" && pwd)

    # The release's own OmniPython goes into the interpreter, not the commit
    # omnipython-builds pins for omnipython-lib: build_mp.py takes the library from
    # modules/.omnipython-lib when it is there, and a link wins. The packages
    # of the release (OmniPython, palettes, pdwidgets) come out of this tree.
    if [[ ! -e "$mpp/modules/.omnipython-lib" ]]; then
        ln -s "$pyd" "$mpp/modules/.omnipython-lib"
    fi

    cd "$mpp"
    case "$target" in
        mp-unix)
            JOBS="$jobs" python3 build_mp.py --port unix --variant omnipython --modules "$MODULES" --allow-unpinned-omnipython
            install -m 755 builds/unix/omnipython/micropython "$out/micropython"
            modules_built builds/unix/omnipython
            ;;
        mp-windows)
            JOBS="$jobs" python3 build_mp.py --port windows --variant omnipython --modules "$MODULES" --allow-unpinned-omnipython
            install -m 755 builds/windows/omnipython/micropython.exe "$out/micropython.exe"
            modules_built builds/windows/omnipython
            ;;
        mp-linux-aarch64|mp-macos-arm64)
            # The same build as mp-unix, run on a machine of the target's own
            # architecture; the file says where it runs. A binary of another
            # architecture is a failed build, never an asset under this name.
            local want
            case "$target" in
                mp-linux-aarch64) want="ELF 64-bit.*ARM aarch64" ;;
                mp-macos-arm64)   want="Mach-O 64-bit executable arm64" ;;
            esac
            JOBS="$jobs" python3 build_mp.py --port unix --variant omnipython --modules "$MODULES" --allow-unpinned-omnipython
            file builds/unix/omnipython/micropython
            file builds/unix/omnipython/micropython | grep -q "$want" || { echo "error: builds/unix/omnipython/micropython is not '$want'" >&2; return 1; }
            install -m 755 builds/unix/omnipython/micropython "$out/micropython-${target#mp-}"
            modules_built builds/unix/omnipython
            ;;
        mp-wasm)
            JOBS="$jobs" python3 build_mp.py --port webassembly --variant omnipython --modules "$MODULES" --allow-unpinned-omnipython
            sed -i 's/[[:space:]]\+$//' builds/webassembly/omnipython/micropython.mjs
            install -m 755 builds/webassembly/omnipython/micropython.mjs "$out/micropython.mjs"
            install -m 755 builds/webassembly/omnipython/micropython.wasm "$out/micropython.wasm"
            modules_built builds/webassembly/omnipython
            ;;
        cp-unix|cp-windows)
            : "${WS_DIR:?set WS_DIR to a directory with a checkout of omnipython-lvgl}"
            local ws cp_port
            ws=$(cd "$WS_DIR" && pwd)
            [[ -f "$ws/omnipython-lvgl/ports/circuitpython/manifest.py" ]] || { echo "error: $ws/omnipython-lvgl is not a checkout" >&2; return 1; }
            # "all" takes LVGL from modules/.omnipython-lvgl, and a link there
            # wins, so the build compiles the omnipython-lvgl sources.lock pins.
            if [[ ! -e "$mpp/modules/.omnipython-lvgl" ]]; then
                ln -s "$ws/omnipython-lvgl" "$mpp/modules/.omnipython-lvgl"
            fi
            cp_port=${target#cp-}
            # The same list as the MicroPython builds, plus CircuitPython's own
            # audiospeed, which the coverage variant leaves out (unix-extras).
            # The unix port's default variant, coverage, has the modules we want
            # and instruments the binary, which then reports on every exit that
            # it can't write its profile data to the machine that built it; the
            # windows port's variant already leaves the instrumenting out.
            JOBS="$jobs" python3 build_mp.py \
                --interpreter circuitpython --port "$cp_port" \
                --modules "$MODULES,$HERE/release_interpreters/circuitpython/unix-extras" \
                --allow-unpinned-omnipython \
                "CFLAGS_EXTRA=-fno-profile-arcs -fno-test-coverage" "LDFLAGS_EXTRA=-fno-profile-arcs -fno-test-coverage"
            if [[ "$cp_port" == unix ]]; then
                install -m 755 builds/circuitpython/unix/coverage/micropython "$out/circuitpython"
            else
                # Without its debug information: 96 MB becomes about 24 MB, and
                # the icon and everything that runs stay.
                x86_64-w64-mingw32-strip --strip-debug -o "$out/circuitpython.exe" \
                    builds/circuitpython/windows/coverage/circuitpython.exe
                chmod 755 "$out/circuitpython.exe"
            fi
            modules_built "builds/circuitpython/$cp_port/coverage"
            ;;
        *)
            echo "error: unknown target '$target' (mp-unix, mp-windows, mp-linux-aarch64, mp-macos-arm64, mp-wasm, cp-unix, cp-windows)" >&2
            return 1
            ;;
    esac
    ls -la "$out"
}

cmd="${1:-}"
[[ $# -gt 0 ]] && shift
case "$cmd" in
    gate) gate "$@" ;;
    fetch) fetch "$@" ;;
    build) build "$@" ;;
    *) sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
