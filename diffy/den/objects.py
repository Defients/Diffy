"""The toy — a few safe scene objects with den-local scoot physics.

Pieces are small glow-shards the resident can push around. They know
nothing about the desktop: positions are den-local (origin = the Den's
top-left), which is also exactly what persistence is allowed to store.
No coordinates of anything outside the Den ever appear here.

Making, not just moving: pieces pushed within snap range click into a
cluster. A cluster's members hold their snap-time relative offsets with
a strong soft spring, so the little cairn travels and tumbles as one
thing. When every piece shares one cluster the toy is assembled — and
it stays where the creature put it.
"""

from __future__ import annotations

import math

PIECE_RADIUS = 11.0          # px, glow-shard core
CONTACT_PAD = 30.0           # body radius margin that scoots a piece
SNAP_DIST = 34.0             # centers closer than this click together
FRICTION = 3.2               # 1/s exponential slide decay
WALL_RESTITUTION = 0.42
GROUP_SPRING = 14.0          # 1/s pull toward cluster formation
MAX_SPEED = 700.0

# the weather toy — what the shards become. Tap it once: a tiny cloud
# gathers overhead and one flash answers. Effects are pure presentation
# state — timed, never persisted, deterministic in the den's own clock.
WEATHER_KIND = "weather"
WEATHER_FLASH_S = 0.22       # one flash, gone before it can nag
WEATHER_CLOUD_S = 2.1        # the little cloud gathers, holds, drifts
WEATHER_COOLDOWN_S = 5.0     # a tap is an answer, not a loop
WEATHER_TAP_SHOVE = 26.0     # below this a brush is not a tap


class Piece:
    __slots__ = ("pid", "kind", "x", "y", "vx", "vy", "rot", "group")

    def __init__(self, pid, kind, x, y, rot=0.0):
        self.pid = pid
        self.kind = kind            # "spark" seed | "shard"
        self.x = float(x)
        self.y = float(y)
        self.vx = 0.0
        self.vy = 0.0
        self.rot = float(rot)
        self.group = 0              # 0 = loose; >0 = cluster id

    def to_dict(self):
        return {"id": self.pid, "kind": self.kind,
                "x": round(self.x, 1), "y": round(self.y, 1),
                "rot": round(self.rot, 3), "group": self.group}


def default_pieces(w, h):
    """The opening arrangement: two shards resting apart in the lower
    half; the spark arrives through the meet scene and joins as the
    third piece wherever it was caught."""
    return [
        Piece("shard_a", "shard", w * 0.30, h * 0.72, rot=0.4),
        Piece("shard_b", "shard", w * 0.68, h * 0.66, rot=2.2),
    ]


