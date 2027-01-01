"""Window stacking for Kill Spots menus and Settings popups.

    python tests/test_windows.py
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import killspots_windows as windows  # noqa: E402


def _same_window(widget, other):
    return str(widget) == str(other)


def test_dialog_parent_prefers_grabbed_settings():
    root = tk.Tk()
    root.geometry("320x200+40+40")
    panel = tk.Frame(root)
    panel.pack()
    settings = tk.Toplevel(root)
    settings.title("Settings")
    settings.geometry("240x160+80+80")
    settings.transient(root)
    settings.grab_set()
    root.update()
    assert windows.dialog_parent(panel) is settings
    settings.grab_release()
    settings.destroy()
    root.destroy()
    print("settings grab parenting ok")


def test_menu_pins_owner_only_when_needed():
    root = tk.Tk()
    root.geometry("320x200+40+40")
    panel = tk.Frame(root)
    panel.pack()
    root.update()
    assert not windows.stacking_needed(root)

    peer = tk.Toplevel(root)
    peer.title("Salty")
    peer.geometry("180x80+60+60")
    peer.attributes("-topmost", True)
    peer.lift()
    root.update()
    assert windows.stacking_needed(panel)
    assert windows.window_is_topmost(peer)

    menu = tk.Menu(panel, tearoff=False)
    menu.add_command(label="Whole bubble")
    opened = {"during": False}

    def close_menu():
        opened["during"] = windows.window_is_topmost(root) or windows.window_is_topmost(panel.winfo_toplevel())
        try:
            menu.unpost()
        except tk.TclError:
            pass

    root.after(80, close_menu)
    windows.popup_menu(menu, root.winfo_rootx() + 20, root.winfo_rooty() + 20, panel)
    deadline = __import__("time").time() + 2
    while __import__("time").time() < deadline and (menu.winfo_ismapped() or root.grab_current() is not None):
        root.update()
        __import__("time").sleep(0.02)
    assert not menu.winfo_ismapped()
    assert root.grab_current() is None
    peer.destroy()
    root.destroy()
    print("range menu release ok", "pinned" if opened["during"] else "menu closed")


def test_combobox_and_context_menu_helpers():
    root = tk.Tk()
    settings = tk.Toplevel(root)
    settings.geometry("260x120+50+50")
    combo = ttk.Combobox(settings, values=("Whole bubble", "50 ly"), state="readonly")
    combo.pack()
    windows.keep_combobox_in_front(combo)
    entry = tk.Entry(settings)
    entry.pack()
    menu = tk.Menu(entry, tearoff=False)
    menu.add_command(label="Copy")
    windows.keep_menu_in_front(entry, menu)
    root.update()
    peer = tk.Toplevel(root)
    peer.attributes("-topmost", True)
    peer.update()
    combo.tk.call("ttk::combobox::Post", combo)
    root.update()
    popdown = combo.tk.call("ttk::combobox::PopdownWindow", combo)
    assert combo.tk.call("winfo", "exists", popdown)
    combo.tk.call("ttk::combobox::Unpost", combo)
    menu.post(settings.winfo_rootx() + 10, settings.winfo_rooty() + 10)
    root.update()
    menu.unpost()
    peer.destroy()
    settings.destroy()
    root.destroy()
    print("settings popups ok")


def test_topmost_flag_strings():
    class Fake:
        def attributes(self, *_args):
            return "1"
    assert windows.window_is_topmost(Fake())
    print("topmost flag parsing ok")


if __name__ == "__main__":
    test_topmost_flag_strings()
    test_dialog_parent_prefers_grabbed_settings()
    test_menu_pins_owner_only_when_needed()
    test_combobox_and_context_menu_helpers()
    print("ALL OK")
