import unittest

from lutris.gui import big_picture as bp
from lutris.gui.big_picture import GamepadTranslator, normalize_axis


class TestNormalizeAxis(unittest.TestCase):
    def test_signed_axis_extremes_and_middle(self):
        self.assertEqual(normalize_axis(-32768, -32768, 32767), -1.0)
        self.assertEqual(normalize_axis(32767, -32768, 32767), 1.0)
        self.assertAlmostEqual(normalize_axis(0, -32768, 32767), 0.0, places=3)

    def test_unsigned_axis_is_centered(self):
        # Many pads report sticks as 0..255 with 128 at rest
        self.assertAlmostEqual(normalize_axis(128, 0, 255), 0.0, places=1)
        self.assertEqual(normalize_axis(0, 0, 255), -1.0)

    def test_degenerate_range_is_neutral(self):
        self.assertEqual(normalize_axis(5, 0, 0), 0.0)


class TestGamepadTranslator(unittest.TestCase):
    def setUp(self):
        self.translator = GamepadTranslator()

    def test_face_buttons_activate_and_go_back(self):
        self.assertEqual(self.translator.handle_button(bp.BTN_SOUTH, True), ["Return"])
        self.assertEqual(self.translator.handle_button(bp.BTN_EAST, True), ["Escape"])

    def test_buttons_act_on_press_not_release(self):
        self.assertEqual(self.translator.handle_button(bp.BTN_SOUTH, False), [])

    def test_start_select_and_guide_open_the_menu(self):
        for code in (bp.BTN_START, bp.BTN_SELECT, bp.BTN_MODE):
            self.assertEqual(self.translator.handle_button(code, True), [bp.MENU])

    def test_shoulders_page(self):
        self.assertEqual(self.translator.handle_button(bp.BTN_TL, True), ["Page_Up"])
        self.assertEqual(self.translator.handle_button(bp.BTN_TR, True), ["Page_Down"])

    def test_unknown_button_is_ignored(self):
        self.assertEqual(self.translator.handle_button(0x2FF, True), [])

    def test_hat_press_moves_once_and_is_held_until_released(self):
        self.assertEqual(self.translator.handle_axis(bp.ABS_HAT0Y, 1), ["Down"])
        self.assertEqual(self.translator.held, "Down")
        # Repeated reports of the same position do not move again
        self.assertEqual(self.translator.handle_axis(bp.ABS_HAT0Y, 1), [])
        self.assertEqual(self.translator.handle_axis(bp.ABS_HAT0Y, 0), [])
        self.assertIsNone(self.translator.held)

    def test_hat_directions(self):
        self.assertEqual(self.translator.handle_axis(bp.ABS_HAT0X, -1), ["Left"])
        self.translator.handle_axis(bp.ABS_HAT0X, 0)
        self.assertEqual(self.translator.handle_axis(bp.ABS_HAT0X, 1), ["Right"])
        self.translator.handle_axis(bp.ABS_HAT0X, 0)
        self.assertEqual(self.translator.handle_axis(bp.ABS_HAT0Y, -1), ["Up"])

    def test_stick_needs_to_pass_the_threshold(self):
        self.assertEqual(self.translator.handle_axis(bp.ABS_X, 0.3), [])
        self.assertIsNone(self.translator.held)
        self.assertEqual(self.translator.handle_axis(bp.ABS_X, 0.8), ["Right"])
        self.assertEqual(self.translator.handle_axis(bp.ABS_X, 0.2), [])
        self.assertIsNone(self.translator.held)

    def test_stick_sliding_across_axis_changes_direction(self):
        self.assertEqual(self.translator.handle_axis(bp.ABS_Y, -0.9), ["Up"])
        self.assertEqual(self.translator.handle_axis(bp.ABS_Y, 0.9), ["Down"])

    def test_dpad_buttons(self):
        self.assertEqual(self.translator.handle_button(bp.BTN_DPAD_LEFT, True), ["Left"])
        self.assertEqual(self.translator.held, "Left")
        self.translator.handle_button(bp.BTN_DPAD_LEFT, False)
        self.assertIsNone(self.translator.held)

    def test_unrelated_axes_are_ignored(self):
        # Triggers and the right stick must not move the selection
        self.assertEqual(self.translator.handle_axis(0x02, 1.0), [])
        self.assertEqual(self.translator.handle_axis(0x03, -1.0), [])
        self.assertIsNone(self.translator.held)

    def test_reset_releases_everything(self):
        self.translator.handle_axis(bp.ABS_HAT0X, 1)
        self.translator.handle_button(bp.BTN_DPAD_UP, True)
        self.translator.reset()
        self.assertIsNone(self.translator.held)


