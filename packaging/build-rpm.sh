#!/bin/sh
# Build a noarch RPM without touching the live FrameDock installation.
set -eu
cd "$(dirname "$0")/.."

name=framedock
version=$(python3 -c "import sys; sys.path.insert(0, '.'); from framedock import __version__; print(__version__)")
top=${FRAMEDOCK_RPM_TOPDIR:-"$PWD/packaging/.rpmbuild"}

rm -rf "$top"
mkdir -p "$top/BUILD" "$top/RPMS" "$top/SOURCES" "$top/SPECS" "$top/SRPMS"
stage=$(mktemp -d "${TMPDIR:-/tmp}/framedock-rpm.XXXXXX")
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/$name-$version"
tar -C "$PWD" \
    --exclude=.git \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude=dist \
    --exclude=packaging/.rpmbuild \
    -cf - . | tar -C "$stage/$name-$version" -xf -
tar -C "$stage" -czf "$top/SOURCES/$name-$version.tar.gz" "$name-$version"

rpmbuild -bb \
    --define "_topdir $top" \
    --define "_sourcedir $top/SOURCES" \
    packaging/framedock.spec

mkdir -p dist
found=0
for rpm in "$top"/RPMS/noarch/"$name-$version"-*.rpm; do
    [ -f "$rpm" ] || continue
    cp -v "$rpm" dist/
    found=1
done
if [ "$found" -eq 0 ]; then
    echo "rpmbuild did not produce an RPM" >&2
    exit 1
fi
rpm -qpl dist/"$name-$version"-*.rpm
ls -lh dist/"$name-$version"-*.rpm
