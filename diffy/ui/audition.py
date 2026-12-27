"""Three synchronized stages on the Nest's existing Tk pump."""

from __future__ import annotations

from collections import deque
import logging
import math
import time
import tkinter as tk

import numpy as np

from ..creature.species import SPECIES
from ..den.audition import CLUES, CLUE_NAMES, CUES, DURATION, WIDTH, HEIGHT, Response
from . import nest_theme as T, portraits

log = logging.getLogger("diffy.ui.audition")
TRAITS = {"que": "Swift dart · warm call", "piv": "Gentle peek · high call",
          "glim": "Wide arc · low call"}
MOVES = {"wave": "Waves", "peek": "Peeks", "dart": "Darts", "swoop": "Swoops"}
CALLS = {"wave": "chirp", "pause": "coo", "invite": "trill", "explore": "chirp"}


HINTS = {
    None: "Choose a cue for all three or click a sky to invite them.",
    "wave": "A wave for all three. Watch the timing of each reply.",
    "pause": "The pointer stops. Watch who leans in and who hangs back.",
    "invite": "One spark, three approaches. Click a sky to move the spark.",
    "explore": "Motion, a new star and a pattern. Which catches each eye?",
}


class Stage:
    def __init__(self, parent, key, nest, invite):
        u = nest._u
        self.key = key
        self.w, self.h = u(154), u(112)
        self.scale = self.w / WIDTH
        self.color = portraits.accent(key)
        self.canvas = c = tk.Canvas(parent, width=self.w, height=self.h, bg=T.C_BG,
                                    highlightthickness=0, bd=0, cursor="hand2")
        c.pack()
        c.bind("<Button-1>", lambda e: invite((e.x/self.scale, e.y/self.scale)))
        self.sky = portraits.scene(key, self.w, self.h, T.C_BG, body=False, orbit=False)
        self.idle = portraits.portrait(c, key, self.w, self.h, bg=T.C_BG)
        self.image = c.create_image(0, 0, anchor="nw", image=self.idle)
        self.trail = deque(maxlen=13)
        self.response = None

    def reset(self):
        self.response = None
        self.offset = 0.
        self.trail.clear()
        self.canvas.delete("cue")
        self.canvas.itemconfigure(self.image, image=self.idle)

    def start(self, cue, at, reduced):
        self.reset()
        r = self.response = Response(self.key, cue, at)
        self._render()
        if cue == "explore":
            for kind, point in CLUES.items():
                self._mark(kind, point, kind == r.clue and reduced)
        else:
            self._mark(cue, r.target, True)
        if not reduced:
            self._stimulus(0.)

    def _mark(self, kind, point, selected):
        c = self.canvas
        x, y = np.asarray(point) * self.scale
        radius = self.w * .064
        c.delete(kind)
        if selected:
            c.create_oval(x-radius, y-radius, x+radius, y+radius, outline=self.color,
                          width=max(1, self.w//100), tags=("cue", kind))
        glyph = {"motion": "»", "novelty": "✦", "pattern": "∴",
                 "wave": "∿", "pause": "Ⅱ"}.get(kind, "✧")
        c.create_text(x, y, text=glyph, fill="#FFFFFF", tags=("cue", kind),
                      font=("Segoe UI Symbol", -round(radius*1.55)))

    def _stimulus(self, elapsed):
        # All three skies see exactly the same movement, including the
        # approach to the pause. Motion ends on the simulated target.
        cue = self.response.cue
        if cue == "invite":
            return
        if cue == "explore":
            marker = "motion"
            offset = 22 * math.sin(3*math.pi*min(2., elapsed))
        elif cue == "wave":
            marker = cue
            offset = 75 * math.sin(5*math.pi*min(.8, elapsed))
        else:
            marker = cue
            offset = -120 * max(0., 1-elapsed/.3)
        if offset != self.offset:
            delta = self.scale * (offset - self.offset)
            dx, dy = (0, delta) if cue == "pause" else (delta, 0)
            self.canvas.move(marker, dx, dy)
            self.offset = offset

    def advance(self, elapsed):
        r = self.response
        self._stimulus(elapsed)
        before = r.steps
        r.advance(elapsed)
        if r.steps == before:
            return
        if not before and r.clue:
            self._mark(r.clue, r.target, True)
            if r.clue == "motion":
                self.canvas.move("motion", self.offset*self.scale, 0)
        self._render()

    def _render(self):
        body = self.response.sim.body
        x, y = body.center * self.scale
        rgb = portraits.paint_body(self.sky, self.key, body, self.scale)
        self.photo = portraits.photo(self.canvas, rgb)
        self.canvas.itemconfigure(self.image, image=self.photo)
        self.trail.append((x, y))
        self.canvas.delete("trail")
        for i, (tx, ty) in enumerate(list(self.trail)[:-5]):
            d = (i+1)*self.scale*.7
            self.canvas.create_oval(tx-d, ty-d, tx+d, ty+d, fill=self.color,
                                    outline="", tags=("trail", "cue"))


class Audition:
    def __init__(self, parent, nest, enabled):
        self.nest, self.bridge = nest, nest.bridge
        self.stages, self.hear, self.captions, self.buttons = {}, {}, {}, {}
        self.cue = None
        self.queue = []
        self.playing = None
        self.error = ""
        self.elapsed = 0.
        self.last = None
        self.reduced = nest._reduce_motion()
        u = nest._u

        def row():
            f = tk.Frame(parent, bg=T.C_BG)
            f.pack(fill="x", padx=u(14), pady=(0, u(7)))
            return f

        self.hint = nest._muted(parent, "", pady=(0, u(10)))
        cues = row()
        for cue, text in CUES.items():
            btn = nest._action(cues, text, lambda k=cue: self.play(k), height=32, width=94)
            btn.pack(side="left", expand=True, fill="x", padx=u(2))
            self.buttons[cue] = btn
        nest._action(cues, "Reset", self.reset, kind="quiet", width=66,
                     height=32).pack(side="right")
        grid = row()
        grid.columnconfigure((0, 1, 2), weight=1, uniform="cast")
        for i, (key, spec) in enumerate(SPECIES.items()):
            card = tk.Frame(grid, bg=T.C_BG)
            card.grid(row=0, column=i, sticky="nsew", padx=u(3))
            self.stages[key] = Stage(card, key, nest, lambda at: self.play("invite", at))
            name = tk.Frame(card, bg=T.C_BG)
            name.pack(fill="x", pady=(u(3), 0))
            tk.Label(name, text=spec["name"], fg=portraits.accent(key),
                     font=nest._f(13, "semi"), bg=T.C_BG).pack(side="left")
            btn = nest._action(name, "Hear", lambda k=key: self.listen(k),
                               width=60, height=27, size=12)
            btn.pack(side="right")
            self.hear[key] = btn
            tk.Label(card, text=TRAITS[key], font=nest._f(9), bg=T.C_BG, anchor="w",
                     fg=T.C_MUTED).pack(fill="x")
            caption = tk.Label(card, font=nest._f(9, "semi"), bg=T.C_BG, anchor="w",
                               fg=T.C_TEXT)
            caption.pack(fill="x")
            self.captions[key] = caption
            if enabled:
                btn = nest._action(card, f"Try {spec['name']}", lambda k=key: nest._try_form(k),
                                   height=32)
                btn.pack(fill="x", pady=(u(5), 0))
                nest._w["forms"][key] = btn
        sound = row()
        self.voice = nest._action(sound, "", self.toggle, width=110, height=32)
        self.voice.pack(side="left")
        self.all = nest._action(sound, "Hear all", self.listen, width=84, height=32)
        self.all.pack(side="left", padx=u(6))
        self.note = tk.Label(sound, bg=T.C_BG, fg=T.C_MUTED, font=nest._f(9),
                             anchor="w", wraplength=u(274), justify="left")
        self.note.pack(side="left", fill="x", expand=True)
        self.reset()

    def stop(self):
        self.queue.clear()
        self.playing = None
        self.bridge.stop_audition()

    def reset(self):
        self.stop()
        self.cue = self.last = None
        self.error = ""
        for stage in self.stages.values():
            stage.reset()
        self.sync()

    def toggle(self):
        self.stop()
        self.bridge.toggle_voice()
        self.error = ""
        self.sync()

    def play(self, cue, at=None):
        self.stop()
        self.cue = cue
        self.error = ""
        self.reduced = self.nest._reduce_motion()
        try:
            for stage in self.stages.values():
                stage.start(cue, at, self.reduced)
        except Exception:
            self._failed()
            return
        self.elapsed = 0.
        self.last = time.perf_counter()
        if not self.bridge.audition_hold():
            self.queue = [(s.response.delay, key, CALLS[cue]) for key, s in self.stages.items()]
        self.sync()

    def listen(self, key=None):
        self.stop()
        self.error = self.bridge.audition_hold()
        if not self.error:
            keys = (key,) if key else SPECIES
            self.queue = [(self.elapsed+i*.85, k, "coo") for i, k in enumerate(keys)]
            self.last = time.perf_counter()
            self._sound()
        self.sync()

    def _sound(self):
        if self.playing and self.elapsed >= self.until:
            self.playing = None
        if self.queue and self.elapsed >= self.queue[0][0]:
            _, key, kind = self.queue.pop(0)
            self.error = self.bridge.audition_call(key, kind)
            if self.error:
                self.stop()
            else:
                self.playing = key
                self.until = self.elapsed + .68

    def sync(self):
        self.hint.configure(text="Demo · " + HINTS[self.cue])
        hold = self.bridge.audition_hold()
        if hold and (self.queue or self.playing):
            self.stop()
        on = self.bridge.get("voice.enabled", False)
        self.voice.display(text="Voice on" if on else "Enable voice", active=on)
        hint = f"Listening to {self.playing.title()}" if self.playing else "Cues include calls · Hear all plays in order"
        if not on and not self.error:
            hint = "Voice is off for the demo and desktop"
        elif hold:
            hint = hold
        self.note.configure(text=self.error or hint)
        for cue, btn in self.buttons.items():
            btn.display(active=cue == self.cue)
        for key, stage in self.stages.items():
            self.hear[key].display(active=self.playing == key)
            r = stage.response
            delay = f"{SPECIES[key]['reaction_s']:g} s"
            if not r:
                label = f"Responds in {delay}"
            elif not self.reduced and self.elapsed < r.delay:
                label = f"Waiting · {delay}"
            else:
                label = f"{CLUE_NAMES.get(r.clue) or MOVES[r.action]} · {delay}"
            self.captions[key].configure(text=label)

    def _failed(self):
        log.exception("Comparison unavailable")
        self.reset()
        self.error = "Demo unavailable. Try again."
        self.sync()

    def tick(self, now):
        if self.last is None or now-self.last < 1/30:
            return
        # Bound catch-up work after a slow frame or a sleeping machine.
        previous = self.elapsed
        self.elapsed += min(.1, now-self.last)
        self.last = now
        try:
            before = (self.playing, len(self.queue))
            if self.playing or self.queue:
                if self.bridge.audition_hold():
                    self.stop()
                else:
                    self._sound()
            moving = self.cue and not self.reduced and self.elapsed <= DURATION+.1
            if moving:
                for stage in self.stages.values():
                    stage.advance(self.elapsed)
            responding = moving and any(previous < s.response.delay <= self.elapsed
                                        for s in self.stages.values())
            if before != (self.playing, len(self.queue)) or responding:
                self.sync()
            if not moving and not self.playing and not self.queue:
                self.last = None
        except Exception:
            self._failed()

