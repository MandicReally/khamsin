# Khamsin User Guide

[← Back to the main page](../README.md)

- [Heating](#heating)
- [Door switch](#door-switch)
- [Changing the temperature limit](#changing-the-temperature-limit)
- [Running your own G-code](#running-your-own-g-code)
- [Choosing which temperatures you see](#choosing-which-temperatures-you-see)
- [Menu](#menu)
- [Mainsail theme](#mainsail-theme)
- [Updating, reinstalling and removing](#updating-reinstalling-and-removing)

## Heating

Tap **Target**, then enter a temperature and a hold time. Klipper runs the timer and turns the heater off at the end, even if the touchscreen stops working.

- The hold starts when the oven is within 2 °C of the target.
- The countdown stops if the run is paused or the oven drops more than 10 °C below the target.
- If the oven spends more than two hours in total below temperature, the run ends with an error and the heater turns off.
- **Stop** ends the run and turns the oven heater off. It also works when the heater was turned on from Mainsail or Fluidd.
- If your door switch pauses the run, close the door and tap **Resume**. This needs the macros under [Door switch](#door-switch).

To change a hold preset, enter a hold time, then press and hold one of the preset buttons for a second.

## Door switch

**Khamsin only checks the door when manual heat starts.** Cutting the heat when the door opens during a run is up to your Klipper config.

This is a shortened version of what my oven uses. Opening the door turns the heater off and pauses the run. **Resume** turns the heat back on, but only once the door is closed.

It replaces `mainsail.cfg` or `fluidd.cfg`, so don't include both. Set the pin for your board, and change `chamber` if your heater has another name.

```ini
[virtual_sdcard]
path: ~/printer_data/gcodes

[pause_resume]
[display_status]
[respond]

# PRESSED has to mean closed. If it's backward, add or remove the ! in front of the pin.
[gcode_button door]
pin: ^!YOUR_PIN
press_gcode:
    {action_respond_info("Door closed")}
release_gcode:
    _DOOR_OPENED

# Cuts the heat and pauses the run
[gcode_macro _DOOR_OPENED]
gcode:
    {% set target = printer["heater_generic chamber"].target %}
    {% if target > 0 %}
        SET_HEATER_TEMPERATURE HEATER=chamber TARGET=0
        {% if printer.virtual_sdcard.is_active or printer.pause_resume.is_paused %}
            SET_GCODE_VARIABLE MACRO=RESUME VARIABLE=door_target VALUE={target}
        {% endif %}
        {% if printer.virtual_sdcard.is_active %}
            PAUSE
        {% endif %}
    {% endif %}

# Refuses to heat with the door open
[gcode_macro SET_HEATER_TEMPERATURE]
rename_existing: SET_HEATER_TEMPERATURE_BASE
gcode:
    {% if params.TARGET|default(0)|float > 0 and printer["gcode_button door"].state != "PRESSED" %}
        {action_raise_error("Close the oven door before heating")}
    {% endif %}
    SET_HEATER_TEMPERATURE_BASE {rawparams}

[gcode_macro PAUSE]
rename_existing: PAUSE_BASE
gcode:
    PAUSE_BASE {rawparams}

# Restores the target if the door cut the heat
[gcode_macro RESUME]
rename_existing: RESUME_BASE
variable_door_target: 0
gcode:
    {% if door_target > 0 %}
        SET_HEATER_TEMPERATURE HEATER=chamber TARGET={door_target}
        SET_GCODE_VARIABLE MACRO=RESUME VARIABLE=door_target VALUE=0
    {% endif %}
    RESUME_BASE {rawparams}

[gcode_macro CANCEL_PRINT]
rename_existing: CANCEL_PRINT_BASE
gcode:
    TURN_OFF_HEATERS
    SET_GCODE_VARIABLE MACRO=RESUME VARIABLE=door_target VALUE=0
    CANCEL_PRINT_BASE
```

Test it at a low temperature before you rely on it:

1. Open the door during a run. The target should change to **Off** and the run should pause.
2. Tap **Resume** with the door still open. It should refuse.
3. Close the door and tap **Resume**. The target should come back.
4. Tap **Stop**. The target should change to **Off**.

## Changing the temperature limit

Two settings control how hot the oven can go. Restart Klipper after changing either one.

| Setting | File | What it does |
|---|---|---|
| `variable_max_target` | `khamsin.cfg` | The highest temperature you can enter on the touchscreen. The default is 230 °C. |
| `max_temp` under your `[heater_generic]` | `printer.cfg` | Klipper shuts down if the oven reads above this. |

Keep `max_temp` at least 10 °C above `variable_max_target`. Ovens overshoot a little, and more room is better. My oven uses 250 and 230.

Before raising either one, make sure your sensor, wiring, heater, fan, seals and insulation are rated for it, and that your over-temperature cutoff still matches. Watch the first run.

Don't edit the files in the `khamsin` folder next to `printer.cfg`. That blocks updates.

## Running your own G-code

Upload the file in Mainsail or Fluidd, then add it to `profiles` in `~/khamsin/moonraker.local.json`:

```json
"profiles": [
  {"name": "PA6-CF", "kind": "Drying", "filename": "pa6-cf.gcode"}
]
```

Restart Khamsin from **☰ → System → Power**, then pick it under **Profile** on the home screen. Your G-code controls its own temperatures and timing, limited only by `max_temp`.

> [!WARNING]
> **`TEMPERATURE_WAIT` blocks Stop and the door switch** until the oven reaches that temperature. If you use it, your hardware E-stop is the only quick way to cut the heat. Manual heat doesn't have this problem.

To show the phase and hold countdown on the touchscreen, call `OVEN_STATUS` in your G-code:

```gcode
OVEN_STATUS PHASE=heating
OVEN_STATUS PHASE=holding STAGE=1 STAGES=1 SECONDS=28800
OVEN_STATUS PHASE=cooling
```

## Choosing which temperatures you see

Every temperature Klipper reports is listed under **☰ → Preferences → Temperatures**.

- **Main** makes that sensor the big number. If it isn't the oven heater, the heater's reading still shows beside it.
- **Top bar** adds it to the top of the home screen. Up to four fit.
- **Hold timer starts from** sets which sensor has to reach temperature before the hold starts. Set it to **Main** to use a probe in your load, for example. The heater still controls from its own sensor. If the chosen sensor has no reading, manual heat won't start.

## Menu

Tap **☰** on the home screen.

| Screen | What's there |
|---|---|
| Wi-Fi | Join or change networks. Hidden networks and company logins aren't supported. |
| Display | Rotation (0°, 90°, 180° or 270°, for a screen mounted sideways or upside down), brightness, dimming, colors, interface style and the Mainsail theme |
| Preferences | °C or °F, 12-hour or 24-hour clock, screen lock, hold presets and temperatures |
| Oven status | Door, fans and temperatures |
| Alerts | Fill the screen when a run finishes or the oven has cooled |
| System | IP address, versions and the **Power** screen |

**Power** restarts Khamsin or Klipper, or reboots or shuts down the Pi. It won't do any of that while the oven is in use. Shut the Pi down here before you cut its power.

**The screen lock** guards against bumps and curious hands. It has no PIN, and **Stop** always works.

**If something goes wrong,** the screen shows Klipper's explanation, along with a button to restart Klipper or clear the error.

## Mainsail theme

Turn on **☰ → Display → Mainsail theme** to give Mainsail the same look as the touchscreen, then reload Mainsail. If it still looks the same, press Ctrl+Shift+R.

Mainsail's own theme menu does nothing while this is on. Turn it off to use that menu again. If you already have a custom Mainsail theme, Khamsin leaves it alone.

## Updating, reinstalling and removing

Update from Mainsail or Fluidd, like the rest of your setup. Restart Klipper afterward.

Run `~/khamsin/install.sh` again at any time. It keeps your settings.

To remove Khamsin, run `~/khamsin/uninstall.sh`. It takes out everything the installer added and asks before deleting your settings. If KlipperScreen was turned off, it offers to turn it back on.