class ToyWorld:
    """Den-local piece physics + cluster assembly. Deterministic: no
    randomness anywhere — the creature supplies all the noise."""

    def __init__(self, w, h, pieces=None):
        self.w = float(w)
        self.h = float(h)
        self.pieces = list(pieces) if pieces is not None else \
            default_pieces(self.w, self.h)
        # cluster id -> {pid: (offset_x, offset_y)} captured at snap time
        self.clusters = {}
        self._next_group = 1
        for p in self.pieces:
            if p.group:
                self._next_group = max(self._next_group, p.group + 1)
        self._rebuild_offsets()
        # weather-fx presentation timers (transient — never persisted)
        self.weather_flash_until = -1.0
        self.weather_cloud_until = -1.0
        self.weather_cooldown_until = -1.0
        self.weather_tap_count = 0      # session-only; the flash count
                                        # is not continuity, just texture

    # ------------------------------------------------------- the making
    def weather_piece(self):
        for p in self.pieces:
            if p.kind == WEATHER_KIND:
                return p
        return None

    def assemble_weather(self):
        """The transformation, atomic by construction: every shard on
        the bench becomes one weather toy standing where they lay. One
        call, one object, no intermediate state — persistence either
        holds the loose pieces or the finished toy, never a mixture.
        Returns the new piece, or None when there is nothing to build
        with (or the toy already exists)."""
        if self.weather_piece() is not None or len(self.pieces) < 2:
            return None
        cx = sum(p.x for p in self.pieces) / len(self.pieces)
        cy = sum(p.y for p in self.pieces) / len(self.pieces)
        m = PIECE_RADIUS + 8.0
        toy = Piece("weather_toy", WEATHER_KIND,
                    min(max(cx, m), max(m, self.w - m)),
                    min(max(cy, m), max(m, self.h - m)),
                    rot=0.0)
        self.pieces = [toy]
        self.clusters = {}
        self._rebuild_offsets()
        return toy

    def tap_weather(self, now):
        """One tap answered: the flash, then the little cloud. Returns
        False while the toy is cooling down or absent — a tap is an
        answer, never a loop."""
        if self.weather_piece() is None or now < self.weather_cooldown_until:
            return False
        self.weather_flash_until = now + WEATHER_FLASH_S
        self.weather_cloud_until = now + WEATHER_CLOUD_S
        self.weather_cooldown_until = now + WEATHER_COOLDOWN_S
        self.weather_tap_count += 1
        return True

    def weather_fx(self, now):
        """Presentation intensities for the renderer: how visible the
        flash and cloud are right now, 0..1 — computed here so the
        renderer never needs the den's clock."""
        flash = 0.0
        if now < self.weather_flash_until:
            flash = max(0.0, (self.weather_flash_until - now) /
                        WEATHER_FLASH_S)
        cloud = 0.0
        if now < self.weather_cloud_until:
            remaining = self.weather_cloud_until - now
            age = WEATHER_CLOUD_S - remaining
            # gather in over the first third, drift out over the last
            cloud = min(1.0, age / 0.45) * \
                min(1.0, remaining / (WEATHER_CLOUD_S * 0.45))
        return {"flash": min(1.0, flash), "cloud": min(1.0, cloud)}

    # --------------------------------------------------------- pieces
    def add_piece(self, piece):
        if all(p.pid != piece.pid for p in self.pieces):
            self.pieces.append(piece)

    def piece(self, pid):
        for p in self.pieces:
            if p.pid == pid:
                return p
        return None

    def nearest(self, x, y):
        best, best_d = None, 1e9
        for p in self.pieces:
            d = math.hypot(p.x - x, p.y - y)
            if d < best_d:
                best, best_d = p, d
        return best, best_d

    @property
    def is_assembled(self):
        return len(self.pieces) >= 2 and \
            len({p.group for p in self.pieces}) == 1 and \
            all(p.group for p in self.pieces)

    # ---------------------------------------------------------- step
    def step(self, dt, body_local=None, body_speed=0.0, body_radius=31.0,
             bodies=(), now=None):
        """Advance piece physics. `body_local`/`body_speed`/`body_radius`
        are the resident's center in den-local coordinates (or None) —
        contact is a soft shove, never a grab. `bodies` is an optional
        list of additional (x, y, speed, radius) tuples in the same
        space — the meet scene's actors push the pieces too. `now` (the
        den's clock) enables the weather toy's tap answer; without it
        the toy is quiet, which keeps legacy callers inert."""
        if dt <= 0.0:
            return
        all_bodies = list(bodies)
        if body_local is not None:
            all_bodies.append((float(body_local[0]), float(body_local[1]),
                               float(body_speed), float(body_radius)))
        for p in self.pieces:
            for bx, by, bspeed, bradius in all_bodies:
                self._contact(p, dt, (bx, by), bspeed, bradius, now=now)
        for p in self.pieces:
            damp = math.exp(-dt * FRICTION)
            p.vx *= damp
            p.vy *= damp
            sp = math.hypot(p.vx, p.vy)
            if sp > MAX_SPEED:
                p.vx *= MAX_SPEED / sp
                p.vy *= MAX_SPEED / sp
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.rot += (p.vx - p.vy) * dt * 0.01
            self._walls(p)
        self._cluster_springs(dt)
        self._snaps()

    def _contact(self, p, dt, body_local, body_speed, body_radius, now=None):
        if body_local is None:
            return
        dx = p.x - float(body_local[0])
        dy = p.y - float(body_local[1])
        d = math.hypot(dx, dy)
        reach = PIECE_RADIUS + body_radius * 0.55 + CONTACT_PAD * 0.4
        if d >= reach:
            return
        if d < 1e-3:
            # dead-center overlap has no geometry — expel along +x
            # rather than leaving the piece embedded in the body
            nx, ny = 1.0, 0.0
        else:
            nx, ny = dx / d, dy / d
        # the softer the touch the smaller the shove; a fast body
        # bowling through scatters pieces, a slow nuzzle nudges them
        overlap = (reach - d) / reach
        shove = overlap * (40.0 + body_speed * 0.55)
        members = self._group_members(p)
        for m in members:
            m.vx += nx * shove
            m.vy += ny * shove
        # a real touch on the finished toy is a tap — it answers once,
        # then needs a moment before it will answer again
        if now is not None and p.kind == WEATHER_KIND and \
                shove >= WEATHER_TAP_SHOVE:
            self.tap_weather(now)

    def _walls(self, p):
        m = PIECE_RADIUS + 8.0
        if p.x < m:
            p.x = m
            p.vx = abs(p.vx) * WALL_RESTITUTION
        elif p.x > self.w - m:
            p.x = self.w - m
            p.vx = -abs(p.vx) * WALL_RESTITUTION
        if p.y < m:
            p.y = m
            p.vy = abs(p.vy) * WALL_RESTITUTION
        elif p.y > self.h - m:
            p.y = self.h - m
            p.vy = -abs(p.vy) * WALL_RESTITUTION

    # -------------------------------------------------------- clusters
    def _group_members(self, piece):
        if not piece.group:
            return [piece]
        return [p for p in self.pieces if p.group == piece.group]

    def _rebuild_offsets(self):
        """Cluster offsets are re-derived from current positions — used
        after a load, when positions came back exactly as saved."""
        self.clusters = {}
        for p in self.pieces:
            if p.group:
                self.clusters.setdefault(p.group, []).append(p.pid)
        for gid, members in self.clusters.items():
            cx = sum(self.piece(pid).x for pid in members) / len(members)
            cy = sum(self.piece(pid).y for pid in members) / len(members)
            self.clusters[gid] = {
                pid: (self.piece(pid).x - cx, self.piece(pid).y - cy)
                for pid in members}

    def _cluster_springs(self, dt):
        for gid, offsets in self.clusters.items():
            members = [self.piece(pid) for pid in offsets
                       if self.piece(pid) is not None]
            if len(members) < 2:
                continue
            cx = sum(p.x for p in members) / len(members)
            cy = sum(p.y for p in members) / len(members)
            k = 1.0 - math.exp(-dt * GROUP_SPRING)
            for p in members:
                ox, oy = offsets[p.pid]
                tx, ty = cx + ox, cy + oy
                p.vx += (tx - p.x) * k * 18.0 * dt
                p.vy += (ty - p.y) * k * 18.0 * dt

    def _snaps(self):
        loose = [p for p in self.pieces]
        for i, a in enumerate(loose):
            for b in loose[i + 1:]:
                if a.group and a.group == b.group:
                    continue
                if math.hypot(a.x - b.x, a.y - b.y) >= SNAP_DIST:
                    continue
                gid = a.group or b.group or self._fresh_group()
                a.group = b.group = gid
                self._rebuild_offsets()
                return          # one click per step — reads as a snap

    def _fresh_group(self):
        gid = self._next_group
        self._next_group += 1
        return gid

    # ---------------------------------------------------- persistence
    def to_dict(self):
        return {"pieces": [p.to_dict() for p in self.pieces],
                "next_group": self._next_group}

    @classmethod
    def from_dict(cls, w, h, data):
        pieces = []
        for row in (data or {}).get("pieces") or ():
            try:
                p = Piece(str(row["id"]), str(row.get("kind", "shard")),
                          float(row["x"]), float(row["y"]),
                          rot=float(row.get("rot", 0.0)))
                p.group = int(row.get("group", 0))
                # positions clamp into the current den — a resized or
                # moved den never strands a piece outside
                m = PIECE_RADIUS + 8.0
                p.x = min(max(p.x, m), max(m, float(w) - m))
                p.y = min(max(p.y, m), max(m, float(h) - m))
                pieces.append(p)
            except (KeyError, TypeError, ValueError):
                continue
        world = cls(w, h, pieces=pieces)
        try:
            world._next_group = max(int((data or {}).get("next_group", 1)),
                                    world._next_group)
        except (TypeError, ValueError):
            pass
        return world
