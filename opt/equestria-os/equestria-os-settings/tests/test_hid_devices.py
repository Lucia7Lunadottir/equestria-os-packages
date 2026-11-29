"""USB/Bluetooth lighting devices (modules/kbd_lighting/hid_devices) on a fake /sys/class/hidraw.

Nothing here touches real hardware: every report goes to a recording FakeIO.
Run:  python3 -m unittest discover -s tests"""

import importlib.machinery
import importlib.util
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "modules"))

from kbd_lighting import access, asusctl, base, controller, hid  # noqa: E402
from kbd_lighting.hid_devices import asus_aura, lamparray, registry  # noqa: E402
from kbd_lighting.hid_devices.base import Look  # noqa: E402

M3_GEN_II_DESCRIPTOR = bytes.fromhex("0601ff0901a101150026ff00750895400902810209039102c0")   # read from the real mouse
M3_POINTER_DESCRIPTOR = bytes.fromhex("05010902a101850d05010901a100c0c0")                      # its mouse interface (cut)
KEYBOARD_DESCRIPTOR = bytes.fromhex("05010906a101c0")


def lamparray_descriptor(attributes=1, multi_update=4, control=6) -> bytes:
    """Page 0x59 LampArray with the three reports the protocol needs (ids chosen by the device)."""
    body = b""
    for usage, rid in ((0x02, attributes), (0x50, multi_update), (0x70, control)):
        body += bytes([0x09, usage, 0xA1, 0x02, 0x85, rid, 0xC0])
    return bytes([0x05, 0x59, 0x09, 0x01, 0xA1, 0x01]) + body + bytes([0xC0])


class FakeHelper:
    def __init__(self):
        self.calls = []

    def request(self, payload):
        self.calls.append(payload)
        return True

    def close(self):
        pass


class FakeIO:
    """Records what a protocol sends; answers feature reads from `features`."""

    def __init__(self, path, features):
        self.path = path
        self.features = features
        self.log = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def write(self, report):
        self.log.append(("out", bytes(report)))

    def set_feature(self, report):
        self.log.append(("feature", bytes(report)))

    def get_feature(self, report_id, length):
        if report_id in self.features:
            return self.features[report_id]
        if self.features.get("strict"):
            raise OSError("no such feature report")
        return bytes([report_id]) + bytes(length - 1)        # an empty configuration of the asked size

    def read(self, length=65, timeout=0.1):
        return None

    def drain(self):
        pass


