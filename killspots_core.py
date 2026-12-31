"""Data side of Kill Spots. No tkinter and no EDMC imports, so it can be tested alone.

Three sources, combined into the All, Popular, Trade, Engineers and Live sections:
  routes   Ardent market prices -> best round trips, using Inara-style filters
  traffic  EDSM 24 h traffic, every ship type
  live     EDDN arrivals and dockings, kept in memory for two hours

EDDN hides who each sender is and scrambles the IDs afresh every 3 minutes, so ships can
only be counted as they arrive, not followed or counted as different people. The IDs just
catch one arrival being reported twice; they are never shown, saved or matched to a commander.
"""
from __future__ import annotations

import json
import math
import os
import re
import socket
import threading
import time
import zlib
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import astuple, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests

from killspots_places import ENGINEERS, PLACES

AGENT = {"User-Agent": "EDMC-KillSpots/1.0"}
ARDENT = "https://api.ardent-insight.com/v2"
EDSM = "https://www.edsm.net"
STEAM = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid=359320"
ORBITAL = {"Orbis", "Coriolis", "Ocellus", "AsteroidBase", "Dodec", "MegaShip"}
SURFACE = {"CraterPort", "CraterOutpost", "SurfaceStation", "PlanetaryPort", "PlanetaryOutpost"}
TRADE_SHIPS = {
    "Type-6 Transporter", "Type-7 Transporter", "Type-8 Transporter",
    "Type-9 Heavy", "Panther Clipper Mk II", "Imperial Cutter",
}
BUBBLE = 300              # ly around Sol; takes in every engineer outside Colonia but one
COMMODITIES = 40          # most profitable goods to look at per scan
LIVE_KEEP = 2 * 3600
LIVE_RECENT = 3600
LIVE_NOW = 900            # what the Live section calls recent
REFRESH_FOR = 3600        # keep daily traffic fresh for this long after a scan
TRAFFIC_TTL = 1800
PRICES_TTL = 1800         # a repeat scan with the same settings reuses prices this fresh
SAVED_KEEP = 24 * 3600    # do not bring back a scan older than this after a restart
SAVE_FORMAT = 1
SENDER = re.compile(rb'"uploaderID"\s*:\s*"([^"]+)"')
RETRY_AFTER = 300         # try a failed traffic lookup again after this long
SERVER = "https://ed-server-status.orerve.net/"       # Frontier's own status page
SERVER_EVERY = 120
# The status page says "Good" before everybody can log in, so after an outage wait for the pilots to return.
USUAL_FOR = 1800          # the usual number of pilots is the most heard in this long before an outage
USUAL_LEAST = 10          # too few to compare with
BACK_SHARE = 0.6          # recovered when this much of the usual number is heard again
RECOVER_MOST = 3600       # stop waiting for them after this long
RECOVER_BLIND = 900       # the same when there is nothing to compare with
PLAYERS_EVERY = 600       # how often to ask Steam how many people are playing
PLAYERS_KEEP = 1800       # stop showing the last answer when it gets this old
EDSM_GAP = 1.0            # EDSM refuses more than about 10 quick requests in a row


