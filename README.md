# Filament oven touchscreen

First-pass Python/GTK 4 interface for a filament drying and annealing oven. It runs a local simulator with sample recipes. Start and Stop affect the simulation only.

![Simulated drying hold at 800 × 480](preview.png)

## Run on Raspberry Pi OS

From a Raspberry Pi OS desktop session, install GTK and the Python bindings, then run the app from the repository directory. The app opens fullscreen on the current display. [PyGObject setup guide](https://pygobject.gnome.org/getting_started.html)

```sh
sudo apt update
sudo apt install python3-gi gir1.2-gtk-4.0
/usr/bin/python3 oven_ui.py
```

Choose a profile, then tap **Start**. The accelerated run advances through heating, holding and cooling. **Stop** cancels the simulated recipe, clears the target and shows cooldown. Use **Simulation** to jump to individual states, including a two-stage anneal, a fault and a lost connection. In the disconnect scenario, the last reading is marked stale while the simulated run continues. Use **Simulation → Reconnect** to see the run where it is now.

## Review other displays

The reference display is the 800 × 480 landscape PiTFT43. The app uses GTK's logical dimensions, with compact spacing for smaller landscape windows, stacked cards for narrow portrait displays and larger type on larger screens.

```sh
/usr/bin/python3 oven_ui.py --windowed --size 800 480 --scene hold
/usr/bin/python3 oven_ui.py --windowed --size 640 360 --scene disconnected
/usr/bin/python3 oven_ui.py --windowed --size 480 800 --scene anneal
```

Press **Esc** to leave fullscreen, or to exit from the windowed dashboard. On Windows, install GTK 4 and Python GObject in an MSYS2 UCRT64 environment and run `python oven_ui.py --windowed` there. [GTK on Windows](https://www.gtk.org/docs/installations/windows/)

`oven_ui.py` builds the GTK screens, `style.css` defines the display styles and `simulation.py` supplies the mock readings. The eventual controller integration will supply live state and handle Start and Stop requests. Boot launch and physical panel commissioning are pending.
