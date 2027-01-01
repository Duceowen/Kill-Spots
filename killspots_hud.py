"""The Kill Spots panel: one canvas, drawn to match whatever EDMC theme is in use."""
from __future__ import annotations

import math
import time
import tkinter as tk
from tkinter import font as tkfont
from typing import Callable

from config import config
from theme import theme

from killspots_core import BUBBLE, LIVE_NOW, PRICES_TTL, Engine, Settings, Spot
from killspots_places import ENGINEERS
from killspots_windows import popup_menu

ROWS = 5
BOOT = 3.5                  # seconds the startup screen stays up
WHOLE = "Whole bubble"
RANGES = (50, 100, 150, 200, 300)       # ly, offered besides the whole bubble
TABS = (("all", "All"), ("popular", "Popular"), ("trade", "Trade"), ("engineers", "Engineers"), ("live", "Live"))
COLUMNS = {     # headings for the three number columns
    "trade": ("TRADERS", "1 HOUR", "LY"),
    "live": ("SHIPS", "SEEN", "LY"),
}
DEFAULT_COLUMNS = ("SHIPS TODAY", "1 HOUR", "LY")


class Where:
    """Where the player is, filled in from the journal."""
    system = ""
    pos: tuple | None = None


def facts(spot: Spot, tab: str) -> list[tuple[str, str]]:
    """Label and value pairs for the opened row."""
    out = []
    if spot.security:
        out.append(("Security", spot.security))
    if spot.system in ENGINEERS:
        out.append(("Engineer", ENGINEERS[spot.system][0]))
    r = spot.route
    if r and tab == "trade":
        mine, other = (r.a, r.b) if r.a.system == spot.system else (r.b, r.a)
        brought, taken = (r.back, r.out) if mine is r.a else (r.out, r.back)
        out.append(("Station", f"{mine.name}, {mine.ls:,.0f} ls out"))
        out.append(("Other end", f"{other.system}, {r.ly:.0f} ly"))
        out.append(("Arrive with", (brought[1] or "empty hold").capitalize()))
        out.append(("Leave with", (taken[1] or "empty hold").capitalize()))
        out.append(("Loop pays", f"{r.profit:,} cr per tonne"))
    if spot.traffic is not None and tab in ("trade", "live"):
        out.append(("Ships today", str(spot.traffic)))
    if spot.traders and tab != "trade":
        out.append(("Traders today", str(spot.traders)))
    if spot.ships:
        top = sorted(spot.ships.items(), key=lambda x: -x[1])[:4]
        out.append(("Flying", ", ".join(f"{n} {ship}" for ship, n in top)))
    if spot.deaths:
        out.append(("Ships lost", f"{spot.deaths} today"))
    return out or [("Details", "Nothing more known yet")]


def numbers(spot: Spot, tab: str) -> tuple[int | None, str, str]:
    """Main count, second column and distance."""
    far = math.dist(spot.pos, Where.pos) if Where.pos else None
    ly = "-" if far is None else "here" if far < 0.5 else f"{far:,.0f}"
    if tab == "live":
        ago = int((time.time() - spot.seen) / 60)
        return spot.live, f"{ago} min ago" if ago else "just now", ly
    return (spot.traders if tab == "trade" else spot.traffic), str(spot.live), ly