def parse_time(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp()


@dataclass
class Settings:
    centre: str = ""
    radius: int = 0                 # 0 = the whole bubble, whatever the centre
    route_ly: int = 20
    price_hours: int = 8
    supply: int = 2500
    demand: int = 5000
    surface: bool = False


@dataclass(frozen=True)
class Station:
    market: int
    name: str
    system: str
    pos: tuple
    ls: float


@dataclass
class Route:
    a: Station
    b: Station
    out: tuple            # (profit per tonne, commodity) carried a -> b
    back: tuple           # carried b -> a, (0, "") when empty
    ly: float
    per_hour: float       # credits per tonne per hour, rough estimate

    @property
    def profit(self) -> int:
        return self.out[0] + self.back[0]


@dataclass
class Spot:
    system: str
    route: Route | None = None
    traffic: int | None = None      # all ships, last 24 h, None = not known
    traders: int | None = None      # how many of those were cargo ships
    ships: dict = field(default_factory=dict)
    deaths: int | None = None
    security: str = ""
    live: int = 0                   # arrivals in the last hour (Live section: last few minutes)
    pos: tuple = (0.0, 0.0, 0.0)
    seen: float = 0.0               # Live section only: when a ship last arrived


# ---------------------------------------------------------------- live feed

class Live:
    """Listens to EDDN with a small built-in ZeroMQ subscriber."""

    def __init__(self, host: str = "eddn.edcd.io", port: int = 9500):
        self.addr = (host, port)
        self.lock = threading.Lock()
        self.events: deque = deque()        # (time, system, sender, docked)
        self.pos: dict[str, tuple] = {}
        self.mine: set = set()              # (timestamp, event) from our own journal
        self.my_ids: set = set()
        self.connected = False
        self.lost_at = 0.0                  # when the connection last dropped
        self.heard: dict[int, set] = {}     # minute -> senders of anything at all, last few minutes only
        self.heard_from = 0.0
        self.started = 0.0
        self.stopping = threading.Event()
        self.sock: socket.socket | None = None

    def start(self) -> None:
        threading.Thread(target=self._run, name="KillSpots-EDDN", daemon=True).start()

    def stop(self) -> None:
        self.stopping.set()
        sock = self.sock
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def note_own(self, timestamp: str, event: str) -> None:
        with self.lock:
            if len(self.mine) > 500:
                self.mine.clear()
            self.mine.add((timestamp, event))

    def _run(self) -> None:
        wait = 5
        while not self.stopping.is_set():
            try:
                self._listen()
            except Exception:     # network trouble or an odd frame: reconnect
                pass
            wait = 5 if self.connected else min(wait * 2, 300)
            if self.connected:
                self.connected, self.lost_at = False, time.time()
            self.stopping.wait(wait)

    def _read(self, n: int) -> bytes:
        data = bytearray()
        while len(data) < n:
            part = self.sock.recv(n - len(data))
            if not part:
                raise EOFError
            data += part
        return bytes(data)

    def _frame(self) -> tuple[int, bytes]:
        flags = self._read(1)[0]
        size = int.from_bytes(self._read(8), "big") if flags & 2 else self._read(1)[0]
        if size > 16_000_000:
            raise ValueError("frame too large")
        return flags, self._read(size)

    def _command(self, body: bytes) -> None:
        self.sock.sendall(bytes([4, len(body)]) + body)

    def _listen(self) -> None:
        with socket.create_connection(self.addr, 15) as sock:
            self.sock = sock
            sock.settimeout(90)
            sock.sendall(b"\xff" + bytes(8) + b"\x7f\x03\x00" + b"NULL".ljust(20, b"\0") + bytes(32))
            greeting = self._read(64)
            if greeting[0] != 0xFF or greeting[10] < 3:
                raise ValueError("not a ZeroMQ 3 relay")
            self._command(b"\x05READY\x0bSocket-Type\x00\x00\x00\x03SUB")
            self._frame()
            sock.sendall(b"\x00\x01\x01")          # subscribe to everything
            self.connected = True
            if time.time() > self.lost_at + 15:         # a quick reconnect does not restart the count
                self.heard_from = time.time()
            self.started = self.started or time.time()
            while not self.stopping.is_set():
                flags, data = self._frame()
                if flags & 4:
                    if data[:5] == b"\x04PING":
                        self._command(b"\x04PONG" + data[7:])
                    continue
                try:
                    raw = zlib.decompress(data)
                    self.hear(raw, time.time())
                    if b"FSDJump" in raw or b"Docked" in raw:
                        self.handle(json.loads(raw))
                except (zlib.error, ValueError, KeyError, TypeError):
                    continue

    def hear(self, raw: bytes, now: float) -> None:
        found = SENDER.search(raw)
        if found:
            minute = int(now // 60)
            with self.lock:
                self.heard.setdefault(minute, set()).add(found[1])
                for old in [m for m in self.heard if m < minute - 3]:
                    del self.heard[old]

    def pilots(self, now: float | None = None) -> int | None:
        """Different pilots heard in a minute, None until a whole minute has been heard.

        IDs change every 3 minutes, which counts people twice in the minute it happens.
        The middle of the last three minutes leaves that minute out.
        """
        now = now or time.time()
        if not self.heard_from or (not self.connected and now > self.lost_at + 30):
            return None
        this = int(now // 60)
        with self.lock:
            counts = sorted(len(self.heard.get(m, ())) for m in range(this - 3, this) if m * 60 >= self.heard_from)
        return counts[(len(counts) - 1) // 2] if counts else None

    def handle(self, packet: dict, now: float | None = None) -> None:
        if not packet["$schemaRef"].endswith("/journal/1"):
            return
        msg, sender = packet["message"], packet["header"]["uploaderID"]
        event = msg.get("event")
        if event not in ("FSDJump", "Docked") or msg.get("StationType") == "FleetCarrier":
            return
        now = now or time.time()
        when = parse_time(msg["timestamp"])
        if not -300 < now - when < 900:             # late uploads of old journals
            return
        with self.lock:
            if (msg["timestamp"], event) in self.mine:
                self.my_ids.add(sender)
            if sender in self.my_ids:
                return
            self.pos[msg["StarSystem"]] = tuple(msg["StarPos"])
            self.events.append((now, msg["StarSystem"], sender, event == "Docked"))
            while self.events and self.events[0][0] < now - LIVE_KEEP:
                self.events.popleft()

    def summary(self, now: float | None = None) -> dict[str, tuple[int, bool]]:
        """system -> (arrivals in the last hour, anyone docked)"""
        now = now or time.time()
        seen, docks = defaultdict(set), set()
        with self.lock:
            while self.events and self.events[0][0] < now - LIVE_KEEP:
                self.events.popleft()
            for when, system, sender, docked in self.events:
                if docked:
                    docks.add(system)
                elif when > now - LIVE_RECENT:
                    seen[system].add(sender)
            for system in set(self.pos) - {e[1] for e in self.events}:
                del self.pos[system]
        return {s: (len(seen.get(s, ())), s in docks) for s in set(seen) | docks}

    def dump(self) -> list:
        """Arrivals to save, one per ship and system, with the sender IDs left out."""
        with self.lock:
            last = {(system, sender, docked): when for when, system, sender, docked in self.events}
            return sorted([when, system, docked, self.pos[system]] for (system, _, docked), when in last.items())

    def restore(self, saved: list, now: float) -> None:
        with self.lock:
            for i, (when, system, docked, pos) in enumerate(saved):
                if now - LIVE_KEEP < when <= now:
                    self.pos[system] = tuple(pos)
                    self.events.append((when, system, f"saved {i}", docked))

    def recent(self, now: float | None = None) -> list[tuple[str, int, float, tuple]]:
        """(system, arrivals, last arrival, position) for the last few minutes"""
        now = now or time.time()
        ships, last = defaultdict(set), {}
        with self.lock:
            for when, system, sender, docked in self.events:
                if when > now - LIVE_NOW and not docked:
                    ships[system].add(sender)
                    last[system] = when
            found = [(s, len(ids), last[s], self.pos[s]) for s, ids in ships.items()]
        return sorted(found, key=lambda f: (-f[1], -f[2]))


# ------------------------------------------------------------- trade routes

def leg_seconds(ly: float, ls: float, jump: float = 20.0) -> float:
    """Rough time for one loaded leg: jumps, supercruise, dock and trade."""
    return max(1, math.ceil(ly / jump)) * 50 + 30 * max(ls, 1) ** 0.29 + 180


def find_routes(markets: dict[str, tuple[list, list]], cfg: Settings, now: float | None = None) -> list[Route]:
    """markets: commodity -> (stations selling it, stations buying it) as Ardent returns them."""
    oldest = (now or time.time()) - cfg.price_hours * 3600
    kinds = ORBITAL | (SURFACE if cfg.surface else set())
    stations: dict[int, Station] = {}

    def usable(row: dict) -> bool:
        if row.get("stationType") not in kinds or row.get("maxLandingPadSize") != 3:
            return False
        if parse_time(row["updatedAt"]) < oldest:
            return False
        stations.setdefault(row["marketId"], Station(
            row["marketId"], row["stationName"], row["systemName"],
            (row["systemX"], row["systemY"], row["systemZ"]), row.get("distanceToArrival") or 0))
        return True

    best: dict[tuple[int, int], tuple[int, str]] = {}
    reach = cfg.route_ly
    for name, (exports, imports) in markets.items():
        grid = defaultdict(list)
        for row in imports:
            # Demand 0 on a market that wants the goods means "unlimited".
            enough = row["demand"] >= cfg.demand or (row["demand"] == 0 and row["demandBracket"])
            if enough and usable(row):
                spot = stations[row["marketId"]]
                grid[tuple(int(c // reach) for c in spot.pos)].append((spot, row["sellPrice"]))
        for row in exports:
            if row["stock"] < cfg.supply or row["buyPrice"] <= 0 or not usable(row):
                continue
            src = stations[row["marketId"]]
            cx, cy, cz = (int(c // reach) for c in src.pos)
            for x in (cx - 1, cx, cx + 1):
                for y in (cy - 1, cy, cy + 1):
                    for z in (cz - 1, cz, cz + 1):
                        for dst, price in grid.get((x, y, z), ()):
                            gain = price - row["buyPrice"]
                            key = (src.market, dst.market)
                            if gain > best.get(key, (0, ""))[0] and src.system != dst.system \
                                    and math.dist(src.pos, dst.pos) <= reach:
                                best[key] = (gain, name)
        time.sleep(0)       # let EDMC's window breathe

    routes = []
    for (a, b), out in best.items():
        back = best.get((b, a), (0, ""))
        if (back[0], b) > (out[0], a):
            continue                                # the other direction covers this pair
        sa, sb = stations[a], stations[b]
        ly = math.dist(sa.pos, sb.pos)
        hours = (leg_seconds(ly, sa.ls) + leg_seconds(ly, sb.ls)) / 3600
        routes.append(Route(sa, sb, out, back, ly, (out[0] + back[0]) / hours))
    routes.sort(key=lambda r: -r.per_hour)
    return routes


# ----------------------------------------------------------------- sections

def build_sections(routes: list[Route], live: dict, traffic: dict, positions: dict,
                   centre: tuple, radius: float) -> dict[str, list[Spot]]:
    """Plain orders a player can check by eye.

    all         most ships today, then most in the last hour
    popular     the same without engineer systems
    engineers   the same with only engineer systems
    trade       most traders today, then best paying loop
    """
    best_route: dict[str, Route] = {}
    for r in routes:
        for system in (r.a.system, r.b.system):
            best_route.setdefault(system, r)
    top = routes[0].per_hour if routes else 1
    names = set(list(best_route)[:40]) | set(traffic) | set(PLACES)
    names |= {s for s, (n, docked) in live.items() if (docked and n or n > 1) and s in positions}
    busy, trade, engineers = [], [], []
    for name in names:
        route = best_route.get(name)
        pos = positions.get(name) or PLACES.get(name)
        if route:
            pos = route.a.pos if route.a.system == name else route.b.pos
        if pos is None or math.dist(pos, centre) > radius:
            continue
        ships_now, _ = live.get(name, (0, False))
        info = traffic.get(name, {})
        spot = Spot(name, route, info.get("traffic"), info.get("traders"), info.get("ships", {}),
                    info.get("deaths"), info.get("security", ""), ships_now, pos)
        if spot.traffic or spot.live:
            busy.append(spot)
        if name in ENGINEERS:
            engineers.append(spot)
        if route and route.per_hour > top / 2:      # weaker loops are not why people come
            trade.append(spot)

    def most(count: int | None) -> int:
        return -1 if count is None else count       # unknown goes below a known zero

    for spots in (busy, engineers):
        spots.sort(key=lambda s: (-most(s.traffic), -s.live, s.system))
    trade.sort(key=lambda s: (-most(s.traders), -s.route.per_hour, s.system))
    popular = [s for s in busy if s.system not in ENGINEERS]
    return {"all": busy, "popular": popular, "trade": trade, "engineers": engineers}

def distinct(spots: list[Spot], count: int) -> list[Spot]:
    """Both ends of one loop are the same hunting ground, so list only the better end."""
    shown, loops = [], set()
    for spot in spots:
        if spot.route:
            pair = frozenset((spot.route.a.system, spot.route.b.system))
            if pair in loops:
                continue
            loops.add(pair)
        shown.append(spot)
        if len(shown) == count:
            break
    return shown


# ------------------------------------------------------------------- engine

class Engine:
    """Background worker. The window only reads `status`, `sections` and `version`."""

    def __init__(self, log=None, store: Path | None = None):
        self.log = log
        self.store = store              # file that keeps results through a restart or crash
        self.store_lock = threading.Lock()
        self.scan_saved: dict = {}      # the last finished scan, ready to write
        self.prices_for: list = []      # settings the routes were worked out with
        self.prices_at = 0.0
        self.live = Live()
        self.status = "Press Scan"
        self.busy = False
        self.progress = 0.0             # 0 to 1 while a scan runs
        self.sections: dict[str, list[Spot]] = {}
        self.routes: list[Route] = []
        self.version = 0
        self.scanned_at = 0.0
        self.centre: tuple | None = None
        self.radius = BUBBLE
        self.scanned_range: int | None = None       # as in Settings.radius, 0 = whole bubble
        self.no_prices = False
        self.prices_complete = False
        self.traffic: dict[str, dict] = {}
        self.traffic_due: dict[str, float] = {}
        self.server = ""                # what is wrong with the game servers, empty = fine or not known
        self.server_down = False
        self.server_known = False       # has the status page answered yet
        self.server_due = 0.0
        self.back_at = 0.0              # when the servers came back, 0 = no outage or long recovered
        self.heard_before: deque = deque()      # (time, pilots) while all was well
        self.players: int | None = None         # in the game through Steam, None = not known
        self.players_at = 0.0
        self.players_due = 0.0
        self.stopping = threading.Event()
        self.wake = threading.Event()
        self.request: Settings | None = None
        self.thread = threading.Thread(target=self._run, name="KillSpots-worker", daemon=True)

    def start(self) -> None:
        self._restore()
        self.live.start()
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        self.wake.set()
        self.live.stop()
        self.thread.join(3)
        self._save()

    def _save(self) -> None:
        """Written beside the old file and then swapped in, so a crash cannot leave half a file."""
        if not self.store:
            return
        with self.store_lock:
            try:
                data = {"format": SAVE_FORMAT, "saved": time.time(), "scan": self.scan_saved,
                        "traffic": {n: dict(i) for n, i in dict(self.traffic).items()},
                        "traffic_due": dict(self.traffic_due),
                        "live": self.live.dump(), "live_started": self.live.started}
                part = self.store.with_name(self.store.name + ".part")
                with open(part, "w", encoding="utf-8") as file:
                    json.dump(data, file)
                    file.flush()
                    os.fsync(file.fileno())
                os.replace(part, self.store)
            except (OSError, RuntimeError):
                if self.log:
                    self.log.warning("Kill Spots could not save its results", exc_info=True)

    def _restore(self) -> None:
        """Bring back the last scan. Anything wrong with the file just means starting empty."""
        if not self.store or not self.store.exists():
            return
        now = time.time()
        try:
            data = json.loads(self.store.read_text(encoding="utf-8"))
            if data["format"] != SAVE_FORMAT:
                return
            due = {n: float(t) for n, t in data["traffic_due"].items() if t <= now + TRAFFIC_TTL}
            traffic = {n: dict(i) for n, i in data["traffic"].items() if due.get(n, 0) > now - SAVED_KEEP}
            scan, routes = data["scan"], []
            for a, b, out, back, ly, per_hour in scan.get("routes", ()):
                a, b = (Station(m, n, s, tuple(p), ls) for m, n, s, p, ls in (a, b))
                routes.append(Route(a, b, tuple(out), tuple(back), ly, per_hour))
            self.traffic, self.traffic_due = traffic, due
            self.live.restore(data["live"], now)
            if now - LIVE_NOW < data["saved"] <= now:
                self.live.started = data["live_started"]
            if scan and now - SAVED_KEEP < scan["at"] <= now:
                self.centre, self.radius, self.routes = tuple(scan["centre"]), scan["radius"], routes
                self.scanned_at, self.scanned_range = scan["at"], scan["range"]
                self.prices_for, self.prices_at = scan["prices_for"], scan["prices_at"]
                self.scan_saved = scan
                self.sections = self._shown()
                self.status = ""
                self.version += 1
        except Exception:
            self.traffic, self.traffic_due, self.routes, self.sections = {}, {}, [], {}
            self.centre, self.scanned_at, self.scanned_range, self.scan_saved = None, 0.0, None, {}
            self.prices_for, self.prices_at = [], 0.0
            with self.live.lock:
                self.live.events.clear()
                self.live.pos.clear()
            if self.log:
                self.log.warning("Kill Spots could not read its saved results", exc_info=True)

    def _keep_scan(self) -> None:
        """Note the finished scan for saving. Only each system's best loop is ever shown."""
        best, systems = [], set()
        for r in self.routes:
            if not {r.a.system, r.b.system} <= systems:
                systems |= {r.a.system, r.b.system}
                best.append(astuple(r))
        self.scan_saved = {"at": self.scanned_at, "range": self.scanned_range, "centre": self.centre,
                           "radius": self.radius, "routes": best, "prices_for": self.prices_for,
                           "prices_at": self.prices_at}
        self._save()

    def scan(self, cfg: Settings) -> None:
        if not self.busy:
            self.busy, self.progress = True, 0.0
            self.request = cfg
            self.wake.set()

    def _say(self, text: str) -> None:
        self.status = text
        self.version += 1

    def _get(self, url: str, params=None):
        reply = requests.get(url, params=params, headers=AGENT, timeout=30)
        reply.raise_for_status()
        return reply.json()

    def _edsm(self, path: str, params: dict):
        """One paced EDSM request, waiting once if EDSM asks us to slow down."""
        for attempt in range(2):
            self.stopping.wait(EDSM_GAP)
            try:
                return self._get(EDSM + path, params)
            except requests.HTTPError as exc:
                if exc.response.status_code != 429 or attempt:
                    raise
                pause = exc.response.headers.get("Retry-After", "")
                self.stopping.wait(min(int(pause) if pause.isdigit() else 10, 60))

    def _run(self) -> None:
        while not self.stopping.is_set():
            self._load_server()
            self._watch_recovery()
            self._load_players()
            self.wake.wait(60)
            self.wake.clear()
            if self.stopping.is_set():
                return
            cfg, self.request = self.request, None
            try:
                if cfg:
                    self._scan(cfg)
                elif self.centre:
                    self._refresh()
            except Exception as exc:
                if self.log:
                    self.log.warning("Kill Spots update failed", exc_info=True)
                if cfg:
                    missing = isinstance(exc, requests.HTTPError) and exc.response.status_code == 404
                    self._say(f"System not found: {cfg.centre}" if missing else "Scan failed, try again")
            finally:
                if cfg and not self.request:
                    self.busy = False
                    self.version += 1
                self._save()

    def _load_server(self) -> None:
        """Frontier answers {"status": "Good", "code": 1} or {"status": "Maintenance", "code": 0}."""
        now, before = time.time(), (self.server, self.server_known, self.back_at)
        if now < self.server_due:
            return
        self.server_due = now + SERVER_EVERY
        try:
            reply = requests.get(SERVER, headers=AGENT, timeout=10)
            reply.raise_for_status()
            answer = reply.json()
            self.server_known = True
            fine = answer["code"] == 1 or answer["status"] == "Good"
            was_down, self.server_down = self.server_down, answer["code"] == 0
            if self.server_down:
                self.back_at = 0.0
            elif was_down:
                self.back_at = now
            self.server = "" if fine else str(answer["status"] or "Not available")
        except (requests.RequestException, ValueError, KeyError, TypeError):
            self.server = ""            # the status page failing says nothing about the game
        if (self.server, self.server_known, self.back_at) != before:
            self.version += 1

    def usual_pilots(self) -> int | None:
        """How many pilots were heard before the outage, None if that is not known."""
        most = max((n for _, n in list(self.heard_before)), default=0)
        return most if most >= USUAL_LEAST else None

    def _watch_recovery(self, now: float | None = None) -> None:
        """Remember how busy it normally is, and after an outage see when it is that busy again."""
        now, pilots = now or time.time(), self.live.pilots(now)
        if self.back_at:
            usual, waited = self.usual_pilots(), now - self.back_at
            if usual and pilots is not None:
                over = pilots >= usual * BACK_SHARE or waited > RECOVER_MOST
            else:
                over = waited > RECOVER_BLIND
            if over:
                self.back_at = 0.0
                self.heard_before.clear()
                self.version += 1
        elif not self.server and not self.server_down and pilots is not None:
            self.heard_before.append((now, pilots))
            while self.heard_before[0][0] < now - USUAL_FOR:
                self.heard_before.popleft()

    def _load_players(self) -> None:
        now = time.time()
        if now < self.players_due:
            return
        self.players_due = now + PLAYERS_EVERY
        try:
            reply = requests.get(STEAM, headers=AGENT, timeout=10)
            reply.raise_for_status()
            self.players, self.players_at = int(reply.json()["response"]["player_count"]), now
        except (requests.RequestException, ValueError, KeyError, TypeError):
            if now > self.players_at + PLAYERS_KEEP:
                self.players = None
        self.version += 1

    def _scan(self, cfg: Settings) -> None:
        self._say("Checking prices...")
        chosen = cfg.radius
        if not cfg.radius:
            cfg = replace(cfg, centre="Sol", radius=BUBBLE)
        here = self._get(f"{ARDENT}/system/name/{quote(cfg.centre, safe='')}")
        self.centre = (here["systemX"], here["systemY"], here["systemZ"])
        self.radius = cfg.radius
        # Hubs and engineers are known up front, so load them while prices come in.
        early = threading.Thread(target=self._load_traffic, args=(self._stale(self._fixed()), True), daemon=True)
        early.start()
        wanted = list(astuple(cfg))
        try:
            if wanted != self.prices_for or time.time() > self.prices_at + PRICES_TTL:
                self.prices_for = []
                self.routes = self._load_routes(cfg)
                if self.prices_complete:
                    self.prices_for, self.prices_at = wanted, time.time()
        finally:
            early.join()
        if self.stopping.is_set():
            return
        self.scanned_at, self.scanned_range = time.time(), chosen
        self._keep_scan()
        self._say("Checking traffic...")
        self._refresh()

    def _load_routes(self, cfg: Settings) -> list[Route]:
        goods = [c for c in self._get(f"{ARDENT}/commodities")
                 if " " not in c["commodityName"] and c["avgBuyPrice"] and c["avgSellPrice"]
                 and (c["totalStock"] or 0) > 100_000 and (c["totalDemand"] or 0) > 100_000]
        goods.sort(key=lambda c: c["avgBuyPrice"] - c["avgSellPrice"])
        goods = goods[:COMMODITIES]
        # Ardent counts days by UTC date, so "1 day" is almost nothing just after midnight.
        # Ask for a day more; find_routes checks the exact age.
        days = math.ceil(cfg.price_hours / 24) + 1
        done, failed = 0, 0
        self.prices_complete = False
        base = f"{ARDENT}/system/name/{quote(cfg.centre, safe='')}/commodity/name"
        common = {"maxDistance": cfg.radius, "maxDaysAgo": days, "fleetCarriers": "false"}

        def fetch(item: dict):
            if self.stopping.is_set():
                return item["commodityName"], None
            url = f"{base}/{quote(item['commodityName'], safe='')}/nearby"
            try:
                return item["commodityName"], (
                    self._get(f"{url}/exports", {**common, "minVolume": cfg.supply}),
                    self._get(f"{url}/imports", {**common, "minVolume": cfg.demand}))
            except (requests.RequestException, ValueError):
                return item["commodityName"], None

        markets = {}
        with ThreadPoolExecutor(3) as pool:
            for name, result in pool.map(fetch, goods):
                done += 1
                if result:
                    markets[name] = result
                else:
                    failed += 1
                self.progress = 0.4 * done / len(goods)
                self._say(f"Checking prices... {done}/{len(goods)}")
        if self.stopping.is_set():
            return []
        self._say("Working out routes...")
        self.no_prices = failed > len(goods) / 2
        self.prices_complete = not failed
        return find_routes(markets, cfg)

    def _build(self) -> dict[str, list[Spot]]:
        live = self.live.summary()
        with self.live.lock:
            positions = dict(self.live.pos)
        return build_sections(self.routes, live, self.traffic, positions, self.centre, self.radius)

    def _shown(self) -> dict[str, list[Spot]]:
        built = self._build()
        return {**built, "trade": distinct(built["trade"], 20)}

    def _fixed(self) -> list[str]:
        return [name for name, pos in PLACES.items() if math.dist(pos, self.centre) <= self.radius]

    def _stale(self, names: list[str]) -> list[str]:
        return [n for n in dict.fromkeys(names) if time.time() > self.traffic_due.get(n, 0)]

    def live_spots(self, centre: tuple, radius: float) -> list[Spot]:
        """The Live section. Quick, no web requests, so the window can call it any time."""
        spots = []
        for system, ships, last, pos in self.live.recent():
            if math.dist(pos, centre) <= radius:
                info = self.traffic.get(system, {})
                spots.append(Spot(system, None, info.get("traffic"), info.get("traders"), info.get("ships", {}),
                                  info.get("deaths"), info.get("security", ""), ships, pos, last))
        return spots

    def _refresh(self) -> None:
        if time.time() < self.scanned_at + REFRESH_FOR:
            now = self._build()
            routes = sorted(now["trade"], key=lambda s: -s.route.per_hour)[:20]
            active = sorted(now["all"], key=lambda s: -s.live)[:15]
            stale = self._stale(self._fixed() + [s.system for s in routes + active])
            if self.busy:
                self.sections = self._shown()       # something to look at while the rest loads
            self._load_traffic(stale)
        self.sections = self._shown()
        self._say("No trade prices" if self.no_prices else "")
        if not self.request:
            self.busy = False
        # Losses only show in the details, so they can arrive after the list.
        for name in dict.fromkeys(s.system for spots in self.sections.values() for s in spots[:5]):
            info = self.traffic.get(name)
            if info and "deaths" not in info:
                if self.stopping.is_set() or self.request:
                    return
                info["deaths"] = None
                try:
                    lost = self._edsm("/api-system-v1/deaths", {"systemName": name})
                    info["deaths"] = (lost.get("deaths") or {}).get("day")
                except (requests.RequestException, ValueError, AttributeError):
                    pass
        self.sections = self._shown()
        self.version += 1

    def _load_traffic(self, names: list[str], quiet: bool = False) -> None:
        if not names:
            return
        security = {}
        try:
            for row in self._edsm("/api-v1/systems", {"systemName[]": names, "showInformation": 1}):
                security[row["name"].lower()] = (row.get("information") or {}).get("security") or ""
        except (requests.RequestException, ValueError, AttributeError):
            pass
        for i, name in enumerate(names, 1):
            if self.stopping.is_set():
                return
            if self.busy and not quiet:
                self.progress = 0.4 + 0.6 * i / len(names)
                self._say(f"Checking traffic... {i}/{len(names)}")
            try:
                seen = self._edsm("/api-system-v1/traffic", {"systemName": name})
                ships = seen.get("breakdown") or {}
                self.traffic[name] = {
                    "traders": sum(v for k, v in ships.items() if k in TRADE_SHIPS), "ships": dict(ships),
                    "traffic": (seen.get("traffic") or {}).get("day"),
                    "security": security.get(name.lower(), "")}
                self.traffic_due[name] = time.time() + TRAFFIC_TTL
                if i % 10 == 0:
                    self._save()        # so a crash during a scan does not waste it all
            except (requests.RequestException, ValueError, AttributeError):
                self.traffic.pop(name, None)
                self.traffic_due[name] = time.time() + RETRY_AFTER
