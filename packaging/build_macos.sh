#!/usr/bin/env bash
# Builds the macOS app and a .dmg to distribute it:
#   dist/RUMMAGED.app
#   dist/RUMMAGED-<version>-macOS-<arch>.dmg
#
# Run from anywhere: it uses the project's environment (../.venv, with
# `pip install -e ".[gui,build]"`) by default; PYTHON=/path/to/python overrides.
#   packaging/build_macos.sh
#
# The app is NOT signed for distribution or notarized: on other Macs, Gatekeeper will block
# it until it is (needs an Apple Developer ID). See packaging/README.md. Locally it's signed
# with a self-signed identity when packaging/make_signing_identity.sh has created one, so the
# keychain's "Always Allow" for the stored keys survives rebuilds.
# Developer build (adds the developer-only handoff mode; never distribute it):
#   PYTHON=../.venv/bin/python packaging/build_macos.sh --dev   -> dist/RUMMAGED Dev.app
# Intel build, from an Apple silicon Mac under Rosetta, with the x86_64
# environment ../.venv-x86_64 (python.org's universal2 Python, run as x86_64):
#   packaging/build_macos.sh --arch x86_64   -> dist/x86_64/RUMMAGED.app, dist/RUMMAGED-<version>-macOS-x86_64.dmg
# Signing: with a "Developer ID Application" certificate in the keychain (or SIGN_IDENTITY=<its SHA-1>),
# PyInstaller signs every binary and the bundle with it (hardened runtime, timestamp, packaging/entitlements.plist);
# without one, the local identity from make_signing_identity.sh as before. A release for other people:
#   packaging/build_macos.sh --notarize [--arch x86_64]
# sends the app, then the DMG, to Apple's notary service (keychain profile NOTARY_PROFILE, default RUMMAGED-notary,
# made with `xcrun notarytool store-credentials`) and staples the tickets: Gatekeeper opens it without a warning.
set -euo pipefail
cd "$(dirname "$0")/.."
NAME="RUMMAGED"          # the app is called RUMMAGED since 0.6.15 (was Parameter Extractor)
unset PE_DEV_BUILD
TARGET=""
NOTARIZE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dev) export PE_DEV_BUILD=1; NAME="RUMMAGED Dev" ;;
    --arch) TARGET="${2:-}"; shift ;;
    --notarize) NOTARIZE=1 ;;
    *) echo "Unknown option $1 (--dev, --arch x86_64, --notarize)" >&2; exit 1 ;;
  esac
  shift
done
if [[ -n "$TARGET" && "$TARGET" != "x86_64" ]]; then
  echo "--arch takes x86_64 (the Apple silicon build is the default)" >&2; exit 1
fi
if [[ -n "$TARGET" && -n "${PE_DEV_BUILD:-}" ]]; then
  echo "The developer build is Apple silicon only." >&2; exit 1
fi
if [[ -n "$NOTARIZE" && -n "${PE_DEV_BUILD:-}" ]]; then
  echo "The developer build isn't for distribution: it isn't notarized." >&2; exit 1
fi
# the Developer ID certificate, by its SHA-1 (the keychain can list one certificate twice)
DEVID="${SIGN_IDENTITY:-}"
if [[ -z "$DEVID" ]]; then
  DEVID="$(security find-identity -p codesigning -v 2>/dev/null | awk '/"Developer ID Application: /{print $2; exit}')"
fi
if [[ -n "$DEVID" ]]; then
  export PE_SIGN_IDENTITY="$DEVID"
  export PE_ENTITLEMENTS="$(pwd)/packaging/entitlements${TARGET:+-$TARGET}.plist"   # x86_64: libffi needs one
else
  unset PE_SIGN_IDENTITY PE_ENTITLEMENTS
  if [[ -n "$NOTARIZE" ]]; then
    echo "--notarize needs a Developer ID Application certificate in the keychain." >&2; exit 1
  fi
fi
NOTARY_PROFILE="${NOTARY_PROFILE:-RUMMAGED-notary}"
RUN=()                    # how Python is started: as itself, or as x86_64 under Rosetta
DIST="dist"
WORK="build"
if [[ -n "$TARGET" ]]; then
  # on an Apple silicon Mac the Intel build runs under Rosetta; a macOS without it (macOS 28 drops it for apps)
  # can't build or check one -- an Intel Mac, or a runner of one, has to
  if [[ "$(uname -m)" == "arm64" ]] && ! arch -x86_64 /usr/bin/true 2>/dev/null; then
    echo "The Intel build needs Rosetta on this Mac, and it isn't available (softwareupdate --install-rosetta;" >&2
    echo "macOS 28 and later don't run Intel apps). Build it on an Intel Mac instead." >&2
    exit 1
  fi
  RUN=(arch -x86_64)
  DIST="dist/x86_64"      # beside the Apple silicon app, never in its place
  WORK="build/x86_64"
  export PE_TARGET_ARCH="x86_64"
else
  unset PE_TARGET_ARCH
fi
# the project's environment (../.venv, where pyinstaller and the app's packages are installed) unless PYTHON says
# otherwise; then an activated environment; then python3
if [[ -n "${PYTHON:-}" ]]; then
  PY="$PYTHON"
elif [[ -n "$TARGET" ]]; then
  PY="../.venv-x86_64/bin/python"
elif [[ -x "../.venv/bin/python" ]]; then
  PY="../.venv/bin/python"
elif [[ -n "${VIRTUAL_ENV:-}" ]]; then
  PY="$VIRTUAL_ENV/bin/python"
