"""Opens the panel with made-up data and clicks through it, with stand-ins for EDMC's own modules.

    python tests/test_panel.py [folder for screenshots]
"""
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import types
from pathlib import Path
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None

store = {}


class Config:
    shutting_down = False
    app_dir_path = Path(tempfile.mkdtemp())
    get_str = staticmethod(lambda key, default=None: store.get(key, default))
    get_int = staticmethod(lambda key, default=0: store.get(key, default))
    get_bool = staticmethod(lambda key, default=False: store.get(key, default))
    set = staticmethod(store.__setitem__)


def stand_in(name, **contents):
    module = types.ModuleType(name)
    vars(module).update(contents)
    sys.modules[name] = module


colours = types.SimpleNamespace(current={"foreground": "#ff8000", "highlight": "white"})
stand_in("config", config=Config, appname="EDMC")
stand_in("theme", theme=colours)
stand_in("myNotebook", Frame=ttk.Frame, Label=tk.Label, EntryMenu=ttk.Entry, Checkbutton=tk.Checkbutton)

import killspots_core as core  # noqa: E402
import killspots_hud as hud  # noqa: E402
import killspots_updater  # noqa: E402
import load  # noqa: E402

killspots_updater.check_for_update = lambda *args, **kwargs: None

listen = core.Live.start
core.Live.start = lambda self: None         # no network while clicking around
ask_steam = core.Engine._load_players
core.Engine._load_players = lambda self: None
ask_frontier = core.Engine._load_server
core.Engine._load_server = lambda self: None

startup, hud.BOOT = hud.BOOT, 0                # the startup screen has its own test further down
store["killspots_auto"] = False
root = tk.Tk()
root.geometry("+20+20")
root.configure(background="grey4")
load.plugin_start3("")
load.plugin_app(root).pack(padx=8, pady=8)
panel, engine = load.panel, load.engine
canvas = panel.canvas
panel.frame.configure(background="grey4")
canvas.configure(background="grey4")
print(sys.platform, "Python", sys.version.split()[0], "Tk", root.tk.call("info", "patchlevel"),
      "| font", panel.f_body.actual("family"), "| size unit", panel.u)


def settle(seconds=0.1):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def click(*action):
    """A real mouse move and click in the middle of a button, tab or row."""
    zone = next(z for z in panel.zones if z[4] == action)
    x, y = round((zone[0] + zone[2]) / 2), round((zone[1] + zone[3]) / 2)
    canvas.event_generate("<Motion>", x=x, y=y)
    canvas.event_generate("<Button-1>", x=x, y=y, rootx=canvas.winfo_rootx() + x, rooty=canvas.winfo_rooty() + y)
    settle()


def picture(name):
    if shots:
        from PIL import ImageGrab
        shots.mkdir(parents=True, exist_ok=True)
        settle(0.3)
        ImageGrab.grab().crop((0, 0, 520, 520)).save(shots / f"{name}.png")


def words():
    return [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]


def names():
    return [spot.system for spot in panel.shown]


# --- everything has to fit, whatever fonts this computer has
settle(0.5)
tabs = [z for z in panel.zones if z[4][0] == "tab"]
assert len(tabs) == 5 and tabs[-1][2] <= panel.width, ("tabs cut off", tabs[-1], panel.width)
assert panel.f_button.measure("REFRESH") < panel.u * 4.6, "REFRESH does not fit its button"

# --- before a scan
settle(0.5)
assert panel.tab == "all" and any("Press SCAN" in w for w in words())
scans = []
engine.scan = scans.append
click("press")
assert len(scans) == 1 and scans[0].radius == 0

# --- player count: hidden until known
assert "on Steam Launcher" not in words()
engine.players = 3082
engine.version += 1
settle(1.2)
assert "on Steam Launcher" in words() and "3,082" in words()

