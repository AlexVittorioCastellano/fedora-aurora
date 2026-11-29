# Aurora Proton for ARM64

`aurora-proton` ships one rebuilt native AArch64 Wine `ntdll.so` for
GE-Proton11-9, with the attributed LGPL SVE/SME signal-record guard, licences
and a manifest of the pinned GE release. The internal Steam compatibility-tool
name is `Aurora-Proton11-9`. RPM version 11.9 corresponds to upstream release
11-9; the installed revision includes the Fedora release (for example
`Aurora-Proton11-9-2.fc44`).

`../../sources.json` pins the release archive, GE source, exact Wine commit, matching
Wine-Staging snapshot, configure restoration patch and Vulkan XML inputs.
`build-ntdll.sh` reproduces GE's own Wine patch preparation before applying
`wine-sve-guard.patch`. The patch checks the SVE signal-record extent before
writing FEX predicates, including SME-only/header-only records. The build
compares the complete exported-symbol sets with GE's original library, rejects
added runtime libraries or a newer GLIBC requirement, and restores the
original runtime path. The `e813ca57` configure restoration is vendored here:
GitHub's `/commit/<sha>.patch` output is not byte-stable.

## First use

GE's runtime is not in the RPM. `aurora-steam-native` recommends this package;
when it is installed, `steam` and `aurora-play` run `prepare-proton.py` before
starting. It downloads the pinned `GE-Proton11-9-aarch64.tar.gz` from GE's
release page (about 620 MiB, cached under
`${XDG_CACHE_HOME:-$HOME/.cache}/aurora-proton`), checks its size and SHA256
while it streams, extracts it with tar's `data` filter into a private staging
directory, replaces only `ntdll.so` and the compatibility-tool name, and
atomically publishes a writable tool under
`${XDG_DATA_HOME:-$HOME/.local/share}/aurora-proton/<package-revision>`
(about 2 GiB). Progress appears on stderr and, with a display, as a desktop
notification. Preparation is serialized between Steam and Play; a failed
download or extraction never publishes a partial tool, and the next launch
retries. If preparation fails, Steam and Play start without the tool.

Copies belonging to removed package revisions are deleted by a launch only
when no other Steam or Play session is running: each launcher takes a shared
use lease (`flock` on `.use.lease` in the tool directory) before preparation
and keeps it through `exec` for the whole session, and pruning needs it
exclusively. A copy is also kept while any process of the user has its
working directory, executable or a mapped file in it, names it in its command
line (an interpreter running its `proton` script) or in its environment
(`STEAM_EXTRA_COMPAT_TOOLS_PATHS`). Paths are compared literally. Running
`prepare-proton.py` directly never prunes. If the lease cannot be taken, the launchers start without the tool. A pruned copy's `user_settings.py`
moves to the current copy if that has none. Unmanaged directories are never replaced or
removed. A nonempty `STEAM_EXTRA_COMPAT_TOOLS_PATHS` takes precedence;
`AURORA_STEAM_PROTON=0` disables default preparation. For offline
preparation set `AURORA_PROTON_ARCHIVE=/path/to/GE-Proton11-9-aarch64.tar.gz`;
its checksum must still match the installed manifest. No URL or checksum
override is accepted.

Aurora Play discovers the configured native Wine tools, including GE-Proton
names, and changes only the `user_settings.py` files it owns. Games launch
through `/usr/bin/steam`, which enters the required 4 KiB process tree.
Building the tool and matching its library ABI do not establish game or
hardware compatibility.

## Corresponding source

The RPM's only binary from a third party's source is Wine's `ntdll.so`
(LGPL-2.1-or-later). Its complete corresponding source is the
`aurora-proton-11.9-2.<dist>.nosrc.rpm` source package that every build
produces and `publish.yml` uploads as an asset of the same GitHub release as
the binary RPMs. It holds this recipe and every file it uses (`build-ntdll.sh`,
`verify-proton.py`, `wine-sve-guard.patch`, the vendored `e813ca57` reversal,
`write-manifest.py`, `prepare-proton.py`) and the exact upstream inputs: Valve
Wine 981e2f0b, GE-Proton11-9's source tag archive, Wine-Staging 6cc805ea and
Vulkan-Docs v1.4.357 `vk.xml`/`video.xml`. GE's binary release archive is
`NoSource`: the build reads it only to check the rebuilt library's ABI, and
each user downloads it from GE's release page; it is not redistributed here.
`rpmbuild --rebuild` with that archive in `SOURCES` reproduces the package.

The recipes were adapted through `aurora-silicon/nixos-aurora` from
`mchalunderscore`'s `flake` repository, `pkgs/ge-proton-arm64/{default.nix,ntdll.nix}`.
The signal fix retains its author attribution and LGPL-2.1-or-later license;
the packaging code follows this repository's MIT license.
