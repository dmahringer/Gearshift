# Gearshift

**Logitech G device control for Linux, Windows and macOS.** DPI, report rate, lighting, button
assignments, G-Shift, G-keys, macros, and **per-game profiles that switch automatically**, all in
one app with a G Hub-style interface. Linux has every feature; see [Windows](#windows) and
[macOS](#macos) for what is missing there.

![A game comes to the front and Gearshift switches profiles by itself](docs/demo.gif)

Also supports the **SteelSeries Arctis Nova Pro Wireless** headset (see below).

> Gearshift is an independent community project. It is not affiliated with, endorsed by
> or supported by Logitech or SteelSeries. Logitech, Logitech G, G HUB and LIGHTSPEED are
> trademarks of Logitech. SteelSeries, Arctis and Sonar are trademarks of SteelSeries.

## Features

- **Per-app profiles:** switch DPI, lighting and buttons when a game or app comes to the
  front (Hyprland, KDE Plasma, Steam Game Mode, GNOME and more, see below).
- **Sensitivity:** up to 5 DPI levels, DPI shift ("sniper") and report rate.
  A DPI action on a keyboard key switches the mouse, for mice without a spare button.
- **Assignments:** remap any button or key to key combos, mouse buttons, media keys, DPI
  actions, shell commands or macros. Includes a G-Shift layer and G-keys on keyboards
  (they act as F1–F5 until you assign them). Keys your keyboard doesn't have (number pad,
  F13–F24, navigation on a 60% board) can be picked from a searchable list. Press a button on the device to select it.
  Back and Forward are listed only on mice that report having them; if yours has them and
  doesn't say so, press them once.
  On a G502, G6 (sniper) to G9 and the wheel tilts are listed by name. Extra mouse buttons
  that don't reach Linux in host mode are read over HID++ instead, so they can be assigned too.
- **Macros:** recorded with timing, in *no repeat*, *repeat while held* and *toggle* modes.
  While you record (a macro or a key for a button), the service grabs your Logitech keyboard,
  so shortcuts like Alt+F4 or Super are recorded instead of acting on the desktop. Keys from
  other keyboards still reach the desktop. For those, switch on CTRL/SHIFT/ALT/SUPER under
  the field and press only the key: Super+L is recorded without the screen locking.
  Press ● RECORD to start and ■ STOP to finish (Esc, Enter and Tab are recorded too).
- **Lighting:** fixed, breathing, colour cycle, pulse and ripple, per zone. On per-key
  keyboards, click, Ctrl+click or drag over keys on the Lighting page to give them their own
  color, over a *Fixed* or *Off* background. *Device default* leaves the device's own lighting alone.
- **Pictures of your devices** in their own color, lit live with your lighting (breathing,
  cycle and ripple animate). Click a key or button on the picture to select it. Off by
  default: they are Logitech's artwork, [downloaded](#device-pictures) only if you switch them
  on. Otherwise Gearshift draws the device.
- **Battery** level for wireless devices.
- **Headsets:** sidetone, equalizer (with presets) and auto power-off, per profile, plus
  lighting and battery. Each starts at *Headset default*, which leaves the headset's own
  value alone. Works with headsets that speak HID++ 2.0 on their own USB dongle or cable,
  such as the G533, G535, G633, G635, G733, G933, G935 and PRO X Wireless. Headsets whose own
  equalizer doesn't change the sound (the G733: G Hub runs its EQ on the PC) get a 10-band
  software equalizer through PipeWire instead.
- **SteelSeries Arctis Nova Pro Wireless** (and Wireless X): battery of the headset and of the
  spare battery in the base station, sidetone (off/low/medium/high), noise cancelling and
  transparency (with its level), the base station's 10-band equalizer, auto power-off, and the
  **ChatMix dial**: Gearshift adds two outputs, *Game* and *Chat*, that play into the headset,
  and the dial balances them (needs PipeWire). Like on Logitech headsets, each setting starts at
  *Headset default* and Gearshift changes nothing you haven't set. With the mixer on, the dial
  balances the mixer's Game and Chat channels instead.
- **Mixer** (any headset or speakers, needs PipeWire): *Game*, *Chat*, *Media* and *Aux* outputs
  and a *Mic* input, plus a *Master* volume. Each channel has its own output (or input) device,
  volume, mute and equalizer preset, and a *ChatMix* slider balances Game against Chat. Drag an
  app from one channel to another and Gearshift remembers it: the next time the app plays, it
  goes to the same channel. Apps you haven't sorted play in Game. Each channel also has its own
  tab with a 10-band **parametric equalizer** (drag the points on the curve; peak, shelf, low/high
  pass and notch bands) and presets you can save. Game and Media also get **spatial audio**:
  the channel becomes a 7.1 output that is mixed down in *headphone* or *speaker* mode, tuned
  between *Performance* and *Immersion* (room reflections) and by distance, and you can drag the
  virtual speakers around your head. The Mic gets **noise suppression** (RNNoise, needs the
  `noise-suppression-for-voice` plugin), a **noise gate** set against a live level meter, and
  *Listen to my mic* to hear yourself after all of that (a software sidetone).
  Every strip has a **level meter**, and **streamer mode** adds a second set of sliders for a
  separate stream mix, *Stream (Gearshift)*, to pick in OBS. Open it with **MIXER** at the top
  of the window.
- Works on **Wayland and X11**: buttons are remapped below the compositor (evdev/uinput).
- **Tray icon:** closing the window keeps Gearshift in the tray, where you can open or quit
  it (turn this off in the gear menu). `gearshift --hidden` starts straight into the tray.

| Sensitivity | Assignments |
|---|---|
| ![](docs/sensitivity.png) | ![](docs/assignments.png) |
| **Lighting** | **Games & applications** |
| ![](docs/lighting.png) | ![](docs/profiles.png) |

| **Mixer** | **Channel tab** |
|---|---|
| ![](docs/mixer.png) | ![](docs/mixer-eq.png) |

## Tested devices

| Device | Connection | Status |
|---|---|---|
| G502 LIGHTSPEED | LIGHTSPEED receiver | DPI, report rate, lighting, buttons |
| PRO X 2 (mouse) | USB cable | DPI, report rate |
| G915 WIRELESS | LIGHTSPEED receiver | lighting, G-keys, key remapping |

Other HID++ 2.0 devices (most G mice and keyboards since around 2017) should work, since
Gearshift asks each device what it supports. Headset support is new and not tested on real
hardware yet: a probe from your headset helps a lot. Please
[report your device](../../issues/new?template=device-report.yml), whether it works or not.

## Install

### Windows

Windows 10 (1809) or 11, 64-bit. Download `Gearshift-*-Windows-x64-Setup.exe` from the
[latest release](../../releases/latest) and run it. It installs for your user only and needs no
administrator rights, no driver and no Python. To update, run the newer installer; to remove it,
use *Settings → Apps*. The installer isn't signed yet, so SmartScreen may say "Windows protected
your PC": choose *More info → Run anyway*.

**Quit G HUB first** (also from the tray): two tools controlling one device fight each other.

Gearshift runs in the tray, and profiles only switch while it runs. *Start with Windows* is in the
gear menu. Quitting it from the tray gives the devices back.

What is different from Linux:

- **Extra mouse buttons and G-keys** (G6 and up, G1–G5 on a keyboard …) come straight from the
  device over HID++, so only that device's button is remapped.
- **Left, right, wheel click, back, forward and ordinary keys** are caught with Windows' input
  hooks, which can't tell devices apart: an assignment on *Back* also applies to the back button
  of another mouse. The hooks only run while the active profile assigns such a button, or while you
  record keys. Recording works with any keyboard.
- Windows doesn't let normal programs type into programs that run as administrator, so
  assignments that press keys have no effect there. Some anti-cheat systems ignore or object to
  input made by software; check the rules of your game.
- **Per-app profiles** match the program's `.exe` name, such as `cs2.exe`.
- The **mixer**, the software equalizer and ChatMix need PipeWire and are Linux-only. Headset
  settings stored in the headset itself (sidetone, equalizer, power-off …) are supported.

Profiles are in `%APPDATA%\Gearshift\config.json`, the service log in
`%LOCALAPPDATA%\Gearshift\gearshiftd.log`. To see what your devices support, quit Gearshift and run
this in a terminal:

```powershell
& "$env:LOCALAPPDATA\Programs\Gearshift\gearshiftd.exe" --probe
```

#### Build the Windows installer

With Python 3.13 and [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`winget install JRSoftware.InnoSetup`):

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -e .[windows-build]
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
```

GitHub builds it too: every run of the *windows* workflow has the installer under *Artifacts*, and
publishing a release attaches it to the release.

### macOS

Open the `Gearshift-*-macOS-*-Installer.dmg` for your Mac. In the **Install Gearshift** window,
drag **Gearshift** onto **Applications**, then launch it from Applications. Quit the old copy
before replacing it. The app includes its own Python, Qt, and device service. Closing the
window can keep it running in the menu bar. Quit Gearshift from the menu bar or with **⌘Q** to
stop the service.

The macOS port uses shared HID access for DPI, report rate, lighting, battery, and supported
headset hardware settings. Per-app profiles match the frontmost app's bundle ID, such as
`com.apple.Safari`. Rules can use wildcards. The app picker lists running apps by name and ID.
Button remapping, G-Shift, macros, and PipeWire features (mixer, software EQ, and ChatMix)
are not available on macOS yet.

The local build is ad hoc signed. Distribution with standard Gatekeeper approval requires
a Developer ID signature and Apple notarization. If macOS denies device access, check
**System Settings → Privacy & Security → Input Monitoring** for Gearshift, then quit and
reopen it. Quit other device managers while using Gearshift with the same device.

Profiles are stored in `~/Library/Application Support/Gearshift/config.json`. The service log
is at `~/Library/Logs/Gearshift/gearshiftd.log`. To inspect device discovery or try the interface
with sample devices, use the app executable (quit any running instance before a probe):

```bash
/Applications/Gearshift.app/Contents/MacOS/Gearshift --service --probe -v
/Applications/Gearshift.app/Contents/MacOS/Gearshift --demo
```

#### Build the macOS disk image

From the repository on a Mac with Python 3.13 or 3.14 and the Xcode command line tools:

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -e '.[macos-build]'
./packaging/macos/build.sh
```

The build produces `dist/Gearshift.app` and a drag-to-install disk image in `dist/`. The
architecture follows the Python interpreter. The build targets macOS 15 or the Python
runtime's deployment target, whichever is newer. Set `GEARSHIFT_MACOS_MIN_VERSION` to raise
that minimum, or `GEARSHIFT_PYTHON` to build with a different environment.

### Linux

The same on every distro: Arch, Bazzite, Fedora (Silverblue too), Ubuntu, Mint, openSUSE and others.

```bash
git clone https://github.com/dmahringer/gearshift && cd gearshift
./install.sh
```

**Update:** `git pull && ./install.sh` in the same folder. The service and an open window switch
to the new version by themselves. **Remove:** `./uninstall.sh`.

`install.sh` installs into your home folder (no layering, no reboot, nothing to rebuild), and
only uses sudo for one udev rule that gives your user access to Logitech devices. You need
Python 3.10 or newer; after a big Python upgrade, run `./install.sh` again.

Moving from the old Arch package? Run `sudo pacman -Rns gearshift` first. Your profiles in
`~/.config/gearshift` stay. (The `PKGBUILD` stays in the repo for packagers.)

Then unplug and replug your receivers once and open **Gearshift** from your app menu.
Don't run Solaar, Piper/ratbagd or OpenRGB on the same devices at the same time: two tools
controlling one device fight each other. For the Arctis Nova Pro, the same goes for
HeadsetControl, arctis-sound-manager and nova-chatmix.

## How profiles know which app is in front

| Desktop | Detection |
|---|---|
| Windows | program in front (its `.exe` name) |
| macOS | frontmost application (bundle ID via AppKit) |
| Hyprland | focused window (Hyprland IPC) |
| KDE Plasma 5/6 | focused window (a small KWin script) |
| Steam Game Mode / Gamescope, GNOME, Sway, others | the running game: Steam/Proton games by their Steam ID, Lutris/Heroic/Bottles games by their `.exe` name |

Rules look the same on every desktop: `steam_app_730` is Counter-Strike 2 under Steam, and
wildcards work (`steam_app_*`). Prefix a rule with `title:` to match the window title with a
regex instead. To force a detection method, run
`gearshiftd --app-detection hyprland|kwin|games`.

## How it works

```
gearshiftd (user service)                   gearshift (GUI, PySide6)
 ├─ HID++ 2.0 over /dev/hidraw ─── DPI, report rate, lighting, battery, G-keys
 ├─ receiver link notifications ── devices appear/disappear instantly
 ├─ Hyprland / KWin / /proc ────── which app is in front → profile
 ├─ evdev grab + uinput ─────────── assignments, G-Shift, macros
 └─ unix socket (JSON) ◀──────────────────▶ GUI
```

- Profiles: `~/.config/gearshift/config.json`. They're plain JSON, so you can copy them
  between machines.
- Mice are put into *host mode* (onboard memory off) while the service runs, so DPI can
  change live. When the service stops, every device gets its onboard profiles and own
  lighting back.
- Buttons are only grabbed while the active profile remaps something on that device.
- Headset sidetone, EQ and power-off timer are only written once you set them. Gearshift
  remembers the headset's own values first and puts them back when you switch to a profile
  that doesn't set them, and when the service stops. A headset that is switched off stays
  listed as *switched off*, and gets its settings again when you switch it on.
- The software equalizer is a PipeWire filter-chain (PipeWire's own filters, nothing extra to
  install) that the service starts as an output called "&lt;headset&gt; (Gearshift EQ)", playing
  into the headset. If the headset was your default output, the EQ output becomes the default
  while it runs, and the headset is made the default again when it stops.
- The Arctis Nova Pro's base station has its own protocol (USB interface 4, vendor
  `1038`), next to HID++. Gearshift only reads it to find the headset, and never sends the
  base station's "save" command, so nothing it sets is stored in the base station. With
  ChatMix on, the dial reports its position instead of changing the volume, and two
  `pw-loopback` processes provide the Game and Chat outputs; switching ChatMix off (or
  stopping the service) makes the dial a volume knob again and makes the headset the default
  output again.
