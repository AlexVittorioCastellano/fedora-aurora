#!/usr/bin/env bash
set -euo pipefail

release=${1:?Fedora release required}
package=${2:?package required}
case "$release" in
  44) digest=9d4aca7003ce5aa7a4db4986e172c1dd4eb3fe8884db2f90571efa7caf56cba8 ;;
  45) digest=c89202d04f913c519376b137691286c2f1e4700be31d3cb5a3b4a2dd2e68eb5d ;;
  *) exit 2 ;;
esac
[[ $package =~ ^[a-z0-9][a-z0-9-]*$ ]] || exit 2
spec="packages/$package/$package.spec"
test -f "$spec"
# x86 FEX guest recipes, Firefox (its build tree outgrows a pool slot's disk),
# the Flatpak GL builder (privileged bubblewrap sandbox), libva (its
# ThreadSanitizer test dies with SIGILL here) and mil-hwx-compiler (its
# Objective-C configure check fails here) stay on GitHub's runners.
if grep -qxE '# aurora-builder: (x86_64|heavy)' "$spec"; then
  exit 2
fi
case "$package" in
  aurora-flatpak-gl|libva-v4l2-request-avd|mil-hwx-compiler) exit 2 ;;
esac

disk=/var/lib/aurora-ci
mountpoint -q "$disk"
test -w "$disk/ccache"
test "$(uname -m)" = aarch64
test "$(nproc)" = 32
test "$(podman info --format '{{.Host.Security.Rootless}}')" = true

# A pool VM runs several jobs at once. The kernel and Mesa keep all 32 jobs,
# the compiler cache and their DNF cache; other recipes build with 16 jobs
# and without either cache so they cannot evict the kernel's.
cached=0
jobs=16
dnf_cache=
case "$package" in
  kernel-aurora) cached=1 jobs=32 dnf_cache="$disk/toolchains/fedora-$release-dnf" ;;
  mesa-aurora) cached=1 jobs=32 dnf_cache="$disk/toolchains/fedora-$release-dnf-mesa-aurora" ;;
esac

sources="$disk/toolchains/fedora-sources"
mkdir -p "$sources" cache/sources
find "$sources" -ignore_readdir_race -mindepth 1 -maxdepth 1 -type f -mtime +14 ! -name .aurora-fetch.lock -delete
volumes=(-v "$PWD:/src" -v "$sources:/src/cache/sources")
if ((cached)); then
  mkdir -p "$dnf_cache"
  find "$dnf_cache" -ignore_readdir_race -type f -name '*.rpm' -atime +7 -delete
  volumes+=(-v "$disk/ccache:/ccache" -v "$dnf_cache:/aurora-dnf-cache")
fi

image="registry.fedoraproject.org/fedora@sha256:$digest"
podman run --rm --pull=missing --security-opt=no-new-privileges \
  --http-proxy=false --platform linux/arm64 -w /src "${volumes[@]}" \
  -e "AURORA_FEDORA_RELEASE=$release" -e "AURORA_BUILD_JOBS=$jobs" \
  -e AURORA_INSTALL_BUILDDEPS=1 -e "AURORA_CACHED=$cached" -e CCACHE_DIR=/ccache \
  -e CCACHE_BASEDIR=/src -e CCACHE_COMPILERCHECK=content \
  -e CCACHE_NAMESPACE=fedora-rpm -e CCACHE_MAXSIZE=12G \
  "$image" bash -euo pipefail -c '
    if [[ $AURORA_CACHED == 1 ]]; then
      mkdir -p /etc/dnf/libdnf5.conf.d
      printf "[main]\nsystem_cachedir=/aurora-dnf-cache\nkeepcache=True\n" > /etc/dnf/libdnf5.conf.d/80-aurora-ci.conf
    fi
    dnf install -y rpm-build dnf5-plugins python3 git tar gzip coreutils findutils ccache util-linux-core
    if [[ $AURORA_CACHED == 1 ]]; then
      # Intercept the unqualified compiler names used by Kbuild and Meson.
      mkdir /tmp/ccache-wrappers
      for compiler in cc c++ gcc g++ clang clang++; do
        ln -s /usr/bin/ccache "/tmp/ccache-wrappers/$compiler"
      done
      export PATH="/tmp/ccache-wrappers:$PATH"
      export CCACHE_STATSLOG=/tmp/aurora-ccache-stats
    fi
    # Jobs on one VM share the source cache; one source fetch runs at a time.
    # Recipes without a source pin carry their sources (build-rpm skips them too).
    if python3 -c "import sys; sys.path.insert(0, \"scripts\"); import fedoralib; sys.exit(sys.argv[1] not in fedoralib.sources(\".\", int(sys.argv[2])))" "$1" "$AURORA_FEDORA_RELEASE"; then
      flock /src/cache/sources/.aurora-fetch.lock \
        python3 scripts/fetch-sources.py --fedora-release "$AURORA_FEDORA_RELEASE" "$1"
    fi
    printf "Building %s for Fedora %s with %s jobs\n" "$1" "$AURORA_FEDORA_RELEASE" "$AURORA_BUILD_JOBS"
    bash scripts/build-rpm "$1"
    if [[ $AURORA_CACHED == 1 ]]; then
      ccache --show-log-stats
    fi
  ' build "$package"
