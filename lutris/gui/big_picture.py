"""Big Picture Mode: a couch-friendly way of using the Lutris main window.

Big Picture Mode is meant for TVs and streaming setups such as Sunshine/Moonlight,
where the only input device may be a gamepad and the screen is read from a distance.
It does the following:

* Puts the main window in fullscreen and removes the chrome that needs a mouse
  (title bar, side panel, game bar, notifications).
* Turns the buttons and sticks of any connected gamepad into keyboard navigation, so
  the library can be browsed and games launched without touching a mouse.
* Offers a pause menu (Start button, or F11) to leave the mode or quit Lutris.

Start it with ``lutris --big-picture`` or toggle it at any time with F11.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from gettext import gettext as _
from typing import TYPE_CHECKING, Any

from gi.repository import Gdk, GLib, Gtk

from lutris import settings
from lutris.util.log import logger

try:
    import evdev
    from evdev import ecodes
except ImportError:
    evdev = None
    ecodes = None
except AttributeError as err:
    # 'evdev' versions 1.5 and earlier are incompatible with Python 3.11
    logger.warning("python3-evdev failed to load, gamepad navigation won't be available: %s", err)
    evdev = None
    ecodes = None

if TYPE_CHECKING:
    from lutris.gui.lutriswindow import LutrisWindow

CSS_CLASS = "big-picture"

# Kernel input event codes. These are written out so that the button mapping can be
# used (and tested) even where python3-evdev is not installed.
EV_KEY = 0x01
EV_ABS = 0x03
ABS_X = 0x00
ABS_Y = 0x01
ABS_HAT0X = 0x10
ABS_HAT0Y = 0x11
BTN_SOUTH = 0x130  # A on an Xbox pad, Cross on a PlayStation pad
BTN_EAST = 0x131  # B / Circle
BTN_TL = 0x136  # Left shoulder
BTN_TR = 0x137  # Right shoulder
BTN_SELECT = 0x13A
BTN_START = 0x13B
BTN_MODE = 0x13C  # The "guide" button
BTN_DPAD_UP = 0x220
BTN_DPAD_DOWN = 0x221
BTN_DPAD_LEFT = 0x222
BTN_DPAD_RIGHT = 0x223

# Fraction of the full axis travel past which a stick counts as pushed.
STICK_THRESHOLD = 0.5

# How long a direction must be held before it starts repeating, and how often it
# repeats afterwards, both in milliseconds.
REPEAT_DELAY_MS = 400
REPEAT_INTERVAL_MS = 110

# The safe area keeps content away from the screen edges, for displays (CRTs, many TVs) that
# crop the picture. It is a percentage of the screen's width and height, applied to every side.
SAFE_AREA_SETTING = "big_picture_safe_area"
SAFE_AREA_MAX = 15


def clamp_safe_area(value: int) -> int:
    """Limits a safe area percentage to the supported range."""
    return max(0, min(SAFE_AREA_MAX, int(value)))


def read_safe_area() -> int:
    """The saved safe area percentage; 0 if there is none or it is not a number."""
    try:
        return clamp_safe_area(int(settings.read_setting(SAFE_AREA_SETTING, default="0")))
    except ValueError:
        return 0


def step_safe_area(value: int, step: int, wrap: bool = False) -> int:
    """Moves a safe area percentage by 'step'. With 'wrap', going past the maximum starts again
    from 0, so a single button can cycle through every value."""
    result = value + step
    if wrap and result > SAFE_AREA_MAX:
        return 0
    return clamp_safe_area(result)


def safe_area_margins(width: int, height: int, percent: int) -> tuple[int, int]:
    """Returns the (horizontal, vertical) margin in pixels for a safe area percentage."""
    percent = clamp_safe_area(percent)
    return round(width * percent / 100), round(height * percent / 100)


# What happens when a button is pressed: a key to send, or the special MENU action.
MENU = "menu"
BUTTON_ACTIONS: dict[int, str] = {
    BTN_SOUTH: "Return",
    BTN_EAST: "Escape",
    BTN_TL: "Page_Up",
    BTN_TR: "Page_Down",
    BTN_START: MENU,
    BTN_SELECT: MENU,
    BTN_MODE: MENU,
}
DPAD_BUTTONS: dict[int, str] = {
    BTN_DPAD_UP: "Up",
    BTN_DPAD_DOWN: "Down",
    BTN_DPAD_LEFT: "Left",
    BTN_DPAD_RIGHT: "Right",
}


class GamepadTranslator:
    """Turns raw gamepad events into navigation actions.

    This holds no GTK state, so it is easy to test. Feed it events through
    `handle_button` and `handle_axis`; each returns the actions (key names, or MENU)
    that should be performed immediately. `held` is the direction currently held down,
    if any, which the caller is expected to repeat.
    """

    def __init__(self) -> None:
        self._axis_directions: dict[int, str | None] = {}
        self._dpad_buttons: set[str] = set()

    @property
    def held(self) -> str | None:
        """The direction being held, or None. D-pad buttons win over sticks."""
        if self._dpad_buttons:
            return sorted(self._dpad_buttons)[0]
        for direction in self._axis_directions.values():
            if direction:
                return direction
        return None

    def handle_button(self, code: int, pressed: bool) -> list[str]:
        """Handles a button event; returns the actions to perform right away."""
        before = self.held
        if code in DPAD_BUTTONS:
            direction = DPAD_BUTTONS[code]
            if pressed:
                self._dpad_buttons.add(direction)
            else:
                self._dpad_buttons.discard(direction)
            return self._direction_actions(before)

        if pressed and code in BUTTON_ACTIONS:
            return [BUTTON_ACTIONS[code]]
        return []

    def handle_axis(self, code: int, position: float) -> list[str]:
        """Handles an axis event. 'position' is normalized to the range -1..1."""
        if code not in (ABS_X, ABS_Y, ABS_HAT0X, ABS_HAT0Y):
            return []

        before = self.held
        horizontal = code in (ABS_X, ABS_HAT0X)
        # The hat is a digital d-pad that only reports -1, 0 and 1, so the same threshold works for both
        if position <= -STICK_THRESHOLD:
            direction = "Left" if horizontal else "Up"
        elif position >= STICK_THRESHOLD:
            direction = "Right" if horizontal else "Down"
        else:
            direction = None
        self._axis_directions[code] = direction
        return self._direction_actions(before)

    def _direction_actions(self, before: str | None) -> list[str]:
        """A newly held direction is acted on once, immediately."""
        after = self.held
        if after and after != before:
            return [after]
        return []

    def reset(self) -> None:
        self._axis_directions.clear()
        self._dpad_buttons.clear()


def normalize_axis(value: int, minimum: int, maximum: int) -> float:
    """Maps a raw axis reading to -1..1; 0 is the middle of the axis's range."""
    if maximum <= minimum:
        return 0.0
    return (value - minimum) / (maximum - minimum) * 2.0 - 1.0


