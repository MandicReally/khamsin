# Khamsin for Klipper

<p align="center">
  <img src="docs/boot-screen.gif" width="640" alt="Khamsin boot screen: amber sand blows in and settles into the K logo">
</p>

**Khamsin** (kahm-SEEN) is a touchscreen interface for filament drying and annealing ovens that run [Klipper](https://github.com/Klipper3d/klipper). Set a temperature and a time, and it handles the heat, the hold and the shutoff. It's named after a hot, dry desert wind.

> [!WARNING]
> **This is a beta, tested on one oven with one screen.** Your oven still needs a hardware E-stop and an independent over-temperature cutoff.

## Klipper Configuration Requirements

What Khamsin expects in your Klipper config files:

| Section | Needed | Notes |
|---|---|---|
| `[heater_generic your_name]` | Always | Your oven's heater, with any name. `extruder` and `heater_bed` won't work. |
| `[virtual_sdcard]` and `[pause_resume]` | Always | Already included in `mainsail.cfg` and `fluidd.cfg`. |
| `[gcode_button door]` | With a door switch | It has to be named `door`. Your config also has to [cut the heat when it opens](docs/user-guide.md#door-switch). |

**Test your heater through the web interface before using Khamsin.** This will eliminate questions about whether an issue is related to Khamsin, your hardware or your Klipper configuration.

## Install

You need a Raspberry Pi running Klipper and Moonraker, with a touchscreen connected. Over SSH, run:

```sh
cd ~ && git clone https://github.com/MandicReally/khamsin.git && ./khamsin/install.sh
```

The installer asks a few questions and takes care of the rest. If you use KlipperScreen, Khamsin replaces it on the display.

## Uninstall

```sh
~/khamsin/uninstall.sh
```

This undoes what the installer changed and asks before deleting your settings.

## Documentation

- [User guide](docs/user-guide.md): heating, temperature limits, settings and the matching Mainsail theme
- [Development notes](docs/development.md): for working on the code

Found a bug in Khamsin? [Open an issue](https://github.com/MandicReally/khamsin/issues). For help with wiring or Klipper itself, try the [Klipper community](https://www.klipper3d.org/Contact.html).

## Support the Project

Khamsin is free to use. If it helps you out, here's how you can support it and the projects that come next:

- **Watch the build:** [I Turned a Wrecked Lab Oven Into a Smart Filament Dryer!](https://youtu.be/tAL98vqxPFo) on YouTube
- **Buy me a coffee:** [Ko-fi](https://ko-fi.com/mandicreally)
- **Become a member:** [Patreon](https://www.patreon.com/MandicReally)

## License

Khamsin is licensed under the [GPL-3.0 License](LICENSE).

The bundled VT323 font, by Peter Hull, is licensed separately under the [SIL Open Font License](app/fonts/OFL.txt).

## Credits

Khamsin is built to work with [Klipper](https://github.com/Klipper3d/klipper), [Moonraker](https://github.com/Arksine/moonraker), [Mainsail](https://github.com/mainsail-crew/mainsail) and [Fluidd](https://github.com/fluidd-core/fluidd). It's an independent project that isn't affiliated with any of them, doesn't include their code and makes no claim to it.

The service that starts Khamsin at boot is based on the one from [KlipperScreen](https://github.com/KlipperScreen/KlipperScreen), which is licensed under AGPL-3.0.
