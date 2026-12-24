"""Stardust particle engine: platform-free expressive particles.

Pure CPU/numpy, no PIL, no capture. Renders premultiplied BGRA uint8
into a caller-provided subframe with the same invariant as
``impressions._over`` (0 <= rgb <= a). The pool is fixed-capacity SoA;
emission replaces the oldest trail particles first and never residue
anchors. All randomness flows from one seeded rng so behaviour is
deterministic given a seed.
"""

from __future__ import annotations

from collections import OrderedDict, deque
import math
from time import perf_counter as _perf

import numpy as np

from .profiles import PROFILES, SHAPE_IDS, emotion_id
from .settings import QUALITY_CAPS, normalize_stardust

KIND_TRAIL, KIND_BURST, KIND_RESIDUE, KIND_CONST, KIND_SELF = range(5)
MAX_RESIDUE = 4
MAX_CONSTEL = 2
SELF_GAP_S = 45.0
SELF_P = 0.35
XFADE_S = 0.6
STOP_DECEL = 1800.0
STOP_CD_S = 0.4
DASH_SPEED = 700.0
GENTLE_SPEED = 120.0
PAUSE_S = 0.5
CONST_LIFE_S = 5.0
CONST_LINK_MAX = 700.0
_FADE_IN = 0.08
# uniform sprite canvas per res-scale; bigger kernels take the
# per-sprite slice path
KMAX_RS = {1: 23, 2: 13, 3: 9}


def _norm_xy(rel):
    d = np.hypot(rel[..., 0], rel[..., 1])
    d = np.maximum(d, 1.0)
    return rel[..., 0] / d, rel[..., 1] / d