class GamepadNavigator:
    """Watches the connected gamepads and sends the keys they stand for to a window.

    Devices are found when it starts and again every few seconds, so a pad that is
    connected later (like the virtual one Sunshine creates when a stream begins)
    still works.
    """

    RESCAN_INTERVAL_SECONDS = 3

    def __init__(self, on_key: Callable[[str], None], on_menu: Callable[[], None]) -> None:
        self.on_key = on_key
        self.on_menu = on_menu
        self.translator = GamepadTranslator()
        self._devices: dict[str, Any] = {}
        self._watches: dict[str, int] = {}
        self._rescan_source = 0
        self._repeat_source = 0
        self._repeating: str | None = None

    @property
    def available(self) -> bool:
        return evdev is not None

    def start(self) -> None:
        if not self.available:
            logger.warning("python3-evdev is not installed; gamepad navigation is not available")
            return
        if self._rescan_source:
            return
        self._scan()
        self._rescan_source = GLib.timeout_add_seconds(self.RESCAN_INTERVAL_SECONDS, self._scan)

    def stop(self) -> None:
        if self._rescan_source:
            GLib.source_remove(self._rescan_source)
            self._rescan_source = 0
        self._stop_repeat()
        for path in list(self._devices):
            self._forget(path)
        self.translator.reset()

    # Devices

    @staticmethod
    def _is_gamepad(device: Any) -> bool:
        capabilities = device.capabilities()
        buttons = capabilities.get(EV_KEY, [])
        return BTN_SOUTH in buttons and BTN_EAST in buttons

    def _scan(self) -> bool:
        try:
            paths = set(evdev.list_devices())
        except OSError as ex:
            logger.debug("Could not list input devices: %s", ex)
            return True

        for path in paths - set(self._devices):
            try:
                device = evdev.InputDevice(path)
            except (OSError, RuntimeError):
                continue
            if not self._is_gamepad(device):
                device.close()
                continue
            os.set_blocking(device.fd, False)
            self._devices[path] = device
            self._watches[path] = GLib.io_add_watch(
                device.fd, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_ERR | GLib.IO_HUP, self._on_device_ready, path
            )
            logger.info("Using gamepad '%s' for Big Picture navigation", device.name)

        for path in set(self._devices) - paths:
            self._forget(path)
        return True  # keep the timer running

    def _forget(self, path: str) -> None:
        if source := self._watches.pop(path, 0):
            GLib.source_remove(source)
        if device := self._devices.pop(path, None):
            try:
                device.close()
            except OSError:
                pass
        self.translator.reset()
        self._stop_repeat()

    def _on_device_ready(self, _fd: int, condition: GLib.IOCondition, path: str) -> bool:
        device = self._devices.get(path)
        if device is None:
            return False
        if condition & (GLib.IO_ERR | GLib.IO_HUP):
            self._watches.pop(path, None)  # this source is removed by returning False
            self._forget(path)
            return False

        try:
            for event in device.read():
                self._handle_event(device, event)
        except BlockingIOError:
            pass
        except OSError:
            # The device was unplugged
            self._watches.pop(path, None)
            self._forget(path)
            return False
        return True

    # Events

    def _handle_event(self, device: Any, event: Any) -> None:
        if event.type == EV_KEY and event.value in (0, 1):
            actions = self.translator.handle_button(event.code, event.value == 1)
        elif event.type == EV_ABS:
            info = device.absinfo(event.code)
            position = normalize_axis(event.value, info.min, info.max) if info else 0.0
            actions = self.translator.handle_axis(event.code, position)
        else:
            return
        self._perform(actions)
        self._update_repeat()

    def _perform(self, actions: list[str]) -> None:
        for action in actions:
            if action == MENU:
                self.on_menu()
            else:
                self.on_key(action)

    def _update_repeat(self) -> None:
        held = self.translator.held
        if held == self._repeating:
            return
        self._stop_repeat()
        if held:
            self._repeating = held
            self._repeat_source = GLib.timeout_add(REPEAT_DELAY_MS, self._begin_repeat)

    def _begin_repeat(self) -> bool:
        self._repeat_source = GLib.timeout_add(REPEAT_INTERVAL_MS, self._repeat)
        return False

    def _repeat(self) -> bool:
        if self._repeating:
            self.on_key(self._repeating)
        return True

    def _stop_repeat(self) -> None:
        if self._repeat_source:
            GLib.source_remove(self._repeat_source)
            self._repeat_source = 0
        self._repeating = None


