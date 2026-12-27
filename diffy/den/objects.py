"""The toy — safe scene objects with den-local scoot physics, v2.

v1 was a few shards and one hardcoded weather machine. v2 generalizes:
loose MATERIALS (pieces) and assembled INVENTIONS share the bench.
Inventions are persistent wholes made through the creative grammar
(`craft.py`) — what they are is data; what they do is an effect state
machine driven by contact and time. Everything remains den-local,
deterministic, and free of randomness — the creature supplies the noise.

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

from .craft import EFFECTS, MAX_INVENTIONS, blueprint, clean_invention
from .keepsake import Keepsake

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


class Invention:
    """An assembled whole — persistent, scoot-able, answerable.

    Identity and composition persist; effect state (timers, counts) is
    session texture that never writes itself into continuity. The
    weather machine's timers reproduce the legacy semantics exactly:
    cooldown gates the answer, flash is instant-decay, cloud gathers
    and drifts."""

    __slots__ = ("iid", "bp", "x", "y", "vx", "vy", "rot",
                 "materials", "motif", "params", "created",
                 "flash_until", "cloud_until", "cooldown_until",
                 "tap_count", "glow")

    def __init__(self, iid, bp_key, x, y, *, materials=None, motif=None,
                 params=None, created=None, rot=0.0):
        self.iid = str(iid)
        self.bp = str(bp_key)
        self.x = float(x)
        self.y = float(y)
        self.vx = 0.0
        self.vy = 0.0
        self.rot = float(rot)
        self.materials = dict(materials or {})
        self.motif = dict(motif or {"type": "arc", "key": None})
        self.params = dict(params or {})
        self.created = dict(created or {})
        # transient effect state — never persisted
        self.flash_until = -1.0
        self.cloud_until = -1.0
        self.cooldown_until = -1.0
        self.tap_count = 0
        self.glow = 0.0             # constellation ambient intensity

    @property
    def effect(self):
        spec = blueprint(self.bp)
        return EFFECTS.get(spec["effect"]) if spec else None

    @property
    def kind(self):
        """Renderer routing — the blueprint's effect class names the
        visual family. Legacy readers asking 'weather' still work."""
        spec = blueprint(self.bp)
        return spec["effect"] if spec else "weather"

    def tap(self, now):
        """One touch answered. The legacy weather semantics verbatim:
        flash + cloud + cooldown; chime shares the tap interaction with
        its own channels. Proximity-effects ignore taps honestly."""
        eff = self.effect
        if eff is None or eff["interaction"] != "tap":
            return False
        if now < self.cooldown_until:
            return False
        cd = float(eff.get("cooldown_s", 0.0))
        if self.effect_name == "weather":
            self.flash_until = now + WEATHER_FLASH_S
            self.cloud_until = now + WEATHER_CLOUD_S
        else:
            self.flash_until = now + 0.9     # chime ripple window
        self.cooldown_until = now + cd if cd > 0 else now + 2.0
        self.tap_count += 1
        return True

    @property
    def effect_name(self):
        spec = blueprint(self.bp)
        return spec["effect"] if spec else "weather"

    def fx(self, now):
        """Presentation channels for the renderer — computed here so
        the renderer never needs the den's clock. Weather channels
        reproduce the legacy intensities bit-for-bit; the instance's
        params ride along so composition shows."""
        name = self.effect_name
        if name == "weather":
            flash = 0.0
            if now < self.flash_until:
                flash = max(0.0, (self.flash_until - now) /
                            WEATHER_FLASH_S)
            cloud = 0.0
            if now < self.cloud_until:
                remaining = self.cloud_until - now
                age = WEATHER_CLOUD_S - remaining
                cloud = min(1.0, age / 0.45) * \
                    min(1.0, remaining / (WEATHER_CLOUD_S * 0.45))
            return {"flash": min(1.0, flash), "cloud": min(1.0, cloud),
                    "warmth": float(self.params.get("warmth", 0.35)),
                    "pale": float(self.params.get("pale", 0.4))}
        if name == "constellation":
            # ambient, proximity-fed: glow follows presence, drifting
            # points read the motif. No cooldown — it is a lamp, not
            # a trick.
            return {"glow": min(1.0, self.glow),
                    "drift": (now % 1000.0),
                    "warmth": float(self.params.get("warmth", 0.3)),
                    "speed": float(self.params.get("speed", 1.0)),
                    "size": float(self.params.get("size", 1.0))}
        if name == "chime":
            ripple = 0.0
            if now < self.flash_until:
                ripple = max(0.0, (self.flash_until - now) / 0.9)
            return {"ripple": ripple,
                    "warmth": float(self.params.get("warmth", 0.4)),
                    "decay": float(self.params.get("decay", 1.0))}
        return {}

    def to_dict(self):
        return {"iid": self.iid, "blueprint": self.bp,
                "x": round(self.x, 1), "y": round(self.y, 1),
                "rot": round(self.rot, 3),
                "materials": dict(self.materials),
                "motif": dict(self.motif),
                "params": dict(self.params),
                "created": dict(self.created)}

    @classmethod
    def from_row(cls, row, w, h):
        clean = clean_invention(row, w, h)
        if clean is None:
            return None
        inv = cls(clean["iid"], clean["blueprint"], clean["x"], clean["y"],
                  materials=clean["materials"], motif=clean["motif"],
                  params=clean["params"], created=clean["created"],
                  rot=clean["rot"])
        return inv


class Piece:
    __slots__ = ("pid", "kind", "x", "y", "vx", "vy", "rot", "group",
                 "carried")

    def __init__(self, pid, kind, x, y, rot=0.0):
        self.pid = pid
        self.kind = kind            # "spark" seed | "shard"
        self.x = float(x)
        self.y = float(y)
        self.vx = 0.0
        self.vy = 0.0
        self.rot = float(rot)
        self.group = 0              # 0 = loose; >0 = cluster id
        self.carried = None         # None, or the carrier's key — while
                                    # carried the carrier's motion IS
                                    # the piece's physics; contact,
                                    # friction and walls stand down

    def to_dict(self):
        return {"id": self.pid, "kind": self.kind,
                "x": round(self.x, 1), "y": round(self.y, 1),
                "rot": round(self.rot, 3), "group": self.group}


class Tool:
    """A tool is a small world object with an owner — the ownership
    half of the object model, exercised honestly: it can be carried,
    dropped, transferred, re-acquired. The pickaxe is the reference:
    what it DOES lives in the outcrop harvest loop, never in passive
    generation."""

    __slots__ = ("tid", "kind", "x", "y", "vx", "vy", "rot",
                 "owner", "carried")

    def __init__(self, tid, kind, x, y, owner="world", rot=0.0):
        self.tid = tid
        self.kind = kind            # "pickaxe" — drill class admitted
        self.x = float(x)
        self.y = float(y)
        self.vx = 0.0
        self.vy = 0.0
        self.rot = float(rot)
        self.owner = owner          # "world" | actor key
        self.carried = None         # None, or the carrier's key

    def to_dict(self):
        return {"id": self.tid, "kind": self.kind,
                "x": round(self.x, 1), "y": round(self.y, 1),
                "rot": round(self.rot, 3), "owner": self.owner}

    @classmethod
    def from_row(cls, row, w, h):
        try:
            t = cls(str(row["id"]), str(row.get("kind", "pickaxe")),
                    float(row["x"]), float(row["y"]),
                    owner=str(row.get("owner", "world")),
                    rot=float(row.get("rot", 0.0)))
        except (KeyError, TypeError, ValueError):
            return None
        m = 14.0
        t.x = min(max(t.x, m), max(m, float(w) - m))
        t.y = min(max(t.y, m), max(m, float(h) - m))
        if len(t.owner) > 24:
            t.owner = "world"
        return t


class Outcrop:
    """A crystal formation embedded at the den's edge — the room being
    a living place. Immovable by construction: it is part of the wall,
    not furniture. Integrity counts strikes remaining; depletion yields
    one piece of its kind and the formation is spent. Regrowth, when it
    happens, is the runtime's rare seeded event — never a faucet."""

    __slots__ = ("oid", "x", "y", "integrity", "yield_kind", "size")

    def __init__(self, oid, x, y, integrity=4, yield_kind="shard",
                 size=1.0):
        self.oid = oid
        self.x = float(x)
        self.y = float(y)
        self.integrity = int(integrity)
        self.yield_kind = yield_kind
        self.size = float(size)

    def strike(self):
        """One honest blow. Returns True while the formation still
        stands afterward — False on the blow that breaks it."""
        if self.integrity <= 0:
            return False
        self.integrity -= 1
        return self.integrity > 0

    def to_dict(self):
        return {"id": self.oid, "x": round(self.x, 1),
                "y": round(self.y, 1), "integrity": self.integrity,
                "yield": self.yield_kind, "size": round(self.size, 2)}

    @classmethod
    def from_row(cls, row, w, h):
        try:
            o = cls(str(row["id"]), float(row["x"]), float(row["y"]),
                    integrity=int(row.get("integrity", 4)),
                    yield_kind=str(row.get("yield", "shard")),
                    size=float(row.get("size", 1.0)))
        except (KeyError, TypeError, ValueError):
            return None
        o.x = min(max(o.x, 8.0), max(8.0, float(w) - 8.0))
        o.y = min(max(o.y, 8.0), max(8.0, float(h) - 8.0))
        return o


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
        self._legacy_tap_count = 0      # legacy loose-piece taps only
        self.inventions = []            # assembled wholes (objects v2)
        self.keepsakes = []             # crystallized moments — small,
                                        # heavy, still; never built
        self.tools = []                 # owned small objects (pickaxe)
        self.outcrops = []              # embedded crystal — the room
                                        # being a living place

    # ------------------------------------------------------- the making
    def weather_piece(self):
        """Legacy seam — the weather machine, wherever it lives. v2
        keeps weather INVENTIONS in their own list; pre-migration
        saves may still carry a weather PIECE. Either way the caller's
        weather machine answers through one honest object."""
        for inv in self.inventions:
            if inv.effect_name == "weather":
                return inv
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

    def assemble(self, bp_key, *, materials=None, motif=None, params=None,
                 created=None, participants=None):
        """The v2 transformation, same atomic discipline as the legacy
        snap: the loose pieces on the bench become one invention where
        they lay — one call, one object, no intermediate state. Returns
        the invention, or None when the bench is empty.

        `participants`, when given, is the honest physical truth of the
        making: only pieces in the set join the transformation. A piece
        in small hands halfway across the room is NOT part of what was
        made — it survives the snap still carried."""
        if len(self.inventions) >= MAX_INVENTIONS:
            return None
        taking = self.pieces if participants is None else \
            [p for p in self.pieces if p.pid in participants]
        if len(taking) < 2:
            return None
        spec = blueprint(bp_key)
        if spec is None:
            return None
        cx = sum(p.x for p in taking) / len(taking)
        cy = sum(p.y for p in taking) / len(taking)
        m = PIECE_RADIUS + 8.0
        existing = {inv.iid for inv in self.inventions}
        n = 1
        while "inv_%d" % n in existing:
            n += 1
        inv = Invention("inv_%d" % n, bp_key,
                        min(max(cx, m), max(m, self.w - m)),
                        min(max(cy, m), max(m, self.h - m)),
                        materials=materials or dict(spec["materials"]),
                        motif=motif, params=params, created=created)
        self.inventions.append(inv)
        consumed = {p.pid for p in taking}
        self.pieces = [p for p in self.pieces if p.pid not in consumed]
        self.clusters = {}
        self._rebuild_offsets()
        return inv

    def tap_weather(self, now):
        """One tap answered: the flash, then the little cloud. Returns
        False while the toy is cooling down or absent — a tap is an
        answer, never a loop. v2: the weather machine is an invention
        with its own state machine; the legacy loose-piece path still
        answers exactly as it always did."""
        piece = self.weather_piece()
        if piece is None:
            return False
        if isinstance(piece, Invention):
            # the invention counts its own answers — the world's
            # weather_tap_count derives them (see the property below)
            return piece.tap(now)
        if now < self.weather_cooldown_until:
            return False
        self.weather_flash_until = now + WEATHER_FLASH_S
        self.weather_cloud_until = now + WEATHER_CLOUD_S
        self.weather_cooldown_until = now + WEATHER_COOLDOWN_S
        self._legacy_tap_count += 1
        return True

    @property
    def weather_tap_count(self):
        """Session tap count however the machine is embodied — legacy
        loose piece plus every weather invention. Session texture only,
        never continuity: the runtime uses it purely as a change
        detector for the tap event."""
        return self._legacy_tap_count + sum(
            inv.tap_count for inv in self.inventions
            if inv.effect_name == "weather")

    def weather_fx(self, now):
        """Presentation intensities for the renderer: how visible the
        flash and cloud are right now, 0..1 — computed here so the
        renderer never needs the den's clock. Bit-for-bit the legacy
        channels whether the machine is an invention or a legacy piece."""
        piece = self.weather_piece()
        if isinstance(piece, Invention):
            fx = piece.fx(now)
            return {"flash": fx.get("flash", 0.0),
                    "cloud": fx.get("cloud", 0.0)}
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
    def keepsake_spot(self, prefer=None):
        """Where a pressing would land — deterministic: the preferred
        spot when clear, else the first lattice candidate with
        clearance. Keepsakes rest away from the workbench traffic,
        along the room's quieter edges. Exposed so choreography can
        walk to the spot before the object exists."""
        m = 34.0
        candidates = []
        if prefer is not None:
            candidates.append((float(prefer[0]), float(prefer[1])))
        # quiet-edge lattice, scan order fixed: corners first
        for fx, fy in ((0.82, 0.24), (0.18, 0.24), (0.86, 0.62),
                       (0.14, 0.62), (0.50, 0.20), (0.50, 0.70),
                       (0.30, 0.45), (0.70, 0.45)):
            candidates.append((self.w * fx, self.h * fy))

        def clear(x, y):
            for inv in self.inventions:
                if abs(inv.x - x) < 64.0 and abs(inv.y - y) < 64.0:
                    return False
            for k in self.keepsakes:
                if abs(k.x - x) < 52.0 and abs(k.y - y) < 52.0:
                    return False
            return True

        for cx, cy in candidates:
            cx = min(max(cx, m), max(m, self.w - m))
            cy = min(max(cy, m), max(m, self.h - m))
            if clear(cx, cy):
                return (cx, cy)
        cx, cy = candidates[0]           # a crowded room: overlap is
        return (min(max(cx, m), max(m, self.w - m)),   # honest — the
                min(max(cy, m), max(m, self.h - m)))   # press still lands

    def press_keepsake(self, entry, texture, born, *, prefer=None):
        """One moment crystallized, at the spot the lattice chooses
        (or the preferred one when clear). Returns the keepsake."""
        x, y = self.keepsake_spot(prefer)
        existing = {k.kid for k in self.keepsakes}
        n = 1
        while "keep_%d" % n in existing:
            n += 1
        k = Keepsake("keep_%d" % n,
                     {"kind": entry.get("kind"),
                      "entry_id": int(entry.get("id")),
                      "t": float(entry.get("t") or 0.0)},
                     texture, x, y, born)
        self.keepsakes.append(k)
        return k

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
            if p.carried:
                continue            # a carried piece is where its
                                    # carrier is — no shoves reach it
            for bx, by, bspeed, bradius in all_bodies:
                self._contact(p, dt, (bx, by), bspeed, bradius, now=now)
        # inventions share the bench's physics — scooted by contact,
        # damped by the same friction, walled by the same room. Their
        # interactions answer through their own effect machines.
        for inv in self.inventions:
            nearest_d = 1e9
            for bx, by, bspeed, bradius in all_bodies:
                self._contact_invention(inv, dt, (bx, by), bspeed,
                                        bradius, now=now)
                d = math.hypot(inv.x - bx, inv.y - by)
                nearest_d = min(nearest_d, d)
            self._feed_ambient(inv, dt, nearest_d)
        # keepsakes: no contact physics — they rest where they were
        # pressed. But presence warms them exactly like the ambient
        # lamps: company is what a memory object is for.
        for k in self.keepsakes:
            nearest_k = 1e9
            for bx, by, bspeed, bradius in all_bodies:
                nearest_k = min(nearest_k,
                                math.hypot(k.x - bx, k.y - by) - bradius)
            near = 80.0
            if nearest_k < near:
                k.glow = min(1.0, k.glow + dt * 0.45 *
                             (1.0 - max(0.0, nearest_k) / near + 0.3))
            else:
                k.glow = max(0.12, k.glow - dt * 0.06)
        # tools share the pieces' humble physics — contact-shoved,
        # frictioned, walled — unless carried, when the carrier's body
        # IS their physics exactly as it is for pieces
        for tl in self.tools:
            if tl.carried:
                continue
            for bx, by, bspeed, bradius in all_bodies:
                self._contact(tl, dt, (bx, by), bspeed, bradius, now=now)
        movable = [p for p in self.pieces + self.inventions
                   if not getattr(p, "carried", None)]
        movable += [tl for tl in self.tools if not tl.carried]
        for p in movable:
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

    def _contact_invention(self, inv, dt, body_local, body_speed,
                           body_radius, now=None):
        """A body's touch on an invention: the same soft shove pieces
        feel, plus the interaction the object's effect declares — a tap
        answered once, or presence feeding a lamp."""
        if body_local is None:
            return
        dx = inv.x - float(body_local[0])
        dy = inv.y - float(body_local[1])
        d = math.hypot(dx, dy)
        reach = PIECE_RADIUS + body_radius * 0.55 + CONTACT_PAD * 0.4
        if d >= reach:
            return
        if d < 1e-3:
            nx, ny = 1.0, 0.0
        else:
            nx, ny = dx / d, dy / d
        overlap = (reach - d) / reach
        shove = overlap * (40.0 + body_speed * 0.55)
        inv.vx += nx * shove
        inv.vy += ny * shove
        eff = inv.effect
        if eff is not None and now is not None and \
                eff["interaction"] == "tap" and shove >= WEATHER_TAP_SHOVE:
            inv.tap(now)

    def _feed_ambient(self, inv, dt, nearest_d):
        """Proximity-interactive inventions breathe with presence:
        glow gathers while anyone is near, settles when the room is
        still. Slow enough to read as alive, never a beacon."""
        eff = inv.effect
        if eff is None or eff["interaction"] != "proximity":
            return
        near = 90.0
        if nearest_d < near:
            inv.glow = min(1.0, inv.glow + dt * 0.5 *
                           (1.0 - nearest_d / near + 0.3))
        else:
            inv.glow = max(0.15, inv.glow - dt * 0.08)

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
        members = self._group_members(p) if hasattr(p, "group") else [p]
        for m in members:
            m.vx += nx * shove
            m.vy += ny * shove
        # a real touch on the finished toy is a tap — it answers once,
        # then needs a moment before it will answer again
        if now is not None and getattr(p, "kind", None) == WEATHER_KIND and \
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
                "next_group": self._next_group,
                "inventions": [inv.to_dict() for inv in self.inventions],
                "keepsakes": [k.to_dict() for k in self.keepsakes],
                "tools": [t.to_dict() for t in self.tools],
                "outcrops": [o.to_dict() for o in self.outcrops]}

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
        for row in (data or {}).get("inventions") or ():
            inv = Invention.from_row(row, w, h)
            if inv is not None and \
                    all(i.iid != inv.iid for i in world.inventions):
                if len(world.inventions) < MAX_INVENTIONS:
                    world.inventions.append(inv)
        seen_keep = set()
        for row in (data or {}).get("keepsakes") or ():
            k = Keepsake.from_row(row)
            if k is None or k.kid in seen_keep:
                continue
            m = 30.0
            k.x = min(max(k.x, m), max(m, float(w) - m))
            k.y = min(max(k.y, m), max(m, float(h) - m))
            if len(world.keepsakes) < 12:        # the shelf is finite
                world.keepsakes.append(k)
                seen_keep.add(k.kid)
        for row in (data or {}).get("tools") or ():
            tl = Tool.from_row(row, w, h)
            if tl is not None and all(t.tid != tl.tid for t in world.tools):
                if len(world.tools) < 4:         # bounded honestly
                    world.tools.append(tl)
        for row in (data or {}).get("outcrops") or ():
            o = Outcrop.from_row(row, w, h)
            if o is not None and all(c.oid != o.oid for c in world.outcrops):
                if len(world.outcrops) < 3:      # the walls hold few
                    world.outcrops.append(o)
        return world