# --- made-up results
now = time.time()
alpha = core.Station(1, "Alpha Port", "Alpha", (1, 0, 0), 300)
beta = core.Station(2, "Beta Hub", "Beta", (9, 0, 0), 2400)
route = core.Route(alpha, beta, (20000, "gold"), (9000, "silver"), 8, 1e5)
engine.traffic = {
    "Shinrarta Dezhra": {"traffic": 105, "traders": 12, "ships": {"Mandalay": 19, "Caspian Explorer": 17}, "security": "High", "deaths": 2},
    "Sol": {"traffic": 27, "traders": 4, "ships": {"Mandalay": 9}, "security": "High", "deaths": 1},
    "Beta": {"traffic": 5, "traders": 3, "ships": {"Type-9 Heavy": 2, "Panther Clipper Mk II": 1}, "security": "Low"},
    "Alpha": {"traffic": 4, "traders": 1, "ships": {}},
}
sections = core.build_sections([route], {"Beta": (2, True)}, engine.traffic, {}, (0, 0, 0), 100)
sections["trade"] = core.distinct(sections["trade"], 20)
engine.sections, engine.centre, engine.scanned_at, engine.scanned_range, engine.status = sections, (0, 0, 0), now, 0, ""
live = engine.live
live.connected, live.started = True, now - 400
live.events.extend([(now - 300, "Sol", "a", False), (now - 90, "Sol", "b", False), (now - 60, "Sol", "b", True),
                    (now - 5, "Beta", "c", False)])
live.pos.update({"Sol": (0, 0, 0), "Beta": (9, 0, 0)})
load.journal_entry("x", False, "Sol", None, {"event": "Location", "timestamp": "t", "StarPos": [0, 0, 0]}, {})
settle(1.2)

assert live.summary() == {"Sol": (2, True), "Beta": (1, False)}, "a docking is not another arrival"

# --- every tab, opening and closing the first row
expected = {"popular": "Beta", "all": "Shinrarta Dezhra", "trade": "Beta", "engineers": "Shinrarta Dezhra", "live": "Sol"}
for tab, first in expected.items():
    click("tab", tab)
    assert names()[0] == first, (tab, names())
    assert ("SEEN" if tab == "live" else "1 HOUR") in words(), f"no room for the middle column on {tab}"
    click("row", first)
    assert panel.status() == f"Copied {first}" and root.clipboard_get() == first
    settle(0.2)
    assert canvas.winfo_height() == int(canvas["height"]), "the panel did not grow to fit the details"
    picture(tab)
    click("row", first)
    assert panel.selected == ""
print("tabs, rows and clipboard ok")

# --- range menu. On Linux this uses the real mouse, as closing menus is where desktops differ.
menus = []
make_menu = panel.range_menu
panel.range_menu = lambda: menus.append(make_menu()) or menus[-1]
real = sys.platform.startswith("linux")
if not real:
    tk.Menu.tk_popup = lambda self, *place: None        # would stop the script on Windows


def mouse(x, y):
    subprocess.run(["xdotool", "mousemove", str(round(x)), str(round(y)), "click", "1"], check=True)
    settle(0.5)


def open_menu():
    if not real:
        click("range")
        return
    zone = next(z for z in panel.zones if z[4] == ("range",))
    mouse(canvas.winfo_rootx() + (zone[0] + zone[2]) / 2, canvas.winfo_rooty() + (zone[1] + zone[3]) / 2)
    assert menus[-1].winfo_viewable(), "the menu did not open"


def choose(entry):
    menu = menus[-1]
    if real:
        mouse(menu.winfo_rootx() + 30, menu.winfo_rooty() + menu.yposition(entry) + 8)
        assert not menu.winfo_viewable() and root.grab_current() is None, "the menu is still holding the mouse"
    else:
        menu.invoke(entry)


open_menu()
assert menus[-1].index("end") == 5
picture("range_menu")
choose(2)
assert store["killspots_area"] == 100 and panel.range_name() == "100 ly around you" and names() == ["Sol", "Beta"]
if real:
    open_menu()
    mouse(900, 700)         # click somewhere else to close it
    assert not menus[-1].winfo_viewable() and root.grab_current() is None, "clicking away did not close the menu"
    assert store["killspots_area"] == 100
click("tab", "all")
assert panel.tab == "all"
open_menu()
choose(0)
assert store["killspots_area"] == 0 and len(scans) == 2
print("range menu ok", "with the real mouse" if real else "")
# --- settings page, scanning look, odd colours
load.plugin_prefs(root, "x", False)
load.prefs["area"].set("150")
load.prefs_changed("x", False)
assert load.load_settings().radius == 150
engine.busy, engine.progress = True, 0.42
panel.draw()
settle(0.5)
assert "42%" in words()
picture("scanning")
engine.busy = False
for current in ({}, {"foreground": "nonsense"}, {"foreground": "black"}):
    colours.current = current
    panel.draw()
print("settings, scan animation and colours ok")

