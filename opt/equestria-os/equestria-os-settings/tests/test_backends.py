"""Backends of the keyboard lighting (one per file in modules/kbd_lighting) on a fake /sys/class/leds tree.

Nothing here touches real hardware.  Run:  python3 -m unittest discover -s tests"""

import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "modules"))

from kbd_lighting import (access, asus_aura_mouse, asus_wmi, asusctl, base, controller,  # noqa: E402
                          kernel_multicolor, system76)

M3_GEN_II_DESCRIPTOR = bytes.fromhex("0601ff0901a101150026ff00750895400902810209039102c0")   # read from the real mouse


class FakeHelper:
    def __init__(self):
        self.calls = []

    def write_led_attr(self, led, attr, value):
        self.calls.append((led, attr, value))
        return True

    def request(self, payload):
        self.calls.append(payload)
        return True

    def close(self):
        pass


class Tree(unittest.TestCase):
    """A fake /sys/class/leds in a temporary folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        saved = base.LEDS_ROOT
        base.LEDS_ROOT = str(self.root)
        self.addCleanup(lambda: setattr(base, "LEDS_ROOT", saved))
        self.helper = FakeHelper()
        self.access = access.Access(self.helper)
        original = asusctl.AsusctlBackend.detect          # whatever is installed on the machine running the tests
        asusctl.AsusctlBackend.detect = classmethod(lambda cls, a: None)
        self.addCleanup(lambda: setattr(asusctl.AsusctlBackend, "detect", original))
        # the mice: a fake /sys/class/hidraw and /dev (the real mouse of the machine running the tests stays out)
        (self.root / "hidraw").mkdir()
        (self.root / "dev").mkdir()
        for name, value in (("HIDRAW_ROOT", str(self.root / "hidraw")), ("DEV_ROOT", str(self.root / "dev"))):
            old = getattr(asus_aura_mouse, name)
            setattr(asus_aura_mouse, name, value)
            self.addCleanup(lambda n=name, o=old: setattr(asus_aura_mouse, n, o))

    def mouse(self, node="hidraw2", pid="1A9B", interface="02", descriptor=M3_GEN_II_DESCRIPTOR, vendor="0B05"):
        """A plugged-in mouse channel: /sys/class/hidraw/<node>/device -> .../<usb interface>/<hid device>."""
        iface = self.root / "usb" / f"3-2:1.{int(interface, 16)}-{node}"
        hid = iface / f"0003:{vendor}:{pid}.0011"
        hid.mkdir(parents=True)
        (iface / "bInterfaceNumber").write_text(interface + "\n")
        (hid / "uevent").write_text(f"DRIVER=hid-generic\nHID_ID=0003:0000{vendor}:0000{pid}\n")
        (hid / "report_descriptor").write_bytes(descriptor)
        (self.root / "hidraw" / node).mkdir()
        (self.root / "hidraw" / node / "device").symlink_to(hid)
        dev = self.root / "dev" / node
        dev.write_bytes(b"")
        return dev

    @staticmethod
    def reports(dev):
        data = dev.read_bytes()
        return [data[i:i + 65] for i in range(0, len(data), 65)]

    def led(self, name, **files):
        d = self.root / name
        d.mkdir()
        for fname, text in files.items():
            (d / fname).write_text(text + "\n")
        return d


class Discovery(Tree):
    def test_every_backend_is_found_and_the_asus_one_comes_first(self):
        ids = [c.id for c in controller.backend_classes()]
        self.assertEqual(ids[0], "asus_wmi")
        self.assertEqual(set(ids), {"asus_wmi", "asusctl", "kernel_multicolor", "system76", "asus_aura_mouse"})

    def test_nothing_on_this_laptop_means_no_backend(self):
        c = controller.RgbController(access=self.access)
        c.backend = None
        c.refresh()
        # asusctl may exist on the machine running the tests; only the /sys based ones must stay silent
        self.assertIsNone(asus_wmi.KernelWmiBackend.detect(self.access))
        self.assertIsNone(kernel_multicolor.KernelMulticolorBackend.detect(self.access))
        self.assertIsNone(system76.System76Backend.detect(self.access))

    def test_a_backend_that_crashes_while_detecting_does_not_stop_the_others(self):
        self.led("system76_acpi::kbd_backlight", color="000000", brightness="0")
        original = asus_wmi.KernelWmiBackend.detect
        asus_wmi.KernelWmiBackend.detect = classmethod(lambda cls, a: 1 / 0)
        self.addCleanup(lambda: setattr(asus_wmi.KernelWmiBackend, "detect", original))
        c = controller.RgbController(access=self.access)
        self.assertEqual(c.backend.id, "system76")

    def test_traits_tell_what_each_backend_offers(self):
        self.assertTrue(asus_wmi.KernelWmiBackend.firmware_save)
        self.assertFalse(asus_wmi.KernelWmiBackend.experimental)
        for cls in (kernel_multicolor.KernelMulticolorBackend, system76.System76Backend):
            self.assertTrue(cls.experimental, cls.id)
            self.assertFalse(cls.firmware_save, cls.id)


class AsusOnFakeTree(Tree):
    def test_the_asus_backend_writes_the_kernel_command(self):
        d = self.led("asus::kbd_backlight", kbd_rgb_mode="", brightness="1")
        backend = controller.RgbController(access=self.access).backend
        self.assertEqual(backend.id, "asus_wmi")
        self.assertTrue(backend.silent)                          # the file is writable here: no password
        self.assertTrue(backend.apply(base.RgbSetting("breathe", "#ff8000", speed=2, intensity=50)))
        self.assertEqual((d / "kbd_rgb_mode").read_text().strip(), "0 1 128 64 0 2")
        backend.apply(base.RgbSetting("static", "#ff0000"), save=True)
        self.assertTrue((d / "kbd_rgb_mode").read_text().startswith("1 0 255 0 0"))   # cmd 1: into the laptop's memory

    def test_the_asus_backend_wins_over_a_multicolor_led(self):
        self.led("asus::kbd_backlight", kbd_rgb_mode="")
        self.led("rgb:kbd_backlight", multi_index="red green blue", multi_intensity="0 0 0")
        self.assertEqual(controller.RgbController(access=self.access).backend.id, "asus_wmi")


class Multicolor(Tree):
    def make(self, order="green blue red", maximum="50 50 50"):
        return self.led("uniwill:rgb:kbd_backlight", multi_index=order, multi_intensity="0 0 0",
                        multi_max_intensity=maximum, brightness="1", max_brightness="2")

    def test_the_colour_is_written_in_the_leds_own_order_and_scale(self):
        d = self.make()
        backend = controller.RgbController(access=self.access).backend
        self.assertEqual(backend.id, "kernel_multicolor")
        self.assertTrue(backend.apply(base.RgbSetting("static", "#ff8000")))
        # order green blue red, maximum 50 each: green 128 -> 25, blue 0 -> 0, red 255 -> 50
        self.assertEqual((d / "multi_intensity").read_text().strip(), "25 0 50")

    def test_virtual_brightness_is_applied_to_the_colour_and_the_leds_brightness_file_is_never_touched(self):
        d = self.make(order="red green blue", maximum="255 255 255")
        backend = controller.RgbController(access=self.access).backend
        backend.apply(base.RgbSetting("static", "#ffffff", intensity=50))
        self.assertEqual((d / "multi_intensity").read_text().strip(), "128 128 128")
        self.assertEqual((d / "brightness").read_text().strip(), "1")

    def test_only_a_static_colour_and_nothing_else_is_offered(self):
        self.make()
        backend = controller.RgbController(access=self.access).backend
        self.assertEqual([e.id for e in backend.effects()], ["static"])
        self.assertFalse(backend.apply(base.RgbSetting("breathe", "#ff0000")))
        c = controller.RgbController(access=self.access)
        self.assertEqual(c.resolve(base.RgbSetting("breathe")).effect, "static")      # never swapped for another animation

    def test_a_colour_the_led_has_but_we_have_no_value_for_stays_off(self):
        d = self.led("x:rgbw:kbd_backlight", multi_index="red green blue white", multi_intensity="0 0 0 0")
        backend = kernel_multicolor.KernelMulticolorBackend.detect(self.access)
        backend.apply(base.RgbSetting("static", "#102030"))
        self.assertEqual((d / "multi_intensity").read_text().split()[3], "0")

    def test_a_read_only_file_goes_through_the_root_helper(self):
        d = self.make()
        os.chmod(d / "multi_intensity", 0o444)
        if os.access(d / "multi_intensity", os.W_OK):
            self.skipTest("rights that ignore file permissions (root)")
        backend = kernel_multicolor.KernelMulticolorBackend.detect(self.access)
        self.assertFalse(backend.silent)
        self.assertTrue(backend.apply(base.RgbSetting("static", "#ff0000")))
        self.assertEqual(self.helper.calls, [("uniwill:rgb:kbd_backlight", "multi_intensity", "0 0 50")])


class System76(Tree):
    def test_the_colour_is_six_hex_digits(self):
        d = self.led("system76_acpi::kbd_backlight", color="000000", brightness="255")
        backend = controller.RgbController(access=self.access).backend
        self.assertEqual(backend.id, "system76")
        backend.apply(base.RgbSetting("static", "#ff8000", intensity=100))
        self.assertEqual((d / "color").read_text().strip(), "FF8000")
        self.assertEqual((d / "brightness").read_text().strip(), "255")                # not touched

    def test_a_missing_colour_file_means_no_backend(self):
        self.led("system76_acpi::kbd_backlight", brightness="255")
        self.assertIsNone(system76.System76Backend.detect(self.access))


class AuraMouse(Tree):
    def test_the_table_has_the_verified_mouse_and_every_entry_is_complete(self):
        models = asus_aura_mouse.load_models()
        self.assertGreater(len(models), 30)
        m3 = models[0x1A9B]
        self.assertTrue(m3.verified)
        self.assertEqual((m3.interface, m3.brightness_max, m3.zone), (2, 100, "logo"))
        self.assertEqual(sum(m.verified for m in models.values()), 1)
        for m in models.values():
            self.assertIn(m.zone, asus_aura_mouse.ZONES, m.name)
            self.assertEqual(m.modes[0], "static", m.name)

    def test_static_pink_is_the_exact_packet_tried_on_the_real_mouse(self):
        dev = self.mouse()
        backend = asus_aura_mouse.AuraMouseBackend.detect(self.access)
        self.assertEqual((backend.node, backend.display_name), ("hidraw2", "ASUS TUF Gaming M3 Gen II"))
        self.assertFalse(backend.experimental)
        self.assertTrue(backend.silent)
        self.assertTrue(backend.apply(base.RgbSetting("static", "#ff1362"), save=True))
        update, save = self.reports(dev)
        self.assertEqual(update[:13].hex(" "), "00 51 28 00 00 00 64 ff 13 62 00 00 00")
        self.assertEqual(save[:3].hex(" "), "00 50 03")
        self.assertEqual(len(update), 65)
        self.assertEqual(self.helper.calls, [])

    def test_mode_numbers_are_positions_in_the_models_own_list(self):
        dev = self.mouse()
        backend = asus_aura_mouse.AuraMouseBackend.detect(self.access)
        # reactive is in OpenRGB's list for this model, but the real mouse refused it (29.11.2026)
        self.assertEqual([e.id for e in backend.effects()], ["static", "breathe", "rainbow_cycle"])
        backend.apply(base.RgbSetting("rainbow_cycle", "#000000"))
        self.assertEqual(self.reports(dev)[0][5], 2)                       # spectrum = 3rd in the list
        self.assertFalse(backend.apply(base.RgbSetting("pulse", "#ff0000")))   # not a mouse effect

    def test_none_slots_count_and_the_brightness_follows_the_model(self):
        dev = self.mouse(pid="1847", interface="02")                     # Strix Impact: static breathing spectrum none reactive
        backend = asus_aura_mouse.AuraMouseBackend.detect(self.access)
        self.assertTrue(backend.experimental)
        backend.apply(base.RgbSetting("breathe", "#102030"))
        packet = self.reports(dev)[0]
        self.assertEqual((packet[3], packet[5], packet[6]), (0, 1, 4))   # logo zone, mode 1, brightness max 4

    def test_wrong_channel_vendor_or_unknown_model_is_not_a_mouse(self):
        self.mouse(node="hidraw0", interface="00")                            # the M3's pointer channel
        self.mouse(node="hidraw1", descriptor=bytes.fromhex("05010902a101"))  # right number, not the vendor page
        self.mouse(node="hidraw3", pid="FFFF")
        self.mouse(node="hidraw4", vendor="1234")
        self.assertIsNone(asus_aura_mouse.AuraMouseBackend.detect(self.access))
        self.mouse(node="hidraw5")                                            # control: the real one is found
        self.assertEqual(asus_aura_mouse.AuraMouseBackend.detect(self.access).node, "hidraw5")

    def test_a_channel_owned_by_root_goes_through_the_helper(self):
        dev = self.mouse()
        os.chmod(dev, 0o444)
        if os.access(dev, os.W_OK):
            self.skipTest("rights that ignore file permissions (root)")
        backend = asus_aura_mouse.AuraMouseBackend.detect(self.access)
        self.assertFalse(backend.silent)
        self.assertTrue(backend.apply(base.RgbSetting("static", "#ff1362", intensity=50)))
        self.assertEqual(self.helper.calls, [{"op": "aura_mouse", "node": "hidraw2", "mode": 0, "r": 128, "g": 10,
                                              "b": 49, "speed": 1, "save": False}])


class KeyboardAndMouse(Tree):
    """Each kind of device has its own controller, settings and page: the keyboard is not the mouse's master."""

    def store(self, name):
        return base.SettingsStore(self.root / name)

    def test_each_controller_finds_only_its_own_kind(self):
        self.led("asus::kbd_backlight", kbd_rgb_mode="")
        self.mouse()
        kbd = controller.RgbController(access=self.access, kind="keyboard", store=self.store("k.json"))
        mouse = controller.RgbController(access=self.access, kind="mouse", store=self.store("m.json"))
        self.assertEqual((kbd.backend.id, mouse.backend.id), ("asus_wmi", "asus_aura_mouse"))

    def test_the_mouse_shows_its_own_setting_and_the_keyboard_is_untouched(self):
        d = self.led("asus::kbd_backlight", kbd_rgb_mode="")
        dev = self.mouse()
        mouse = controller.RgbController(access=self.access, kind="mouse", store=self.store("m.json"))
        self.assertTrue(mouse.apply(base.RgbSetting("breathe", "#00ff00")))
        self.assertEqual(self.reports(dev)[0][5:10], bytes([1, 100, 0, 255, 0]))
        self.assertEqual((d / "kbd_rgb_mode").read_text().strip(), "")

    def test_a_mouse_effect_the_model_lacks_becomes_its_plain_colour(self):
        dev = self.mouse()
        mouse = controller.RgbController(access=self.access, kind="mouse", store=self.store("m.json"))
        self.assertEqual(mouse.resolve(base.RgbSetting("rainbow_wave")).effect, "static")   # M3 Gen II has no wave
        mouse.apply(base.RgbSetting("pulse", "#ff1362"))
        self.assertEqual(self.reports(dev)[0][5], 0)

    def test_the_default_settings_files_are_separate(self):
        kbd = controller.RgbController(access=self.access, kind="keyboard")
        mouse = controller.RgbController(access=self.access, kind="mouse")
        self.assertEqual((kbd.store.path.name, mouse.store.path.name), ("kbd-rgb.json", "mouse-rgb.json"))

    def test_controllers_lists_only_devices_that_are_there(self):
        self.mouse()
        self.assertEqual([c.kind for c in controller.controllers(access=self.access)], ["mouse"])
        self.led("asus::kbd_backlight", kbd_rgb_mode="")
        self.assertEqual([c.kind for c in controller.controllers(access=self.access)], ["keyboard", "mouse"])

    def test_the_theme_service_leaves_out_a_mouse_that_would_ask_for_a_password(self):
        dev = self.mouse()
        os.chmod(dev, 0o444)
        if os.access(dev, os.W_OK):
            self.skipTest("rights that ignore file permissions (root)")
        self.assertIsNone(controller.RgbController(access=self.access, kind="mouse", silent_only=True).backend)
        self.assertIsNotNone(controller.RgbController(access=self.access, kind="mouse").backend)   # the page keeps it

    def test_an_unplugged_mouse_is_simply_gone_after_refresh(self):
        self.mouse()
        mouse = controller.RgbController(access=self.access, kind="mouse", store=self.store("m.json"))
        (self.root / "hidraw" / "hidraw2" / "device").unlink()
        (self.root / "hidraw" / "hidraw2").rmdir()
        mouse.refresh()
        self.assertIsNone(mouse.backend)
        self.assertFalse(mouse.apply(base.RgbSetting("static", "#ff0000")))

    def test_speed_is_offered_only_where_it_changes_something(self):
        self.mouse()
        m3 = controller.RgbController(access=self.access, kind="mouse").backend
        breathe, wave = base.EFFECTS_BY_ID["breathe"], base.EFFECTS_BY_ID["rainbow_wave"]
        self.assertFalse(m3.uses_speed(breathe))
        self.assertFalse(m3.uses_speed(wave))                 # the M3 Gen II has no speed range
        self.mouse(node="hidraw5", pid="1845")                # Gladius II: wave with speeds 255..1
        gladius = asus_aura_mouse.AuraMouseBackend(
            "hidraw5", asus_aura_mouse.load_models()[0x1845], self.access)
        self.assertTrue(gladius.uses_speed(wave))
        self.assertEqual([gladius.model.speed_value(s) for s in (0, 1, 2)], [255, 128, 1])

    def test_an_old_rule_without_the_mice_shows_as_off_on_the_mouse_page(self):
        self.led("asus::kbd_backlight", kbd_rgb_mode="")
        dev = self.mouse()
        rule = self.root / "91-rule"
        rule.write_text("old\n")
        old = controller.RULE_PATH
        controller.RULE_PATH = str(rule)
        self.addCleanup(lambda: setattr(controller, "RULE_PATH", old))
        mouse = controller.RgbController(access=self.access, kind="mouse")
        self.assertTrue(mouse.direct_access_enabled())               # control: writable -> on
        os.chmod(dev, 0o444)
        if os.access(dev, os.W_OK):
            self.skipTest("rights that ignore file permissions (root)")
        self.assertFalse(mouse.direct_access_enabled())
        self.assertTrue(controller.RgbController(access=self.access, kind="keyboard").direct_access_enabled())

    def test_reactive_is_a_mouse_effect_and_no_keyboard_backend_offers_it(self):
        self.mouse(pid="1898")                                # TUF M5: reactive as OpenRGB lists it (not tried)
        self.led("asus::kbd_backlight", kbd_rgb_mode="")
        mouse = controller.RgbController(access=self.access, kind="mouse").backend
        self.assertIn("reactive", [e.id for e in mouse.effects()])
        kbd = controller.RgbController(access=self.access).backend
        self.assertNotIn("reactive", [e.id for e in kbd.effects()])
        self.assertNotIn("reactive", [e.id for e in asusctl.AsusctlBackend().effects()])