- The mixer runs one small PipeWire process per channel: a filter-chain (PipeWire's own
  filters, nothing extra to install) that plays into the channel's device (*Same as Master* /
  *Default output* = your default output from before). Gearshift computes the equalizer's filter
  coefficients itself, so every EQ change is live. Spatial audio is a simple head model, not an HRTF:
  the far ear hears each speaker a little later and only its low end, rear speakers lose some
  treble, and a timbre filter keeps stereo music as bright as without it. Immersion and Distance
  add a few quiet early reflections (at most 9 dB below the direct sound). Tuning it is live; switching it on
  or off or changing a channel's device restarts only that channel. While the mixer
  runs, Game is the default output and Mic (Gearshift) the default input; apps are sent to
  their channel the way pavucontrol moves them (the `target.object` metadata, so it needs
  WirePlumber or another session manager). An app moved somewhere else by hand is left there.
  Switching the mixer off or stopping the service brings the old default output and input back.
- The Mic's noise gate is built from PipeWire's basic filters too (its own `noisegate` never
  opens in the 1.6 releases): it follows the mic's level and fades it out over the 10 dB below
  the threshold. Noise suppression loads `librnnoise_ladspa.so` from the usual LADSPA folders
  or `~/.ladspa`; on Arch it's `pacman -S noise-suppression-for-voice`, elsewhere copy it from
  the [release zip](https://github.com/werman/noise-suppression-for-voice/releases). Streamer
  mode is one more filter-chain that mixes every channel (as apps play it, before your EQ;
  the Mic after its processing) at its own volume into *Stream (Gearshift)*, linked in with
  `pw-link`. The meters are small 8 kHz `pw-record`s that only run while the Mixer is on screen.
- After an update the service restarts itself with the new code within about 20 seconds
  (`install.sh` restarts it right away). A window left in the tray offers a restart.
- Mouse buttons the firmware doesn't send to Linux in host mode are found by reading the
  mouse's button mapping (HID++ feature 0x8110, read only). Gearshift only starts the
  mouse's button spy while one of them is assigned or the Assignments page waits for a
  press, and stops it again when the service exits.
- No compiled dependencies: Gearshift talks to evdev and uinput directly, so it installs
  on immutable distros without a compiler.

## Device pictures

The pictures are Logitech's copyrighted G HUB artwork. Gearshift doesn't include them and has
no license to them, so they are **off by default**. If you switch on *Show real device
pictures* in the gear menu, Gearshift first shows a warning; once you agree, the window
downloads each connected model's picture from `assets.openlogi.org`, an unofficial mirror run
by the [OpenLogi](https://github.com/AprilNEA/OpenLogi) project, and keeps it in
`~/.cache/gearshift/pictures`. The server sees your IP address and which model's files are
requested, nothing else. Whether you may download and use the pictures is your own
responsibility. Switch the option off again to stop the downloads.

Gearshift draws the device itself when the model has no picture, and on the Lighting and
Assignments pages when the picture doesn't show where the keys are or lacks the extra key of
your ISO layout. The legends in a picture may be for another country than your keyboard's.

## Troubleshooting

```bash
gearshiftd --probe                               # what does each device support?
GEARSHIFT_TRACE=1 gearshiftd --probe -v          # every HID++ packet
systemctl --user status gearshiftd               # is the service running?
journalctl --user -u gearshiftd -n 50            # service log
gearshift --demo                                 # the GUI with fake devices
```

## Not supported yet

Firmware updates, headset mic effects (noise reduction, Blue VO!CE), surround sound, the newer
PRO X 2 LIGHTSPEED and G522 headsets (they use a different protocol), screen-sampler and audio-visualizer lighting,
editing the profiles stored in a device's onboard memory, and receiver pairing (use Solaar
for that once). Contributions are very welcome, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits

The HID++ protocol work stands on the shoulders of [Solaar](https://github.com/pwr-Solaar/Solaar),
[libratbag](https://github.com/libratbag/libratbag) and, for headsets,
[HeadsetControl](https://github.com/Sapd/HeadsetControl), which documented much of it in the open.

The Arctis Nova Pro Wireless protocol comes from HeadsetControl,
[arctis-sound-manager](https://pypi.org/project/arctis-sound-manager/) (both GPL-3.0) and
[nova-chatmix-linux](https://github.com/Dymstro/nova-chatmix-linux) (0BSD), whose authors
worked it out first. Thank you.

Device pictures are © Logitech and come from [OpenLogi](https://github.com/AprilNEA/OpenLogi)'s
asset mirror; they are not part of this repository or its license.

## License

[GPL-3.0-or-later](LICENSE)