# --- pilots heard: a whole minute first, and the 3 minute ID change must not inflate it
ears = core.Live()
assert ears.pilots(6000) is None
ears.connected, ears.heard_from = True, 6000
for minute, ids in enumerate(("abc", "abcxyz", "xyz", "q")):       # everyone gets a new ID in the second minute
    for i in ids:
        ears.hear(b'{"header": {"uploaderID": "%s"}}' % i.encode(), 6000 + minute * 60 + 5)
assert [ears.pilots(t) for t in (6050, 6070, 6130, 6190)] == [None, 3, 3, 3]
assert ears.pilots(6600) == 0, "a silent feed means nobody is heard"
ears.connected, ears.lost_at = False, 6190
assert ears.pilots(6195) == 3 and ears.pilots(6230) is None
live.pilots = lambda: 104
settle(1.2)
assert "104" in words() and "pilots heard live" in words(), "no room for the pilot count"
click("tab", "all")
picture("counts")

# --- server status: shown only while something is wrong
def frontier(answer):
    reply = types.SimpleNamespace(raise_for_status=lambda: None, json=lambda: answer)
    real_get, core.requests.get = core.requests.get, lambda *a, **k: reply
    engine.server_due = 0
    ask_frontier(engine)
    core.requests.get = real_get
    settle(1.2)


kept, live.events = live.events, type(live.events)()
click("tab", "live")
frontier({"status": "Maintenance", "message": "", "code": 0})
assert "SERVERS DOWN" in words() and any(w.startswith("Maintenance") for w in words())
assert "Replacing hamster..." in words() and canvas.find_withtag("hamster"), "no hamster, or no room for the text"
assert any("servers are down" in w for w in words())
picture("maintenance")
for answer in ({"status": "Good", "message": "", "code": 1}, {"odd": 1}, None):
    engine.server = "Maintenance"
    frontier(answer)
    assert engine.server == "" and "SERVERS DOWN" not in words(), answer
live.events = kept

# --- after an outage: recovering until the pilots are back, whatever the status page says
good, bad, heard = {"status": "Good", "code": 1}, {"status": "Maintenance", "code": 0}, live.pilots
engine.server_down, engine.back_at, engine.heard_before = False, 0.0, type(engine.heard_before)()
engine.version += 1
frontier(good)
assert not engine.back_at and "SERVERS RECOVERING" not in words(), "there was no outage"
start = time.time()
for ago, pilots in ((4000, 900), (1500, 100), (600, 104), (60, 30)):       # the drop comes before the page says so
    live.pilots = lambda now=None, n=pilots: n
    engine._watch_recovery(start - ago)
assert engine.usual_pilots() == 104, "only the last half hour counts"
frontier(bad)
engine._watch_recovery()
assert engine.usual_pilots() == 104 and "SERVERS DOWN" in words() and "SERVERS RECOVERING" not in words()
frontier(None)
assert not engine.back_at, "the page not answering does not mean the servers are back"
live.pilots = lambda now=None: 28
frontier(good)
engine._watch_recovery()
settle(1.2)
assert "SERVERS RECOVERING" in words() and "Logins may fail. 28 of about 104 pilots back." in words(), words()
assert ("Game servers", "recovering", False) in panel.checks()
picture("recovering")
frontier(bad)
assert not engine.back_at and "SERVERS DOWN" in words(), "down again"
frontier(good)
live.pilots = lambda now=None: 70
engine._watch_recovery()
settle(1.2)
assert not engine.back_at and "SERVERS RECOVERING" not in words(), "enough pilots are back"
for usual, pilots, wait in ((104, 5, core.RECOVER_MOST), (104, None, core.RECOVER_BLIND), (3, 5, core.RECOVER_BLIND)):
    engine.heard_before = type(engine.heard_before)([(start, usual)])
    live.pilots = lambda now=None, n=pilots: n
    engine.back_at = start
    engine._watch_recovery(start + wait - 5)
    assert engine.back_at, "too early"
    if usual == 3 or pilots is None:
        settle(1.2)
        panel.draw()
        assert "Logins may still fail for a while." in words()
    engine._watch_recovery(start + wait + 5)
    assert not engine.back_at, "it must not wait forever"
live.pilots = heard
print("recovery ok")
engine.server_due = 0
ask_frontier(engine)
print("game servers:", engine.server or "nothing wrong reported")