class RootHelper(Tree):
    @classmethod
    def setUpClass(cls):
        loader = importlib.machinery.SourceFileLoader("helper", str(ROOT / "pg-kbd-rgb-helper"))
        spec = importlib.util.spec_from_loader("helper", loader)
        cls.hmod = importlib.util.module_from_spec(spec)
        loader.exec_module(cls.hmod)

    def setUp(self):
        super().setUp()
        # the table from these sources, not the one of the installed package
        for name, value in (("LEDS_ROOT", str(self.root)), ("SYSFS", str(self.root)),
                            ("MICE_TABLE", str(ROOT / "modules" / "kbd_lighting" / "asus_aura_mice.json"))):
            old = getattr(self.hmod, name)
            setattr(self.hmod, name, value)
            self.addCleanup(lambda n=name, o=old: setattr(self.hmod, n, o))
        self.d = self.led("uniwill:rgb:kbd_backlight", multi_index="green blue red", multi_intensity="0 0 0",
                          multi_max_intensity="50 50 50")

    def call(self, **kw):
        req = {"led": "uniwill:rgb:kbd_backlight", "attr": "multi_intensity", "value": "10 20 30"}
        req.update(kw)
        return self.hmod.handle_led_attr(req)

    def test_a_good_request_is_written(self):
        self.assertEqual(self.call(), {"ok": True})
        self.assertEqual((self.d / "multi_intensity").read_text().strip(), "10 20 30")

    def test_everything_else_is_refused_before_anything_is_written(self):
        for bad in ({"led": "../etc"}, {"led": "uniwill:rgb:status"}, {"led": "a/b:kbd_backlight"}, {"led": 5},
                    {"attr": "brightness"}, {"attr": "trigger"}, {"attr": "../multi_intensity"},
                    {"value": "10 20"}, {"value": "10 20 30 40"}, {"value": "10 20 51"}, {"value": "a b c"},
                    {"value": "10;20 30"}, {"value": 5}, {"value": ""}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.call(**bad)
        self.assertEqual((self.d / "multi_intensity").read_text().strip(), "0 0 0")

    def test_system76_colour_must_be_six_hex_digits(self):
        d = self.led("system76_acpi::kbd_backlight", color="000000")
        ok = {"led": "system76_acpi::kbd_backlight", "attr": "color"}
        self.assertEqual(self.hmod.handle_led_attr({**ok, "value": "FF8000"}), {"ok": True})
        for bad in ("FF80", "GG0000", "FF8000 ", "#FF8000", "1234567"):
            with self.assertRaises(ValueError, msg=bad):
                self.hmod.handle_led_attr({**ok, "value": bad})
        self.assertEqual((d / "color").read_text().strip(), "FF8000")

    def test_the_udev_rule_covers_every_colour_file(self):
        for name in ("kbd_rgb_mode", "multi_intensity", "color"):
            self.assertIn(name, self.hmod.RULE_TEXT)

    def test_the_udev_rule_covers_the_asus_mice_and_nothing_else_on_hidraw(self):
        text = self.hmod.rule_text()
        mouse_lines = [line for line in text.splitlines() if "hidraw" in line]
        self.assertEqual(len(mouse_lines), 1)
        self.assertIn('ATTRS{idVendor}=="0b05"', mouse_lines[0])
        self.assertIn("1a9b", mouse_lines[0])
        self.assertIn('MODE="0660"', mouse_lines[0])

    def point_helper_at_fake_mice(self):
        for name, value in (("HIDRAW_ROOT", str(self.root / "hidraw")), ("DEV_ROOT", str(self.root / "dev"))):
            old = getattr(self.hmod, name)
            setattr(self.hmod, name, value)
            self.addCleanup(lambda n=name, o=old: setattr(self.hmod, n, o))

    def test_the_helper_builds_the_mouse_packets_itself(self):
        self.point_helper_at_fake_mice()
        dev = self.mouse()
        req = {"op": "aura_mouse", "node": "hidraw2", "mode": 0, "r": 255, "g": 19, "b": 98, "speed": 1, "save": True}
        self.assertEqual(self.hmod.handle_aura_mouse(req), {"ok": True})
        update, save = self.reports(dev)
        self.assertEqual(update[:13].hex(" "), "00 51 28 00 00 00 64 ff 13 62 00 00 00")
        self.assertEqual(save[:3].hex(" "), "00 50 03")

    def test_the_helper_refuses_anything_but_a_known_mouse_channel_and_its_effects(self):
        self.point_helper_at_fake_mice()
        dev = self.mouse()
        self.mouse(node="hidraw0", interface="00")
        ok = {"op": "aura_mouse", "node": "hidraw2", "mode": 0, "r": 1, "g": 2, "b": 3, "speed": 0, "save": False}
        for bad in ({"node": "hidraw0"}, {"node": "../sda"}, {"node": "hidraw9"}, {"node": 2},
                    {"mode": 4},                    # past the end of the M3 Gen II's list {"mode": -1}, {"mode": True}, {"r": 256}, {"g": "1"}, {"speed": 3},
                    {"save": 1}, {"save": None}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.hmod.handle_aura_mouse({**ok, **bad})
        self.assertEqual(dev.read_bytes(), b"")
        gladius3 = self.mouse(node="hidraw7", pid="197B", interface="00")      # battery is the 7th mode there
        with self.assertRaises(ValueError):
            self.hmod.handle_aura_mouse({**ok, "node": "hidraw7", "mode": 6})
        self.assertEqual(gladius3.read_bytes(), b"")
        with self.assertRaises(ValueError):                                  # a slot the real mouse refused
            self.hmod.handle_aura_mouse({**ok, "mode": 3})
        self.assertEqual(dev.read_bytes(), b"")
        self.assertEqual(self.hmod.handle_aura_mouse(ok), {"ok": True})    # control: the good one passes
        self.assertEqual(len(dev.read_bytes()), 65)


if __name__ == "__main__":
    unittest.main()
