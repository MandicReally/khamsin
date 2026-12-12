# Filament oven touchscreen

Python/GTK 4 touchscreen for a Klipper-controlled filament drying and annealing oven. It can run a local simulator or connect to Moonraker.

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

1. Copy [oven-manual-heat.cfg](klipper/oven-manual-heat.cfg) to the Klipper configuration folder and add `[include oven-manual-heat.cfg]` to `printer.cfg`. Check `variable_max_target` in it against your oven. The touchscreen reads its limits from this file. If `[sdcard_loop]` is already in your configuration, remove the duplicate.
2. Copy [oven-manual-heat.gcode](klipper/oven-manual-heat.gcode) to the top level of the G-code folder.
3. Restart Klipper. **Target** becomes a button when the oven is idle and controls are enabled.

The hold starts within 2 °C of the target. The countdown stops while the job is paused or the chamber is more than 10 °C below target. The run ends with an error and the heater off after two hours in total below temperature. It refuses to start while `[gcode_button door]`, if you have one, reads open.

If opening the door pauses the job in your configuration, **Start** becomes **Resume**. Close the door and tap it to reheat and continue. For this to work, your `RESUME` macro must restore the heater target.

### Raising the temperature limit

Manual heat stops at 230 °C by default. Two settings control how hot the oven may go, and both need a Klipper restart:

1. `max_temp` under `[heater_generic chamber]` in `printer.cfg`. Klipper shuts down if the chamber reads above it.
2. `variable_max_target` in `oven-manual-heat.cfg`. This is the highest target the touchscreen accepts.

Keep `max_temp` comfortably above `variable_max_target`, because the chamber overshoots its target. The oven this was built for uses 250 and 230. With the two set too close together, a normal overshoot can shut Klipper down during a run.

Before raising either one, confirm that the sensor, its wiring and amplifier, the heater, fan, door seals, insulation and nearby electronics are rated for the higher temperature. Match the independent over-temperature cutoff to the new limit, and watch the first run. These limits apply to manual heat. G-code recipes are limited only by `max_temp`.

The display shows three digits, so it cannot go past 999 °C. Kilns are not supported: manual heat has no controlled ramps.

This is software control. An oven still needs a hardware E-stop and an independent over-temperature cutoff.

## Rotate the display

Tap **☰** and turn on **Rotate 180°** for a display mounted upside down. It turns the picture and touch together and applies the choice at every launch. It needs an X11 session with a single display and `sudo apt install x11-xserver-utils xinput`. Boot text is not affected.

## Start at boot

After `moonraker.local.json` works from the command line, install the desktop autostart entry from the repository directory on the Pi:

```sh
sh deploy/install-autostart.sh
```

The entry opens the touchscreen fullscreen with Start and Stop enabled and the pointer hidden. Use `--read-only` for monitoring only, or `--remove` to stop launching it at login. The Pi must boot to the desktop with automatic login. The app waits and retries if Moonraker is not ready yet. The entry runs without your shell environment, so it works best when Moonraker trusts local clients. Otherwise, provide `MOONRAKER_API_KEY` to the desktop session.

To keep the display on, turn off **Screen Blanking** in `sudo raspi-config` under **Display Options**.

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

`oven_ui.py` builds the GTK screens, `readout.py` draws the segment temperature and hold bar from the geometry in `segments.py`, `manual_entry.py` handles the manual heat keypad, `display.py` rotates the display, `style.css` defines the display styles, `simulation.py` supplies simulated readings and `moonraker.py` handles live status and commands. Run `python -m unittest -v` to exercise the integration against a local Moonraker HTTP fixture.