# --- a failed Steam lookup keeps a recent answer, drops an old one and never raises
get, core.requests.get = core.requests.get, lambda *a, **k: (_ for _ in ()).throw(core.requests.ConnectionError())
for age, left in ((60, 3082), (7200, None)):
    engine.players, engine.players_at, engine.players_due = 3082, time.time() - age, 0
    ask_steam(engine)
    assert engine.players == left, (age, engine.players)
core.requests.get = get
engine.players_due = 0
ask_steam(engine)
print("steam:", f"{engine.players:,} playing" if engine.players else "not reachable from here")

# --- startup screen, then one scan by itself
def fresh_panel(auto=True):
    store["killspots_auto"] = auto
    new = hud.Panel(root, engine, load.load_settings)
    new.frame.configure(background="grey4")
    new.canvas.configure(background="grey4")
    new.frame.pack(padx=8, pady=8)
    return new


def text_on(new):
    return [new.canvas.itemcget(i, "text") for i in new.canvas.find_all() if new.canvas.type(i) == "text"]


panel.frame.pack_forget()
kept, store["killspots_area"], hud.BOOT = (engine.sections, engine.scanned_at), 0, startup
engine.sections, engine.scanned_at, engine.server_known = {}, 0.0, True
scans.clear()
store["killspots_tab"] = "all"
new = fresh_panel()
settle(startup - 0.6)
assert "Live feed" in text_on(new) and "NONE SAVED" in text_on(new) and any("INITIALIZING" in w for w in text_on(new))
for i in new.canvas.find_all():
    x0, _, x1, _ = new.canvas.bbox(i)
    assert x0 >= -3 and x1 <= new.width + 3, ("startup screen too wide", new.canvas.type(i), x0, x1)
panel, whole = new, panel
picture("startup")
settle(2)
assert len(scans) == 1 and scans[0].radius == 0, "it should scan once by itself"
engine.busy, engine.progress = True, 0.55
new.draw()
assert "25%" in text_on(new) and "READY" in text_on(new) and any("ACQUIRING" in w for w in text_on(new))
picture("acquiring")
engine.busy, (engine.sections, engine.scanned_at) = False, kept
new.draw()
assert names(), "the results should replace the startup screen"
new.frame.destroy()
hud.BOOT = 30
panel = fresh_panel(auto=False)
canvas_before, canvas = canvas, panel.canvas
settle(0.3)
assert not names()
click("tab", "popular")
assert names(), "a click should skip the startup screen"
panel.frame.destroy()
canvas, hud.BOOT = canvas_before, 0
for auto, scanned, expect in ((True, time.time(), 1), (False, 0.0, 1), (True, time.time() - 7200, 2)):
    engine.scanned_at, engine.scanned_range = scanned, 0
    other = fresh_panel(auto)
    settle(1.3)
    assert len(scans) == expect, (auto, scanned, len(scans))
    other.frame.destroy()
store["killspots_area"], hud.Where.system = 100, ""
other = fresh_panel()
settle(1.3)
assert len(scans) == 2, "it must wait until it knows where you are"
hud.Where.system = "Sol"
settle(1.3)
assert len(scans) == 3 and scans[-1].centre == "Sol"
other.frame.destroy()
engine.scanned_at, panel = kept[1], whole
panel.frame.pack(padx=8, pady=8)
print("startup screen and first scan ok")

# --- results come back after a crash, and a damaged file is ignored
engine.routes, engine.traffic_due = [route], dict.fromkeys(engine.traffic, now + 60)
engine._keep_scan()
again = core.Engine(store=engine.store)
again._restore()
assert again.sections == engine._shown() and again.sections["trade"], "the saved scan came back different"
assert again.live.summary() == live.summary() and (again.scanned_at, again.scanned_range) == (now, 0)
saved = engine.store.read_text(encoding="utf-8")
for text in ("", saved[:len(saved) // 2], "[]", saved.replace('"routes": [[', '"routes": [["x", ')):
    engine.store.write_text(text, encoding="utf-8")
    broken = core.Engine(store=engine.store)
    broken._restore()
    assert not broken.sections and not broken.traffic and broken.centre is None and not broken.live.events
print("saving ok")

# --- the live feed is somebody else's server, so only report on it
feed = core.Live()
listen(feed)
settle(12)
print("live feed:", f"connected, {len(feed.events)} arrivals heard" if feed.connected else "not reachable from here")
feed.stop()

load.plugin_stop()
assert not engine.thread.is_alive()
Config.shutting_down = True
root.destroy()
print("ALL OK")
