"""Catalog: available languages come from locales/<код>.json."""
from pathlib import Path

from equestria_kit import live_i18n

catalog = live_i18n.Catalog("equestria-pip", Path(__file__).resolve().parents[1] / "equestria_pip.py")
tr = catalog.tr
