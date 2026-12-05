# Lutris Big Picture Mode

A fork of [Lutris](https://github.com/lutris/lutris) (based on upstream commit `277ae5c`) that adds
**Big Picture Mode**: a fullscreen, gamepad-navigable library meant for a TV, and in particular for
streaming it with [Sunshine](https://github.com/LizardByte/Sunshine) to a
[Moonlight](https://moonlight-stream.org/) client.

The original Lutris README is in [`README.rst`](../README.rst).

## What Big Picture Mode does

- Starts fullscreen with `lutris --big-picture`, or toggles with **F11** / *Big Picture Mode* in the view menu.
- Hides the title bar, side panel, game bar and notification banners. None of this is saved to your
  settings, so the normal window comes back exactly as it was.
- Turns any connected gamepad into keyboard navigation. Gamepads are read through `evdev`, which Lutris
  already depends on.
- Has a pause menu with **Resume**, **Screen Edge Margin**, **Exit Big Picture Mode** and **Quit Lutris**,
  so you never need a keyboard.
- Has an adjustable **safe area** for displays that crop the picture, such as CRTs and many TVs
  (see [Overscan and the safe area](#overscan-and-the-safe-area)).
- Ignores the gamepad while a game has focus, so pressing Start in a game doesn't open Lutris's menu.

### Controls

| Input                 | Action                                  |
| --------------------- | --------------------------------------- |
| D-pad / left stick    | Move around the grid (hold to repeat)   |
| A (south button)      | Launch the selected game                |
| B (east button)       | Back / escape                           |
| LB / RB               | Page up / page down                     |
| Start, Select, Guide  | Open or close the pause menu            |

Keyboard: arrow keys, Enter, Escape and F11 work as you would expect.

### Overscan and the safe area

Some displays, CRTs in particular, hide the outer edge of the picture. To keep everything visible, Big Picture
Mode can inset its contents from all four edges:

1. Press **Start** (or Select/Guide) to open the pause menu.
2. Move down to **Screen Edge Margin**.
3. Press **left/right** to change the margin in 1% steps (0-15%). **A** also steps it up, wrapping back to 0
   after the maximum. The change shows immediately behind the menu.
4. Press **B** to close the menu.

The margin is a percentage of the screen's width and height, applied to every side, and it is saved, so you
only set it once. It only applies in Big Picture Mode; the normal window is unaffected. The default is 0%.
Start around 5% and raise it until the left, right, top and bottom edges of the content are all visible.

If you stream with Sunshine, remember that the overscan happens on the display, after the picture leaves the
host, so the margin is applied to the streamed image and nothing else needs changing on the host.

## Setting up with Sunshine

### 1. Prerequisites

- A working Sunshine install on the host and a Moonlight client paired to it
  (see the [Sunshine documentation](https://docs.lizardbyte.dev/projects/sunshine/)).
- This fork of Lutris on the host (see [Running this fork](#running-this-fork) below).
- Games already added to Lutris and launching correctly from the normal window.

### 2. Add Lutris to Sunshine

Open the Sunshine web UI (by default `https://localhost:47990`), go to **Applications** and choose
**Add New**:

| Field            | Value                                                                              |
| ---------------- | ---------------------------------------------------------------------------------- |
| Application Name | `Lutris Big Picture`                                                               |
| Command          | `lutris --big-picture` (Flatpak: `flatpak run net.lutris.Lutris --big-picture`)    |

Adjust the options to taste. The two most useful ones for this app:

- **Auto-detach** keeps the stream alive if the command you launch returns early.
- **Wait for all app processes to exit** keeps it alive until Lutris and the things it started have exited.

If you prefer to edit `apps.json` directly, an entry looks like this (the exact file location depends on how
Sunshine was installed):

```json
{
  "name": "Lutris Big Picture",
  "cmd": "lutris --big-picture",
  "auto-detach": "true",
  "wait-all": "true"
}
```

### 3. Make Lutris stay out of the way during games

In Lutris, open **Preferences → Interface** and enable **Minimize client when a game is launched**.
The stream then shows the game instead of the launcher, and the Lutris window returns, still in Big Picture
Mode, when the game exits.

### 4. Make sure the gamepad works

Sunshine presents your Moonlight controller to the host as a virtual gamepad created through `uinput`.
Two things have to be in place:

1. **Sunshine can create the pad.** Sunshine's own packages normally set this up. If controllers do not appear
   at all, follow the Sunshine documentation on `/dev/uinput` permissions.
2. **Lutris can read the pad.** Lutris reads `/dev/input/event*`. If the pad works in games but Lutris ignores
   it, your user probably cannot read those devices. Adding your user to the `input` group fixes this, but be
   aware that membership in `input` lets a process read **all** keyboards and mice on the machine. Only do it on
   a machine where that is acceptable.

Lutris rescans for gamepads every few seconds, so the virtual pad is picked up even though it only appears
once a stream starts.

### 5. Connect

Pick **Lutris Big Picture** in Moonlight. Lutris opens fullscreen on the streamed display. Use the pause menu
(Start) to exit the mode or quit Lutris; with Sunshine, quitting Lutris is also a clean way to end the session
from the couch.

## Tips and known limitations

- **Quit Lutris before you start the stream.** Lutris runs as a single instance. If it is already running,
  `lutris --big-picture` hands the request to that instance and returns immediately, which can make Sunshine
  think the app has already exited. Use **Auto-detach** if you often start streams with Lutris already open.
- **Use large covers.** Icon size follows your normal zoom setting. For a TV, set it to the largest cover size
  (view options → zoom). There is no separate Big Picture size yet.
- **One margin for all sides.** The safe area is a single percentage, not separate values for each edge.
- **No remapping.** The button mapping in the table above is fixed.
- **Fullscreen needs a window manager or compositor** that honours fullscreen requests, which every common
  desktop does. Without one the window will not fill the screen.
- Gamepad support requires `python3-evdev`. Without it, keyboard navigation still works.
- The gamepad code path has been unit-tested and the window behaviour was tested headless, but it has not yet
  been exercised against a real Sunshine/Moonlight session. Please report anything odd.

## Running this fork

Clone the repository and follow the normal Lutris source instructions in [`INSTALL.rst`](../INSTALL.rst), then run:

```bash
./bin/lutris --big-picture
```

For a Sunshine entry that runs from a checkout, use the full path to `bin/lutris` as the command.

## Development

The feature lives in [`lutris/gui/big_picture.py`](../lutris/gui/big_picture.py) and is wired into
`lutris/gui/lutriswindow.py` and `lutris/gui/application.py`. Tests are in
[`tests/_test_big_picture.py`](../tests/_test_big_picture.py) and cover the gamepad translation and
repeat logic without needing a display or a real controller:

```bash
python -m pytest tests/_test_big_picture.py
```

## License

Lutris is licensed under the GPL-3.0-or-later; see [`LICENSE`](../LICENSE). This fork is distributed under the
same license.
