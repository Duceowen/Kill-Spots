"""Self-update Kill Spots from GitHub releases.

The module name is unique so it cannot collide with another EDMC plugin.
No Side-Kick imports: the check, download, prompt and install all live here.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import tempfile
import threading
import tkinter as tk
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from tkinter import ttk
from urllib.parse import urlparse

GITHUB_REPO = "Duceowen/Kill-Spots"
LATEST_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
USER_AGENT = "EDMC-KillSpots-updater"
PLUGIN_MARKERS = ("load.py", "killspots_core.py")
USER_DATA_NAMES = frozenset({
    "killspots-saved.json",
    "settings.json",
    "config.json",
    "prefs.json",
})
USER_DATA_SUFFIXES = (".cfg", ".ini", ".log")
MAX_ZIP_BYTES = 20 * 1024 * 1024
MAX_UNPACKED_BYTES = 50 * 1024 * 1024
CHECK_TIMEOUT = 10
DOWNLOAD_TIMEOUT = 60
SKIP_PREFIXES = ("__MACOSX/",)
SKIP_NAMES = frozenset({".ds_store", "thumbs.db"})

logger = logging.getLogger(__name__)
_checking = False


def version_key(version: str) -> tuple[int, ...]:
    """Numeric parts of a version, ignoring a leading v and any suffix."""
    text = (version or "").strip()
    if len(text) > 1 and text[0] in "vV" and text[1].isdigit():
        text = text[1:]
    parts = tuple(int(n) for n in re.findall(r"\d+", text))
    return parts or (0,)


def is_newer(remote: str, installed: str) -> bool:
    return version_key(remote) > version_key(installed)


def plain_notes(body: str) -> str:
    """Release notes as plain text, without pictures or the manual install steps."""
    lines, skipping = [], False
    for line in (body or "").splitlines():
        heading = re.match(r"#+\s+(.+?)\s*#*$", line)
        if heading:
            skipping = heading[1].lower().startswith("install")
            line = heading[1]
        if skipping:
            continue
        if line.strip().lower().startswith("**install or update:**") or line.strip().lower().startswith("install or update:"):
            continue
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"^(\s*)[-*]\s+", r"\1• ", line)
        lines.append(re.sub(r"\*\*|`", "", line).rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def zip_asset(release: dict) -> dict | None:
    """The release zip, preferring Kill-Spots.zip, using the asset's own download URL."""
    assets = [a for a in (release.get("assets") or []) if isinstance(a, dict)]
    zips = [
        a for a in assets
        if str(a.get("name") or "").lower().endswith(".zip") and str(a.get("browser_download_url") or "").startswith("https://")
    ]
    named = [a for a in zips if a.get("name") == "Kill-Spots.zip"]
    chosen = named or zips
    return chosen[0] if chosen else None


