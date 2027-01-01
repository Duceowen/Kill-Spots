"""Kill Spots: where other players are likely to be right now. EDMC plugin."""
from __future__ import annotations

import logging
import os
import tkinter as tk
from tkinter import ttk

import myNotebook as nb
from config import appname, config

from killspots_core import Engine, Settings
from killspots_hud import RANGES, WHOLE, Panel, Where
from killspots_windows import keep_combobox_in_front, keep_menu_in_front

__version__ = "1.5.0"
VERSION = __version__

plugin_name = os.path.basename(os.path.dirname(__file__))
PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
logger = logging.getLogger(f"{appname}.{plugin_name}")

AREAS = (WHOLE, *RANGES)
FIELDS = (      # setting, label, choices
    ("route_ly", "Max. route distance (ly)", (10, 20, 30, 40, 60)),
    ("price_hours", "Max. price age (hours)", (8, 16, 24, 48)),
    ("supply", "Min. supply", (500, 1000, 2500, 5000, 10000)),
    ("demand", "Min. demand", (500, 1000, 2500, 5000, 10000)),
)

engine: Engine | None = None
panel: Panel | None = None
prefs: dict[str, tk.Variable] = {}


def load_settings() -> Settings:
    cfg = Settings()
    cfg.centre = (config.get_str("killspots_centre") or "").strip()
    cfg.radius = config.get_int("killspots_area", default=0)       # 0 = whole bubble
    for key, _, _ in FIELDS:
        setattr(cfg, key, config.get_int(f"killspots_{key}", default=getattr(cfg, key)))
    cfg.surface = config.get_bool("killspots_surface", default=False)
    return cfg


def plugin_start3(plugin_dir: str) -> str:
    global engine
    engine = Engine(logger, config.app_dir_path / "killspots-saved.json")
    engine.start()
    return "Kill Spots"


def plugin_stop() -> None:
    if engine:
        engine.stop()


def plugin_app(parent: tk.Misc) -> tk.Frame:
    global panel
    panel = Panel(parent, engine, load_settings)
    try:
        import killspots_updater
        killspots_updater.check_for_update(panel.frame, __version__, PLUGIN_DIR)
    except Exception:
        logger.debug("Kill Spots update check skipped", exc_info=True)
    return panel.frame


def journal_entry(cmdr, is_beta, system, station, entry, state) -> None:
    if system:
        Where.system = system
    if entry.get("StarPos"):
        Where.pos = tuple(entry["StarPos"])
    if engine and entry.get("event") in ("FSDJump", "Docked"):
        engine.live.note_own(entry["timestamp"], entry["event"])


def plugin_prefs(parent, cmdr, is_beta):
    cfg = load_settings()
    frame = nb.Frame(parent)
    frame.columnconfigure(1, weight=1)
    prefs["centre"] = tk.StringVar(value=cfg.centre)
    prefs["area"] = tk.StringVar(value=str(cfg.radius or WHOLE))
    nb.Label(frame, text="Look within (ly)").grid(row=0, column=0, padx=10, pady=3, sticky=tk.W)
    area = ttk.Combobox(frame, textvariable=prefs["area"], values=AREAS, state="readonly", width=14)
    area.grid(row=0, column=1, padx=10, pady=3, sticky=tk.W)
    keep_combobox_in_front(area)
    nb.Label(frame, text="Near system (blank = where I am, not used for the whole bubble)").grid(row=1, column=0, padx=10, pady=3, sticky=tk.W)
    centre = nb.EntryMenu(frame, textvariable=prefs["centre"])
    centre.grid(row=1, column=1, padx=10, pady=3, sticky=tk.W)
    if getattr(centre, "menu", None) is not None:
        keep_menu_in_front(centre, centre.menu)
    for i, (key, label, choices) in enumerate(FIELDS, 2):
        prefs[key] = tk.StringVar(value=str(getattr(cfg, key)))
        nb.Label(frame, text=label).grid(row=i, column=0, padx=10, pady=3, sticky=tk.W)
        combo = ttk.Combobox(frame, textvariable=prefs[key], values=choices, state="readonly", width=10)
        combo.grid(row=i, column=1, padx=10, pady=3, sticky=tk.W)
        keep_combobox_in_front(combo)
    prefs["surface"] = tk.BooleanVar(value=cfg.surface)
    nb.Checkbutton(frame, text="Use surface stations", variable=prefs["surface"]).grid(
        row=len(FIELDS) + 2, column=0, columnspan=2, padx=10, pady=3, sticky=tk.W)
    prefs["auto"] = tk.BooleanVar(value=config.get_bool("killspots_auto", default=True))
    nb.Checkbutton(frame, text="Scan when EDMC starts", variable=prefs["auto"]).grid(
        row=len(FIELDS) + 3, column=0, columnspan=2, padx=10, pady=3, sticky=tk.W)
    return frame


def prefs_changed(cmdr, is_beta) -> None:
    if not prefs:
        return
    area = prefs["area"].get()
    config.set("killspots_area", int(area) if area.isdigit() else 0)
    config.set("killspots_centre", prefs["centre"].get().strip())
    for key, _, _ in FIELDS:
        config.set(f"killspots_{key}", int(prefs[key].get()))
    config.set("killspots_surface", bool(prefs["surface"].get()))
    config.set("killspots_auto", bool(prefs["auto"].get()))
