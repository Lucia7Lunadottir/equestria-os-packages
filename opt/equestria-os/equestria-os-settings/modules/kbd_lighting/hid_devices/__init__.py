"""USB/Bluetooth lighting devices driven over HID (mice; keyboards that are not part of the laptop).

One file per protocol family; each defines LightingDevice subclasses (see base.py). Nothing outside this package
knows about a brand: the backends in ../hid_lighting.py and the root helper only use `registry`.
"""
