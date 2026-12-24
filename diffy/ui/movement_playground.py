"""The Nest's disposable practice stage, pumped by the existing UI host."""
from __future__ import annotations

import tkinter as tk

import numpy as np

from ..playground import LESSONS, Rehearsal
from ..render.rasterizer import Rasterizer
from ..render.theme import rgb01_to_hex
from . import nest_theme as T
from .trail_studio import _rgb_to_photoimage


class MovementPlayground(tk.Frame):
    FRAME_S = 1 / 30
    MAX_STEPS = 8

    def __init__(self, master, *, scale=1.0, theme="cosmos"):
        super().__init__(master, bg=T.C_BG)
        self.scale = scale
        self.session = Rehearsal()
        self.paused = False
        self._last_tick = None
        self._last_draw = None
        self._accumulator = 0.0
        self._photo = None
        self._dirty = True
        self._size = max(160, int(336 * scale) // 4 * 4)
        self._height = int(self._size * 0.66)
        self._raster = Rasterizer(self._size, theme=theme, trail=False, res_scale=2)
        self._frame = np.zeros((self._size, self._size, 4), dtype=np.uint8)
        self._buttons = {}
        self._selectors = {}
        font = (T.FONT_MAIN, -max(10, int(12 * scale)))
        small = (T.FONT_MAIN, -max(10, int(11 * scale)))

        def label(text, color=T.C_MUTED):
            w = tk.Label(self, text=text, bg=T.C_BG, fg=color, font=font,
                         anchor="w", justify="left", wraplength=self._size)
            w.pack(fill="x", pady=(0, int(7 * scale)))
            return w

        label("A small stage for a shared language", T.C_ACCENT_HI)
        label("Practice creature · Playful intensity · nothing is saved")
        choices = tk.Frame(self, bg=T.C_BG)
        choices.pack(fill="x", pady=(0, int(8 * scale)))
        for i, lesson in enumerate(LESSONS):
            button = tk.Button(choices, text=lesson.title, font=small,
                               command=lambda key=lesson.key: self.select(key),
                               relief="flat", bd=0, padx=5, pady=5,
                               bg=T.C_CARD, fg=T.C_TEXT, activebackground=T.C_RAISED,
                               activeforeground=T.C_TEXT, highlightthickness=1,
                               highlightbackground=T.C_BORDER, highlightcolor=T.C_ACCENT)
            button.grid(row=i // 3, column=i % 3, sticky="ew", padx=2, pady=2)
            choices.columnconfigure(i % 3, weight=1, uniform="lesson")
            self._selectors[lesson.key] = button
        self.instruction = label("", T.C_TEXT)
        self.instruction.configure(height=2)
        self.canvas = tk.Canvas(self, width=self._size, height=self._height,
                                bg=T.C_PANEL, bd=0, highlightthickness=1,
                                highlightbackground=T.C_BORDER, cursor="crosshair")
        self.canvas.pack(pady=(0, int(6 * scale)))
        self.canvas.bind("<Motion>", self._motion)
        self.canvas.bind("<Leave>", lambda _e: self.session.set_hand(None))
        self.canvas.bind("<Button-1>", self._press)
        self.canvas.bind("<ButtonRelease-1>",
                         lambda _e: self.session.set_button(False))
        self.canvas.bind("<Escape>", lambda _e: self.pause())
        self.canvas.configure(takefocus=1)
        controls = tk.Frame(self, bg=T.C_BG)
        controls.pack(fill="x", pady=(0, int(8 * scale)))
        for key, title, command in (
                ("demo", "Watch", lambda: self.start("demo")),
                ("practice", "Try it", lambda: self.start("practice")),
                ("pause", "Pause", self.pause),
                ("reset", "Reset", self.reset)):
            button = tk.Button(controls, text=title, command=command, font=font,
                               relief="flat", bg=T.C_CARD, fg=T.C_TEXT,
                               activebackground=T.C_RAISED, activeforeground=T.C_TEXT,
                               highlightcolor=T.C_ACCENT, bd=0, pady=5)
            button.pack(side="left", fill="x", expand=True, padx=2)
            self._buttons[key] = button
        self.progress = label("", T.C_CYAN)
        self.feedback = label("", T.C_TEXT)
        self.feedback.configure(height=2)
        self.hint = label("")
        self.response = label("")
        label("On the desktop: enable Playful interactions. Duets and After you need Playful or Interactive intensity. Take it somewhere uses the button like a real carry. A busy or frightened creature may answer quietly or decline.")
        self.select("duet")

    def select(self, key):
        self.session.reset(key)
        self._restart_clock()
        for name, widget in self._selectors.items():
            widget.configure(bg=T.C_ACCENT if name == key else T.C_CARD)
        self.instruction.configure(text=self.session.lesson.instruction)
        self.hint.configure(text=self.session.lesson.hint)
        self.response.configure(text="Look for: " + self.session.lesson.response)
        self._draw()

    def _restart_clock(self):
        self.paused = False
        self._last_tick = self._last_draw = None
        self._accumulator = 0.0
        self._raster.trail.clear()
        self._buttons["pause"].configure(text="Pause")

    def start(self, mode):
        self.session.reset(mode=mode)
        self._restart_clock()
        self._draw()

    def reset(self):
        self.select(self.session.lesson.key)

    def pause(self):
        if self.session.mode == "ready" or self.session.finished:
            return "break"
        self.paused = not self.paused
        self.session.set_hand(None)
        self._last_tick = None
        self._accumulator = 0.0
        self._buttons["pause"].configure(text="Resume" if self.paused else "Pause")
        self._draw()
        return "break"

    def _transform(self):
        # Identical transform for input, annotations and creature pixels.
        k = self._size / self.session.WIDTH
        return k, (self._height - self.session.HEIGHT * k) / 2

    def _press(self, _event):
        self.canvas.focus_set()
        if self.session.lesson.touch:
            self.session.set_button(True)

    def _motion(self, event):
        if self.paused:
            return
        k, y = self._transform()
        self.session.set_hand((event.x / k, (event.y - y) / k))

    def tick(self, now):
        if self._last_tick is None:
            self._last_tick = now
        elapsed = max(0.0, now - self._last_tick)
        self._last_tick = now
        if not self.paused and self.session.mode != "ready" and not self.session.finished:
            # A stalled UI never runs seconds of simulation in one frame.
            self._accumulator = min(self._accumulator + elapsed, self.MAX_STEPS * Rehearsal.DT)
            steps = int((self._accumulator + 1e-10) / Rehearsal.DT)
            if steps:
                self.session.advance(steps)
                self._accumulator -= steps * Rehearsal.DT
                self._dirty = True
        if self._last_draw is None or now - self._last_draw >= self.FRAME_S:
            self._last_draw = now
            if self._dirty:
                self._draw()

    def _draw(self):
        self._dirty = False
        s = self.session
        k, oy = self._transform()
        snap = s.sim.snapshot()
        snap["pos"] = snap["pos"] * k + (0, oy)
        snap["center"] = snap["center"] * k + (0, oy)
        snap["radius"] *= k
        snap["vel"] *= k
        snap["somatic"] = dict(snap["somatic"])
        if snap["somatic"]["cursor_pos"] is not None:
            snap["somatic"]["cursor_pos"] = snap["somatic"]["cursor_pos"] * k + (0, oy)
        self._raster.render(self._frame, snap, (0, 0), dt=self.FRAME_S)
        frame = self._frame[:self._height]
        alpha = frame[..., 3:4].astype(float) / 255
        background = np.array(T.hex_to_rgb255(T.C_PANEL))
        rgb = frame[..., [2, 1, 0]].astype(float) + background * (1 - alpha)
        self._photo = _rgb_to_photoimage(np.clip(rgb, 0, 255).astype(np.uint8))
        c = self.canvas
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self._photo)

        def line(points, color, **kwargs):
            if len(points) > 1:
                coords = [v for p in points for v in (p[0] * k, p[1] * k + oy)]
                c.create_line(*coords, fill=color, **kwargs)

        # The glass blooms normally live on a different desktop surface.
        # Here the actual book's light envelope supplies the practice mark.
        for bloom in snap["glass"]["blooms"]:
            if bloom.get("form") == "trace" and bloom.get("points") is not None:
                # The ghost of a traded line, drawn as its contour.
                pts = bloom["points"]
                color = T.mix_hex(T.C_PANEL,
                                  rgb01_to_hex(bloom["rgb"]),
                                  min(1.0, bloom["alpha"] * 2.2))
                line(pts, color, width=max(1, int(self.scale)), smooth=True)
                continue
            if bloom.get("form") == "constellation" and \
                    bloom.get("points") is not None:
                # A dream's asterism — filament then star knots.
                pts = bloom["points"]
                color = T.mix_hex(T.C_PANEL,
                                  rgb01_to_hex(bloom["rgb"]),
                                  min(1.0, bloom["alpha"] * 2.2))
                line(pts, color, width=1)
                dot = 2.0 * self.scale
                for p in pts:
                    px, py = p[0] * k, p[1] * k + oy
                    c.create_oval(px - dot, py - dot, px + dot, py + dot,
                                  fill=color, outline="")
                continue
            x, y, radius = bloom["x"] * k, bloom["y"] * k + oy, bloom["radius"] * k
            color = T.mix_hex(T.C_PANEL, "#FFD787", bloom["alpha"])
            c.create_oval(x-radius, y-radius, x+radius, y+radius, outline=color,
                          width=2 if s.sim.glass.shared_target() is not None else 1)
            if bloom.get("pointed"):
                # the shown mark beckons — a dashed halo over its own
                # shimmer, so the hand can see which light to circle
                halo = radius + 6.0 * self.scale
                c.create_oval(x-halo, y-halo, x+halo, y+halo,
                              outline=color, width=1, dash=(2, 4))
        if not s.answered:
            line(s.guide(), T.C_BORDER, dash=(3, 5), width=1)
        line(s.trace, T.C_MUTED, width=1)
        line(s.flight, T.C_CYAN, width=max(1, int(self.scale)))
        if s.hand is not None:
            x, y = s.hand[0] * k, s.hand[1] * k + oy
            r = 3 * self.scale
            c.create_oval(x-r, y-r, x+r, y+r, fill=T.C_TEXT, outline="")
        caption = "EXAMPLE" if s.mode == "demo" else "YOUR HAND" if s.mode == "practice" else "PRACTICE STAGE"
        c.create_text(10, 10, text=caption, fill=T.C_MUTED, anchor="nw",
                      font=(T.FONT_MAIN, -max(9, int(10*self.scale))))
        self.progress.configure(text=("Invitation noticed" if s.recognized else "Offer an invitation") +
                                "  ·  " + ("Answer observed" if s.answered else "Waiting for an answer"))
        self.feedback.configure(text="Paused. Resume when you are ready." if self.paused else s.status)
