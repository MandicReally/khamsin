# Khamsin

Khamsin is a Python/GTK 4 touchscreen for a Klipper-controlled filament drying and annealing oven. It can run a local simulator or connect to Moonraker.

![Simulated drying hold at 800 × 480](preview.png)

## Run on Raspberry Pi OS

From a Raspberry Pi OS desktop session, install GTK and the Python bindings, then run the app from the repository directory. The app opens fullscreen on the current display. [PyGObject setup guide](https://pygobject.gnome.org/getting_started.html)

```sh
sudo apt update
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0
/usr/bin/python3 oven_ui.py
```

With no arguments, the app uses the simulator. Choose a profile and tap **Start** to see an accelerated cycle. Use **Simulation** to jump to individual states, including a two-stage anneal, a fault and a lost connection.

## Test through Moonraker with the heater output disabled

1. Clone or update this repository on the Pi. In the Klipper configuration folder, add [oven-ui-status.cfg](bench/oven-ui-status.cfg) and include it from `printer.cfg` with `[include oven-ui-status.cfg]`. The fixture adds a Pi temperature sensor and status macros. If you already have an `OVEN_STATUS` macro, use the [status contract](#klipper-status-contract) to adapt the fixture. The test uses an existing, working Klipper setup with `[virtual_sdcard]` and `[pause_resume]`.
2. Save and restart Klipper. Upload [oven-ui-bench.gcode](bench/oven-ui-bench.gcode) to the top level of Mainsail's G-code files. This job publishes phases and uses short waits. It issues zero heater or movement commands. Keep the heater output disabled for commissioning and check that the oven's `CANCEL_PRINT` clears heater targets and handles fan cooldown.
3. From the repository directory on the Pi, use the bench settings and open the touchscreen. The fixture labels the sensor **Pi temperature**. If your Moonraker instance requires authentication, set `MOONRAKER_API_KEY` in your local environment before launching. [Moonraker authentication](https://moonraker.readthedocs.io/en/latest/external_api/authorization/)

   ```sh
   /usr/bin/python3 oven_ui.py --moonraker bench/moonraker.example.json --enable-controls
   ```

4. Tap **Start** to run the bench job. Check Heating, Holding with a 30-second countdown, Cooling and Complete. Repeat and tap **Stop** during the hold. Confirm the job cancels in Mainsail and the target stays cleared. Start the same file in Mainsail, then close and reopen the app during the hold to check that the recipe and remaining time recover.

Omit `--enable-controls` for read-only monitoring. For your oven, copy the example to `moonraker.local.json`, set `chamber_object` to your chamber heater or sensor object, remove the bench-specific `temperature_label` and list the G-code files you want selectable on the touchscreen. Use the exact filenames relative to Moonraker's G-code directory. To find the available objects on the default local Moonraker port, open `http://127.0.0.1:7125/printer/objects/list`.

## Manual heat

Tap **Target** to enter any temperature and hold time without a G-code file. Klipper runs the timer and turns the heater off at the end, so the touchscreen app is not needed to finish a run. To enable it on an oven with a `[heater_generic chamber]` heater:

1. From the repository directory, link the two files it needs. Links keep them current when you update Khamsin. If you copied them earlier, delete the copies first.

   ```sh
   ln -s "$PWD/klipper/oven-manual-heat.cfg" ~/printer_data/config/
   ln -s "$PWD/klipper/oven-manual-heat.gcode" ~/printer_data/gcodes/
   ```

2. Add `[include oven-manual-heat.cfg]` to `printer.cfg`. Check that the 230 °C limit suits your oven, and [change it](#raising-the-temperature-limit) if not.
3. Restart Klipper. **Target** becomes a button when the oven is idle and controls are enabled.

The hold starts within 2 °C of the target. The countdown stops while the job is paused or the chamber is more than 10 °C below target. The run ends with an error and the heater off after two hours in total below temperature. It refuses to start while `[gcode_button door]`, if you have one, reads open.

If opening the door pauses the job in your configuration, **Start** becomes **Resume**. Close the door and tap it to reheat and continue. For this to work, your `RESUME` macro must restore the heater target.

### Raising the temperature limit

Manual heat stops at 230 °C by default. Two settings control how hot the oven may go, and both need a Klipper restart:

1. `max_temp` under `[heater_generic chamber]` in `printer.cfg`. Klipper shuts down if the chamber reads above it.
2. `variable_max_target`, the highest target the touchscreen accepts. Set it in `printer.cfg`, below the include. Editing `oven-manual-heat.cfg` itself blocks updates.

   ```ini
   [include oven-manual-heat.cfg]

   [gcode_macro OVEN_MANUAL_HEAT]
   variable_max_target: 230
   ```

Keep `max_temp` comfortably above `variable_max_target`, because the chamber overshoots its target. The oven this was built for uses 250 and 230. With the two set too close together, a normal overshoot can shut Klipper down during a run, so manual heat refuses targets within 10 °C of `max_temp`.

Before raising either one, confirm that the sensor, its wiring and amplifier, the heater, fan, door seals, insulation and nearby electronics are rated for the higher temperature. Match the independent over-temperature cutoff to the new limit, and watch the first run. These limits apply to manual heat. G-code recipes are limited only by `max_temp`.

The display shows three digits, so it cannot go past 999 °C. Kilns are not supported: manual heat has no controlled ramps.

This is software control. An oven still needs a hardware E-stop and an independent over-temperature cutoff.

## Menu

Tap **☰** on the home screen.

| Screen | What it does | Needs |
|---|---|---|
| Wi-Fi | Join, rejoin or change networks with an on-screen keyboard. Hidden networks and company logins are not supported. | NetworkManager |
| Display | Rotate 180°, brightness, dim when idle, °C or °F. **Colors** opens the interface style (Digital or Modern), temperature digits, temperature color and highlight color | X11 for rotation, a Linux backlight for brightness and dimming |
| Oven status | Door, fans and temperatures that Klipper reports | Moonraker |
| Alerts | Fill the screen when a run finishes or the chamber cools | |
| System | IP address and versions | |
| Power | Restart the app or Klipper, reboot or shut down the Pi. Refused during a run or while a heater target is set. | `--enable-controls` |

Rotation turns the picture and touch together, but not the boot text. Dimming never happens during a run, and the touch that wakes the screen does nothing else. Choices are saved in `~/.config/khamsin/settings.json`. Klipper always works in °C.

While the app joins a network, the password is briefly visible to other users logged in to the Pi, because it is passed to the `nmcli` command. NetworkManager then stores it as usual.

A fault fills the screen with Klipper's explanation. With controls enabled, it offers **Restart Klipper** after a shutdown, or **Clear** after a run that ended in an error. **Clear** also turns the heaters off.

## Start at boot

On a Pi without a desktop, get `moonraker.local.json` working from the command line first. Then run this as your normal user:

```sh
sh deploy/install-service.sh
```

It installs the packages it needs and starts the touchscreen at boot with controls enabled. It also lets your user change Wi-Fi and brightness, and lets X start from a service. Use `--read-only` for monitoring, `--simulator` to try it without an oven, `--replace-klipperscreen` if KlipperScreen's service is also enabled, or `--remove` to undo it.

On a Pi that boots to the desktop, use `sh deploy/install-autostart.sh` instead. In that case, turn off **Screen Blanking** in `sudo raspi-config` under **Display Options**.

## Updates

After starting Khamsin at boot, add it to Mainsail's update manager:

```sh
sh deploy/install-updates.sh
```

This needs a copy cloned from GitHub over https, on the `main` branch. It adds Khamsin to `moonraker.conf`, lets Moonraker restart its service, and restarts Moonraker. Mainsail then offers each released version. Moonraker refuses to update during a run. Restart Klipper after an update to load any macro changes.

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

Press **Esc** to leave fullscreen, or to exit from the windowed dashboard. Add `--hide-cursor` to check the touch-only view. On Windows, install GTK 4 and Python GObject in an MSYS2 UCRT64 environment and run `python oven_ui.py --windowed` there. [GTK on Windows](https://www.gtk.org/docs/installations/windows/)

`oven_ui.py` builds the home, profile and manual heat screens, `menu_ui.py` builds the rest, `widgets.py` holds shared GTK helpers, `readout.py` draws the segment temperature and hold bar from the geometry in `segments.py`, `manual_entry.py` handles the manual heat keypad, `display.py` controls rotation and brightness, `network.py` handles Wi-Fi, `preferences.py` saves choices, `alerts.py` decides when to notify, `appearance.py` holds the styles and colors, `fonts/` holds the bundled font, `style.css` defines the display styles, `simulation.py` supplies simulated readings and `moonraker.py` handles live status and commands. Run `python -m unittest -v` to exercise the integration against a local Moonraker HTTP fixture.

## License

Khamsin is free software under the [GNU General Public License v3.0](LICENSE). It comes with no warranty.

The interface uses [VT323](https://fonts.google.com/specimen/VT323) by Peter Hull, bundled under the [SIL Open Font License 1.1](fonts/OFL.txt). It loads from the `fonts` folder, so it does not need to be installed.
