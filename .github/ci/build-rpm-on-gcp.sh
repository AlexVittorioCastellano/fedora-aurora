#!/usr/bin/env bash
set -euo pipefail

release=${1:?Fedora release required}
package=${2:?package required}
case "$release" in
  44) digest=9d4aca7003ce5aa7a4db4986e172c1dd4eb3fe8884db2f90571efa7caf56cba8 ;;
  45) digest=c89202d04f913c519376b137691286c2f1e4700be31d3cb5a3b4a2dd2e68eb5d ;;
  *) exit 2 ;;
esac
case "$package" in
  mesa-aurora|kernel-aurora|aura) ;;
  *) exit 2 ;;
esac

disk=/var/lib/aurora-ci
mountpoint -q "$disk"
test -w "$disk/ccache"
test "$(uname -m)" = aarch64
test "$(nproc)" = 32
test "$(podman info --format '{{.Host.Security.Rootless}}')" = true

sources="$disk/toolchains/fedora-sources"
dnf_cache="$disk/toolchains/fedora-$release-dnf"
mkdir -p "$sources" "$dnf_cache" cache/sources
find "$sources" -mindepth 1 -maxdepth 1 -type f -mtime +14 -delete
find "$dnf_cache" -type f -name '*.rpm' -atime +7 -delete

image="registry.fedoraproject.org/fedora@sha256:$digest"
podman run --rm --pull=missing --security-opt=no-new-privileges \
  --http-proxy=false --platform linux/arm64 \
  -v "$PWD:/src" -w /src -v "$disk/ccache:/ccache" \
  -v "$sources:/src/cache/sources" -v "$dnf_cache:/aurora-dnf-cache" \
  -e "AURORA_FEDORA_RELEASE=$release" -e AURORA_BUILD_JOBS=32 \
  -e AURORA_INSTALL_BUILDDEPS=1 -e CCACHE_DIR=/ccache \
  -e CCACHE_BASEDIR=/src -e CCACHE_COMPILERCHECK=content \
  -e CCACHE_NAMESPACE=fedora-rpm -e CCACHE_MAXSIZE=12G \
  "$image" bash -euo pipefail -c '
    mkdir -p /etc/dnf/libdnf5.conf.d
    printf "[main]\nsystem_cachedir=/aurora-dnf-cache\nkeepcache=True\n" > /etc/dnf/libdnf5.conf.d/80-aurora-ci.conf
    dnf install -y rpm-build dnf5-plugins python3 git tar gzip coreutils findutils ccache
    # Intercept the unqualified compiler names used by Kbuild and Meson.
    mkdir /tmp/ccache-wrappers
    for compiler in cc c++ gcc g++ clang clang++; do
      ln -s /usr/bin/ccache "/tmp/ccache-wrappers/$compiler"
    done
    export PATH="/tmp/ccache-wrappers:$PATH"
    export CCACHE_STATSLOG=/tmp/aurora-ccache-stats
    python3 scripts/fetch-sources.py --fedora-release "$AURORA_FEDORA_RELEASE" "$1"
    printf "Building %s for Fedora %s with %s jobs\n" "$1" "$AURORA_FEDORA_RELEASE" "$AURORA_BUILD_JOBS"
    bash scripts/build-rpm "$1"
    ccache --show-log-stats
  ' build "$package"
