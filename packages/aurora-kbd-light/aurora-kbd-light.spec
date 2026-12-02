%global commit 619dc6a05ac7f82542969e8690142f7f8e7f274b
Name: aurora-kbd-light
Version: 0.1.0
Release: 5%{?dist}
Summary: Keyboard backlight and display brightness that follow the ambient light sensor
License: MIT
URL: https://github.com/aurora-silicon/kbd-light
Source0: https://github.com/aurora-silicon/kbd-light/archive/%{commit}/%{name}-%{commit}.tar.gz
Source1: 80-aurora-kbd-light.preset
Source2: 90-aurora-kbd-light.rules
Source3: 80-aurora-display-light.preset
ExclusiveArch: aarch64
BuildRequires: gcc make pkgconfig(libsystemd) systemd-rpm-macros

%description
Drives the keyboard backlight of an Apple silicon MacBook from its ambient
light sensor, the way macOS does: brightest in the dark, fading out as the
room gets brighter and off in daylight, and off with the lid closed or the
displays asleep. A change
made from the desktop's slider or by its idle dimming is respected. Settings
are in /etc/default/aurora-kbd-light.

%prep
%autosetup -n kbd-light-%{commit}

%build
%make_build CFLAGS="%{optflags}" LDFLAGS="%{build_ldflags}"

%check
make check CFLAGS="%{optflags}" LDFLAGS="%{build_ldflags}"

%install
%make_install PREFIX=%{_prefix} UNITDIR=%{_unitdir} USERUNITDIR=%{_userunitdir}
# On for every Mac, like the keyboard backlight on macOS.
install -Dm644 %{SOURCE1} %{buildroot}%{_presetdir}/80-aurora-kbd-light.preset
install -Dm644 %{SOURCE3} %{buildroot}%{_userpresetdir}/80-aurora-display-light.preset
# The unit's boot start can come before the keyboard backlight LED and the
# light sensor exist; udev starts it, if it is enabled, when either appears.
install -Dm644 %{SOURCE2} %{buildroot}%{_udevrulesdir}/90-aurora-kbd-light.rules

%post
%systemd_post aurora-kbd-light.service
%systemd_user_post aurora-display-light.service
%preun
%systemd_preun aurora-kbd-light.service
%systemd_user_preun aurora-display-light.service
%postun
%systemd_postun_with_restart aurora-kbd-light.service
%systemd_user_postun_with_restart aurora-display-light.service

# %%systemd_user_post applies the preset on first install only; apply it once
# when upgrading from a release that did not ship aurora-display-light.service,
# preserving administrator global enablement on later upgrades.
%triggerpostun -- aurora-kbd-light < 0.1.0-5
systemctl --no-reload --global --preset-mode=enable-only preset aurora-display-light.service >/dev/null 2>&1 || :

%files
%license LICENSE
%doc README.md
%{_bindir}/aurora-kbd-light
%{_bindir}/aurora-display-light
%{_unitdir}/aurora-kbd-light.service
%{_userunitdir}/aurora-display-light.service
%{_presetdir}/80-aurora-kbd-light.preset
%{_userpresetdir}/80-aurora-display-light.preset
%{_udevrulesdir}/90-aurora-kbd-light.rules

%changelog
* Sun Nov 29 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-5
- Refresh to kbd-light 619dc6a0 (kbd-light#2): ship aurora-display-light user service and preset alongside aurora-kbd-light, and run make check.
* Fri Nov 27 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-4
- Turn the keyboard backlight off after 30 seconds without keyboard activity.
- Count a nonzero manual brightness adjustment as activity.

* Mon Nov 23 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-3
- Move to kbd-light 72c3bb35 (kbd-light#1), as Arch Linux ARM ships since
  alarm-aurora#336: optional idle dimming. With AURORA_KBD_LIGHT_IDLE_SECONDS
  set in /etc/default/aurora-kbd-light, the backlight fades to
  AURORA_KBD_LIGHT_IDLE_PERCENT (default 0) after that many seconds without
  a key press, and comes back at the next one. Off by default.

* Thu Nov 12 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-2
- Start the service, if it is enabled, when the keyboard backlight LED or the
  AOP light sensor appears; at boot its condition could be checked before
  either existed.

* Thu Nov 05 2026 DjDeveloperr <hey@djdev.me> - 0.1.0-1
- Package kbd-light 727076b83eb6: the keyboard backlight follows the ambient
  light sensor, and is off while the displays sleep.
