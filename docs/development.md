# Development Notes

[← Back to the main page](../README.md)

You don't need any of this to use Khamsin.

## Run it without an oven

With no arguments, Khamsin runs a simulated oven. It needs GTK 4 and PyGObject:

```sh
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0
python3 oven_ui.py --windowed --size 800 480
```

Add `--scene hold` to open one state, or change `--size` to check another screen. `--size 480 800` shows the portrait layout. `--help` lists the options.

## Test with a real Klipper, without heat

1. Copy [oven-ui-status.cfg](../klipper/bench/oven-ui-status.cfg) and [oven-status.cfg](../klipper/oven-status.cfg) into your Klipper config folder and include both in `printer.cfg`. Skip the second if Khamsin is already installed.
2. Upload [oven-ui-bench.gcode](../klipper/bench/oven-ui-bench.gcode). It steps through a run without sending any heater commands.
3. Run `python3 oven_ui.py --moonraker klipper/bench/moonraker.example.json --enable-controls`

If Moonraker needs an API key, set `MOONRAKER_API_KEY` first.

## Tests

```sh
python3 -m unittest
```

## How the touchscreen knows the phase

Klipper doesn't know the difference between heating up and holding, so the `OVEN_STATUS` macro in [oven-status.cfg](../klipper/oven-status.cfg) publishes the phase, stage and hold time. `hold_started_at` uses the same clock as `print_stats.total_duration`. Without the macro, the touchscreen shows the run but not the hold countdown.

## Releasing

Merge to `main` and push a version tag, such as `v0.2.0`. Mainsail and Fluidd only offer tagged versions.