else
  PY="python3"
fi
if ! "${RUN[@]+"${RUN[@]}"}" "$PY" -c "import PyInstaller" 2>/dev/null; then
  echo "PyInstaller isn't installed for $PY. Install the build tools into the project's environment:" >&2
  echo "  ../.venv/bin/pip install -e \".[gui,build]\"" >&2
  exit 1
fi
VERSION="$("${RUN[@]+"${RUN[@]}"}" "$PY" -c 'import sys; sys.path.insert(0, "src"); import parameter_extractor as p; print(p.__version__)')"
ARCH="${TARGET:-$(uname -m)}"
if [[ -n "$TARGET" && "$("${RUN[@]}" "$PY" -c 'import platform; print(platform.machine())')" != "x86_64" ]]; then
  echo "$PY doesn't run as x86_64 (it needs python.org's universal2 Python; see packaging/constraints-x86_64.txt)." >&2
  exit 1
fi

# never replace an app that is running: it reads its code from the bundle as it goes, and a rebuilt bundle under it
# fails later ("zlib.error ... unknown compression method" -- 2026-11-12, a run stuck at its last step).
# ALLOW_RUNNING=1 overrides.
if [[ -z "${ALLOW_RUNNING:-}" ]] && pgrep -f "$(pwd)/${DIST}/${NAME}.app/Contents/MacOS/" >/dev/null 2>&1; then
  echo "${DIST}/${NAME}.app is running: quit it first (rebuilding under a running app breaks it)." >&2
  exit 2
fi

"${RUN[@]+"${RUN[@]}"}" "$PY" -m PyInstaller --noconfirm --clean --distpath "$DIST" --workpath "$WORK" \
  packaging/parameter_extractor.spec

APP="${DIST}/${NAME}.app"
# the same signing identity on every build keeps the keychain's "Always Allow" for the stored API keys
# (packaging/make_signing_identity.sh creates one); without it PyInstaller's ad-hoc signature stays
SIGN_ID="Parameter Extractor Local Signing"
if [[ -n "$DEVID" ]]; then
  codesign --verify --deep --strict "$APP"
  echo "Signed with the Developer ID certificate (hardened runtime, timestamp)."
elif security find-identity -p codesigning 2>/dev/null | grep -q "\"$SIGN_ID\""; then
  codesign --force --deep --sign "$SIGN_ID" "$APP" 2>/dev/null
  echo "Signed with '$SIGN_ID' (keychain access is kept across rebuilds)."
else
  echo "Ad-hoc signed: macOS asks again for keychain access after every rebuild."
  echo "  Run packaging/make_signing_identity.sh once to keep it."
fi
echo "Built: $APP ($(du -sh "$APP" | cut -f1))"
# the built app's self-check, with a time limit, before anything is packaged or sent to Apple (a signed
# x86_64 build without its entitlement hung forever in libffi; the self-check is what showed it)
if ! env -i HOME="$HOME" PARAMETER_EXTRACTOR_NO_KEYCHAIN=1 perl -e 'alarm shift; exec @ARGV' 180 \
    "${RUN[@]+"${RUN[@]}"}" "$APP/Contents/MacOS/$NAME" --self-check > "$WORK/self_check.log" 2>&1; then
  echo "The app's self-check failed or didn't finish in 3 minutes:" >&2
  tail -20 "$WORK/self_check.log" >&2
  exit 4
fi
echo "Self-check passed."
if [[ -n "${PE_DEV_BUILD:-}" ]]; then
  echo "Developer build: no .dmg (not for distribution)."
  echo "Self-check: \"$APP/Contents/MacOS/$NAME\" --self-check"
  exit 0
fi
notarize() {             # one file to Apple's notary service; the ticket stapled to `$2` (the file, or the app)
  xcrun notarytool submit "$1" --keychain-profile "$NOTARY_PROFILE" --wait --timeout 60m | tee "$WORK/notary.log"
  if ! grep -q "status: Accepted" "$WORK/notary.log"; then
    id="$(awk '/^  id: /{print $2; exit}' "$WORK/notary.log")"
    echo "Notarization didn't pass. Apple's log:" >&2
    [[ -n "$id" ]] && xcrun notarytool log "$id" --keychain-profile "$NOTARY_PROFILE" >&2
    exit 3
  fi
  xcrun stapler staple "$2"
}
if [[ -n "$NOTARIZE" ]]; then     # the app first (stapled, so it opens offline too), then the DMG that holds it
  ditto -c -k --keepParent "$APP" "$WORK/notarize.zip"
  notarize "$WORK/notarize.zip" "$APP"
  rm -f "$WORK/notarize.zip"
fi
DMG="dist/RUMMAGED-${VERSION}-macOS-${ARCH}.dmg"
rm -f "$DMG"
# the disk image: the app, a link to Applications to drag it onto, and the testers' note
STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
cp packaging/TESTER_NOTE.txt "$STAGE/Read me first.txt"
hdiutil create -quiet -volname "RUMMAGED" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
rm -rf "$STAGE"
if [[ -n "$DEVID" ]]; then
  codesign --force --timestamp --sign "$DEVID" "$DMG"
fi
if [[ -n "$NOTARIZE" ]]; then
  notarize "$DMG" "$DMG"
  spctl --assess --type open --context context:primary-signature -v "$DMG"
  spctl --assess --type execute -v "$APP"
fi

echo "       $DMG ($(du -sh "$DMG" | cut -f1))"
echo "Self-check: \"$APP/Contents/MacOS/$NAME\" --self-check"