class FakeEvent:
    def __init__(self, type_, code, value):
        self.type, self.code, self.value = type_, code, value


class FakeAbsInfo:
    def __init__(self, minimum, maximum):
        self.min, self.max = minimum, maximum


class FakeDevice:
    def absinfo(self, code):
        if code in (bp.ABS_HAT0X, bp.ABS_HAT0Y):
            return FakeAbsInfo(-1, 1)  # the d-pad hat is digital
        return FakeAbsInfo(-32768, 32767)


class TestGamepadNavigator(unittest.TestCase):
    def setUp(self):
        self.keys = []
        self.menus = 0
        self.navigator = bp.GamepadNavigator(self.keys.append, self.on_menu)
        self.device = FakeDevice()

    def tearDown(self):
        self.navigator.stop()

    def on_menu(self):
        self.menus += 1

    def feed(self, type_, code, value):
        self.navigator._handle_event(self.device, FakeEvent(type_, code, value))

    def test_button_press_sends_key(self):
        self.feed(bp.EV_KEY, bp.BTN_SOUTH, 1)
        self.feed(bp.EV_KEY, bp.BTN_SOUTH, 0)
        self.assertEqual(self.keys, ["Return"])

    def test_start_opens_menu(self):
        self.feed(bp.EV_KEY, bp.BTN_START, 1)
        self.assertEqual(self.menus, 1)
        self.assertEqual(self.keys, [])

    def test_stick_is_normalized_from_the_device_range(self):
        self.feed(bp.EV_ABS, bp.ABS_Y, 30000)
        self.assertEqual(self.keys, ["Down"])
        self.feed(bp.EV_ABS, bp.ABS_Y, 100)  # back near the middle
        self.assertIsNone(self.navigator.translator.held)

    def test_holding_a_direction_schedules_repeat_until_released(self):
        self.feed(bp.EV_ABS, bp.ABS_HAT0X, 1)
        self.assertEqual(self.navigator._repeating, "Right")
        self.feed(bp.EV_ABS, bp.ABS_HAT0X, 0)
        self.assertIsNone(self.navigator._repeating)
        self.assertEqual(self.keys, ["Right"])

    def test_key_repeat_sends_held_direction(self):
        self.feed(bp.EV_ABS, bp.ABS_HAT0Y, -1)
        self.navigator._repeat()
        self.navigator._repeat()
        self.assertEqual(self.keys, ["Up", "Up", "Up"])

    def test_autorepeat_button_events_are_ignored(self):
        # value 2 is the kernel's key repeat; Lutris does its own
        self.feed(bp.EV_KEY, bp.BTN_SOUTH, 2)
        self.assertEqual(self.keys, [])


class TestSafeArea(unittest.TestCase):
    def test_clamp(self):
        self.assertEqual(bp.clamp_safe_area(-3), 0)
        self.assertEqual(bp.clamp_safe_area(7), 7)
        self.assertEqual(bp.clamp_safe_area(99), bp.SAFE_AREA_MAX)

    def test_margins_are_a_percentage_of_each_dimension(self):
        self.assertEqual(bp.safe_area_margins(1920, 1080, 5), (96, 54))
        self.assertEqual(bp.safe_area_margins(1920, 1080, 0), (0, 0))

    def test_margins_clamp_the_percentage(self):
        self.assertEqual(bp.safe_area_margins(1000, 1000, 80), (150, 150))

    def test_step_clamps_at_both_ends(self):
        self.assertEqual(bp.step_safe_area(bp.SAFE_AREA_MAX, 1), bp.SAFE_AREA_MAX)
        self.assertEqual(bp.step_safe_area(0, -1), 0)
        self.assertEqual(bp.step_safe_area(4, 1), 5)

    def test_step_can_wrap_to_zero(self):
        self.assertEqual(bp.step_safe_area(bp.SAFE_AREA_MAX, 1, wrap=True), 0)
        self.assertEqual(bp.step_safe_area(3, 1, wrap=True), 4)
