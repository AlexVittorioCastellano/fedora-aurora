# Only the rebuilt native ntdll is packaged. GE-Proton11-9's own release
# archive is a build input (ABI reference) that each user downloads from GE
# on first use; it is neither installed nor put in the source package.
%global debug_package %{nil}
%global _build_id_links none
# Keep the checked ntdll bytes: no strip or other rewriting.
%global __os_install_post %{nil}
%global upstream_version 11-9
%global revision Aurora-Proton%{upstream_version}-%{release}
%global proton_dir %{_datadir}/aurora-proton/%{revision}
Name: aurora-proton
Version: 11.9
Release: 2%{?dist}
Summary: Native ARM64 Proton ntdll fix with verified first-launch GE preparation
# Shipped: Wine's ntdll.so and the SVE guard (LGPL-2.1-or-later),
# prepare-proton.py, write-manifest.py and the packaging (MIT).
License: LGPL-2.1-or-later AND MIT
URL: https://github.com/GloriousEggroll/proton-ge-custom
Source0: GE-Proton11-9-aarch64.tar.gz
NoSource: 0
Source1: 981e2f0b9007fd70a6e0ed6119cb18f4164e26f9.tar.gz
Source2: GE-Proton11-9.tar.gz
Source3: 6cc805ea57132eeaf44764e9213823c9b8d0d300.tar.gz
Source4: e813ca5771658b00875924ab88d525322e50d39f.patch
Source5: vk.xml
Source6: video.xml
Source7: build-ntdll.sh
Source8: verify-proton.py
Source9: prepare-proton.py
Source10: README.md
Source11: write-manifest.py
Patch0: wine-sve-guard.patch
ExclusiveArch: aarch64
# verify-proton.py proves ntdll.so needs nothing beyond GE's original library.
AutoReqProv: no
BuildRequires: gcc gcc-c++ make clang lld llvm autoconf bison flex perl python3
BuildRequires: pkgconf-pkg-config patchelf util-linux patch gawk tar gzip binutils
Requires: bash coreutils python3 glibc ca-certificates
Recommends: libnotify

%description
Aurora's rebuilt native AArch64 Wine ntdll for GE-Proton11-9, which safely
handles SME-only SVE signal records. The exact GE and Wine-Staging source
preparation is reproduced before applying Aurora's fix, and the library must
match GE's original exports, runtime libraries and GLIBC requirement.
GE's runtime itself is not packaged: on first use Steam and Aurora Play
download the pinned GE-Proton11-9 archive (about 620 MiB), verify its SHA256,
and prepare a writable per-user tool with this ntdll (about 2 GiB).

%prep
%setup -q -n GE-Proton%{upstream_version}-aarch64

%build
bash %{SOURCE7} "$PWD/aurora-wine-build" %{SOURCE1} %{SOURCE2} %{SOURCE3} %{SOURCE4} %{SOURCE5} %{SOURCE6} %{PATCH0}
python3 %{SOURCE8} files/lib/wine/aarch64-unix/ntdll.so aurora-wine-build/ge/wine/build/dlls/ntdll/ntdll.so

%install
install -dm755 %{buildroot}%{proton_dir}
install -m755 aurora-wine-build/ge/wine/build/dlls/ntdll/ntdll.so %{buildroot}%{proton_dir}/ntdll.so
install -m755 %{SOURCE9} %{buildroot}%{proton_dir}/prepare-proton.py
python3 %{SOURCE11} %{buildroot}%{proton_dir} %{SOURCE0} %{_sourcedir}
ln -s %{revision} %{buildroot}%{_datadir}/aurora-proton/current
install -Dm644 LICENSE %{buildroot}%{_licensedir}/%{name}/GE-Proton-LICENSE
install -Dm644 LICENSE.OFL %{buildroot}%{_licensedir}/%{name}/GE-Proton-LICENSE.OFL
install -Dm644 aurora-wine-build/ge/wine/COPYING.LIB %{buildroot}%{_licensedir}/%{name}/LGPL-2.1
install -Dm644 %{SOURCE10} %{buildroot}%{_docdir}/%{name}/README.md
install -Dm644 %{PATCH0} %{buildroot}%{_docdir}/%{name}/wine-sve-guard.patch

%check
python3 %{SOURCE8} files/lib/wine/aarch64-unix/ntdll.so %{buildroot}%{proton_dir}/ntdll.so
test -x proton

%files
%{_datadir}/aurora-proton/
%{_licensedir}/%{name}/
%{_docdir}/%{name}/

%changelog
* Sun Nov 29 2026 Ryan Murray <ryan@aurorasilicon.org> - 11.9-2
- Package only the rebuilt ntdll: each user downloads the pinned GE archive on
  first use, verified against its SHA256, so the RPM redistributes only our own
  LGPL build, whose complete source is the .nosrc.rpm (GE's binary archive is
  NoSource). Prune per-user copies of removed revisions, report progress as a
  desktop notification, vendor the e813ca57 reversal.

* Sat Nov 07 2026 Aurora Silicon <hey@djdev.me> - 11.9-1
- Package native GE-Proton11-9 with exact GE/Wine-Staging preparation and
  the Aurora SME signal-record fix; retain the bundled runtime layout.
