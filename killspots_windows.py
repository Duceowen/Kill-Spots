"""Keep Kill Spots popups in front of the window that launched them.

A normal window cannot stay above an always-on-top window, even with
transient() and lift(). Join that band only while it is needed.
"""
from __future__ import annotations

import tkinter as tk


def window_is_topmost(window: tk.Misc) -> bool:
    try:
        value = window.attributes("-topmost")
    except (tk.TclError, AttributeError):
        try:
            value = window.tk.call("wm", "attributes", str(window), "-topmost")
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
    """The window a popup should sit on, including EDMC Settings while it holds the grab."""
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


def _set_topmost(window: tk.Misc, needed: bool) -> None:
    try:
        mapped = bool(window.winfo_ismapped())
        if mapped and window_is_topmost(window) != needed:
            window.withdraw()
            window.attributes("-topmost", needed)
            window.deiconify()
        else:
            window.attributes("-topmost", needed)
    except tk.TclError:
        try:
            window.tk.call("wm", "attributes", str(window), "-topmost", "1" if needed else "0")
        except tk.TclError:
            pass


class temporary_topmost:
    """Pin `owner` for a native menu or dropdown, then restore its previous state."""

    def __init__(self, owner: tk.Misc):
        self.owner = dialog_parent(owner)
        self.previous = window_is_topmost(self.owner)
        self.changed = False

    def __enter__(self):
        if stacking_needed(self.owner) and not self.previous:
            try:
                _set_topmost(self.owner, True)
                self.owner.update_idletasks()
                self.owner.lift()
                self.changed = True
            except tk.TclError:
                pass
        try:
            self.owner.lift()
        except tk.TclError:
            pass
        return self.owner

    def __exit__(self, *_exc):
        try:
            if self.owner.winfo_exists():
                if self.changed:
                    _set_topmost(self.owner, self.previous)
                self.owner.lift()
        except tk.TclError:
            pass
        return False


def popup_menu(menu: tk.Menu, x: int, y: int, owner: tk.Misc) -> None:
    """Post a menu above always-on-top windows and release its grab afterwards."""
    pin = temporary_topmost(owner)
    pin.__enter__()

    def release(event=None):
        if event is not None and getattr(event, "widget", menu) is not menu:
            return
        if getattr(menu, "_killspots_released", False):
            return
        menu._killspots_released = True
        try:
            menu.grab_release()
        except tk.TclError:
            pass
        pin.__exit__(None, None, None)

    menu._killspots_released = False
    menu.bind("<Unmap>", release, add="+")
    try:
        menu.tk_popup(x, y)
    finally:
        try:
            mapped = bool(menu.winfo_ismapped())
        except tk.TclError:
            mapped = False
        if not mapped:
            release()


def keep_menu_in_front(widget: tk.Misc, menu: tk.Menu) -> None:
    """Wrap Menu.post / tk_popup so a context menu stays in front while open."""
    if getattr(menu, "_killspots_kept", False):
        return
    menu._killspots_kept = True
    original_post = menu.post
    original_popup = menu.tk_popup
    held = {"pin": None}

    def release(event=None):
        if event is not None and getattr(event, "widget", menu) is not menu:
            return
        pin = held["pin"]
        held["pin"] = None
        if pin is not None:
            pin.__exit__(None, None, None)

    def arm():
        if held["pin"] is None:
            held["pin"] = temporary_topmost(widget)
            held["pin"].__enter__()

    def post(x, y):
        arm()
        return original_post(x, y)

    def tk_popup(x, y, entry=""):
        arm()
        try:
            return original_popup(x, y, entry)
        finally:
            try:
                mapped = bool(menu.winfo_ismapped())
            except tk.TclError:
                mapped = False
            if not mapped:
                release()

    menu.bind("<Unmap>", release, add="+")
    menu.post = post
    menu.tk_popup = tk_popup


def keep_combobox_in_front(combo: tk.Misc) -> None:
    """Raise a Combobox dropdown above always-on-top windows while it is open."""
    if getattr(combo, "_killspots_kept", False):
        return
    combo._killspots_kept = True
    state = {"pin": None, "job": None}

    def popdown():
        try:
            return combo.tk.call("ttk::combobox::PopdownWindow", combo)
        except tk.TclError:
            return None

    def mapped():
        name = popdown()
        if not name:
            return False
        try:
            return bool(int(combo.tk.call("winfo", "ismapped", name)))
        except (tk.TclError, ValueError):
            return False

    def raise_popdown():
        name = popdown()
        if not name:
            return
        owner = dialog_parent(combo)
        if stacking_needed(owner):
            _set_topmost_path(combo, name, True)
        try:
            combo.tk.call("raise", name)
        except tk.TclError:
            pass

    def stop():
        if state["job"] is not None:
            try:
                combo.after_cancel(state["job"])
            except tk.TclError:
                pass
            state["job"] = None
        pin = state["pin"]
        state["pin"] = None
        if pin is not None:
            pin.__exit__(None, None, None)

    def poll():
        state["job"] = None
        if mapped():
            raise_popdown()
            state["job"] = combo.after(50, poll)
        else:
            stop()

    def start(_event=None):
        if state["pin"] is None:
            state["pin"] = temporary_topmost(combo)
            state["pin"].__enter__()
        if state["job"] is None:
            state["job"] = combo.after(20, poll)

    combo.bind("<Button-1>", start, add="+")
    combo.bind("<Down>", start, add="+")
    combo.bind("<KeyPress-space>", start, add="+")
    combo.bind("<<ComboboxSelected>>", lambda _event: combo.after(20, poll), add="+")
    combo.bind("<Destroy>", lambda _event: stop(), add="+")


def _set_topmost_path(widget: tk.Misc, path: str, needed: bool) -> None:
    try:
        widget.tk.call("wm", "attributes", path, "-topmost", "1" if needed else "0")
    except tk.TclError:
        pass
