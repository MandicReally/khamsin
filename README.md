# Khamsin for Klipper

<p align="center">
  <img src="docs/boot-screen.gif" width="640" alt="Khamsin boot screen: amber sand blows in and settles into the K logo">
</p>

Khamsin is a Python/GTK 4 touchscreen for a Klipper-controlled filament drying and annealing oven. It can run a local simulator or connect to Moonraker.

## Install

You need a Raspberry Pi that already runs Klipper, Moonraker and your oven's `[heater_generic]` heater, with a touchscreen connected. Over SSH, copy and paste:

```sh
cd ~ && git clone https://github.com/MandicReally/khamsin.git
```

```sh
./khamsin/install.sh
```

It finds your oven's heater, asks for your temperature limit, and then:

- installs everything Khamsin needs. The font is included.
- sets up [manual heat](#manual-heat). It adds one line to `printer.cfg`, saves a backup first, and puts the original back if Klipper cannot start.
- starts Khamsin at boot. If KlipperScreen is enabled, it asks before turning it off.
- adds Khamsin to the update list in Mainsail and Fluidd.

You can run it again at any time. Your settings are kept.

To remove Khamsin, run `./khamsin/uninstall.sh`. It undoes the changes above and asks before deleting your settings or the app folder. It leaves Klipper, Moonraker, Mainsail and the system packages installed. It refuses to run while the oven is in use.

Shut the Pi down from the **Power** screen before cutting its power, especially after an update. Files that are still being saved can be lost.

### What your Klipper setup needs

Khamsin works with any board Klipper supports. It never uses pins itself: the touchscreen sends ordinary Klipper commands, and the pins stay in your own `printer.cfg`. Your names for things don't matter, with two exceptions:

- The oven heater must be a `[heater_generic]`, with any name. Setting it up as `extruder` or `heater_bed` isn't supported. If you have more than one, the installer asks which heats the oven.
- A door switch, if you have one, must be `[gcode_button door]`. Manual heat refuses to start while it reads open.

Every other temperature Klipper reports, such as a `[temperature_sensor]` in the load, is found by itself. See [Temperatures](#temperatures).

To start your own G-code recipes from the touchscreen, list them in `moonraker.local.json`, in the format shown in [the example](klipper/bench/moonraker.example.json).

The sections below cover doing each part by hand.

## Try the simulator

From a Raspberry Pi OS desktop session, install GTK and the Python bindings, then run the app from the repository directory. The app opens fullscreen on the current display. [PyGObject setup guide](https://pygobject.gnome.org/getting_started.html)

```sh
sudo apt update
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0
/usr/bin/python3 oven_ui.py
```

With no arguments, the app uses the simulator. Choose a profile and tap **Start** to see an accelerated cycle. Use **Simulation** to jump to individual states, including a two-stage anneal, a fault and a lost connection.

## Test through Moonraker with the heater output disabled

1. Clone or update this repository on the Pi. In the Klipper configuration folder, add [oven-ui-status.cfg](klipper/bench/oven-ui-status.cfg) and [oven-status.cfg](klipper/oven-status.cfg), and include both from `printer.cfg`. They add a Pi temperature sensor and status macros. If you already have an `OVEN_STATUS` macro, use the [status contract](#klipper-status-contract) to adapt the fixture. The test uses an existing, working Klipper setup with `[virtual_sdcard]` and `[pause_resume]`.
2. Save and restart Klipper. Upload [oven-ui-bench.gcode](klipper/bench/oven-ui-bench.gcode) to the top level of Mainsail's G-code files. This job publishes phases and uses short waits. It issues zero heater or movement commands. Keep the heater output disabled for commissioning and check that the oven's `CANCEL_PRINT` clears heater targets and handles fan cooldown.
3. From the repository directory on the Pi, use the bench settings and open the touchscreen. The fixture labels the sensor **Pi temperature**. If your Moonraker instance requires authentication, set `MOONRAKER_API_KEY` in your local environment before launching. [Moonraker authentication](https://moonraker.readthedocs.io/en/latest/external_api/authorization/)

   ```sh
   /usr/bin/python3 oven_ui.py --moonraker klipper/bench/moonraker.example.json --enable-controls
   ```

4. Tap **Start** to run the bench job. Check Heating, Holding with a 30-second countdown, Cooling and Complete. Repeat and tap **Stop** during the hold. Confirm the job cancels in Mainsail and the target stays cleared. Start the same file in Mainsail, then close and reopen the app during the hold to check that the recipe and remaining time recover.

Omit `--enable-controls` for read-only monitoring. For your oven, copy the example to `moonraker.local.json`, set `chamber_object` to your chamber heater or sensor object, remove the bench-specific `temperature_label` and list the G-code files you want selectable on the touchscreen. Use the exact filenames relative to Moonraker's G-code directory. To find the available objects on the default local Moonraker port, open `http://127.0.0.1:7125/printer/objects/list`.

## Manual heat

Tap **Target** to enter any temperature and hold time without a G-code file. Klipper runs the timer and turns the heater off at the end, so the touchscreen app is not needed to finish a run. The installer sets this up. Its settings are in `khamsin.cfg`, next to `printer.cfg`, and the macros are linked from this repository so that updates reach them. It needs `[virtual_sdcard]` and `[pause_resume]`.

The hold starts within 2 °C of the target. The countdown stops while the job is paused or the chamber is more than 10 °C below target. The run ends with an error and the heater off after two hours in total below temperature. It refuses to start while `[gcode_button door]`, if you have one, reads open.

With **Hold timer starts from** set to **Main** under [Temperatures](#temperatures), the hold waits for the sensor shown as the big number instead, such as a probe in a salt bath. The heater still controls from its own sensor, so a load that never comes within 2 °C of the target ends the run after the two hours. G-code recipes time their holds themselves.

If opening the door pauses the job in your configuration, **Start** becomes **Resume**. Close the door and tap it to reheat and continue. For this to work, your `RESUME` macro must restore the heater target.

### Raising the temperature limit

Manual heat stops at 230 °C by default. Two settings control how hot the oven may go, and both need a Klipper restart:

1. `max_temp` under `[heater_generic chamber]` in `printer.cfg`. Klipper shuts down if the chamber reads above it.
2. `variable_max_target` in `khamsin.cfg`. This is the highest target the touchscreen accepts. Do not edit the files in the `khamsin` folder, because that blocks updates.

Keep `max_temp` comfortably above `variable_max_target`, because the chamber overshoots its target. The oven this was built for uses 250 and 230. With the two set too close together, a normal overshoot can shut Klipper down during a run, so manual heat refuses targets within 10 °C of `max_temp`.

Before raising either one, confirm that the sensor, its wiring and amplifier, the heater, fan, door seals, insulation and nearby electronics are rated for the higher temperature. Match the independent over-temperature cutoff to the new limit, and watch the first run. These limits apply to manual heat. G-code recipes are limited only by `max_temp`.

The display shows three digits, so it cannot go past 999 °C. Kilns are not supported: manual heat has no controlled ramps.

This is software control. An oven still needs a hardware E-stop and an independent over-temperature cutoff.

## Temperatures

Under **☰ → Preferences → Temperatures**, every temperature Klipper reports is listed with its reading:

- **Main** puts that sensor on the big number. When it isn't the oven heater, the heater's reading shows smaller beside it, so you can always see what Klipper is controlling.
- **Top bar** adds that sensor's reading to the bar at the top of the home screen. Up to four fit. On a narrow screen they shorten to fit, never the clock.
- **Hold timer starts from** chooses whether manual heat's hold waits for the heater's sensor or the big number's. See [Manual heat](#manual-heat).

Alerts, the cooldown notice and the checks before Start always use the oven heater.

## Menu

Tap **☰** on the home screen.

| Screen | What it does | Needs |
|---|---|---|
| Wi-Fi | Join, rejoin or change networks with an on-screen keyboard. Hidden networks and company logins are not supported. | NetworkManager |
| Display | Rotate 180°, brightness, dim when idle, the Mainsail theme. **Colors** opens the interface style (Digital or Modern), temperature digits, temperature color and highlight color | X11 for rotation, a Linux backlight for brightness and dimming |
| Preferences | °C or °F, 12-hour or 24-hour clock, screen lock and hold presets. **Temperatures** chooses which sensors the home screen shows. | |
| Oven status | Door, fans and temperatures that Klipper reports | Moonraker |
| Alerts | Fill the screen when a run finishes or the chamber cools | |
| System | IP address and versions. **Power** opens the power screen. | |
| Power | Restart the app or Klipper, reboot or shut down the Pi. Refused during a run or while a heater target is set. | `--enable-controls` |

A short boot screen plays when the app opens. Tap to skip it. It gives way at once to an active run, a fault, or any other state that needs attention.

Rotation turns the picture and touch together, but not the boot text. Dimming never happens during a run or while an alert is on screen, and the touch that wakes the screen does nothing else. Choices are saved in `~/.config/khamsin/settings.json`. Klipper always works in °C.

The screen lock turns on after the idle time you choose and whenever the app starts. While locked, only **Stop**, **OK** and **Hold to unlock** respond. It guards against bumps and curious hands, not intruders: there is no PIN, and Mainsail can still control the oven.

To change one of the four hold presets, enter a hold time under **Target**, then press and hold a preset button for a second.

While the app joins a network, the password is briefly visible to other users logged in to the Pi, because it is passed to the `nmcli` command. NetworkManager then stores it as usual.

A fault fills the screen with Klipper's explanation. With controls enabled, it offers **Restart Klipper** after a shutdown, or **Clear** after a run that ended in an error. **Clear** also turns the heaters off.

## Start at boot

On a Pi without a desktop, get `moonraker.local.json` working from the command line first. Then run this as your normal user:

```sh
sh deploy/install-service.sh
```

It installs the packages it needs and starts the touchscreen at boot with controls enabled. It also lets your user change Wi-Fi and brightness, and lets X start from a service. Use `--read-only` for monitoring, `--simulator` to try it without an oven, `--replace-klipperscreen` if KlipperScreen's service is also enabled, or `--remove` to undo it.

On a Pi that boots to the desktop, use `sh deploy/install-autostart.sh` instead. In that case, turn off **Screen Blanking** in `sudo raspi-config` under **Display Options**.

## Mainsail theme

Khamsin can dress Mainsail to match the touchscreen: black panels with thin borders, the amber highlight, VT323 titles, and the Khamsin logo and browser icon. It is off until you turn it on. On the touchscreen, open **☰**, **Display** and turn on **Mainsail theme**. Without the touchscreen, run this from the repository folder on the Pi:

```sh
python3 app/mainsail_theme.py on
```

Use `off` to remove it, or `status` to check. The uninstaller also removes it. Then reload Mainsail. If the old look remains, clear the browser cache with Ctrl+Shift+R.

Mainsail's theme menu has no effect while this is on, because Mainsail lets a custom theme take the place of the chosen one. Turn it off to use the menu again. [Mainsail custom themes](https://docs.mainsail.xyz/features/custom-themes/)

The files in [mainsail-theme](app/mainsail-theme) go into the `.theme` folder in Klipper's config folder, with `khamsin.json` listing what was added. Turning it off removes only those files. If you edit one of them in Mainsail, it is left in place. If Mainsail already has a custom theme of your own, Khamsin refuses to replace it. While it is on, the touchscreen app brings the files up to date each time it starts, so updates reach Mainsail.

## Updates

The installer adds Khamsin to the update list in Mainsail and Fluidd. To do only that step:

```sh
sh deploy/install-updates.sh
```

This needs a copy cloned from GitHub over https, on the `main` branch. It adds Khamsin to `moonraker.conf`, lets Moonraker restart its service, and restarts Moonraker. Mainsail and Fluidd then offer each released version. Moonraker refuses to update during a run. Restart Klipper after an update to load any macro changes.

To publish a version, merge it to `main` and push a tag such as `v0.2.0`. Commits without a tag are not offered.

## Klipper status contract

- The app reads the configured chamber object's `temperature` and `target`, plus job state and filename from `print_stats`. Start submits the selected file through Moonraker. Stop calls the regular job cancel endpoint and displays the resulting controller state. [Moonraker printer API](https://moonraker.readthedocs.io/en/latest/external_api/printer/)
- The optional status macro publishes `phase` as `heating`, `holding`, or `cooling` during an active job. For a hold, publish one-based `stage`, `stages`, `hold_seconds`, and `hold_started_at` when the oven reaches the recipe's target condition. Publish the first phase at the start of each recipe.
- `hold_started_at` uses seconds on the same clock as `print_stats.total_duration`. This clock advances for jobs without extrusion. The initial contract counts elapsed time during pauses. If a recipe excludes time spent paused, update its published hold-start offset when it resumes. The app can still report active jobs if the macro is absent, with hold timing unavailable. [Klipper job timing source](https://github.com/Klipper3d/klipper/blob/master/klippy/extras/print_stats.py)

## Review other displays

The reference display is the 800 × 480 landscape PiTFT43. The app uses GTK's logical dimensions, with compact spacing for smaller landscape windows, stacked cards for narrow portrait displays and larger type on larger screens.

```sh
/usr/bin/python3 oven_ui.py --windowed --size 800 480 --scene hold
/usr/bin/python3 oven_ui.py --windowed --size 640 360 --scene disconnected
/usr/bin/python3 oven_ui.py --windowed --size 480 800 --scene anneal
```

Press **Esc** to leave fullscreen, or to exit from the windowed dashboard. `--scene` skips the boot screen. Add `--hide-cursor` to check the touch-only view. On Windows, install GTK 4 and Python GObject in an MSYS2 UCRT64 environment and run `python oven_ui.py --windowed` there. [GTK on Windows](https://www.gtk.org/docs/installations/windows/)

The code is in the `app` folder, and `oven_ui.py` at the top level starts it. In `app`, `oven_ui.py` builds the home, profile and manual heat screens, `menu_ui.py` builds the rest, `widgets.py` holds shared GTK helpers, `readout.py` draws the segment temperature and hold bar from the geometry in `segments.py` and plays the boot screen, `splash.py` draws the boot animation from `logo/khamsin-logo.svg`, `manual_entry.py` handles the manual heat keypad, `display.py` controls rotation and brightness, `network.py` handles Wi-Fi, `preferences.py` saves choices, `alerts.py` decides when to notify, `appearance.py` holds the styles and colors, `fonts/` holds the bundled font, `style.css` defines the display styles, `mainsail_theme.py` turns the Mainsail theme on and off, `simulation.py` supplies simulated readings and `moonraker.py` handles live status and commands. The tests are in `tests`. Run `python -m unittest -v` to exercise the integration against a local Moonraker HTTP fixture.

## License

Khamsin is free software under the [GNU General Public License v3.0](LICENSE). It comes with no warranty.

The interface uses [VT323](https://fonts.google.com/specimen/VT323) by Peter Hull, bundled under the [SIL Open Font License 1.1](app/fonts/OFL.txt). It loads from the `app/fonts` folder, so it does not need to be installed. The Mainsail theme carries its own copy.