class Panel:
    def __init__(self, parent: tk.Misc, engine: Engine, settings: Callable[[], Settings]):
        self.engine, self.settings = engine, settings
        self.frame = tk.Frame(parent)
        self.frame.columnconfigure(0, weight=1)
        self.canvas = c = tk.Canvas(self.frame, highlightthickness=0, borderwidth=0)
        c.grid(row=0, column=0, sticky=tk.EW)
        c.bind("<Configure>", self.resized)
        c.bind("<Motion>", self.moved)
        c.bind("<Leave>", self.left)
        c.bind("<Button-1>", self.clicked)

        self.make_fonts()
        c.configure(width=self.width, height=self.u * 5)

        saved = config.get_str("killspots_tab")
        self.tab = saved if saved in dict(TABS) else "all"
        self.selected = ""
        self.shown: list[Spot] = []
        self.live_list: list[Spot] = []
        self.live_at = 0.0
        self.message, self.message_until = "", 0.0
        self.zones: list[tuple] = []        # (x0, y0, x1, y1, action)
        self.hot: tuple | None = None
        self.angle = 90.0
        self.last_look: tuple = ()
        self.wheel: tuple | None = None     # middle of the hamster wheel while it is on show
        self.born, self.boot_drawn = time.time(), False
        self.auto_scan = config.get_bool("killspots_auto", default=True)
        self.tick()
        self.spin()

    # ------------------------------------------------------------ look

    def make_fonts(self) -> None:
        base = tkfont.nametofont("TkDefaultFont")
        self.u = u = base.metrics("linespace")      # everything scales with this
        families = set(tkfont.families())
        self.elite = "Euro Caps" in families        # EDMC loads the game's font itself
        display = "Euro Caps" if self.elite else "Bahnschrift" if "Bahnschrift" in families else base.actual("family")
        body = "Segoe UI" if "Segoe UI" in families else base.actual("family")
        weight = "normal" if self.elite else "bold"

        def font(family: str, size: float, w: str = "normal") -> tkfont.Font:
            return tkfont.Font(family=family, size=-max(9, round(u * size)), weight=w)

        self.f_title = font(display, 1.55, weight)
        self.f_body = font(body, 0.84)
        self.f_bold = font(body, 0.9, "bold")
        self.f_long = font(body, 0.74, "bold")      # for names too long for f_bold
        self.f_small = font(body, 0.72)
        self.f_head = font(body, 0.62, "bold")

        # Some systems, Linux above all, only have wider letters than this was drawn for.
        # Make room for an ordinary name beside all three columns; EDMC stretches the rest.
        needed = (self.f_bold.measure("Shinrarta Dezhra" + "here") + sum(map(self.f_head.measure, DEFAULT_COLUMNS[:2]))
                  + u * 3.6)
        self.width = max(u * 20, math.ceil(needed))

        def shrink(size: float, words: list[str], room: float) -> tkfont.Font:
            while size > 0.6 and sum(font(display, size, weight).measure(w) for w in words) > room:
                size -= 0.05
            return font(display, size, weight)

        self.f_tab = shrink(0.95, [title.upper() for _, title in TABS], self.width - u * 3.0)
        self.f_button = shrink(1.0, ["REFRESH"], u * 4.4)
        self.f_banner = shrink(1.5, ["SERVER TROUBLE"], self.width - u * 6)
        self.f_boot = shrink(1.35, ["ACQUIRING TARGETS_"], self.width - u * 1.5)

    def palette(self) -> None:
        def rgb(name: str) -> tuple:
            return tuple(v // 257 for v in self.canvas.winfo_rgb(name))

        def mix(a: tuple, b: tuple, share: float) -> str:
            return "#%02x%02x%02x" % tuple(round(x * share + y * (1 - share)) for x, y in zip(a, b))

        back = rgb(self.canvas["background"])
        try:
            fore = rgb((getattr(theme, "current", None) or {}).get("foreground") or "SystemButtonText")
        except tk.TclError:
            fore = (0, 0, 0)
        dark = sum(back) < 384
        hot = (255, 74, 28) if dark else (200, 52, 10)
        if self.engine.server:              # gloomy colours while there is nobody to hunt
            hot = (104, 146, 214) if dark else (52, 88, 150)
            fore = tuple(round(f * 0.35 + g * 0.65) for f, g in zip(fore, (150, 166, 190) if dark else (70, 80, 100)))
        self.bg, self.fg, self.accent = mix(back, back, 1), mix(fore, fore, 1), mix(hot, hot, 1)
        self.dim = mix(fore, back, 0.74 if dark else 0.72)
        self.faint = mix(fore, back, 0.22)
        self.bar = mix(hot, back, 0.24 if dark else 0.18)
        self.bar_hot = mix(hot, back, 0.40 if dark else 0.30)
        self.panel = mix(fore, back, 0.07)

    @staticmethod
    def fit(text: str, font: tkfont.Font, room: float) -> str:
        if font.measure(text) <= room:
            return text
        while text and font.measure(text + "\u2026") > room:
            text = text[:-1]
        return text.rstrip() + "\u2026"

    def wrap(self, text: str, font: tkfont.Font, room: float) -> list[str]:
        """Break at commas so lists are never cut short."""
        lines = [""]
        for part in text.split(", "):
            longer = f"{lines[-1]}, {part}" if lines[-1] else part
            if lines[-1] and font.measure(longer) > room:
                lines.append(part)
            else:
                lines[-1] = longer
        return [self.fit(line, font, room) for line in lines]

    # ---------------------------------------------------------- drawing

    def draw(self) -> None:
        self.palette()
        self.canvas.delete("all")
        self.zones = []
        y = self.draw_header()
        y = self.draw_server(y)
        y = self.draw_tabs(y)
        y = self.draw_rows(y)
        y = self.draw_players(y)
        if int(float(self.canvas["height"])) != round(y):
            self.canvas.configure(height=round(y))

    def is_hot(self, action: tuple) -> bool:
        return self.hot == action

    def draw_header(self) -> float:
        c, u, w = self.canvas, self.u, self.width
        self.draw_reticle()
        x = u * 2.75
        kill, spots = "KILL", "SPOTS"
        title_y = u * 0.92
        c.create_text(x, title_y, text=kill, font=self.f_title, fill=self.accent, anchor=tk.W)
        c.create_text(x + self.f_title.measure(kill + " "), title_y, text=spots, font=self.f_title,
                      fill=self.fg, anchor=tk.W)

        # Button with cut corners, filled while the mouse is over it.
        label, action = self.button_state()
        bw, bh, cut = u * 5.0, u * 1.45, u * 0.4
        x1, y0 = w - 2, u * 0.15
        x0, y1 = x1 - bw, y0 + bh
        hot = action and self.is_hot(action)
        shape = (x0 + cut, y0, x1, y0, x1, y1 - cut, x1 - cut, y1, x0, y1, x0, y0 + cut)
        c.create_polygon(shape, fill=self.accent if hot else self.bg, outline=self.accent, width=max(1, u // 12))
        c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=label, font=self.f_button,
                      fill=self.bg if hot else self.accent)
        if action:
            self.zones.append((x0, y0, x1, y1, action))

        # The range is a button too: click it to pick another.
        line_y, room = u * 2.08, w - x - u * 0.2
        name, free = self.range_name(), not self.engine.busy or self.tab == "live"
        size = self.f_small.measure(name)
        lit_up = self.is_hot(("range",))
        c.create_text(x, line_y, text=name, font=self.f_small, fill=self.accent if lit_up else self.fg, anchor=tk.W)
        x += size + u * 0.25
        if free:
            a = u * 0.17
            c.create_polygon(x, line_y - a * 0.6, x + a * 2, line_y - a * 0.6, x + a, line_y + a * 0.8,
                             fill=self.accent, outline="")
            self.zones.append((x - size - u * 0.4, u * 1.55, x + a * 2 + u * 0.3, u * 2.55, ("range",)))
        x += u * 0.75
        c.create_text(x, line_y, text=self.fit(self.status(), self.f_small, room - (x - u * 2.75)),
                      font=self.f_small, fill=self.dim, anchor=tk.W)

        # Rule with a step in it; doubles as the scan progress bar.
        ry, step, mid = u * 2.95, u * 0.3, w * 0.42
        points = [(0, ry), (mid, ry), (mid + step, ry - step), (w, ry - step)]
        c.create_line(*[v for p in points for v in p], fill=self.faint, width=max(1, u // 14))
        share = self.engine.progress if self.engine.busy else 0.16
        end = w * share
        lit = [p for p in points if p[0] < end]
        if mid < end < mid + step:
            lit.append((end, ry - (end - mid)))
        else:
            lit.append((end, ry if end <= mid else ry - step))
        if end > 2:
            c.create_line(*[v for p in lit for v in p], fill=self.accent, width=max(2, u // 6))
        return u * 3.2

    def draw_reticle(self) -> None:
        c, u = self.canvas, self.u
        c.delete("reticle")
        if self.engine.server:
            self.draw_sad_face()
            return
        cx, cy, r = u * 1.3, u * 1.35, u * 1.0
        line = max(2, u // 7)
        busy = self.engine.busy
        tag = {"tags": "reticle"}
        for i in range(4):
            start = (self.angle if busy or self.booting() else 0) + i * 90 + 18
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=start, extent=54, style=tk.ARC,
                         outline=self.accent, width=line, **tag)
        inner = r * 0.52
        c.create_oval(cx - inner, cy - inner, cx + inner, cy + inner, outline=self.dim, width=1, **tag)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            c.create_line(cx + dx * r * 0.36, cy + dy * r * 0.36, cx + dx * r * 1.22, cy + dy * r * 1.22,
                          fill=self.fg, width=1, **tag)
        dot = max(1.5, u * 0.11)
        c.create_oval(cx - dot, cy - dot, cx + dot, cy + dot, fill=self.accent, outline="", **tag)

    def draw_tabs(self, y: float) -> float:
        c, u, w = self.canvas, self.u, self.width
        h = u * 1.7
        names = [title.upper() for _, title in TABS]
        sizes = [self.f_tab.measure(n) for n in names]
        gap = min(u * 2.0, max(u * 0.4, (w - sum(sizes) - u * 0.6) / len(TABS)))
        x = u * 0.3
        for (key, _), name, size in zip(TABS, names, sizes):
            action, active = ("tab", key), key == self.tab
            colour = self.fg if active or self.is_hot(action) else self.dim
            c.create_text(x, y + h * 0.48, text=name, font=self.f_tab, fill=colour, anchor=tk.W)
            if active:
                c.create_rectangle(x, y + h - u * 0.24, x + size, y + h - u * 0.1, fill=self.accent, outline="")
            self.zones.append((x - gap / 2, y, x + size + gap / 2, y + h, action))
            x += size + gap
        return y + h

    def draw_rows(self, y: float) -> float:
        c, u, w = self.canvas, self.u, self.width
        spots = self.live_list if self.tab == "live" else self.engine.sections.get(self.tab, [])
        self.shown = [] if self.booting() else spots[:ROWS]
        if self.booting() or (self.engine.busy and not self.shown and self.tab != "live"):
            return self.draw_startup(y)
        if not self.shown:
            c.create_text(u * 0.3, y + u * 1.0, text=self.fit(self.empty_text(), self.f_body, w - u * 0.6),
                          font=self.f_body, fill=self.dim, anchor=tk.W)
            return y + u * 1.9

        heads = COLUMNS.get(self.tab, DEFAULT_COLUMNS)
        pad = u * 0.35
        values = [numbers(s, self.tab) for s in self.shown]
        # Each column is as wide as its heading or its longest value.
        wide = [max([self.f_head.measure(h)] + [self.f_bold.measure(str(v[i])) for v in values])
                for i, h in enumerate(heads)]
        right3 = w - pad
        right2 = right3 - wide[2] - u * 0.9
        right1 = right2 - wide[1] - u * 0.9
        longest = max(self.f_bold.measure(s.system) for s in self.shown)
        middle = right1 - wide[0] - u * 0.9 - pad >= min(longest, u * 11)
        if not middle:                      # narrow window: the name matters more than column two
            right1 = right2
        name_room = right1 - wide[0] - u * 0.9 - pad

        c.create_text(pad, y + u * 0.6, text="SYSTEM", font=self.f_head, fill=self.dim, anchor=tk.W)
        for right, head, show in zip((right1, right2, right3), heads, (True, middle, True)):
            if not show:
                continue
            c.create_text(right, y + u * 0.6, text=head, font=self.f_head, fill=self.dim, anchor=tk.E)
        y += u * 1.1

        most = max((v[0] or 0 for v in values), default=0) or 1
        h = u * 1.5
        for spot, (count, second, ly) in zip(self.shown, values):
            action, opened = ("row", spot.system), spot.system == self.selected
            hot = self.is_hot(action)
            mid = y + h / 2
            c.create_rectangle(0, y + 1, w, y + h - 1, fill=self.panel, outline="")
            length = w * (count or 0) / most
            if length > 1:
                c.create_rectangle(0, y + 1, length, y + h - 1, fill=self.bar_hot if hot or opened else self.bar,
                                   outline="")
            if hot or opened:
                c.create_rectangle(0, y + 1, max(2, u * 0.16), y + h - 1, fill=self.accent, outline="")
            face = self.f_bold if self.f_bold.measure(spot.system) <= name_room else self.f_long
            name = self.fit(spot.system, face, name_room)
            c.create_text(pad, mid, text=name, font=face, fill=self.fg, anchor=tk.W)
            if self.tab == "engineers":
                used = face.measure(name) + u * 0.5
                who = ENGINEERS[spot.system][0].split()[-1]
                if self.f_small.measure(who) <= name_room - used:
                    c.create_text(pad + used, mid, text=who, font=self.f_small, fill=self.dim, anchor=tk.W)
            c.create_text(right1, mid, text="-" if count is None else f"{count:,}", font=self.f_bold,
                          fill=self.fg, anchor=tk.E)
            lively = second not in ("0", "-")
            if middle:
                c.create_text(right2, mid, text=second, font=self.f_body, fill=self.fg if lively else self.dim,
                              anchor=tk.E)
            c.create_text(right3, mid, text=ly, font=self.f_body, fill=self.dim, anchor=tk.E)
            self.zones.append((0, y, w, y + h, action))
            y += h
            if opened:
                y = self.draw_facts(spot, y)
        return y + u * 0.3

    def booting(self) -> bool:
        return time.time() < self.born + BOOT

    def checks(self) -> list[tuple[str, str, bool]]:
        """What the startup screen reports: name, state, and whether it is ready."""
        e = self.engine
        prices, traffic = min(1.0, e.progress / 0.4), max(0.0, (e.progress - 0.4) / 0.6)

        def stage(share: float, started: bool) -> str:
            return "ready" if share >= 1 else f"{share:.0%}" if e.busy and started else "standing by"

        return [
            ("Live feed", "online" if e.live.connected else "connecting", e.live.connected),
            ("Game servers", e.server.lower() or ("recovering" if e.back_at else "online" if e.server_known else "checking"),
             e.server_known and not e.server and not e.back_at),
            ("Last scan", self.age() if e.scanned_at else "none saved", bool(e.scanned_at)),
            ("Market prices", stage(prices, True), prices >= 1),
            ("Ship traffic", stage(traffic, prices >= 1), traffic >= 1),
        ]

    def draw_startup(self, y: float) -> float:
        c, u, w = self.canvas, self.u, self.width
        booting, since = self.booting(), time.time() - self.born
        pad = u * 0.5
        title = "INITIALIZING" if booting else "ACQUIRING TARGETS"
        letters = title[:int(since * 14) + 1] if booting else title        # typed out
        cursor = "_" if since * 2 % 1 < 0.6 else ""
        c.create_text(pad, y + u * 1.1, text=letters + cursor, font=self.f_boot, fill=self.accent, anchor=tk.W)
        y += u * 2.1
        for i, (name, state, ready) in enumerate(self.checks()):
            if not booting or since > 0.7 + i * 0.4:
                mid = y + u * 0.55
                c.create_text(pad, mid, text=name, font=self.f_body, fill=self.dim, anchor=tk.W)
                c.create_text(w - pad, mid, text=state.upper(), font=self.f_head,
                              fill=self.fg if ready else self.accent, anchor=tk.E)
                x0 = pad + self.f_body.measure(name) + u * 0.4
                x1 = w - pad - self.f_head.measure(state.upper()) - u * 0.4
                if x1 > x0:
                    c.create_line(x0, mid + u * 0.2, x1, mid + u * 0.2, fill=self.faint, dash=(1, 4))
            y += u * 1.15
        # A row of blocks that fills up.
        share = since / BOOT if booting else self.engine.progress
        y, blocks = y + u * 0.35, 28
        step = (w - pad * 2) / blocks
        for i in range(blocks):
            c.create_rectangle(pad + i * step, y, pad + (i + 0.72) * step, y + u * 0.55, outline="",
                               fill=self.accent if i < share * blocks else self.faint)
        return y + u * 1.1

    def draw_facts(self, spot: Spot, y: float) -> float:
        c, u, w = self.canvas, self.u, self.width
        rows = facts(spot, self.tab)
        step, top = u * 1.12, y
        labels = max(self.f_small.measure(label) for label, _ in rows)
        x = u * 0.7
        y += u * 0.3
        for label, value in rows:
            c.create_text(x, y + step / 2, text=label, font=self.f_small, fill=self.dim, anchor=tk.W)
            left = x + labels + u * 0.8
            for line in self.wrap(value, self.f_body, w - left - u * 0.3):
                c.create_text(left, y + step / 2, text=line, font=self.f_body, fill=self.fg, anchor=tk.W)
                y += step
        y += u * 0.3
        c.create_rectangle(0, top, max(2, u * 0.16), y, fill=self.accent, outline="")
        return y

    def draw_server(self, y: float) -> float:
        """Big banner, only there while Frontier reports a problem or just after an outage."""
        c, u, w, e = self.canvas, self.u, self.width, self.engine
        self.wheel = None
        if not e.server and not e.back_at:
            return y
        down = e.server and e.server_down
        tall = u * (4.6 if down else 3.0)
        c.create_rectangle(0, y, w, y + tall, fill=self.accent, outline="")
        if down:
            self.wheel = (u * 2.7, y + u * 2.15)
            self.draw_hamster()
            left = u * 5.2
            lines = [("SERVERS DOWN", self.f_banner, 1.2), ("Replacing hamster...", self.f_bold, 2.55),
                     (f"{e.server}. Nobody to hunt.", self.f_small, 3.6)]
        elif not e.server:
            left, usual, pilots = u * 0.5, e.usual_pilots(), e.live.pilots()
            counted = usual and pilots is not None
            lines = [("SERVERS RECOVERING", self.f_banner, 1.05),
                     (f"Logins may fail. {pilots:,} of about {usual:,} pilots back." if counted
                      else "Logins may still fail for a while.", self.f_small, 2.3)]
        else:
            left = u * 0.5
            lines = [("SERVER TROUBLE", self.f_banner, 1.05), (e.server, self.f_body, 2.3)]
        for text, font, drop in lines:
            c.create_text((left + w) / 2, y + u * drop, text=self.fit(text, font, w - left - u * 0.4), font=font,
                          fill=self.bg)
        return y + tall + u * 0.2

    def draw_hamster(self) -> None:
        """It ran as long as it could. The wheel is still rocking a little."""
        if not self.wheel:
            return
        c, u, (cx, cy) = self.canvas, self.u, self.wheel
        c.delete("hamster")
        r, tilt = u * 1.8, math.sin(time.time() * 1.6) * 0.16
        cos, sin = math.cos(tilt), math.sin(tilt)
        thin, thick = max(1, u // 14), max(2, u // 7)
        tag = {"tags": "hamster"}
        fur, belly, pink = "#c98a4b", "#f6dfbd", "#ef8f9c"

        def at(x: float, y: float) -> tuple[float, float]:
            return cx + (x * cos - y * sin) * r, cy + (x * sin + y * cos) * r

        def line(*points, fill: str, width: int = thin) -> None:
            c.create_line(*[v for p in points for v in at(*p)], fill=fill, width=width, capstyle=tk.ROUND, **tag)

        def blob(x: float, y: float, rx: float, ry: float, fill: str) -> None:
            ring = [at(x + rx * math.cos(k * math.pi / 8), y + ry * math.sin(k * math.pi / 8)) for k in range(16)]
            c.create_polygon(*[v for p in ring for v in p], fill=fill, outline=self.bg, width=thin, smooth=True, **tag)

        for side in (-1, 1):                    # the stand stays still
            c.create_line(cx, cy, cx + side * r * 0.75, cy + r * 1.26, fill=self.bg, width=thick, **tag)
        for k in range(4):
            x, y = math.cos(k * math.pi / 4) * 0.96, math.sin(k * math.pi / 4) * 0.96
            line((-x, -y), (x, y), fill=self.bg)
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=self.bg, width=thick, **tag)
        for x, lean in ((-0.08, -0.07), (0.08, 0.04), (0.34, -0.04), (0.48, 0.08)):       # legs in the air
            line((x, 0.4), (x + lean, 0.06), fill=self.bg, width=thick + 2 * thin)
            line((x, 0.4), (x + lean, 0.06), fill=pink, width=thick)
        blob(0.66, 0.5, 0.08, 0.07, pink)                                               # tail
        blob(0.18, 0.53, 0.47, 0.27, fur)
        blob(0.18, 0.43, 0.33, 0.14, belly)
        blob(-0.38, 0.74, 0.1, 0.09, pink)                                              # ear
        blob(-0.44, 0.5, 0.25, 0.23, fur)
        line((-0.63, 0.4), (-0.72, 0.27), fill=pink, width=thick)                       # tongue
        blob(-0.67, 0.47, 0.05, 0.05, pink)                                             # nose
        for k in (-1, 1):                                                               # X for an eye
            line((-0.51, 0.5 - 0.075 * k), (-0.36, 0.5 + 0.075 * k), fill=self.bg, width=max(thin + 1, thick - 1))
    def draw_sad_face(self) -> None:
        c, u = self.canvas, self.u
        cx, cy, r = u * 1.3, u * 1.35, u * 1.1
        line = max(2, u // 7)
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=self.accent, width=line, tags="reticle")
        for side in (-1, 1):
            x, y, dot = cx + side * r * 0.38, cy - r * 0.12, max(1.5, u * 0.13)
            c.create_oval(x - dot, y - dot, x + dot, y + dot, fill=self.fg, outline="", tags="reticle")
            c.create_line(x - side * r * 0.16, y - r * 0.42, x + side * r * 0.24, y - r * 0.24, fill=self.fg,
                          width=max(1, u // 10), tags="reticle")
        c.create_arc(cx - r * 0.45, cy + r * 0.28, cx + r * 0.45, cy + r * 1.0, start=25, extent=130, style=tk.ARC,
                     outline=self.fg, width=line, tags="reticle")
        fall = time.time() / 2.4 % 1            # one tear every couple of seconds
        x, y, drop = cx + r * 0.42, cy + r * (0.12 + 0.62 * fall), u * 0.13
        c.create_polygon(x, y - drop * 2, x + drop, y, x, y + drop, x - drop, y, smooth=True, fill=self.accent,
                         outline="", tags="reticle")
    def draw_players(self, y: float) -> float:
        """Steam's count on the left, pilots heard on the live feed on the right."""
        c, u, w = self.canvas, self.u, self.width
        steam, pilots = self.engine.players, self.engine.live.pilots()
        if steam is None and pilots is None:
            return y
        c.create_line(0, y + 1, w, y + 1, fill=self.faint, width=max(1, u // 14))
        mid, x, end = y + u * 0.75, u * 0.35, w - u * 0.35
        if steam is not None:
            count = f"{steam:,}"
            c.create_text(x, mid, text=count, font=self.f_bold, fill=self.fg, anchor=tk.W)
            x += self.f_bold.measure(count) + u * 0.3
            c.create_text(x, mid, text="on Steam Launcher", font=self.f_small, fill=self.dim, anchor=tk.W)
            x += self.f_small.measure("on Steam Launcher") + u * 0.6
        if pilots is not None:
            count = f"{pilots:,}"
            room = end - x - self.f_bold.measure(count) - u * 0.3
            label = next((t for t in ("pilots heard live", "heard live") if self.f_small.measure(t) <= room), "live")
            c.create_text(end, mid, text=label, font=self.f_small, fill=self.dim, anchor=tk.E)
            c.create_text(end - self.f_small.measure(label) - u * 0.3, mid, text=count, font=self.f_bold,
                          fill=self.fg, anchor=tk.E)
        return y + u * 1.4
    # ------------------------------------------------------------- text

    def button_state(self) -> tuple[str, tuple | None]:
        if self.tab == "live" and self.live_centre():
            return "REFRESH", ("press",)
        if self.engine.busy:
            return f"{self.engine.progress:.0%}", None
        return "SCAN", ("press",)

    def status(self) -> str:
        if time.time() < self.message_until:
            return self.message
        e = self.engine
        if self.tab == "live" and self.live_centre():
            heard = time.time() - e.live.started if e.live.started else 0
            text = f"last {int(min(heard, LIVE_NOW) / 60)} min"
        elif e.busy or e.status or not e.scanned_at:
            text = e.status
        elif e.scanned_range != self.settings().radius:
            text = "range changed, press Scan"
        else:
            text = "scanned " + self.age()
        return text if e.live.connected else text + " (live feed offline)"

    def age(self) -> str:
        ago = int((time.time() - self.engine.scanned_at) / 60)
        return f"{ago // 60} h ago" if ago >= 60 else f"{ago} min ago" if ago else "just now"

    def range_name(self) -> str:
        cfg = self.settings()
        return f"{cfg.radius} ly around {cfg.centre or 'you'}" if cfg.radius else WHOLE

    def empty_text(self) -> str:
        e = self.engine
        if self.tab == "live" and self.live_centre():
            if e.server:
                return "Elite's servers are down, so nobody is flying."
            return "Nobody seen yet. The feed fills up while EDMC is open."
        if not e.scanned_at:
            return "Press SCAN to find where everyone is."
        return {"engineers": "No engineers in range.", "trade": "No good routes in range."}.get(
            self.tab, "Nothing in range.")

    def note(self, text: str) -> None:
        self.message, self.message_until = text, time.time() + 4

    # ----------------------------------------------------------- clicks

    def zone_at(self, x: float, y: float) -> tuple | None:
        return next((z[4] for z in self.zones if z[0] <= x < z[2] and z[1] <= y < z[3]), None)

    def moved(self, event) -> None:
        action = self.zone_at(event.x, event.y)
        if action != self.hot:
            self.hot = action
            # Set only while hovering: EDMC's theme code treats a cursor as a text link.
            self.canvas["cursor"] = "hand2" if action else ""
            self.draw()

    def left(self, _event) -> None:
        if self.hot:
            self.hot = None
            self.canvas["cursor"] = ""
            self.draw()

    def clicked(self, event) -> None:
        action = self.zone_at(event.x, event.y)
        if not action:
            return
        self.born = min(self.born, time.time() - BOOT)      # a click skips the startup screen
        if action[0] == "tab":
            self.show(action[1])
        elif action[0] == "range":
            popup_menu(self.range_menu(), event.x_root, event.y_root, self.canvas)
        elif action[0] == "row":
            self.pick(action[1])
        else:
            self.press()

    def show(self, tab: str) -> None:
        self.tab, self.selected, self.message_until = tab, "", 0.0
        config.set("killspots_tab", tab)
        if tab == "live":
            self.load_live()
        self.draw()

    def press(self) -> None:
        if self.tab == "live" and self.live_centre():
            self.load_live()
            self.note("Refreshed")
        elif not self.engine.busy:
            cfg = self.settings()
            cfg.centre = cfg.centre or Where.system
            if cfg.radius and not cfg.centre:
                self.note("Start the game, or set a system in Settings")
            else:
                self.message_until = 0.0
                self.engine.scan(cfg)
        self.draw()

    def range_menu(self) -> tk.Menu:
        now = self.settings().radius
        menu = tk.Menu(self.canvas, tearoff=False, background=self.bg, foreground=self.fg, font=self.f_body,
                       activebackground=self.accent, activeforeground=self.bg, borderwidth=1, relief=tk.SOLID)
        for radius in (0, *RANGES):
            name = f"{radius} ly" if radius else WHOLE
            menu.add_command(label=("\u2022 " if radius == now else "   ") + name,
                             command=lambda r=radius: self.set_range(r))
        return menu

    def set_range(self, radius: int) -> None:
        if radius == self.settings().radius:
            return
        config.set("killspots_area", radius)
        self.message_until = 0.0
        if self.tab == "live":
            self.load_live()
        elif self.engine.scanned_at:
            self.press()            # the lists belong to the old range, so scan again
        self.draw()

    def pick(self, system: str) -> None:
        if system == self.selected:
            self.selected = ""
        else:
            self.selected = system
            self.frame.clipboard_clear()
            self.frame.clipboard_append(system)
            self.note(f"Copied {system}")
        self.draw()

    # ------------------------------------------------------------- live

    def live_centre(self) -> tuple | None:
        """Sol for the whole bubble, else around you unless a system is set in Settings."""
        cfg = self.settings()
        if not cfg.radius:
            return 0.0, 0.0, 0.0
        if cfg.centre:
            return self.engine.centre
        return Where.pos or self.engine.centre

    def load_live(self) -> None:
        centre = self.live_centre()
        self.live_list = self.engine.live_spots(centre, self.settings().radius or BUBBLE) if centre else []
        self.live_at = time.time()

    # ---------------------------------------------------------- updates

    def resized(self, event) -> None:
        if event.width != self.width and event.width > 50:
            self.width = event.width
            self.draw()

    def tick(self) -> None:
        """Once a second, redraw if anything on show has changed."""
        if config.shutting_down:
            return
        if self.auto_scan and time.time() > self.born + BOOT * 0.6:
            self.first_scan()
        if self.tab == "live" and time.time() - self.live_at > 60:
            self.load_live()
        look = (self.engine.version, self.status(), self.range_name(), self.button_state(), self.live_at, Where.pos,
                self.engine.live.pilots(),
                self.canvas["background"], (getattr(theme, "current", None) or {}).get("foreground"))
        if look != self.last_look:
            self.last_look = look
            self.draw()
        self.frame.after(1000, self.tick)

    def first_scan(self) -> None:
        """Scan by itself once after EDMC starts, unless the saved results are still fresh."""
        e, cfg = self.engine, self.settings()
        cfg.centre = cfg.centre or Where.system
        if cfg.radius and not cfg.centre and not e.busy:
            return                      # not known where the player is yet, so look again in a second
        self.auto_scan = False
        fresh = e.scanned_range == cfg.radius and time.time() < e.scanned_at + PRICES_TTL
        if not e.busy and not fresh:
            e.scan(cfg)

    def spin(self) -> None:
        """Turn the reticle while a scan runs, and animate the startup screen."""
        if config.shutting_down:
            return
        if self.booting():
            self.angle = (self.angle - 9) % 360
            self.draw()
            self.boot_drawn = True
            self.frame.after(60, self.spin)
            return
        if self.boot_drawn:             # startup is over, so show the normal panel
            self.boot_drawn = False
            self.draw()
        if self.engine.busy:
            self.angle = (self.angle - 7) % 360
        if self.engine.busy or self.engine.server:
            self.draw_reticle()
            self.draw_hamster()
        self.frame.after(50 if self.engine.busy else 100 if self.engine.server else 300, self.spin)
