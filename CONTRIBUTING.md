# Contributing to Gearshift

Thanks for helping! The most useful contributions right now are **device reports** and
**support for more devices/features**.

## Reporting a device

Open an issue with the *Device report* template and include the output of
`gearshiftd --probe`. If a setting doesn't apply, also include a trace:

```bash
GEARSHIFT_TRACE=1 gearshiftd -v 2>&1 | tee gs.log   # change the setting once, then Ctrl+C
```

That log shows every HID++ packet and the device's answers, which is usually all that's
needed to fix it.

## Development setup

```bash
git clone https://github.com/dmahringer/gearshift && cd gearshift
python -m venv .venv && . .venv/bin/activate
pip install -e . pytest
python -m pytest tests                 # no hardware needed
gearshift --demo                       # GUI against fake devices
gearshiftd -v                          # the real service (stop the installed one first:
                                       #   systemctl --user stop gearshiftd)
```

## Code map

| Path | What |
|---|---|
| `gearshift/hidpp/transport.py` | hidraw I/O, request/response matching, packet trace |
| `gearshift/hidpp/device.py` | HID++ 2.0 feature discovery and calls, error codes |
| `gearshift/hidpp/features.py` | one function per HID++ feature (DPI, lighting, battery, G-keys, headset sidetone/EQ …) |
| `gearshift/hidpp/manager.py` | finding devices, receivers, hotplug, device ids |
| `gearshift/daemon.py` | the service: applying profiles, actions, IPC |
| `gearshift/remap.py` | button grab, assignments, G-Shift, macros, press-to-select |
| `gearshift/evdev_lite.py` | minimal evdev/uinput via ioctl (no compiled deps) |
| `gearshift/softeq.py` | software equalizer for headsets (PipeWire filter-chain) |
| `gearshift/steelseries.py` | SteelSeries Arctis Nova Pro Wireless: the base station's own protocol (second backend next to HID++) |
| `gearshift/chatmix.py` | ChatMix: Game and Chat outputs (pw-loopback) balanced by the Nova Pro's dial |
| `gearshift/mixer.py` | the mixer: Game/Chat/Media/Aux/Mic channels (a PipeWire filter-chain each), parametric EQ maths, presets, spatial audio (Game and Media), mic noise gate/suppression, streamer mode, apps remembered per channel |
| `gearshift/appwatch.py` | which app is in front (Hyprland, KWin, running games) |
| `gearshift/hidpp/windows.py` | Windows: HID++ over HIDAPI, joining the collections Windows splits a device into |
| `gearshift/winput.py`, `gearshift/scancodes.py` | Windows: assignments and recording with input hooks and SendInput, press-to-select with raw input |
| `gearshift/winapps.py` | Windows: which program is in front |
| `packaging/windows/` | Windows app (PyInstaller), installer (Inno Setup) and the test that installs it |
| `gearshift/config.py` | profile storage |
| `gearshift/gui/` | the PySide6 interface (`gui/mixer.py`: the Mixer page) |
| `tests/fake_device.py` | simulated mouse, keyboard, headset, receiver: add your device here |
| `tests/test_steelseries.py` | simulated Nova Pro base station |

## Adding support for a feature

1. Add the feature's calls to `hidpp/features.py`. Raise `FeatureMissing` (via `dev.has()`)
   when the device doesn't have it, so probing stays safe.
2. Teach the fake devices in `tests/fake_device.py` to answer those calls, and write a
   test, ideally from a real trace.
3. Use it in `daemon.py` and expose it in the GUI.

Two rules matter more than anything else:

- **Probing must never change device state.** Only applying a profile may.
- **Leave devices the way you found them.** If you take over something (host mode, lighting,
  G-keys), give it back in `Daemon.restore_devices()`.

## Pull requests

Keep them focused, make sure `python -m pytest tests` passes, and mention which hardware
you tested on (or that you couldn't).