def _request(url: str, timeout: float) -> bytes:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"refusing non-https URL: {url}")
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json, application/octet-stream;q=0.9, */*;q=0.8",
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(MAX_ZIP_BYTES + 1)
    if len(data) > MAX_ZIP_BYTES:
        raise ValueError("download is larger than the updater allows")
    return data


def _get_json(url: str, timeout: float) -> dict:
    payload = json.loads(_request(url, timeout).decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("GitHub did not return a release object")
    return payload


class Update:
    """A release newer than the installed version."""

    def __init__(self, version: str, changelog: str, plugin_dir: str, download_url: str):
        self.version = version
        self.changelog = changelog
        self.plugin_dir = plugin_dir
        self.download_url = download_url

    def install(self) -> None:
        """Download the release zip and unpack it over this plugin folder. Raises on failure."""
        logger.info("Kill Spots update: fetching %s", self.download_url)
        handle, zip_path = tempfile.mkstemp(prefix="killspots-update-", suffix=".zip")
        os.close(handle)
        try:
            Path(zip_path).write_bytes(_request(self.download_url, DOWNLOAD_TIMEOUT))
            install_archive(zip_path, self.plugin_dir)
        finally:
            try:
                os.remove(zip_path)
            except OSError:
                pass
        logger.info("Kill Spots update installed")


def find_update(installed_version: str, plugin_dir: str) -> Update | None:
    """Return an Update if GitHub has a newer release, else None. Blocking. Never raises."""
    try:
        release = _get_json(LATEST_URL, CHECK_TIMEOUT)
        tag = str(release.get("tag_name") or "").strip()
        version = tag[1:].strip() if len(tag) > 1 and tag[0] in "vV" and tag[1].isdigit() else tag
        asset = zip_asset(release)
        if not version or not asset or not is_newer(version, installed_version):
            return None
        return Update(version, plain_notes(str(release.get("body") or "")), plugin_dir, asset["browser_download_url"])
    except (OSError, ValueError, urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        logger.debug("Kill Spots update check failed: %s", error)
        return None
    except Exception as error:
        logger.debug("Kill Spots update check failed: %s", error)
        return None


def _is_user_data(relative: str) -> bool:
    name = Path(relative).name.lower()
    return name in USER_DATA_NAMES or name.endswith(USER_DATA_SUFFIXES)


def _safe_relative(name: str) -> str:
    relative = name.replace("\\", "/").lstrip("/")
    parts = [part for part in relative.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts) or relative.startswith("/") or re.match(r"^[a-zA-Z]:", name):
        raise ValueError(f"unsafe path in update zip: {name}")
    return "/".join(parts)


def archive_prefix(names: list[str]) -> str:
    """Folder inside the zip to strip, or '' when load.py is already at the root."""
    files = []
    for name in names:
        relative = name.replace("\\", "/")
        if relative.endswith("/") or relative.startswith(SKIP_PREFIXES):
            continue
        files.append(relative)
    if "load.py" in files:
        return ""
    tops = {relative.split("/")[0] for relative in files if "/" in relative}
    if len(tops) == 1:
        top = next(iter(tops))
        if f"{top}/load.py" in files:
            return top + "/"
    raise ValueError("update zip does not look like Kill Spots")


def inspect_archive(zip_path: str) -> list[tuple[zipfile.ZipInfo, str]]:
    """Validate the zip and return (member, path relative to the plugin folder)."""
    if not zipfile.is_zipfile(zip_path):
        raise ValueError("update is not a zip file")
    with zipfile.ZipFile(zip_path) as archive:
        corrupt = archive.testzip()
        if corrupt:
            raise ValueError(f"update zip is damaged: {corrupt}")
        prefix = archive_prefix(archive.namelist())
        members, unpacked = [], 0
        for info in archive.infolist():
            raw = info.filename.replace("\\", "/")
            if raw.endswith("/") or raw.startswith(SKIP_PREFIXES) or Path(raw).name.lower() in SKIP_NAMES:
                continue
            if prefix:
                if not raw.startswith(prefix):
                    continue
                relative = raw[len(prefix):]
            else:
                relative = raw
            if not relative:
                continue
            relative = _safe_relative(relative)
            if _is_user_data(relative):
                continue
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise ValueError(f"update zip contains a symlink: {info.filename}")
            unpacked += info.file_size
            if unpacked > MAX_UNPACKED_BYTES:
                raise ValueError("update zip unpacks to more than the updater allows")
            members.append((info, relative))
        found = {relative for _, relative in members}
        missing = [name for name in PLUGIN_MARKERS if name not in found]
        if missing:
            raise ValueError("update zip is missing " + ", ".join(missing))
        return members


def _plugin_files(plugin_dir: Path) -> list[Path]:
    files = []
    for root, dirs, names in os.walk(plugin_dir):
        dirs[:] = [d for d in dirs if d not in {".git", "__pycache__"}]
        for name in names:
            files.append(Path(root) / name)
    return files


def _backup_plugin(plugin_dir: Path, backup_dir: Path) -> None:
    for path in _plugin_files(plugin_dir):
        relative = path.relative_to(plugin_dir)
        target = backup_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def _restore_plugin(plugin_dir: Path, backup_dir: Path) -> None:
    kept = {path.relative_to(backup_dir).as_posix() for path in _plugin_files(backup_dir)}
    for path in _plugin_files(plugin_dir):
        relative = path.relative_to(plugin_dir).as_posix()
        if relative not in kept and not _is_user_data(relative):
            try:
                path.unlink()
            except OSError:
                pass
    for path in _plugin_files(backup_dir):
        target = plugin_dir / path.relative_to(backup_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def install_archive(zip_path: str, plugin_dir: str) -> None:
    """Unpack a validated release zip into plugin_dir, rolling back if anything fails."""
    destination = Path(plugin_dir).resolve()
    if not destination.is_dir():
        raise ValueError(f"plugin folder is missing: {plugin_dir}")
    members = inspect_archive(zip_path)
    backup_dir = Path(tempfile.mkdtemp(prefix="killspots-backup-"))
    try:
        _backup_plugin(destination, backup_dir)
        try:
            with zipfile.ZipFile(zip_path) as archive:
                for info, relative in members:
                    target = (destination / relative).resolve()
                    if destination not in target.parents and target != destination:
                        raise ValueError(f"refusing to write outside the plugin folder: {relative}")
                    if _is_user_data(relative) and target.exists():
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as source, open(target, "wb") as out:
                        shutil.copyfileobj(source, out)
        except Exception:
            _restore_plugin(destination, backup_dir)
            raise
    finally:
        shutil.rmtree(backup_dir, ignore_errors=True)


def _shutting_down() -> bool:
    try:
        from config import config  # type: ignore
        return bool(getattr(config, "shutting_down", False))
    except Exception:
        return False


def _run_in_background(widget: tk.Misc, work, done, poll_ms: int = 200) -> None:
    results: queue.Queue = queue.Queue()

    def worker():
        try:
            results.put((work(), None))
        except Exception as error:
            results.put((None, error))

    def poll():
        if _shutting_down():
            return
        try:
            if not widget.winfo_exists():
                done(None, None)
                return
            result, error = results.get_nowait()
        except queue.Empty:
            try:
                widget.after(poll_ms, poll)
            except tk.TclError:
                done(None, None)
                return
            return
        except tk.TclError:
            done(None, None)
            return
        done(result, error)

    threading.Thread(target=worker, daemon=True, name="Kill Spots updater").start()
    widget.after(poll_ms, poll)


def window_is_topmost(window: tk.Misc) -> bool:
    try:
        value = window.attributes("-topmost")
    except (tk.TclError, AttributeError):
        return False
    if isinstance(value, str):
        return value.lower() in ("1", "true", "yes")
    return bool(value)


def _iter_toplevels(widget: tk.Misc):
    try:
        root = widget._root()
    except (tk.TclError, AttributeError):
        return
    stack = [root]
    seen = set()
    while stack:
        current = stack.pop()
        ident = str(current)
        if ident in seen:
            continue
        seen.add(ident)
        try:
            if current is root or isinstance(current, tk.Toplevel):
                yield current
            stack.extend(current.winfo_children())
        except tk.TclError:
            continue


def stacking_needed(owner: tk.Misc | None, window: tk.Misc | None = None) -> bool:
    """True when a child must join the always-on-top band to stay visible."""
    try:
        if owner is not None and window_is_topmost(owner.winfo_toplevel()):
            return True
    except tk.TclError:
        pass
    start = owner if owner is not None else window
    if start is None:
        return False
    for top in _iter_toplevels(start):
        if window is not None and top is window:
            continue
        try:
            if top.winfo_viewable() and window_is_topmost(top):
                return True
        except tk.TclError:
            continue
    return False


def dialog_parent(widget: tk.Misc, exclude: tk.Misc | None = None) -> tk.Misc:
    """The window a dialog should sit on, including EDMC Settings while it holds the grab."""
    try:
        grab = widget.grab_current()
        if grab is not None:
            top = grab.winfo_toplevel()
            if top is not exclude and top.winfo_viewable():
                return top
    except tk.TclError:
        pass
    try:
        top = widget.winfo_toplevel()
    except tk.TclError:
        return widget
    return widget if top is exclude else top


def apply_stacking(window: tk.Misc, owner: tk.Misc | None = None) -> tk.Misc:
    preferred = owner if owner is not None else window.master
    owner = dialog_parent(preferred, exclude=window)
    if owner is window:
        owner = window.master.winfo_toplevel()
        if owner is window:
            owner = window.master
    try:
        window.transient(owner)
    except tk.TclError:
        pass
    needed = stacking_needed(owner, window)
    try:
        mapped = bool(window.winfo_ismapped())
        # Some window managers ignore -topmost after the window is already mapped.
        if mapped and needed and not window_is_topmost(window):
            window.withdraw()
            window.attributes("-topmost", True)
            window.deiconify()
        else:
            window.attributes("-topmost", needed)
    except tk.TclError:
        pass
    window._killspots_owner = owner
    return owner


def raise_window(window: tk.Misc, owner: tk.Misc | None = None, focus: bool = False) -> tk.Misc:
    owner = apply_stacking(window, owner or getattr(window, "_killspots_owner", None) or window.master)
    try:
        if not window.winfo_viewable():
            window.deiconify()
    except tk.TclError:
        return owner
    apply_stacking(window, owner)
    try:
        window.lift(owner)
    except tk.TclError:
        try:
            window.lift()
        except tk.TclError:
            return owner
    if focus:
        try:
            window.focus_force()
        except tk.TclError:
            try:
                window.focus_set()
            except tk.TclError:
                pass
    return owner


def keep_window_in_front(window: tk.Misc, owner: tk.Misc | None = None) -> None:
    if getattr(window, "_killspots_keep_front", False):
        return
    window._killspots_keep_front = True
    owner = owner or getattr(window, "_killspots_owner", None)

    def _raise(event=None):
        if event is not None and getattr(event, "widget", window) is not window:
            return
        if getattr(window, "_killspots_raising", False):
            return
        try:
            if window.winfo_exists() and window.winfo_viewable():
                window._killspots_raising = True
                try:
                    raise_window(window, owner)
                finally:
                    window._killspots_raising = False
        except tk.TclError:
            pass

    window.bind("<Map>", _raise, add="+")
    window.bind("<FocusIn>", _raise, add="+")
    jobs = [window.after_idle(_raise), window.after(120, _raise)]

    def _cancel(event=None):
        if event is not None and getattr(event, "widget", window) is not window:
            return
        for job in jobs:
            try:
                window.after_cancel(job)
            except tk.TclError:
                pass

    window.bind("<Destroy>", _cancel, add="+")


def _dialog(parent: tk.Misc, title: str, message: str, buttons: list[tuple[str, object]]) -> object:
    owner = dialog_parent(parent)
    window = tk.Toplevel(owner)
    window.withdraw()
    window.title(title)
    window.resizable(False, False)
    window.transient(owner)
    result = [buttons[-1][1]]

    def close(value):
        result[0] = value
        window.destroy()

    body = ttk.Frame(window, padding=16)
    body.pack(fill=tk.BOTH, expand=True)
    if message.count("\n") < 16 and len(message) < 900:
        ttk.Label(body, text=message, justify=tk.LEFT, wraplength=440).pack(anchor=tk.W)
    else:
        text = tk.Text(body, wrap=tk.WORD, width=64, height=16, font="TkDefaultFont")
        text.insert("1.0", message)
        text.configure(state=tk.DISABLED)
        text.pack(fill=tk.BOTH, expand=True)
    row = ttk.Frame(body)
    row.pack(anchor=tk.E, pady=(16, 0))
    for label, value in buttons:
        ttk.Button(row, text=label, command=lambda v=value: close(v)).pack(side=tk.LEFT, padx=(8, 0))
    window.protocol("WM_DELETE_WINDOW", lambda: close(buttons[-1][1]))
    window.bind("<Escape>", lambda _event: close(buttons[-1][1]))
    window.update_idletasks()
    raise_window(window, owner, focus=True)
    keep_window_in_front(window, owner)
    window.wait_visibility()
    window.grab_set()
    window.focus_force()
    window.wait_window()
    return result[0]


def _ask_install(parent: tk.Misc, update: Update) -> bool:
    message = (
        f"New Kill Spots update available! ({update.version})\n"
        "If you choose to install it, EDMC will close so the new files can load."
    )
    if update.changelog:
        message += f"\n\n{update.changelog}"
    message += "\n\nInstall?"
    return bool(_dialog(parent, "Kill Spots", message, [("Install", True), ("Not now", False)]))


def _tell(parent: tk.Misc, message: str) -> None:
    _dialog(parent, "Kill Spots", message, [("OK", None)])


def _offer(parent: tk.Misc, update: Update, ask=None, tell=None, quit_app=None) -> None:
    ask = _ask_install if ask is None else ask
    tell = _tell if tell is None else tell
    if not ask(parent, update):
        return
    owner = dialog_parent(parent)
    waiting = tk.Toplevel(owner)
    waiting.title("Kill Spots")
    waiting.resizable(False, False)
    waiting.transient(owner)
    ttk.Label(waiting, text="Downloading and installing update, please wait…", padding=16).pack()
    waiting.update_idletasks()
    raise_window(waiting, owner, focus=True)
    keep_window_in_front(waiting, owner)

    def installed(_result, error):
        try:
            waiting.destroy()
        except tk.TclError:
            pass
        if error:
            logger.debug("Kill Spots update failed: %s", error)
            tell(parent, "Update failed. The previous files were left in place.")
            return
        tell(parent, "Update installed. EDMC will now close.")
        if quit_app:
            quit_app(parent)
            return
        parent.winfo_toplevel().event_generate("<<Quit>>")

    _run_in_background(parent, update.install, installed)


def check_for_update(parent: tk.Misc, installed_version: str, plugin_dir: str, finder=find_update) -> None:
    """Look for a newer release off the Tk thread. Failures stay silent."""
    global _checking
    if _checking:
        return
    _checking = True

    def finished(update, error):
        global _checking
        _checking = False
        if error or not update:
            if error:
                logger.debug("Kill Spots update check failed: %s", error)
            return
        try:
            if parent.winfo_exists():
                _offer(parent, update)
        except Exception as problem:
            logger.debug("Kill Spots update prompt failed: %s", problem)

    try:
        _run_in_background(parent, lambda: finder(installed_version, plugin_dir), finished)
    except Exception as error:
        _checking = False
        logger.debug("Kill Spots update check failed: %s", error)
