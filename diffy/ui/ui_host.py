"""UIHost — one Tk root, one event pump, many companion windows.

Diffy's main thread owns everything; there is no second Tk mainloop.
UIHost lazily creates the single (withdrawn) tk.Tk root that Trail
Studio and The Nest share, and pumps it from DiffyApp's loop:

    for each registered client: client._ui_tick(now)
    root.update_idletasks(); root.update()          # exactly once

Clients (TrailStudio, ControlNest) implement:

    _ui_tick(now)   — cheap periodic work while the window is open
    _tk_died()      — mark state after a TclError (window went away)
    hwnd()          — top-level HWND for own-window spatial exclusion
    is_open         — truthy while the client has a live window
    close_window()  — teardown on app shutdown
"""

from __future__ import annotations

import logging

log = logging.getLogger("diffy.ui.host")


class UIHost:
    """Owns the shared Tk root and coordinates companion UI windows."""

    def __init__(self):
        self.root = None            # tk.Tk | None — created on first need
        self._clients: list = []

    # ------------------------------------------------------------ root
    def acquire_root(self):
        """Return the shared Tk root, creating (and hiding) it once."""
        if self.root is None:
            import tkinter as tk
            self.root = tk.Tk()
            self.root.withdraw()
            try:
                from ..icons import icon_path
                ico = icon_path()
                if ico:
                    # -default: every Toplevel and dialog on this root
                    # inherits the app icon.
                    self.root.iconbitmap(default=ico)
            except Exception as e:
                log.debug("UI host default icon: %s", e)
            try:
                # One CosmoTech ttk theme for every surface, installed
                # before the first Toplevel — no per-window fragments,
                # no first-open-wins theme race.
                from .cosmotech import install
                install(self.root)
            except Exception as e:
                log.debug("UI host CosmoTech theme: %s", e)
            log.info("UI host Tk root created")
        return self.root

    @property
    def has_root(self) -> bool:
        return self.root is not None

    # --------------------------------------------------------- clients
    def register(self, client) -> None:
        if client not in self._clients:
            self._clients.append(client)

    def unregister(self, client) -> None:
        try:
            self._clients.remove(client)
        except ValueError:
            pass

    def any_open(self) -> bool:
        return any(getattr(c, "is_open", False) for c in self._clients)

    def owned_hwnds(self) -> tuple:
        """Live top-level HWNDs of our UI surfaces — fed to the spatial
        observer so Diffy never treats its own windows as obstacles."""
        out = []
        for c in self._clients:
            if not getattr(c, "is_open", False):
                continue
            try:
                h = c.hwnd()
            except Exception:
                h = 0
            if h:
                out.append(int(h))
        return tuple(out)

    # ------------------------------------------------------------ pump
    def pump(self, now: float) -> None:
        """One non-blocking UI cycle — called from the app's frame loop."""
        if self.root is None or not self.any_open():
            return
        for c in list(self._clients):
            if not getattr(c, "is_open", False):
                continue
            try:
                c._ui_tick(now)
            except Exception as e:
                _mark_dead(c)
                log.warning("UI client tick failed: %s", e)
        try:
            self.root.update_idletasks()
            self.root.update()
        except Exception:
            # The root or a toplevel vanished mid-pump (destroy during a
            # callback). Mark every client dead; the next open rebuilds.
            for c in self._clients:
                _mark_dead(c)

    # -------------------------------------------------------- shutdown
    def shutdown(self) -> None:
        for c in list(self._clients):
            try:
                c.close_window()
            except Exception:
                pass
        if self.root is not None:
            try:
                # ttk keeps its artwork for the lifetime of the interpreter.
                # Release it here, before deferred GC can run on a worker.
                getattr(self.root, "_nest_sliders", {}).clear()
                self.root.destroy()
            except Exception:
                pass
            self.root = None


def _mark_dead(client) -> None:
    try:
        client._tk_died()
    except Exception:
        pass
