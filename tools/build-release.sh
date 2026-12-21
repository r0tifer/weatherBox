#!/bin/bash
# Builds what a release ships: dist/weatherbox-<version>.tar.gz (only station/ files), its
# .sha256 file, and dist/get.sh. Used by .github/workflows/release.yml; also runs locally:
#   tools/build-release.sh 1.2.0
set -euo pipefail

VERSION=${1:?usage: tools/build-release.sh <version, e.g. 1.2.0>}
VERSION=${VERSION#v}
[[ "$VERSION" =~ ^[0-9]+(\.[0-9]+){0,3}$ ]] || { echo "Version '$VERSION' should look like 1.2.0" >&2; exit 1; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NAME="weatherbox-$VERSION"
DIST="$ROOT/dist"
rm -rf "$DIST"
mkdir -p "$DIST/$NAME"

cp -r "$ROOT/station/install.sh" "$ROOT/station/deploy" "$ROOT/station/epaper_station" \
      "$ROOT/station/config.example.json" "$ROOT/station/personal.example.json" \
      "$ROOT/README.md" "$ROOT/docs/guide.md" "$DIST/$NAME/"
find "$DIST/$NAME" -name __pycache__ -prune -exec rm -rf {} +
# Stamp the version into the copy only, so the working tree stays untouched
sed -i "s/^__version__ = .*/__version__ = '$VERSION'/" "$DIST/$NAME/epaper_station/__init__.py"
grep -q "^__version__ = '$VERSION'" "$DIST/$NAME/epaper_station/__init__.py"

tar -C "$DIST" --owner=0 --group=0 --numeric-owner -czf "$DIST/$NAME.tar.gz" "$NAME"
(cd "$DIST" && sha256sum "$NAME.tar.gz" > "$NAME.tar.gz.sha256")
install -m 755 "$ROOT/station/get.sh" "$DIST/get.sh"
rm -rf "${DIST:?}/$NAME"
ls -l "$DIST"
