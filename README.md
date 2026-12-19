# Gearshift

**Logitech G device control for Linux.** DPI, report rate, lighting, button assignments,
G-Shift, G-keys, macros, and **per-game profiles that switch automatically**, all in one
app with a G Hub-style interface.

![A game comes to the front and Gearshift switches profiles by itself](docs/demo.gif)

> Gearshift is an independent community project. It is not affiliated with, endorsed by
> or supported by Logitech. Logitech, Logitech G, G HUB and LIGHTSPEED are trademarks of
> Logitech.

## Features

- **Per-app profiles:** switch DPI, lighting and buttons when a game or app comes to the
  front (Hyprland, KDE Plasma, Steam Game Mode, GNOME and more, see below).
- **Sensitivity:** up to 5 DPI levels, DPI shift ("sniper") and report rate.
- **Assignments:** remap any button or key to key combos, mouse buttons, media keys, DPI
  actions, shell commands or macros. Includes a G-Shift layer and G-keys on keyboards
  (they act as F1–F5 until you assign them). Press a button on the device to select it.
  On a G502, G6 (sniper) to G9 and the wheel tilts are listed by name. Extra mouse buttons
  that don't reach Linux in host mode are read over HID++ instead, so they can be assigned too.
- **Macros:** recorded with timing, in *no repeat*, *repeat while held* and *toggle* modes.
  While you record (a macro or a key for a button), the service grabs your Logitech keyboard,
  so shortcuts like Alt+F4 or Super are recorded instead of acting on the desktop. Keys from
  other keyboards still reach the desktop. For those, switch on CTRL/SHIFT/ALT/SUPER under
  the field and press only the key: Super+L is recorded without the screen locking.
  Click outside the field to stop recording.
- **Lighting:** fixed, breathing, colour cycle, pulse and ripple, per zone. Per-key keyboards
  are painted key by key. *Device default* leaves the device's own lighting alone.
- **Device illustrations** lit live with your lighting (breathing, cycle and ripple animate),
  with a full ISO/ANSI keyboard layout in your language. In Assignments, click a key or button
  on the drawing to select it.
- **Battery** level for wireless devices.
- Works on **Wayland and X11**: buttons are remapped below the compositor (evdev/uinput).
- **Tray icon:** closing the window keeps Gearshift in the tray, where you can open or quit
  it (turn this off in the gear menu). `gearshift --hidden` starts straight into the tray.

| Sensitivity | Assignments |
|---|---|
| ![](docs/sensitivity.png) | ![](docs/assignments.png) |
| **Lighting** | **Games & applications** |
| ![](docs/lighting.png) | ![](docs/profiles.png) |

## Tested devices

| Device | Connection | Status |
|---|---|---|
| G502 LIGHTSPEED | LIGHTSPEED receiver | DPI, report rate, lighting, buttons |
| G915 WIRELESS | LIGHTSPEED receiver | lighting, G-keys, key remapping |

Other HID++ 2.0 devices (most G mice and keyboards since around 2017) should work, since
Gearshift asks each device what it supports. Please
[report your device](../../issues/new?template=device-report.yml), whether it works or not.

## Install

**Arch and Arch-based (pacman):**

```bash
git clone https://github.com/dmahringer/gearshift && cd gearshift
makepkg -si
systemctl --user enable --now gearshiftd     # on Hyprland: exec-once = gearshiftd
```

To update: `git pull && makepkg -sif`. The `-f` matters: between releases the version
number stays the same, and without it makepkg reinstalls the package it built last time.

**Everything else, including Bazzite, Fedora (Silverblue too), Ubuntu, Mint and openSUSE:**

```bash
git clone https://github.com/dmahringer/gearshift && cd gearshift
./install.sh
```

`install.sh` installs into your home folder (no layering, no reboot), and only uses sudo
once, for one udev rule that gives your user access to Logitech devices. `./uninstall.sh`
removes everything.

Then unplug and replug your receivers once and open **Gearshift** from your app menu.
Don't run Solaar, Piper/ratbagd or OpenRGB on the same devices at the same time: two tools
controlling one device fight each other.

## How profiles know which app is in front

| Desktop | Detection |
|---|---|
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
- After an update the service restarts itself with the new code within about 20 seconds
  (`install.sh` restarts it right away). A window left in the tray offers a restart.
- Mouse buttons the firmware doesn't send to Linux in host mode are found by reading the
  mouse's button mapping (HID++ feature 0x8110, read only). Gearshift only starts the
  mouse's button spy while one of them is assigned or the Assignments page waits for a
  press, and stops it again when the service exits.
- No compiled dependencies: Gearshift talks to evdev and uinput directly, so it installs
  on immutable distros without a compiler.

## Troubleshooting

```bash
gearshiftd --probe                               # what does each device support?
GEARSHIFT_TRACE=1 gearshiftd --probe -v          # every HID++ packet
systemctl --user status gearshiftd               # is the service running?
journalctl --user -u gearshiftd -n 50            # service log
gearshift --demo                                 # the GUI with fake devices
```

## Not supported yet

Firmware updates, headset EQ and mic effects, screen-sampler and audio-visualizer lighting,
editing the profiles stored in a device's onboard memory, and receiver pairing (use Solaar
for that once). Contributions are very welcome, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits

The HID++ protocol work stands on the shoulders of [Solaar](https://github.com/pwr-Solaar/Solaar)
and [libratbag](https://github.com/libratbag/libratbag), which documented much of it in the open.

## License

[GPL-3.0-or-later](LICENSE)