class StardustEngine:
    """Fixed-capacity expressive particle engine."""

    def __init__(self, settings_provider, seed=None):
        self._provider = settings_provider
        self._cfg = normalize_stardust(
            settings_provider() if callable(settings_provider)
            else settings_provider)
        self._rng = np.random.default_rng(seed)
        self._cap = int(QUALITY_CAPS.get(
            self._cfg["quality"], QUALITY_CAPS["balanced"]))
        n = max(QUALITY_CAPS.values())
        self._live = np.zeros(n, bool)
        self._pos = np.zeros((n, 2), np.float32)
        self._vel = np.zeros((n, 2), np.float32)
        self._home = np.zeros((n, 2), np.float32)   # orbit/gather anchor
        self._color = np.zeros((n, 3), np.float32)
        self._age = np.zeros(n, np.float32)
        self._life = np.zeros(n, np.float32)
        self._size = np.zeros(n, np.float32)
        self._rot = np.zeros(n, np.float32)
        self._spin = np.zeros(n, np.float32)
        self._alpha0 = np.zeros(n, np.float32)
        self._stretch = np.zeros(n, np.float32)     # >1 => streak
        self._phase = np.zeros(n, np.float32)       # noise / rhythm phase
        self._shape = np.zeros(n, np.int8)
        self._emotion = np.zeros(n, np.int8)
        self._kind = np.zeros(n, np.int8)
        self._anchor = np.full(n, -1, np.int16)     # residue cluster id
        # per-particle motion params (from profile at emit time)
        self._arad = np.zeros(n, np.float32)
        self._asw = np.zeros(n, np.float32)
        self._aturb = np.zeros(n, np.float32)
        self._adrift = np.zeros((n, 2), np.float32)
        self._agrav = np.zeros(n, np.float32)
        self._arhythm = np.zeros(n, np.float32)
        self._free = deque(range(self._cap))
        self._trail_fifo = deque()                  # oldest trail slots
        self._all_fifo = deque()                    # all spawns, oldest first
        self._residues = []                         # <= MAX_RESIDUE
        self._constels = []                         # <= MAX_CONSTEL
        self._res_cid = 0
        self._act_cur = "rest"
        self._act_prev = "rest"
        self._act_strength = 0.0
        self._xfade = 1.0                           # 0..1 prev -> cur
        self._prev_center = None
        self._prev_vel = None
        self._prev_t = None
        self._emit_frac = 0.0
        self._stop_cd = 0.0
        self._self_cd = -SELF_GAP_S
        self._emits = deque()                       # (t, n) last second
        self._emitted_n = 0
        self._render_ms = 0.0
        self._reduced = False
        self._suppress = False
        self._kernels = OrderedDict()
        self._krow = OrderedDict()
        self._acc = None
        self._acc_dirty = None
        self._offs = {}
        self._now = 0.0
        self._enabled_cache = self._cfg["enabled"]

    # ----------------------------------------------------------- settings

    def settings(self):
        raw = self._provider() if callable(self._provider) else self._provider
        self._cfg = normalize_stardust(raw)
        cap = int(QUALITY_CAPS.get(
            self._cfg["quality"], QUALITY_CAPS["balanced"]))
        if cap != self._cap:
            self._cap = cap
            self._live[cap:] = False
            self._free = deque(s for s in range(cap)
                               if not self._live[s])
        return self._cfg

    # ------------------------------------------------------------- pool

    def _kill(self, s):
        self._live[s] = False
        self._free.append(s)

    def _oldest_trail(self):
        while self._trail_fifo:
            s = self._trail_fifo.popleft()
            if self._live[s] and self._kind[s] == KIND_TRAIL:
                return s
        # fall back to the oldest non-residue particle
        while self._all_fifo:
            s = self._all_fifo.popleft()
            if self._live[s] and self._kind[s] != KIND_RESIDUE:
                return s
        return None

    def _emit(self, kind, shape, emotion, pos, vel, life, size, color,
              alpha0, *, stretch=1.0, spin=0.0, anchor=-1, home=None,
              prof=None):
        if self._free:
            s = self._free.popleft()
        else:
            s = self._oldest_trail()
            if s is None:
                return None
            # `s` is overwritten in place; it is already out of the
            # trail fifo and never a residue anchor.
        self._live[s] = True
        self._pos[s] = pos
        self._vel[s] = vel
        self._home[s] = pos if home is None else home
        self._color[s] = color
        self._age[s] = 0.0
        self._life[s] = life
        self._size[s] = size
        self._rot[s] = self._rng.random() * math.tau
        self._spin[s] = spin
        self._alpha0[s] = alpha0
        self._stretch[s] = stretch
        self._phase[s] = self._rng.random() * math.tau
        self._shape[s] = shape
        self._emotion[s] = emotion
        self._kind[s] = kind
        self._anchor[s] = anchor
        if prof is not None:
            self._arad[s] = prof.radial
            self._asw[s] = prof.swirl
            self._aturb[s] = prof.turbulence * (0.0 if self._reduced else 1.0)
            self._adrift[s] = prof.drift
            self._agrav[s] = prof.gravity
            self._arhythm[s] = prof.rhythm_hz
        else:
            self._arad[s] = self._asw[s] = self._aturb[s] = 0.0
            self._adrift[s] = 0.0
            self._agrav[s] = 0.0
            self._arhythm[s] = 0.0
        if kind == KIND_TRAIL:
            self._trail_fifo.append(s)
        self._all_fifo.append(s)
        self._emitted_n += 1
        return s

    def _palette(self, prof, emotion):
        pals = self._cfg["palettes"].get(emotion)
        if pals:
            return [tuple(int(c[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
                    for c in pals]
        if not self._cfg["color_mapping"]:
            try:
                from ..render.theme import THEMES
            except Exception:
                THEMES = None
            theme = THEMES.get("cosmos") if THEMES else None
            if theme:
                return [theme["spark"], theme["core"], theme["spark"]]
        return prof.palette

    def _pick(self, seq):
        return seq[int(self._rng.random() * len(seq))]

    def _count_emit(self, t, n):
        self._emits.append((t, n))

    # ----------------------------------------------------------- activity

    def set_activity(self, emotion, strength):
        emotion = str(emotion)
        if emotion != self._act_cur:
            self._act_prev = self._act_cur
            self._act_cur = emotion
            self._xfade = 0.0
        self._act_strength = float(np.clip(strength, 0.0, 1.0))

    @property
    def activity_strength(self) -> float:
        return self._act_strength

    def _active_profile(self):
        """Current trail profile, crossfaded over XFADE_S seconds."""
        if self._xfade >= 1.0 or self._act_prev == self._act_cur:
            return PROFILES.get(self._act_cur, PROFILES["rest"])
        if self._rng.random() < self._xfade:
            return PROFILES.get(self._act_cur, PROFILES["rest"])
        return PROFILES.get(self._act_prev, PROFILES["rest"])

    # -------------------------------------------------------------- trails

    def _trail_step(self, dt, snap, cfg):
        if snap.get("center") is None:
            self._prev_center = None
            return
        center = np.asarray(snap.get("center"), np.float32)
        t = float(snap.get("t", self._now))
        vel_raw = snap.get("vel")
        if vel_raw is not None:
            vel = np.asarray(vel_raw, np.float32)
            vel = vel[0] if vel.ndim == 2 else vel
        elif self._prev_center is not None and dt > 0:
            vel = (center - self._prev_center) / dt
        else:
            vel = np.zeros(2, np.float32)
        speed = float(snap.get("speed", np.hypot(vel[0], vel[1])))

        gap = self._prev_t is not None and (t - self._prev_t) > PAUSE_S
        if gap or self._prev_center is None:
            self._prev_center = center.copy()
            self._prev_vel = vel.copy()
            self._prev_t = t
            self._emit_frac = 0.0
            return
        seg = center - self._prev_center
        accel = (vel - self._prev_vel) / max(dt, 1e-4)
        amag = float(np.hypot(accel[0], accel[1]))

        density = cfg["density"] * (0.4 if self._reduced else 1.0)
        rate = cfg["trail"] * density * (4.0 + speed / 18.0)
        if speed < GENTLE_SPEED:                 # sparse glimmer motes
            rate *= max(0.12, speed / GENTLE_SPEED)
        want = rate * dt + self._emit_frac
        n = min(int(want), 64)
        self._emit_frac = min(want - int(want), 2.0)
        if n:
            self._count_emit(t, n)
        dash = speed > DASH_SPEED
        stretch = (3.0 if dash
                   else 1.0 + min(2.2, amag / 900.0))
        if self._reduced:
            stretch = 1.0
        inherit = 0.15 + 0.20 * self._rng.random()
        # tight turn => spawn biased to the outside of the curve
        cross = float(self._prev_vel[0] * vel[1]
                      - self._prev_vel[1] * vel[0])
        turn = abs(cross) / max(speed * speed, 1.0)
        outward = None
        if turn > 0.004 and speed > 60.0:
            side = 1.0 if cross > 0 else -1.0
            outward = np.array([-vel[1], vel[0]], np.float32) * side
            nrm = float(np.hypot(outward[0], outward[1]))
            if nrm > 1e-3:
                outward /= nrm
            else:
                outward = None
        for k in range(n):
            prof = self._active_profile()
            f = (k + 1.0) / (n + 1.0)
            p = self._prev_center + seg * f
            if outward is not None:
                p = p + outward * (4.0 + 14.0 * self._rng.random())
            ang = self._rng.random() * math.tau
            vmag = prof.speed * (0.35 + 0.65 * self._rng.random())
            if dash:
                vmag *= 1.6
            d = np.array([math.cos(ang), math.sin(ang)], np.float32)
            v = d * vmag * prof.spread + vel * inherit
            life = (prof.life[0] + (prof.life[1] - prof.life[0])
                    * self._rng.random()) * cfg["lifetime"]
            size = (prof.size[0] + (prof.size[1] - prof.size[0])
                    * self._rng.random()) * cfg["size"]
            if dash:
                shape = SHAPE_IDS["spark"]
                stretch_p = stretch
            else:
                shape = SHAPE_IDS[self._pick(prof.shapes)]
                stretch_p = stretch if amag > 900.0 else 1.0
            pal = self._palette(prof, self._act_cur)
            color = pal[int(self._rng.random() * len(pal))]
            self._emit(KIND_TRAIL, shape, emotion_id(self._act_cur),
                       p, v, life, size, color,
                       0.55 + 0.3 * self._act_strength,
                       stretch=stretch_p, spin=prof.rhythm_hz * 0.4,
                       prof=prof)
        # abrupt stop => small scatter puff, at most 10, 0.4 s cooldown
        if (amag > STOP_DECEL and speed < 90.0
                and t - self._stop_cd > STOP_CD_S):
            self._stop_cd = t
            prof = self._active_profile()
            m = min(10, 4 + int(self._rng.random() * 4))
            self._count_emit(t, m)
            pal = self._palette(prof, self._act_cur)
            for _ in range(m):
                ang = self._rng.random() * math.tau
                v = np.array([math.cos(ang), math.sin(ang)],
                             np.float32) * (60.0 + 120.0
                                            * self._rng.random())
                self._emit(KIND_TRAIL,
                           SHAPE_IDS[self._pick(prof.shapes)],
                           emotion_id(self._act_cur), center, v,
                           prof.life[0] * cfg["lifetime"],
                           prof.size[0] * cfg["size"],
                           pal[int(self._rng.random() * len(pal))],
                           0.5, prof=prof)
        self._prev_center = center.copy()
        self._prev_vel = vel.copy()
        self._prev_t = t

    # -------------------------------------------------------------- bursts

    def burst(self, emotion, pos, salience, confidence, preview=False,
              kind="burst"):
        cfg = self.settings()
        if not cfg["enabled"]:
            return 0
        prof = PROFILES.get(str(emotion), PROFILES["wonder"])
        sal = float(np.clip(salience, 0.0, 1.0))
        conf = float(np.clip(confidence, 0.0, 1.0))
        count = round(cfg["bursts"] * (6.0 + 38.0 * sal * conf))
        count = int(min(48, count))
        if self._suppress and not preview:
            count = max(1, int(round(count * 0.35)))
        k = KIND_SELF if kind == "self" else KIND_BURST
        pos = np.asarray(pos, np.float32)
        pal = self._palette(prof, str(emotion))
        if self._reduced:
            # reduced motion: one soft glow instead of a scatter
            count = 1
        self._count_emit(self._now, count)
        dim = 0.35 + 0.65 * conf          # low confidence => small & dim
        for _ in range(count):
            ang = self._rng.random() * math.tau
            if k == KIND_SELF:
                vmag = 18.0 + 20.0 * self._rng.random()
            else:
                vmag = prof.speed * (0.4 + 0.8 * self._rng.random())
            v = np.array([math.cos(ang), math.sin(ang)],
                         np.float32) * vmag
            life = (prof.life[0] + (prof.life[1] - prof.life[0])
                    * self._rng.random()) * cfg["lifetime"]
            size = ((prof.size[0] + (prof.size[1] - prof.size[0])
                     * self._rng.random()) * cfg["size"]
                    * (1.6 if self._reduced else dim))
            if self._reduced:
                shape = SHAPE_IDS["mote"]
                alpha = 0.5
            else:
                shape = SHAPE_IDS["star" if k == KIND_SELF
                                  else self._pick(prof.shapes)]
                alpha = 0.85 * dim
            self._emit(k, shape, emotion_id(emotion), pos, v, life,
                       size, pal[int(self._rng.random() * len(pal))],
                       alpha, prof=prof)
        return count

    # ------------------------------------------------------------- residue

    def residue(self, rect, emotion, strength, anchor=None):
        cfg = self.settings()
        if (not cfg["enabled"] or not cfg["residue"] or self._suppress):
            return None
        self._res_cid += 1
        cid = self._res_cid
        if len(self._residues) >= MAX_RESIDUE:
            self._drop_residue(self._residues[0])
        prof = PROFILES.get(str(emotion), PROFILES["rest"])
        rect = tuple(float(v) for v in rect)
        cx, cy = (rect[0] + rect[2]) * 0.5, (rect[1] + rect[3]) * 0.5
        n = 3 + int(self._rng.random() * 6)          # 3-8 slow motes
        pal = self._palette(prof, str(emotion))
        slots = []
        self._count_emit(self._now, n)
        for _ in range(n):
            p = np.array([cx + (self._rng.random() - 0.5)
                          * max(8.0, rect[2] - rect[0]) * 0.7,
                          cy + (self._rng.random() - 0.5)
                          * max(8.0, rect[3] - rect[1]) * 0.7],
                         np.float32)
            v = np.array([(self._rng.random() - 0.5) * 14.0,
                          (self._rng.random() - 0.5) * 14.0 - 6.0],
                         np.float32)
            life = 6.0 + self._rng.random() * 4.0
            s = self._emit(KIND_RESIDUE, SHAPE_IDS["mote"],
                           emotion_id(emotion), p, v, life,
                           prof.size[1] * cfg["size"],
                           pal[int(self._rng.random() * len(pal))],
                           min(0.35, 0.12 + 0.28 * float(strength)),
                           anchor=cid, prof=prof)
            if s is not None:
                slots.append(s)
        self._residues.append({
            "cid": cid, "rect": rect, "emotion": str(emotion),
            "strength": float(strength),
            "anchor": tuple(anchor) if anchor else rect,
            "slots": slots, "fade": 1.0, "fade_t": 1.0,
            "born": self._now})
        return cid

    def _drop_residue(self, cl):
        for s in cl["slots"]:
            if (self._live[s] and self._kind[s] == KIND_RESIDUE
                    and self._anchor[s] == cl["cid"]):
                self._kill(s)
        if cl in self._residues:
            self._residues.remove(cl)

    def update_anchors(self, windows):
        """Match residue anchors to moved windows (size within 12%,
        nearest) and translate the cluster; fade out in 0.4 s when the
        window is gone."""
        for cl in list(self._residues):
            ax, ay = cl["anchor"][0], cl["anchor"][1]
            aw, ah = cl["anchor"][2] - ax, cl["anchor"][3] - ay
            best, best_d = None, None
            for w in windows or ():
                wr = tuple(float(v) for v in w[:4])
                ww, wh = wr[2] - wr[0], wr[3] - wr[1]
                if (abs(ww - aw) > 0.12 * max(aw, 1.0)
                        or abs(wh - ah) > 0.12 * max(ah, 1.0)):
                    continue
                d = ((wr[0] + ww * 0.5 - ax - aw * 0.5) ** 2
                     + (wr[1] + wh * 0.5 - ay - ah * 0.5) ** 2)
                if best is None or d < best_d:
                    best, best_d = wr, d
            if best is None:
                cl["fade_t"] = 0.0
                continue
            dx, dy = best[0] - ax, best[1] - ay
            if dx or dy:
                for s in cl["slots"]:
                    if (self._live[s] and self._kind[s] == KIND_RESIDUE
                            and self._anchor[s] == cl["cid"]):
                        self._pos[s, 0] += dx
                        self._pos[s, 1] += dy
                        self._home[s, 0] += dx
                        self._home[s, 1] += dy
                cl["rect"] = (cl["rect"][0] + dx, cl["rect"][1] + dy,
                              cl["rect"][2] + dx, cl["rect"][3] + dy)
            cl["anchor"] = best
            cl["fade_t"] = 1.0

    def clear_in(self, rects):
        """Instantly remove residue/constellations intersecting rects."""
        rects = [tuple(r) for r in rects or ()]

        def hit(rect):
            for r in rects:
                if (rect[0] < r[2] and rect[2] > r[0]
                        and rect[1] < r[3] and rect[3] > r[1]):
                    return True
            return False

        for cl in list(self._residues):
            if hit(cl["rect"]):
                self._drop_residue(cl)
        for co in list(self._constels):
            if any(hit((p[0] - 4, p[1] - 4, p[0] + 4, p[1] + 4))
                   for p in co["points"]):
                self._drop_constel(co)

    # -------------------------------------------------------- constellations

    def constellation(self, points, strengths=None):
        cfg = self.settings()
        if (not cfg["enabled"] or not cfg["constellations"]
                or self._suppress):
            return False
        pts = [tuple(float(v) for v in p[:2]) for p in points or ()]
        if len(pts) < 2:
            return False
        if len(self._constels) >= MAX_CONSTEL:
            self._drop_constel(self._constels[0])
        prof = PROFILES.get(self._act_cur, PROFILES["wonder"])
        pal = self._palette(prof, self._act_cur)
        strs = (list(strengths) if strengths is not None
                else [1.0] * len(pts))
        knots = []
        for i, p in enumerate(pts):
            s = self._emit(KIND_CONST, SHAPE_IDS["star"],
                           emotion_id(self._act_cur), np.asarray(p, np.float32),
                           np.zeros(2, np.float32), CONST_LIFE_S,
                           3.2 * cfg["size"],
                           pal[int(self._rng.random() * len(pal))],
                           min(0.9, 0.4 + 0.6 * float(strs[i])),
                           spin=1.5)
            if s is not None:
                knots.append(s)
        links = []
        for i in range(len(pts) - 1):              # consecutive only
            d = math.hypot(pts[i + 1][0] - pts[i][0],
                           pts[i + 1][1] - pts[i][1])
            if d <= CONST_LINK_MAX:
                links.append((i, i + 1))
        self._constels.append({"points": pts, "strengths": strs,
                               "knots": knots, "links": links,
                               "born": self._now})
        return True

    def _drop_constel(self, co):
        for s in co["knots"]:
            if self._live[s]:
                self._kill(s)
        if co in self._constels:
            self._constels.remove(co)

    # ------------------------------------------------------- self-curiosity

    def self_target(self, now, creature_pos):
        """A living residue/constellation point 120-600 px away, at most
        once per 45 s (p=0.35 per eligible check). Kind 'self' particles
        are never eligible; self bursts never create residue or
        constellations."""
        cfg = self.settings()
        if not cfg["enabled"] or not cfg["self_curiosity"]:
            return None
        if now - self._self_cd < SELF_GAP_S:
            return None
        cx, cy = float(creature_pos[0]), float(creature_pos[1])
        pts = [((cl["rect"][0] + cl["rect"][2]) * 0.5,
                (cl["rect"][1] + cl["rect"][3]) * 0.5)
               for cl in self._residues]
        for co in self._constels:
            pts.extend(co["points"])
        pts = [p for p in pts
               if 120.0 <= math.hypot(p[0] - cx, p[1] - cy) <= 600.0]
        if not pts:
            return None
        self._self_cd = now                     # rate-limit the check
        if self._rng.random() >= SELF_P:
            return None
        return pts[int(self._rng.random() * len(pts))]

    # ------------------------------------------------------------------ step

    def step(self, dt, snap, *, suppress=False, reduced_motion=False):
        cfg = self.settings()
        if not cfg["enabled"]:
            self.clear()
            return
        dt = min(0.1, max(0.0, float(dt)))
        self._now = float(snap.get("t", self._now + dt)) if snap else (
            self._now + dt)
        self._suppress = bool(suppress)
        self._reduced = bool(reduced_motion)
        self._xfade = min(1.0, self._xfade + dt / XFADE_S)
        if snap:
            self._trail_step(dt, snap, cfg)
        self._physics(dt)
        # residue fades
        for cl in list(self._residues):
            cl["fade"] += (cl["fade_t"] - cl["fade"]) * min(
                1.0, dt / 0.4)
            if cl["fade_t"] <= 0.0 and cl["fade"] <= 0.01:
                self._drop_residue(cl)
        for co in list(self._constels):
            if self._now - co["born"] > CONST_LIFE_S + 0.5:
                self._drop_constel(co)
        # prune emission rate window
        while self._emits and self._emits[0][0] < self._now - 1.0:
            self._emits.popleft()

    def _physics(self, dt):
        live = np.flatnonzero(self._live)
        if live.size == 0:
            return
        self._age[live] += dt
        dead = live[self._age[live] >= self._life[live]]
        for s in dead.tolist():
            self._kill(s)
        live = np.flatnonzero(self._live)
        if live.size == 0:
            return
        rel = self._pos[live] - self._home[live]
        ux, uy = _norm_xy(rel)
        # deterministic per-particle noise (seeded at emit)
        n = (np.sin(self._age[live] * 2.7 + self._phase[live]) * 0.6
             + np.sin(self._age[live] * 5.3
                      + self._phase[live] * 1.7) * 0.4)
        acc = np.empty((live.size, 2), np.float32)
        acc[:, 0] = (self._adrift[live, 0] + self._arad[live] * ux
                     - self._asw[live] * uy + self._aturb[live] * n)
        acc[:, 1] = (self._adrift[live, 1] + self._agrav[live]
                     + self._arad[live] * uy + self._asw[live] * ux
                     + self._aturb[live] * n * 0.7)
        vel = self._vel[live]                       # gather copy
        # confusion: hesitant start-stop gating
        conf = self._emotion[live] == emotion_id("confusion")
        if conf.any():
            gate = np.sin(self._age[live] * math.tau
                          * self._arhythm[live]
                          + self._phase[live]) > -0.15
            vel[conf & ~gate] *= 0.02
        vel += acc * dt
        vel *= math.exp(-1.4 * dt)
        self._vel[live] = vel                       # write back
        self._pos[live] += vel * dt
        self._rot[live] += self._spin[live] * dt

    # ---------------------------------------------------------------- bounds

    def bounds(self, center, max_w, max_h, union_with=None):
        """(x, y, w, h) quantized to 16 px, anchored on the creature and
        clipped to max_w x max_h; optionally unioned with an existing
        bbox. None when nothing is alive."""
        live = np.flatnonzero(self._live)
        xs, ys, pads = [], [], []
        if live.size:
            p = self._pos[live]
            r = self._size[live] * np.maximum(
                self._stretch[live], 1.0) * 2.4 + 12.0
            xs += [float((p[:, 0] - r).min()), float((p[:, 0] + r).max())]
            ys += [float((p[:, 1] - r).min()), float((p[:, 1] + r).max())]
            pads += [0.0, 0.0]
        for co in self._constels:
            for x, y in co["points"]:
                xs.append(x); ys.append(y); pads.append(12.0)
        if union_with is not None:
            x0, y0, w, h = union_with
            xs += [x0, x0 + w]; ys += [y0, y0 + h]; pads += [0.0, 0.0]
        if center is not None:
            xs.append(float(center[0])); ys.append(float(center[1]))
            pads.append(8.0)
        if not xs:
            return None
        q = 16
        x_min = min(x - p for x, p in zip(xs, pads))
        x_max = max(x + p for x, p in zip(xs, pads))
        y_min = min(y - p for y, p in zip(ys, pads))
        y_max = max(y + p for y, p in zip(ys, pads))
        qx0 = int(math.floor(x_min / q) * q)
        qy0 = int(math.floor(y_min / q) * q)
        qx1 = int(math.ceil(x_max / q) * q)
        qy1 = int(math.ceil(y_max / q) * q)
        w = max(q * 4, qx1 - qx0)
        h = max(q * 4, qy1 - qy0)
        cx, cy = (float(center[0]), float(center[1])) \
            if center is not None else (
            (qx0 + qx1) * 0.5, (qy0 + qy1) * 0.5)
        if w > max_w:
            qx0 = int(math.floor((cx - max_w * 0.5) / q) * q)
            w = int(max_w)
        if h > max_h:
            qy0 = int(math.floor((cy - max_h * 0.5) / q) * q)
            h = int(max_h)
        return (qx0, qy0, int(w), int(h))

    # ---------------------------------------------------------------- render

    def _baked(self, shape, size_b, rot_b, stretch_b, color, g45, rs):
        """Premultiplied sprite kernel as (K, K, 4): channels 0-2 are
        rgb premultiplied plus glow, channel 3 is coverage alpha.
        `rs` is the accumulation resolution scale (kernel shrinks)."""
        key = (int(shape), int(size_b), int(rot_b), int(stretch_b),
               int(rs), round(g45, 2),
               tuple(round(float(c), 3) for c in color))
        k = self._kernels.get(key)
        if k is not None:
            self._kernels.move_to_end(key)
            return k
        if len(self._kernels) >= 256:
            self._kernels.popitem(last=False)
        r = (size_b * 0.5 + 2.0) / rs
        ext = max(stretch_b * 0.5 + 1.0, 1.0)
        km = KMAX_RS.get(int(rs), 23)
        if ext <= 1.5 and shape not in (SHAPE_IDS["star"],
                                        SHAPE_IDS["diamond"]):
            # round sprites don't need the rotation margin — bound the
            # kernel by the halo radius instead (2.6r); the truncated
            # ring is ~0 intensity
            reach = int(2.6 * r)
        else:
            reach = int(math.ceil(r * ext)) + 3
        cap = (km - 1) >> 1
        if reach > cap:
            # shrink the sprite (streaks keep their proportions) so
            # every kernel lands on the uniform canvas
            r *= cap / reach
            reach = cap
        xs = np.arange(-reach, reach + 1, dtype=np.float32)
        gx, gy = np.meshgrid(xs, xs)
        ang = rot_b * (math.pi / 4.0)
        ca, sa = math.cos(ang), math.sin(ang)
        rx = gx * ca + gy * sa
        ry = -gx * sa + gy * ca
        ex = rx / max(stretch_b * 0.5, 1.0)
        rd = np.hypot(rx, ry)
        d = np.hypot(ex, ry)
        if shape == SHAPE_IDS["star"]:
            # 4-point star: core disc + spikes along axes
            base = np.clip(1.0 - d / (r + 1e-3), 0.0, 1.0)
            spike = np.clip(1.0 - (np.abs(np.abs(rx) - np.abs(ry))
                                   / (r * 0.8)), 0.0, 1.0)
            spike *= np.clip(1.0 - d / (r * 2.2), 0.0, 1.0)
            mask = np.maximum(base ** 0.7, spike * 0.8)
        elif shape == SHAPE_IDS["diamond"]:
            dm = (np.abs(ex) + np.abs(ry)) / (r + 1e-3)
            mask = np.clip(1.0 - dm, 0.0, 1.0) ** 0.6
        elif shape == SHAPE_IDS["spark"]:
            sm = np.hypot(ex / r, ry / max(r * 0.45, 1e-3))
            mask = np.clip(1.0 - sm, 0.0, 1.0) ** 0.5
        elif shape == SHAPE_IDS["ring"]:
            rr = np.hypot(ex, ry) / (r + 1e-3)
            mask = np.clip(1.0 - np.abs(rr - 0.85) * 4.0, 0.0, 1.0) ** 0.8
        else:  # mote
            mask = np.clip(1.0 - d / (r + 1e-3), 0.0, 1.0) ** 1.4
        halo = np.clip(1.0 - d / (r * 2.6 + 1e-3), 0.0, 1.0) ** 2.0
        # the halo can outrun the mask reach on star/diamond kernels —
        # window it to zero at the canvas edge or it clips into a
        # visible square
        halo *= np.clip(reach + 0.5 - rd, 0.0, 1.5) * (2.0 / 3.0)
        rim = np.clip(mask - np.clip(mask * 1.9 - 0.9, 0.0, 1.0),
                      0.0, 1.0)
        # kernel stores premultiplied B,G,R so the final composite is
        # a single contiguous uint8 write
        bgr = np.asarray(color, np.float32)[::-1]
        k4 = np.empty(mask.shape + (4,), np.float32)
        k4[..., :3] = (mask[..., None] * bgr
                       + rim[..., None] * (bgr * 0.6 * 0.25)
                       + halo[..., None] * bgr * g45)
        # halo coverage in alpha keeps the kernel premul-valid:
        # rgb <= mask + rim*0.0875 + halo*g45 <= alpha always
        k4[..., 3] = np.clip(mask + rim * 0.25 + halo * g45, 0.0, 1.0)
        # pad onto the uniform canvas so every sprite stamps through
        # one gather+scatter; oversized kernels crop to the canvas
        km = KMAX_RS.get(int(rs), 23)
        kh, kw = k4.shape[0], k4.shape[1]
        if kh <= km and kw <= km:
            out = np.zeros((km, km, 4), np.float32)
            oy = (km - kh) // 2
            ox = (km - kw) // 2
            out[oy:oy + kh, ox:ox + kw] = k4
            k4 = out
        self._kernels[key] = k4
        return k4

    def render_into(self, frame, origin) -> bool:
        """Composite live particles into a premultiplied BGRA uint8
        subframe whose top-left is world `origin`. Writes nothing
        outside sprite footprints. Returns True if any pixel changed."""
        cfg = self.settings()
        if not cfg["enabled"] or frame is None:
            return False
        t0 = _perf()
        h, w = frame.shape[:2]
        ox, oy = float(origin[0]), float(origin[1])
        g45 = float(cfg["glow"]) * 0.45
        live = np.flatnonzero(self._live)
        # sprite accumulation runs at reduced resolution under load —
        # the same trick the trail engine uses (res_scale), which keeps
        # the per-particle stamp small at 320 live particles
        rs = 1 if live.size <= 140 else (2 if live.size <= 240 else 3)
        ih, iw = -(-h // rs), -(-w // rs)
        km = KMAX_RS.get(int(rs), 23)
        kr = km >> 1
        # planar layout (contiguous per-channel planes are ~3x faster to
        # scatter into) padded by kr on every side, so sprites near the
        # frame edge stamp without a bounds mask
        ah, aw = ih + 2 * kr, iw + 2 * kr
        if self._acc is None or self._acc.shape != (4, ah, aw):
            self._acc = np.zeros((4, ah, aw), np.float32)
            self._acc_dirty = None
        acc = self._acc
        if self._acc_dirty is not None:
            y0, y1, x0, x1 = self._acc_dirty
            acc[:, y0:y1, x0:x1] = 0.0
        # vectorized alpha for all live particles
        frac = self._age[live] / np.maximum(self._life[live], 1e-3)
        alpha = (self._alpha0[live] * np.minimum(1.0, frac / _FADE_IN)
                 * (1.0 - np.minimum(frac, 1.0)) ** 1.4)
        if not self._reduced:
            alpha *= (0.75 + 0.25 * np.sin(
                self._age[live] * math.tau * self._arhythm[live]
                + self._phase[live]))
        # per-particle fields hoisted to plain python via one bulk
        # gather — numpy scalar indexing inside the loop is the
        # dominant cost otherwise
        kinds = self._kind[live]
        res_fade = {c["cid"]: c["fade"] for c in self._residues}
        con_age = {}
        for co in self._constels:
            f = max(0.0, 1.0 - (self._now - co["born"]) / CONST_LIFE_S)
            for s in co["knots"]:
                con_age[s] = f
        if self._residues or con_age:
            for i, s in enumerate(live.tolist()):
                if kinds[i] == KIND_RESIDUE:
                    alpha[i] = min(
                        alpha[i] * res_fade.get(int(self._anchor[s]),
                                                1.0), 0.35)
                elif kinds[i] == KIND_CONST:
                    alpha[i] *= con_age.get(s, 1.0)
        seen = (alpha >= 0.004) & (frac < 1.0)
        live = live[seen]
        alpha = alpha[seen]
        if live.size == 0 and not self._constels:
            self._acc_dirty = None
            ms = (_perf() - t0) * 1e3
            self._render_ms = (ms if self._render_ms == 0.0
                               else self._render_ms * 0.9 + ms * 0.1)
            return False
        # vectorized kernel keys: shape / size / rotation / stretch /
        # packed colour — one integer id per particle, np.unique groups
        shapes = self._shape[live].astype(np.int64)
        stretches = self._stretch[live]
        vels = self._vel[live]
        ang = np.where(stretches > 1.2,
                       np.arctan2(vels[:, 1], vels[:, 0]),
                       self._rot[live])
        sds = ((shapes == SHAPE_IDS["star"])
               | (shapes == SHAPE_IDS["diamond"])
               | (shapes == SHAPE_IDS["spark"]))
        rot_b = np.where(sds, (np.round(ang * 1.2732395447351628)
                               .astype(np.int64) % 8), 0)
        size_b = np.maximum(2, np.round(self._size[live] * 2.0)
                            .astype(np.int64))
        stretch_b = np.maximum(1, np.round(stretches).astype(np.int64))
        cpack = (np.round(self._color[live] * 255.0)
                 .astype(np.int64))
        kid = (((((shapes * 64 + size_b) * 16 + rot_b) * 8 + stretch_b)
                * 16777216 + (cpack[:, 0] << 16 | cpack[:, 1] << 8
                              | cpack[:, 2])) * 256 + int(rs) * 64
               + int(round(g45 * 20)))
        # flat acc-space centre index per particle (padded coords —
        # margin kr); a spatial sort keeps the scatter cache-local
        px = (self._pos[live, 0] - ox) / rs + kr
        py = (self._pos[live, 1] - oy) / rs + kr
        cix = np.round(px).astype(np.int64)
        ciy = np.round(py).astype(np.int64)
        order = np.argsort(ciy * aw + cix, kind="stable")
        if not (order[:-1] <= order[1:]).all():
            cix = cix[order]
            ciy = ciy[order]
            kid = kid[order]
            alpha = alpha[order]
        uniq, inv = np.unique(kid, return_inverse=True)
        # every sprite bakes onto the same km×km canvas, so the whole
        # particle set stamps through ONE gather + ONE flat scatter —
        # a python loop per sprite group was the dominant cost.  The
        # per-kid row cache persists across frames, so steady-state
        # frames only pay dict lookups.
        kflat = np.zeros((len(uniq), 4, km * km), np.float32)
        krow = self._krow
        for gi, u in enumerate(uniq.tolist()):
            r = krow.get(u)
            if r is None:
                # key fields: shape / size / rot / stretch, then a
                # 24-bit colour, then an 8-bit rs+glow tail
                shape = int(u // (64 * 16 * 8 * 16777216 * 256))
                size_k = int(u // (16 * 8 * 16777216 * 256)) % 64
                rot_k = int(u // (8 * 16777216 * 256)) % 16
                str_k = int(u // (16777216 * 256)) % 8
                cpk = int((u // 256) % 16777216)
                color = np.array([(cpk >> 16) & 255, (cpk >> 8) & 255,
                                  cpk & 255],
                                 np.float32) * (1.0 / 255.0)
                k4 = self._baked(shape, size_k, rot_k, str_k, color,
                                 g45, rs)
                r = np.ascontiguousarray(k4.reshape(-1, 4).T)
                if len(krow) >= 384:
                    krow.popitem(last=False)
                krow[u] = r
            kflat[gi] = r
        offs = self._offs.get((km, aw))
        if offs is None:
            offs = (np.arange(km, dtype=np.int32)[:, None] * aw
                    + np.arange(km, dtype=np.int32)[None, :]).ravel()
            if len(self._offs) > 8:
                self._offs.clear()
            self._offs[(km, aw)] = offs
        # centres near the padded-acc border (the kr margin, or well
        # offscreen) still need an element mask — rare with padding
        pedge = ((cix < kr) | (ciy < kr) | (cix + kr >= aw)
                 | (ciy + kr >= ah))
        base = (ciy.astype(np.int32) * aw + cix.astype(np.int32)
                - (kr * aw + kr))
        idx2 = base[:, None] + offs[None, :]
        i2r = idx2.ravel()
        vals = kflat[inv] * alpha[:, None, None]   # (n, 4, K) one gather
        if pedge.any():
            # margin/offscreen sprites stamp only their inside pixels
            valid = ((idx2 >= 0) & (idx2 < ah * aw)).ravel()
            np.clip(idx2, 0, ah * aw - 1, out=idx2)
            i2r = idx2.ravel()
            for c in range(4):
                vc = vals[:, c, :].ravel()
                vc[~valid] = 0.0
                acc[c].ravel()[i2r] += vc
        else:
            for c in range(4):
                acc[c].ravel()[i2r] += vals[:, c, :].ravel()
        if live.size:
            dx0 = max(0, int(cix.min()) - kr)
            dy0 = max(0, int(ciy.min()) - kr)
            dx1 = min(iw, int(cix.max()) + kr + 1)
            dy1 = min(ih, int(ciy.max()) + kr + 1)
        else:
            dx0 = dy0 = 1 << 30
            dx1 = dy1 = -1
        # constellation links: thin AA lines in bounded patches
        for co in self._constels:
            tfrac = max(0.0, 1.0 - (self._now - co["born"]) / CONST_LIFE_S)
            la = min(0.28, tfrac * 0.28)
            if la < 0.004:
                continue
            prof = PROFILES.get(self._act_cur, PROFILES["wonder"])
            rgb = np.asarray(self._palette(prof, self._act_cur)[0],
                             np.float32)[::-1]  # premul BGR order
            for i, j in co["links"]:
                p0 = np.array([(co["points"][i][0] - ox) / rs + kr,
                               (co["points"][i][1] - oy) / rs + kr],
                              np.float32)
                p1 = np.array([(co["points"][j][0] - ox) / rs + kr,
                               (co["points"][j][1] - oy) / rs + kr],
                              np.float32)
                x0 = int(max(0, math.floor(min(p0[0], p1[0]) - 2)))
                y0 = int(max(0, math.floor(min(p0[1], p1[1]) - 2)))
                x1 = int(min(aw, math.ceil(max(p0[0], p1[0]) + 2)))
                y1 = int(min(ah, math.ceil(max(p0[1], p1[1]) + 2)))
                if x1 - x0 < 1 or y1 - y0 < 1:
                    continue
                xs = np.arange(x0, x1, dtype=np.float32)[None, :]
                ys = np.arange(y0, y1, dtype=np.float32)[:, None]
                seg = p1 - p0
                ll = float(seg @ seg)
                if ll < 1.0:
                    continue
                tt = np.clip(((xs - p0[0]) * seg[0]
                              + (ys - p0[1]) * seg[1]) / ll, 0.0, 1.0)
                dx = xs - (p0[0] + tt * seg[0])
                dy = ys - (p0[1] + tt * seg[1])
                line = (np.clip(1.0 - np.hypot(dx, dy) / 1.2, 0.0, 1.0)
                        * la)
                acc[:3, y0:y1, x0:x1] += (line[None, :, :]
                                          * rgb[:, None, None])
                acc[3, y0:y1, x0:x1] += line
                dx0 = min(dx0, x0); dx1 = max(dx1, x1)
                dy0 = min(dy0, y0); dy1 = max(dy1, y1)
        wrote = dx1 > dx0
        self._acc_dirty = None
        if wrote:
            # padded -> interior crop: interior acc row i maps to
            # frame rows [i*rs, (i+1)*rs)
            iy0, ix0 = max(dy0, kr), max(dx0, kr)
            iy1, ix1 = min(dy1, kr + ih), min(dx1, kr + iw)
            fy0, fx0 = (iy0 - kr) * rs, (ix0 - kr) * rs
            ph = min(h - fy0, (iy1 - iy0) * rs)
            pw = min(w - fx0, (ix1 - ix0) * rs)
            patch = frame[fy0:fy0 + ph, fx0:fx0 + pw]
            # only covered acc pixels write into the frame — the dirty
            # bbox is mostly empty sky, and the dst blend only matters
            # where sprite energy actually lands
            m = acc[3, iy0:iy0 + -(-ph // rs),
                    ix0:ix0 + -(-pw // rs)] > (0.002 if rs == 1
                                               else 0.02)
            cov = np.flatnonzero(m)
            if cov.size:
                dw = m.shape[1]
                rr = (cov // dw).astype(np.int64)
                cc = (cov - rr * dw).astype(np.int64)
                sv = acc[:, iy0 + rr, ix0 + cc].T    # (n, 4) premul
                y0_ = rr * rs
                x0_ = cc * rs
                # one (n, rs²) gather+write for the nearest upsample —
                # edge px clip to the patch border, duplicating the
                # outermost covered pixel
                yoff = np.repeat(np.arange(rs), rs)
                xoff = np.tile(np.arange(rs), rs)
                Y = np.minimum(y0_[:, None] + yoff[None, :], ph - 1)
                X = np.minimum(x0_[:, None] + xoff[None, :], pw - 1)
                if not patch.any():
                    np.clip(sv, 0.0, 1.0, out=sv)
                    # glow can exceed coverage alpha; premul invariant
                    np.minimum(sv[:, :3], sv[:, 3:4], out=sv[:, :3])
                    o8 = (sv * 255.0).astype(np.uint8)
                else:
                    dcov = (patch[Y, X].astype(np.float32)
                            .sum(axis=1))
                    inv = 1.0 - np.clip(sv[:, 3:4], 0.0, 1.0)
                    out4 = sv + dcov * (inv
                                        * (1.0 / (255.0 * rs * rs)))
                    np.minimum(out4[:, :3], out4[:, 3:4],
                               out=out4[:, :3])
                    o8 = (np.clip(out4, 0.0, 1.0) * 255.0
                          ).astype(np.uint8)
                patch[Y, X] = o8[:, None, :]
            self._acc_dirty = (dy0, dy1, dx0, dx1)
        ms = (_perf() - t0) * 1e3
        self._render_ms = (ms if self._render_ms == 0.0
                           else self._render_ms * 0.9 + ms * 0.1)
        return wrote

    # ----------------------------------------------------------------- misc

    def stats(self):
        while self._emits and self._emits[0][0] < self._now - 1.0:
            self._emits.popleft()
        return {
            "live": int(self._live.sum()),
            "cap": self._cap,
            "residue": len(self._residues),
            "constellations": len(self._constels),
            "render_ms_avg": round(self._render_ms, 3),
            "emitted_per_s": int(sum(n for _, n in self._emits)),
        }

    def clear(self):
        self._live[:] = False
        self._free = deque(range(self._cap))
        self._trail_fifo.clear()
        self._all_fifo.clear()
        self._residues.clear()
        self._constels.clear()
        self._prev_center = None
        self._prev_vel = None
        self._prev_t = None
        self._emit_frac = 0.0
        self._emits.clear()