class BigPictureMenu(Gtk.Dialog):
    """The pause menu, shown over Big Picture Mode. It is made of big buttons that
    the gamepad can navigate like anything else."""

    RESUME = 1
    EXIT_MODE = 2
    QUIT = 3

    def __init__(
        self, parent: Gtk.Window, safe_area: int = 0, on_safe_area_changed: Callable[[int], None] | None = None
    ) -> None:
        super().__init__(title=_("Big Picture Mode"), transient_for=parent, modal=True, destroy_with_parent=True)
        self.safe_area = clamp_safe_area(safe_area)
        self._on_safe_area_changed = on_safe_area_changed
        self.set_decorated(False)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        self.get_style_context().add_class(CSS_CLASS)
        self.get_style_context().add_class("big-picture-menu")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=36)
        title = Gtk.Label(label=_("Big Picture Mode"))
        title.get_style_context().add_class("big-picture-title")
        box.pack_start(title, False, False, 12)

        first = None
        for response, label in (
            (self.RESUME, _("Resume")),
            (self.EXIT_MODE, _("Exit Big Picture Mode")),
            (self.QUIT, _("Quit Lutris")),
        ):
            button = Gtk.Button(label=label)
            button.get_style_context().add_class("big-picture-button")
            button.connect("clicked", lambda _b, r=response: self.response(r))
            box.pack_start(button, False, False, 0)
            first = first or button

        # Sits between Resume and the exit items; Left/Right change it, A steps it up
        self.safe_area_button = Gtk.Button()
        self.safe_area_button.get_style_context().add_class("big-picture-button")
        self.safe_area_button.connect("clicked", lambda _b: self.change_safe_area(1, wrap=True))
        self.safe_area_button.connect("key-press-event", self._on_safe_area_key)
        box.pack_start(self.safe_area_button, False, False, 0)
        box.reorder_child(self.safe_area_button, 2)  # after the title and the Resume button
        self._update_safe_area_label()

        self.get_content_area().add(box)
        self.show_all()
        if first:
            first.grab_focus()

    def _update_safe_area_label(self) -> None:
        self.safe_area_button.set_label(_("◀  Screen Edge Margin: {percent}%  ▶").format(percent=self.safe_area))

    def _on_safe_area_key(self, _button: Gtk.Button, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Left:
            self.change_safe_area(-1)
            return True
        if event.keyval == Gdk.KEY_Right:
            self.change_safe_area(1)
            return True
        return False

    def change_safe_area(self, step: int, wrap: bool = False) -> None:
        value = step_safe_area(self.safe_area, step, wrap)
        if value == self.safe_area:
            return
        self.safe_area = value
        self._update_safe_area_label()
        if self._on_safe_area_changed:
            self._on_safe_area_changed(value)


class BigPictureMode:
    """Owns the state of Big Picture Mode for a main window."""

    def __init__(self, window: LutrisWindow) -> None:
        self.window = window
        self.active = False
        self.navigator = GamepadNavigator(self.send_key, self.show_menu)
        self._menu: BigPictureMenu | None = None
        self._side_panel_was_visible = False
        self.safe_area = read_safe_area()
        self._size_handler = 0

    # Entering and leaving

    def toggle(self) -> None:
        if self.active:
            self.exit()
        else:
            self.enter()

    def enter(self) -> None:
        if self.active:
            return
        logger.info("Entering Big Picture Mode")
        self.active = True
        window = self.window
        window.get_style_context().add_class(CSS_CLASS)

        # These are not saved to the settings, so the normal window comes back as it was
        self._side_panel_was_visible = window.sidebar_revealer.get_reveal_child()
        window.sidebar_revealer.set_reveal_child(False)
        window.game_revealer.set_reveal_child(False)
        window.login_notification_revealer.set_reveal_child(False)
        window.version_notification_revealer.set_reveal_child(False)
        if titlebar := window.get_titlebar():
            titlebar.hide()
        window.fullscreen()
        self._size_handler = window.connect("size-allocate", self._on_window_size_allocate)
        self.apply_safe_area()

        window.current_view.grab_focus()
        self.navigator.start()

    def exit(self) -> None:
        if not self.active:
            return
        logger.info("Leaving Big Picture Mode")
        self.active = False
        window = self.window
        self.navigator.stop()
        self.close_menu()
        if self._size_handler:
            window.disconnect(self._size_handler)
            self._size_handler = 0
        self.apply_safe_area()

        window.unfullscreen()
        if titlebar := window.get_titlebar():
            titlebar.show()
        window.get_style_context().remove_class(CSS_CLASS)
        window.sidebar_revealer.set_reveal_child(self._side_panel_was_visible)
        window.update_revealer()

    # The safe area

    def set_safe_area(self, percent: int) -> None:
        """Sets and saves the safe area, and applies it right away."""
        self.safe_area = clamp_safe_area(percent)
        settings.write_setting(SAFE_AREA_SETTING, self.safe_area)
        self.apply_safe_area()

    def apply_safe_area(self) -> None:
        """Insets the window's contents from the screen edges, or removes the inset
        when Big Picture Mode is not active."""
        content = self.window.get_child()
        if not content:
            return
        horizontal, vertical = (0, 0)
        if self.active:
            horizontal, vertical = safe_area_margins(
                self.window.get_allocated_width(), self.window.get_allocated_height(), self.safe_area
            )
        content.set_margin_start(horizontal)
        content.set_margin_end(horizontal)
        content.set_margin_top(vertical)
        content.set_margin_bottom(vertical)

    def _on_window_size_allocate(self, _window: Gtk.Window, _allocation: Gdk.Rectangle) -> None:
        # The margins depend on the window's size, which is not final until the window manager
        # has made it fullscreen. The margins are on the child, so this does not change the window's size.
        self.apply_safe_area()

    # The pause menu

    def show_menu(self) -> None:
        """Shows the pause menu, or closes it if it is already open."""
        if self._menu:
            self.close_menu()
            return
        if not self.has_focus():
            return

        self._menu = BigPictureMenu(self.window, self.safe_area, self.set_safe_area)
        self._menu.connect("response", self._on_menu_response)
        self._menu.show()

    def close_menu(self) -> None:
        if self._menu:
            menu, self._menu = self._menu, None
            menu.destroy()

    def _on_menu_response(self, _menu: Gtk.Dialog, response: int) -> None:
        self.close_menu()
        if response == BigPictureMenu.EXIT_MODE:
            self.exit()
        elif response == BigPictureMenu.QUIT:
            self.window.application.quit()

    # Keys

    def send_key(self, key_name: str) -> None:
        """Delivers a key press and release to the window that is in front, as if the
        key had been pressed on a keyboard."""
        keyval = Gdk.keyval_from_name(key_name)
        window = self._get_target_window()
        gdk_window = window.get_window() if window else None
        if not keyval or not gdk_window:
            return

        display = gdk_window.get_display()
        device = display.get_default_seat().get_keyboard()
        found, keys = Gdk.Keymap.get_for_display(display).get_entries_for_keyval(keyval)

        for event_type in (Gdk.EventType.KEY_PRESS, Gdk.EventType.KEY_RELEASE):
            event = Gdk.Event.new(event_type)
            event.window = gdk_window
            event.send_event = True
            event.time = Gdk.CURRENT_TIME
            event.state = 0
            event.keyval = keyval
            if found and keys:
                event.hardware_keycode = keys[0].keycode
                event.group = keys[0].group
            event.set_device(device)
            Gtk.main_do_event(event)

    def has_focus(self) -> bool:
        """True if one of Lutris's windows is the one in front. While a game is in front,
        the gamepad belongs to the game, and Lutris must not react to it."""
        return self._get_target_window() is not None

    def _get_target_window(self) -> Gtk.Window | None:
        """The window that should receive keys: the active one, as a dialog may be in front of
        the main window. If nothing is active (a game is running), the keys are not sent anywhere."""
        for toplevel in Gtk.Window.list_toplevels():
            if isinstance(toplevel, Gtk.Window) and toplevel.is_active():
                return toplevel
        return None
