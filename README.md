# Memory Monitor

A background memory monitor for Ubuntu. It keeps the available memory in the top bar, the same figure as the `available` column of `free -m`, and warns you before the machine runs out of RAM and freezes.

![Memory Monitor window with the available-memory gauge, swap, history, and the largest programs](screenshot.png)

The number refreshes every 2 seconds. The ring next to it is green while memory is above your limit, amber when available memory falls below that limit, and red when the situation is critical.

## What you see

Click the top-bar icon for a short summary. Choose **Show chart and programs**, or middle-click the icon, to open the window.

The window shows:

- Available memory as a gauge, in GB and in the same megabytes `free -m` prints
- Total, used, free, buff/cache, shared, and available
- A bar with your warning line
- Swap, including a note when swap is full
- Available memory over the last 15 minutes
- The programs using the most resident memory

Closing the window leaves the monitor running. Quit from the top-bar menu, or from the gear menu in the window.

## Warnings

The default warning line is **25%** of total memory still available. Change it from the gear menu (10% to 50%).

| State | When | What happens |
| --- | --- | --- |
| Amber | Available memory is below your line | The icon changes and a notification appears |
| Red | Available memory is under 10%, or it is below your line and swap is at least 90% full | The notification stays until you dismiss it or memory recovers |

Notifications repeat while memory stays low: every 10 minutes in the amber state, and every 5 minutes in the red state. They stop once available memory is back above the line by a small margin. Turn notifications off from the gear menu.

## Requirements

Ubuntu 24.04 with the GNOME session (the default Ubuntu desktop). The top bar needs the AppIndicator support that Ubuntu ships.

System packages:

```bash
sudo apt install \
  python3-gi \
  python3-gi-cairo \
  python3-cairo \
  gir1.2-gtk-3.0 \
  gir1.2-notify-0.7 \
  gir1.2-ayatanaappindicator3-0.1
```

The program uses `/usr/bin/python3.12`, the Python that ships with Ubuntu 24.04, because the GTK bindings come from those packages.

## Run

```bash
chmod +x free-memory
./free-memory
```

Useful forms:

```bash
./free-memory --background   # top bar only, no window
./free-memory --help
```

The first run also installs a desktop entry, so **Memory Monitor** shows up in the app grid.

## Start at login

By default the monitor starts a few seconds after you sign in to the desktop. That is when the top bar exists, so it follows a boot into Ubuntu rather than starting before the graphical session.

Two entries are created:

- `~/.config/autostart/io.local.FreeMemory.desktop`
- `~/.config/systemd/user/free-memory.service`, enabled for `graphical-session.target`

Uncheck **Start when I log in** in the gear menu to remove both. Settings are stored in `~/.config/free-memory/settings.json`.

## Memory figures

Numbers come from `/proc/meminfo` and follow current `procps` `free`:

- **available** is `MemAvailable`
- **used** is total minus available
- **buff/cache** is buffers plus cache plus reclaimable slab
- **shared** is `Shmem`

Program sizes are resident memory (`VmRSS`), grouped by application. Shared pages can be counted in more than one process, so the list is a guide to what to close, not a sum that equals used memory.

## Layout

```
free-memory              launcher
free_memory/             application
data/                    app icon
```
