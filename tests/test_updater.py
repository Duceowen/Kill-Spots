"""Checks the Kill Spots updater without EDMC.

    python tests/test_updater.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import tkinter as tk
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import killspots_updater as updater  # noqa: E402


def write_zip(path, files, prefix=""):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(prefix + name, data)


PLUGIN_FILES = {
    "load.py": b"# plugin\n",
    "killspots_core.py": b"# core\n",
    "killspots_hud.py": b"# hud\n",
    "README.md": b"notes\n",
}


def make_plugin(folder, extra=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in PLUGIN_FILES.items():
        (folder / name).write_bytes(b"old " + data)
    if extra:
        for name, data in extra.items():
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    return folder


def test_versions():
    assert updater.version_key("v1.4.0") == updater.version_key("1.4.0") == (1, 4, 0)
    assert updater.version_key("V1.10.0") > updater.version_key("1.9.9")
    assert updater.is_newer("v1.4.0", "1.3.0")
    assert not updater.is_newer("v1.4.0", "1.4.0")
    assert not updater.is_newer("1.4.0", "v1.4.1")
    assert updater.version_key("1.4.0") != updater.version_key("version")
    print("versions ok")


def test_notes_and_asset():
    notes = updater.plain_notes(
        "- **Servers recovering.** Wait.\n\n**Install or update:** close EDMC, unzip `Kill-Spots.zip`."
    )
    assert "Servers recovering" in notes and "Install or update" not in notes
    release = {
        "assets": [
            {"name": "notes.txt", "browser_download_url": "https://example.invalid/notes.txt"},
            {"name": "other.zip", "browser_download_url": "https://example.invalid/other.zip"},
            {"name": "Kill-Spots.zip", "browser_download_url": "https://github.com/Duceowen/Kill-Spots/releases/download/v1.4.0/Kill-Spots.zip"},
        ]
    }
    asset = updater.zip_asset(release)
    assert asset["name"] == "Kill-Spots.zip"
    assert asset["browser_download_url"].endswith("/Kill-Spots.zip")
    print("notes and asset ok")


def test_find_update_uses_latest_release():
    plugin = tempfile.mkdtemp()
    release = {
        "tag_name": "v1.5.0",
        "body": "- Something new.\n\n**Install or update:** unzip.",
        "assets": [{
            "name": "Kill-Spots.zip",
            "browser_download_url": "https://github.com/Duceowen/Kill-Spots/releases/download/v1.5.0/Kill-Spots.zip",
        }],
    }
    with patch.object(updater, "_get_json", return_value=release):
        found = updater.find_update("1.4.0", plugin)
        assert found and found.version == "1.5.0"
        assert found.download_url == release["assets"][0]["browser_download_url"]
        assert "Something new" in found.changelog
        assert updater.find_update("1.5.0", plugin) is None
        assert updater.find_update("v1.5.0", plugin) is None
    with patch.object(updater, "_get_json", side_effect=OSError("offline")):
        assert updater.find_update("1.4.0", plugin) is None
    print("find_update ok")


def test_extract_strips_top_folder_and_keeps_user_files():
    with tempfile.TemporaryDirectory() as tmp:
        plugin = make_plugin(Path(tmp) / "Kill-Spots", extra={
            "killspots-saved.json": b'{"keep": true}',
            "my-notes.cfg": b"mine",
            "custom.txt": b"leave me",
        })
        zip_path = Path(tmp) / "Kill-Spots.zip"
        write_zip(zip_path, {**PLUGIN_FILES, "killspots-saved.json": b"from zip", "killspots_updater.py": b"# updater\n"}, prefix="KillSpots/")
        updater.install_archive(str(zip_path), str(plugin))
        assert (plugin / "load.py").read_bytes() == PLUGIN_FILES["load.py"]
        assert not (plugin / "KillSpots").exists(), "files must land in the plugin folder, not nested"
        assert (plugin / "killspots_updater.py").read_bytes() == b"# updater\n"
        assert (plugin / "killspots-saved.json").read_bytes() == b'{"keep": true}'
        assert (plugin / "my-notes.cfg").read_bytes() == b"mine"
        assert (plugin / "custom.txt").read_bytes() == b"leave me"
    print("extract layout and user files ok")


def test_extract_flat_zip_into_megapack_folder():
    with tempfile.TemporaryDirectory() as tmp:
        plugin = make_plugin(Path(tmp) / "KillSpots")
        zip_path = Path(tmp) / "flat.zip"
        write_zip(zip_path, PLUGIN_FILES)
        updater.install_archive(str(zip_path), str(plugin))
        assert (plugin / "load.py").read_bytes() == PLUGIN_FILES["load.py"]
        assert (plugin / "killspots_core.py").exists()
    print("flat zip and KillSpots folder ok")


def test_rejects_bad_archives():
    with tempfile.TemporaryDirectory() as tmp:
        plugin = make_plugin(Path(tmp) / "plugin")
        before = (plugin / "load.py").read_bytes()
        slip = Path(tmp) / "slip.zip"
        with zipfile.ZipFile(slip, "w") as archive:
            archive.writestr("KillSpots/load.py", b"new")
            archive.writestr("KillSpots/killspots_core.py", b"new")
            archive.writestr("KillSpots/../../outside.py", b"nope")
        try:
            updater.install_archive(str(slip), str(plugin))
            raise AssertionError("zip slip should fail")
        except ValueError:
            pass
        assert (plugin / "load.py").read_bytes() == before
        assert not (Path(tmp) / "outside.py").exists()

        empty = Path(tmp) / "empty.zip"
        write_zip(empty, {"README.md": b"no plugin"})
        try:
            updater.install_archive(str(empty), str(plugin))
            raise AssertionError("zip without load.py should fail")
        except ValueError:
            pass
        junk = Path(tmp) / "junk.zip"
        junk.write_bytes(b"not a zip")
        try:
            updater.install_archive(str(junk), str(plugin))
            raise AssertionError("non-zip should fail")
        except ValueError:
            pass
        assert (plugin / "load.py").read_bytes() == before
    print("bad archives rejected ok")


def test_rollback_on_failure():
    with tempfile.TemporaryDirectory() as tmp:
        plugin = make_plugin(Path(tmp) / "plugin", extra={"custom.txt": b"leave me"})
        zip_path = Path(tmp) / "Kill-Spots.zip"
        write_zip(zip_path, PLUGIN_FILES, prefix="KillSpots/")
        original = {path.name: path.read_bytes() for path in plugin.iterdir() if path.is_file()}

        writes = {"n": 0}
        real_copy = updater.shutil.copyfileobj

        def flaky_copy(source, dest, *args, **kwargs):
            writes["n"] += 1
            if writes["n"] >= 2:
                raise OSError("disk full")
            return real_copy(source, dest, *args, **kwargs)

        with patch.object(updater.shutil, "copyfileobj", flaky_copy):
            try:
                updater.install_archive(str(zip_path), str(plugin))
                raise AssertionError("install should fail")
            except OSError:
                pass
        restored = {path.name: path.read_bytes() for path in plugin.iterdir() if path.is_file()}
        assert restored == original, restored
    print("rollback ok")


def test_check_is_silent_and_asks_first():
    root = tk.Tk()
    root.withdraw()
    asked = []
    installed = []

    class Fake(updater.Update):
        def install(self):
            installed.append(self.version)

    update = Fake("1.5.0", "notes", tempfile.mkdtemp(), "https://example.invalid/Kill-Spots.zip")

    def decline(parent, offered):
        asked.append(offered.version)
        return False

    updater._checking = False
    with patch.object(updater, "_ask_install", decline), patch.object(updater, "_offer", wraps=updater._offer):
        updater.check_for_update(root, "1.4.0", update.plugin_dir, finder=lambda *_: update)
        deadline = time.time() + 3
        while time.time() < deadline and not asked:
            root.update()
            time.sleep(0.05)
        assert asked == ["1.5.0"], "the install prompt never appeared"
        assert installed == []

    told, quit_called = [], []

    def accept(parent, offered):
        asked.append("yes")
        return True

    def note(parent, message):
        told.append(message)

    updater._checking = False
    asked.clear()
    with patch.object(updater, "_ask_install", accept), patch.object(updater, "_tell", note):
        updater._offer(root, update, quit_app=lambda _parent: quit_called.append(True))
        deadline = time.time() + 3
        while time.time() < deadline and not quit_called:
            root.update()
            time.sleep(0.05)
        assert installed == ["1.5.0"]
        assert told == ["Update installed. EDMC will now close."]
        assert quit_called == [True]

    updater._checking = False
    updater.check_for_update(root, "1.4.0", update.plugin_dir, finder=lambda *_: (_ for _ in ()).throw(RuntimeError("boom")))
    deadline = time.time() + 3
    while time.time() < deadline and updater._checking:
        root.update()
        time.sleep(0.05)
    assert not updater._checking
    root.destroy()
    print("prompt and silent failure ok")


def test_live_github_release():
    plugin = tempfile.mkdtemp()
    latest = None
    last_error = None
    for attempt in range(3):
        try:
            latest = updater.find_update("0.0.1", plugin)
            if latest:
                break
            updater._get_json(updater.LATEST_URL, 10)
        except Exception as error:
            last_error = error
        time.sleep(2)
    assert latest, f"GitHub should report a Kill Spots release newer than 0.0.1 ({last_error})"
    assert latest.download_url.startswith("https://")
    assert "Kill-Spots.zip" in latest.download_url or latest.download_url.endswith(".zip")
    installed = Path(__file__).resolve().parent.parent.joinpath("load.py").read_text(encoding="utf-8")
    version = next(line.split("=", 1)[1].strip().strip('"') for line in installed.splitlines() if line.startswith("__version__"))
    current = updater.find_update(version, plugin)
    if latest.version == version or not updater.is_newer(latest.version, version):
        assert current is None
    print("live GitHub:", latest.version, latest.download_url)

    handle, zip_path = tempfile.mkstemp(suffix=".zip")
    os.close(handle)
    try:
        Path(zip_path).write_bytes(updater._request(latest.download_url, 60))
        members = updater.inspect_archive(zip_path)
        names = {relative for _, relative in members}
        assert "load.py" in names and "killspots_core.py" in names
        with tempfile.TemporaryDirectory() as tmp:
            plugin_dir = make_plugin(Path(tmp) / "KillSpots")
            updater.install_archive(zip_path, str(plugin_dir))
            assert (plugin_dir / "load.py").is_file()
            assert not (plugin_dir / "KillSpots" / "load.py").exists()
    finally:
        os.remove(zip_path)
    print("live zip extract ok")


def _same_window(widget, other):
    return str(widget) == str(other)


def test_update_prompt_stays_in_front():
    root = tk.Tk()
    root.geometry("320x200+40+40")
    panel = tk.Frame(root)
    panel.pack()
    root.update()

    window = tk.Toplevel(panel)
    window.withdraw()
    updater.raise_window(window, updater.dialog_parent(panel), focus=True)
    root.update()
    assert _same_window(window.transient(), root)
    assert not updater.window_is_topmost(window)

    peer = tk.Toplevel(root)
    peer.title("Salty")
    peer.geometry("180x80+60+60")
    peer.attributes("-topmost", True)
    peer.lift()
    root.update()
    updater.raise_window(window, root)
    root.update()
    assert updater.stacking_needed(root, window)
    assert updater.window_is_topmost(window), "prompt must join the always-on-top band when another window is topmost"

    settings = tk.Toplevel(root)
    settings.title("Settings")
    settings.geometry("240x160+80+80")
    settings.transient(root)
    settings.deiconify()
    settings.grab_set()
    root.update()
    assert updater.dialog_parent(panel) is settings
    prompt = tk.Toplevel(settings)
    prompt.withdraw()
    owner = updater.raise_window(prompt, updater.dialog_parent(panel), focus=True)
    root.update()
    assert owner is settings
    assert _same_window(prompt.transient(), settings)
    prompt.grab_set()
    updater.raise_window(prompt, focus=True)
    assert prompt.transient() != prompt

    prompt.destroy()
    settings.grab_release()
    settings.destroy()
    peer.destroy()
    window.destroy()
    root.destroy()
    print("update prompt stacking ok")


def test_plugin_app_starts_the_check():
    source = Path(__file__).resolve().parent.parent.joinpath("load.py").read_text(encoding="utf-8")
    assert '__version__ = "1.5.0"' in source and "VERSION = __version__" in source
    assert "killspots_updater.check_for_update" in source
    print("plugin wiring ok")


if __name__ == "__main__":
    test_versions()
    test_notes_and_asset()
    test_find_update_uses_latest_release()
    test_extract_strips_top_folder_and_keeps_user_files()
    test_extract_flat_zip_into_megapack_folder()
    test_rejects_bad_archives()
    test_rollback_on_failure()
    test_check_is_silent_and_asks_first()
    test_update_prompt_stays_in_front()
    test_plugin_app_starts_the_check()
    test_live_github_release()
    print("ALL OK")