class HidTree(unittest.TestCase):
    """A fake /sys/class/hidraw + /dev; devices are opened as FakeIO."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "hidraw").mkdir()
        (self.root / "dev").mkdir()
        (self.root / "leds").mkdir()
        patches = ((hid, "HIDRAW_ROOT", str(self.root / "hidraw")), (hid, "DEV_ROOT", str(self.root / "dev")),
                   (base, "LEDS_ROOT", str(self.root / "leds")))
        for module, name, value in patches:
            old = getattr(module, name)
            setattr(module, name, value)
            self.addCleanup(lambda m=module, n=name, o=old: setattr(m, n, o))
        self.ios: dict[str, FakeIO] = {}
        self.features: dict[str, dict[int, bytes]] = {}
        self.unreadable: set[str] = set()
        old_open = hid.open_node
        hid.open_node = self.open_node
        self.addCleanup(lambda: setattr(hid, "open_node", old_open))
        original = asusctl.AsusctlBackend.detect
        asusctl.AsusctlBackend.detect = classmethod(lambda cls, a: None)
        self.addCleanup(lambda: setattr(asusctl.AsusctlBackend, "detect", original))
        self.helper = FakeHelper()
        self.access = access.Access(self.helper)
        pauses = mock.patch("time.sleep")          # pauses real devices need between packets
        pauses.start()
        self.addCleanup(pauses.stop)

    def open_node(self, path):
        if os.path.basename(path) in self.unreadable or not os.access(path, os.W_OK):
            raise PermissionError(path)
        io = FakeIO(path, self.features.get(os.path.basename(path), {}))
        self.ios.setdefault(os.path.basename(path), io)
        return self.ios[os.path.basename(path)]

    def device(self, node, vendor=0x0B05, product=0x1A9B, interface=2, descriptor=M3_GEN_II_DESCRIPTOR,
               usb="3-2", name="ASUSTeK TUF GAMING M3 GEN II"):
        """/sys/class/hidraw/<node>/device -> usb/<usb>/<usb>:1.<interface>/0003:VID:PID.<node>"""
        iface = self.root / "usb" / usb / f"{usb}:1.{interface}"
        hid_dir = iface / f"0003:{vendor:04X}:{product:04X}.{node}"
        hid_dir.mkdir(parents=True)
        (iface / "bInterfaceNumber").write_text(f"{interface:02x}\n")
        (hid_dir / "uevent").write_text(
            f"DRIVER=hid-generic\nHID_ID=0003:0000{vendor:04X}:0000{product:04X}\nHID_NAME={name}\n")
        (hid_dir / "report_descriptor").write_bytes(descriptor)
        (self.root / "hidraw" / node).mkdir()
        (self.root / "hidraw" / node / "device").symlink_to(hid_dir)
        dev = self.root / "dev" / node
        dev.write_bytes(b"")
        return dev

    def lamp_mouse(self, count=10, kind=2, node="hidraw7"):
        """A device of any brand speaking HID LampArray (kind 2 = mouse, 1 = keyboard, 7 = chassis)."""
        self.device(node, vendor=0x1209, product=0x7A11, interface=3, descriptor=lamparray_descriptor(),
                    usb="9-1", name="Some Brand Mouse")
        self.features[node] = {"strict": True, 1: bytes([1]) + struct.pack("<HIIIII", count, 0, 0, 0, kind, 0)}

    def sent(self, node):
        return self.ios[node].log if node in self.ios else []

    def m3(self):
        """The real mouse: three interfaces, the lighting channel on interface 2."""
        self.device("hidraw0", interface=0, descriptor=M3_POINTER_DESCRIPTOR)
        self.device("hidraw1", interface=1, descriptor=KEYBOARD_DESCRIPTOR)
        return self.device("hidraw2")


# ── Parsing ───────────────────────────────────────────────────────────────────

class Descriptors(unittest.TestCase):
    def test_top_level_collections_like_hidapi(self):
        self.assertEqual(hid.top_level_collections(M3_GEN_II_DESCRIPTOR), ((0xFF01, 0x01),))
        self.assertEqual(hid.top_level_collections(M3_POINTER_DESCRIPTOR), ((0x01, 0x02),))
        self.assertEqual(hid.top_level_collections(lamparray_descriptor()), ((0x59, 0x01),))

    def test_lamparray_report_ids_are_read_from_the_descriptor(self):
        self.assertEqual(lamparray.report_ids(lamparray_descriptor(3, 7, 9)),
                         {"attributes": 3, "multi_update": 7, "control": 9})

    def test_a_cut_descriptor_does_not_raise(self):
        self.assertEqual(hid.top_level_collections(bytes([0x05])), ())
        hid.parse_items(bytes([0xFE]))


# ── ASUS Aura ─────────────────────────────────────────────────────────────────

class AsusAura(HidTree):
    def test_the_table_has_the_verified_mouse_and_every_entry_is_complete(self):
        models = asus_aura.AsusAuraMouse.MODELS
        self.assertGreater(len(models), 30)
        self.assertEqual([m.name for m in models if m.verified], ["ASUS TUF Gaming M3 Gen II"])
        for m in models:
            self.assertIn(m.params["zone"], asus_aura.ZONES, m.name)
            self.assertEqual(m.params["modes"][0], "static", m.name)

    def test_static_pink_is_the_exact_packet_tried_on_the_real_mouse(self):
        self.m3()
        (mouse,) = registry.devices("mouse")
        self.assertEqual((mouse.node, mouse.name, mouse.experimental), ("hidraw2", "ASUS TUF Gaming M3 Gen II", False))
        self.assertTrue(mouse.apply(Look("static", (0xFF, 0x13, 0x62)), save=True))
        (kind1, update), (kind2, save) = self.sent("hidraw2")
        self.assertEqual((kind1, kind2), ("out", "out"))
        self.assertEqual(update[:13].hex(" "), "00 51 28 00 00 00 64 ff 13 62 00 00 00")
        self.assertEqual(len(update), 65)
        self.assertEqual(save[:3].hex(" "), "00 50 03")

    def test_the_m3_gen_ii_has_no_reactive_it_was_refused_by_the_real_mouse(self):
        self.m3()
        (mouse,) = registry.devices("mouse")
        self.assertEqual(mouse.effects(), ("static", "breathe", "rainbow_cycle"))
        self.assertFalse(mouse.apply(Look("reactive", (1, 2, 3))))
        self.assertEqual(self.sent("hidraw2"), [])

    def test_none_slots_count_and_the_brightness_follows_the_model(self):
        self.device("hidraw5", product=0x1847)              # Strix Impact: static breathing spectrum none reactive
        (mouse,) = registry.devices("mouse")
        self.assertTrue(mouse.experimental)
        mouse.apply(Look("reactive", (1, 2, 3)))
        packet = self.sent("hidraw5")[0][1]
        self.assertEqual((packet[3], packet[5], packet[6]), (0, 4, 4))   # logo zone, mode 4, brightness max 4

    def test_wrong_channel_vendor_or_unknown_model_is_not_a_mouse(self):
        self.device("hidraw0", interface=0, usb="a")                        # right ids, the pointer interface
        self.device("hidraw1", descriptor=M3_POINTER_DESCRIPTOR, usb="b")   # right interface, not the vendor page
        self.device("hidraw3", product=0xFFFF, usb="c")
        self.device("hidraw4", vendor=0x1234, usb="d")
        self.assertEqual(registry.devices(), [])
        self.device("hidraw5", usb="e")                                     # control: the real one is found
        self.assertEqual([d.node for d in registry.devices()], ["hidraw5"])

    def test_speed_only_where_it_changes_something(self):
        self.device("hidraw2")
        self.device("hidraw5", product=0x1845, usb="g")                     # Gladius II: wave, speeds 255..1
        m3, gladius = registry.devices("mouse")
        self.assertFalse(m3.uses_speed("rainbow_wave"))
        self.assertTrue(gladius.uses_speed("rainbow_wave"))
        gladius.apply(Look("rainbow_wave", (0, 0, 0), speed=2))
        self.assertEqual(self.sent("hidraw5")[0][1][12], 1)


# ── HID LampArray ─────────────────────────────────────────────────────────────

class LampArray(HidTree):

    def test_any_brand_with_the_standard_is_found_and_says_what_it_is(self):
        self.lamp_mouse()
        (mouse,) = registry.devices("mouse")
        self.assertEqual((mouse.name, mouse.lamp_count, mouse.experimental), ("Some Brand Mouse", 10, True))
        self.assertEqual(mouse.effects(), ("static",))
        self.assertFalse(mouse.firmware_save)

    def test_the_colour_goes_to_every_lamp_eight_at_a_time(self):
        self.lamp_mouse(count=10)
        (mouse,) = registry.devices("mouse")
        self.ios.clear()
        self.assertTrue(mouse.apply(Look("static", (0xFF, 0x13, 0x62))))
        control, first, second = self.sent("hidraw7")
        self.assertEqual(control, ("feature", bytes([6, 0])))            # the host draws from now on
        self.assertEqual(first[1][:3], bytes([4, 8, 0]))                    # 8 lamps, not complete yet
        self.assertEqual(struct.unpack_from("<8H", first[1], 3), tuple(range(8)))
        self.assertEqual(first[1][19:23], bytes([0xFF, 0x13, 0x62, 0xFF]))
        self.assertEqual(second[1][:3], bytes([4, 2, 1]))                   # the last 2, update complete
        self.assertEqual(struct.unpack_from("<2H", second[1], 3), (8, 9))
        self.assertEqual(second[1][27:31], bytes(4))                        # unused slots stay empty
        self.assertEqual(len(first[1]), lamparray.MULTI_UPDATE_SIZE)

    def test_a_lamp_array_that_is_neither_mouse_nor_keyboard_has_no_page(self):
        self.lamp_mouse(kind=7)                                             # a computer case
        self.assertEqual(registry.devices(), [])

    def test_without_access_the_kind_comes_from_its_other_interfaces(self):
        self.lamp_mouse(node="hidraw7")
        self.device("hidraw6", vendor=0x1209, product=0x7A11, interface=0, descriptor=M3_POINTER_DESCRIPTOR,
                    usb="9-1")
        self.unreadable.add("hidraw7")
        (mouse,) = registry.devices("mouse")
        self.assertEqual((mouse.node, mouse.lamp_count), ("hidraw7", None))

    def test_a_lamparray_keyboard_is_a_keyboard_after_the_laptops_own(self):
        self.lamp_mouse(kind=1)
        c = controller.RgbController(access=self.access, kind="keyboard")
        self.assertEqual(c.backend.id, "hid_keyboard")
        (self.root / "leds" / "asus::kbd_backlight").mkdir()
        (self.root / "leds" / "asus::kbd_backlight" / "kbd_rgb_mode").write_text("\n")
        c.refresh()
        self.assertEqual(c.backend.id, "asus_wmi")                         # the laptop's keyboard comes first


# ── Every table protocol ──────────────────────────────────────────────────────

def descriptor_for(page: int | None, usage: int | None, reports: tuple[int, ...] = ()) -> bytes:
    """A minimal descriptor whose one top-level collection is (page, usage), declaring `reports`."""
    page = 0xFF00 if page is None else page
    usage = 0x01 if usage is None else usage
    head = bytes([0x05, page]) if page <= 0xFF else bytes([0x06, page & 0xFF, page >> 8])
    use = bytes([0x09, usage]) if usage <= 0xFF else bytes([0x0A, usage & 0xFF, usage >> 8])
    ids = b"".join(bytes([0x85, r]) for r in reports)
    return head + use + bytes([0xA1, 0x01]) + ids + bytes([0xC0])


class EveryProtocol(HidTree):
    """Each model of each table protocol is found on its own channel and sends every effect without an error."""

    def test_every_model_is_found_and_every_effect_sends_reports(self):
        from kbd_lighting.hid_devices.base import TableDevice
        classes = [c for c in registry.device_classes() if issubclass(c, TableDevice)]
        self.assertGreater(len(classes), 15)
        n = 0
        for cls in classes:
            self.assertTrue(cls.MODELS, cls.__name__)
            self.assertIn(cls.kind, ("mouse", "keyboard"), cls.__name__)
            for match in cls.MODELS:
                n += 1
                node = f"hidraw{n}"
                self.device(node, vendor=match.vendor, product=match.product,
                            interface=0 if match.interface is None else match.interface,
                            descriptor=descriptor_for(match.usage_page, match.usage, cls.REQUIRED_REPORTS),
                            usb=f"u{n}", name=match.name)
                device = registry.device_at(node)
                self.assertIsInstance(device, cls, match.name)
                self.assertEqual(device.name, match.name)
                effects = device.effects()
                self.assertEqual(effects[0], "static", match.name)
                self.assertTrue(set(effects) <= set(base.EFFECTS_BY_ID), (match.name, effects))
                for effect in effects:
                    for speed in (0, 1, 2):
                        self.ios.pop(node, None)
                        ok = device.apply(Look(effect, (0xFF, 0x13, 0x62), speed), save=True)
                        self.assertTrue(ok, (match.name, effect, speed))
                        reports = self.sent(node)
                        self.assertTrue(reports, (match.name, effect))
                        for kind, data in reports:
                            self.assertIn(kind, ("out", "feature"))
                            self.assertIsInstance(data, bytes)
                            self.assertLessEqual(len(data), 1024, match.name)
        self.assertGreater(n, 60)


# ── Logitech HID++ 2.0 (the device answers questions) ─────────────────────────

class FakeHidpp(FakeIO):
    """A Logitech mouse with feature 0x8070 at index 0x0B: one zone, effects ON, SPECTRUM, BREATHING."""

    KINDS = (0x0001, 0x0003, 0x000A)

    def __init__(self, path, features, has_lighting=True):
        super().__init__(path, features)
        self.answers = []
        self.has_lighting = has_lighting

    def write(self, report):
        super().write(report)
        rid, dev, feature, fn = report[0], report[1], report[2], report[3] & 0xF0
        data = bytearray(16)
        if feature == 0x00:                                     # root: which index has this page?
            page = report[4] << 8 | report[5]
            data[0] = 0x0B if (page == 0x8070 and self.has_lighting) else 0x00
        elif feature == 0x0B and fn == 0x00:
            data[0] = 1                                         # one zone
        elif feature == 0x0B and fn == 0x10:
            data[0], data[3] = report[4], len(self.KINDS)       # zone, effect count
        elif feature == 0x0B and fn == 0x20:
            kind = self.KINDS[report[5]]
            data[2], data[3] = kind >> 8, kind & 0xFF
        self.answers.append(bytes([0x11, dev, feature, report[3]]) + bytes(data))

    def read(self, length=65, timeout=0.1):
        return self.answers.pop(0) if self.answers else None


class LogitechHidppDevices(HidTree):
    def plug(self, has_lighting=True, name="Logitech G502 HERO Gaming Mouse"):
        long_reports = bytes([0x06, 0x00, 0xFF, 0x09, 0x02, 0xA1, 0x01, 0x85, 0x11, 0xC0])   # (FF00, 2), report 0x11
        self.device("hidraw3", vendor=0x046D, product=0xC0FF, interface=1, descriptor=long_reports, usb="lg",
                    name=name)
        self.device("hidraw2", vendor=0x046D, product=0xC0FF, interface=0, descriptor=M3_POINTER_DESCRIPTOR,
                    usb="lg", name=name)
        fake = FakeHidpp(str(self.root / "dev" / "hidraw3"), {}, has_lighting)
        self.ios["hidraw3"] = fake
        return fake

    def test_a_mouse_with_the_lighting_feature_is_found_and_coloured(self):
        fake = self.plug()
        (mouse,) = registry.devices("mouse")
        self.assertEqual((mouse.node, mouse.name, mouse.experimental), ("hidraw3", "Logitech G502 HERO Gaming Mouse", True))
        fake.log.clear()
        self.assertTrue(mouse.apply(Look("breathe", (0xFF, 0x13, 0x62), speed=2)))
        set_effect = [r for _k, r in fake.log if r[2] == 0x0B and r[3] & 0xF0 == 0x30]
        self.assertEqual(len(set_effect), 1)
        data = set_effect[0][4:]
        self.assertEqual((data[0], data[1]), (0, 2))                # zone 0, the breathing effect is the 3rd
        self.assertEqual(data[2:5], bytes([0xFF, 0x13, 0x62]))
        self.assertEqual((data[5] << 8 | data[6], data[8]), (0x0A * 100, 0x64))
        software = [r for _k, r in fake.log if r[2] == 0x0B and r[3] & 0xF0 == 0x80]
        self.assertEqual(software[0][4:6], bytes([0, 0]))           # firmware effects, not host control

    def test_without_the_lighting_feature_there_is_no_device(self):
        self.plug(has_lighting=False)
        self.assertEqual(registry.devices(), [])

    def test_without_access_only_gaming_names_are_offered(self):
        self.plug()
        self.unreadable.add("hidraw3")
        self.assertEqual(len(registry.devices("mouse")), 1)
        for path in (self.root / "hidraw").iterdir():
            (path / "device").unlink()
            path.rmdir()
        self.root.joinpath("usb").rename(self.root / "usb_old")
        self.plug(name="Logitech M185")                             # an office mouse: not offered blindly
        self.unreadable.add("hidraw3")
        self.assertEqual(registry.devices("mouse"), [])


# ── Backends and controllers ──────────────────────────────────────────────────

class Backends(HidTree):
    def test_the_mouse_page_sees_the_mouse_and_writes_directly(self):
        self.m3()
        c = controller.RgbController(access=self.access, kind="mouse")
        self.assertEqual((c.backend.id, c.backend.display_name, c.backend.silent),
                         ("hid_mouse", "ASUS TUF Gaming M3 Gen II", True))
        self.assertEqual([e.id for e in c.backend.effects()], ["static", "breathe", "rainbow_cycle"])
        self.assertTrue(c.apply(base.RgbSetting("breathe", "#00ff00")))
        self.assertEqual(self.sent("hidraw2")[0][1][5:10], bytes([1, 100, 0, 255, 0]))
        self.assertEqual(self.helper.calls, [])

    def test_an_effect_the_mouse_lacks_becomes_its_plain_colour(self):
        self.m3()
        c = controller.RgbController(access=self.access, kind="mouse")
        c.apply(base.RgbSetting("pulse", "#ff1362"))
        self.assertEqual(self.sent("hidraw2")[0][1][5], 0)

    def test_a_channel_owned_by_root_goes_through_the_helper(self):
        dev = self.m3()
        os.chmod(dev, 0o444)
        if os.access(dev, os.W_OK):
            self.skipTest("rights that ignore file permissions (root)")
        c = controller.RgbController(access=self.access, kind="mouse")
        self.assertFalse(c.backend.silent)
        self.assertTrue(c.apply(base.RgbSetting("static", "#ff1362", intensity=50), save=True))
        self.assertEqual(self.helper.calls, [{"op": "hid_apply", "node": "hidraw2", "kind": "mouse",
                                              "effect": "static", "r": 128, "g": 10, "b": 49, "speed": 1,
                                              "save": True}])
        self.assertIsNone(controller.RgbController(access=self.access, kind="mouse", silent_only=True).backend)

    def test_unplugged_means_gone_after_refresh(self):
        self.m3()
        c = controller.RgbController(access=self.access, kind="mouse")
        for node in ("hidraw0", "hidraw1", "hidraw2"):
            (self.root / "hidraw" / node / "device").unlink()
            (self.root / "hidraw" / node).rmdir()
        c.refresh()
        self.assertIsNone(c.backend)

    def test_one_physical_device_is_one_device(self):
        self.m3()
        self.assertEqual(len(registry.devices()), 1)

    def test_the_rule_covers_every_table_model_and_plugged_lamp_arrays(self):
        ids = registry.usb_ids()
        self.assertIn((0x0B05, 0x1A9B), ids)
        self.assertNotIn((0x1209, 0x7A11), ids)
        self.lamp_mouse()
        self.assertIn((0x1209, 0x7A11), registry.usb_ids())


# ── The root helper ───────────────────────────────────────────────────────────

class RootHelper(HidTree):
    @classmethod
    def setUpClass(cls):
        loader = importlib.machinery.SourceFileLoader("helper_hid", str(ROOT / "pg-kbd-rgb-helper"))
        spec = importlib.util.spec_from_loader("helper_hid", loader)
        cls.hmod = importlib.util.module_from_spec(spec)
        loader.exec_module(cls.hmod)

    def setUp(self):
        super().setUp()
        old = self.hmod.MODULES_DIR
        self.hmod.MODULES_DIR = str(ROOT / "modules")    # the device code of these sources
        self.addCleanup(lambda: setattr(self.hmod, "MODULES_DIR", old))
        self.m3()
        self.ok = {"op": "hid_apply", "node": "hidraw2", "kind": "mouse", "effect": "static",
                   "r": 255, "g": 19, "b": 98, "speed": 1, "save": True}

    def test_the_helper_runs_the_same_protocol_code(self):
        self.assertEqual(self.hmod.handle_hid_apply(self.ok), {"ok": True})
        (_k, update), (_k2, save) = self.sent("hidraw2")
        self.assertEqual(update[:13].hex(" "), "00 51 28 00 00 00 64 ff 13 62 00 00 00")
        self.assertEqual(save[:3].hex(" "), "00 50 03")

    def test_the_helper_refuses_anything_but_a_known_device_its_kind_and_its_effects(self):
        for bad in ({"node": "hidraw0"},                 # the mouse's pointer interface
                    {"node": "../sda"}, {"node": "hidraw9"}, {"node": 2},
                    {"kind": "keyboard"}, {"kind": "printer"},
                    {"effect": "reactive"},              # refused by the real M3 Gen II
                    {"effect": "laser"}, {"effect": 3},
                    {"r": 256}, {"g": "1"}, {"speed": 3}, {"save": 1}, {"save": None}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.hmod.handle_hid_apply({**self.ok, **bad})
        self.assertEqual(self.sent("hidraw2"), [])
        self.assertEqual(self.hmod.handle_hid_apply(self.ok), {"ok": True})   # control: the good one passes

    def test_the_rule_has_one_line_per_vendor(self):
        lines = [line for line in self.hmod.rule_text().splitlines() if "hidraw" in line]
        asus = [line for line in lines if 'idVendor}=="0b05"' in line]
        self.assertEqual(len(asus), 1)
        self.assertIn("1a9b", asus[0])
        self.assertIn('GROUP="wheel", MODE="0660"', asus[0])
        self.assertEqual(len(lines), len({line.split('idVendor}=="')[1][:4] for line in lines}))


if __name__ == "__main__":
    unittest.main()
