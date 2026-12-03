%global commit 2415056469fc07e97693dccb558ab3f305dff75a
Name: alsa-ucm-conf-aurora
Version: 10
Release: 11%{?dist}
Summary: Aurora ALSA use-case profiles
License: BSD-3-Clause
URL: https://github.com/aurora-silicon/alsa-ucm-conf-asahi
Source0: alsa-ucm-conf-aurora-%{commit}.tar.gz
BuildArch: noarch
Provides: alsa-ucm-asahi
Conflicts: alsa-ucm-asahi
Requires: alsa-ucm

%description
Aurora ALSA use-case profiles. Built from the recorded Aurora source revision.

%prep
%autosetup -n alsa-ucm-conf-asahi-%{commit}

%build

%install
mkdir -p %{buildroot}%{_datadir}/alsa
cp -a ucm2 %{buildroot}%{_datadir}/alsa/

%files
%license LICENSE.asahi
%{_datadir}/alsa/ucm2/*

%changelog
* Thu Dec 03 2026 DjDeveloperr <hey@djdev.me> - 10-11
- Move to alsa-ucm-conf-asahi 24150564 (#39: the headphone jack is "External
  Headphones"; #40: J704 microphone array uses the 3-channel HiFi profile).

* Thu Dec 03 2026 Ryan Murray <ryan@aurorasilicon.org> - 10-10
- Move to alsa-ucm-conf-asahi efcf20d5 (alsa-ucm-conf-asahi#38: macOS-style
  External Microphone jack and desktop Speakers labels).

* Mon Nov 30 2026 Ryan Murray <ryan@aurorasilicon.org> - 10-9
- Move to alsa-ucm-conf-asahi caa52d5f (alsa-ucm-conf-asahi#35: discover the
  internal microphone jack on the card).

* Sat Nov 28 2026 Ryan Murray <ryan@aurorasilicon.org> - 10-8
- Refresh to alsa-ucm-conf-asahi 4d1cf44b (J716 UCM and generic headphone-jack fallback).

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 10-7
- Refresh to alsa-ucm-conf-asahi d480f68a (display-port naming, J604/J614/J713/J714/J815/J575 profiles).

* Sun Nov 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 10-6
- Move to alsa-ucm-conf-asahi 099f2b9: no laptop Speaker device while
  speakerguardd v2 owns the speakers (alsa-ucm-conf-asahi#13).

* Sun Nov 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 10-5
- Move to alsa-ucm-conf-asahi a3bffe5: the J614s headphone jack card
  (aurora-silicon/alsa-ucm-conf-asahi#11).

* Thu Nov 05 2026 Michal S. <michal_stopyra@icloud.com> - 10-4
- Include the J614 HPAI microphone mapping (alsa-ucm-conf-asahi#9)
- and the earlier merged DCP DisplayPort/HDMI audio definitions.

* Thu Oct 29 2026 Ryan Murray <ryan@aurorasilicon.org> - 10-3
- Move to alsa-ucm-conf-asahi a270b2e: the 3-channel AOP microphone follows
  the lid's "Internal Mic Jack" (aurora-silicon/alsa-ucm-conf-asahi#8), so
  the M1 Pro and M2 hide the internal microphones while the lid is closed.
  Also brings the J616s high-quality microphone card (#7).

* Sat Oct 24 2026 Ryan Murray <ryan@aurorasilicon.org> - 10-2
- Move to alsa-ucm-conf-asahi 777d704: the J616s speaker and headphone jack
  cards (aurora-silicon/alsa-ucm-conf-asahi#5) and the J700 internal
  microphone following its jack (#4).

* Sun Oct 18 2026 Aurora Silicon <hey@djdev.me> - 1
- Initial Fedora Aurora package.
