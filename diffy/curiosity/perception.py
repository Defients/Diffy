"""Perception: pure frame analysis and Tier-1 window-geometry events.

Frames are low-resolution in-memory samples (1 frame px = `scale`
desktop px). No Win32, no capture — the platform layer hands arrays in.
Cells are keyed by absolute desktop cell so different tiles share one
history; the history itself lives in fixed-capacity SoA arrays indexed
through a bounded key->slot map, so a frame's per-cell statistics are
computed vectorized and Python only touches changed cells / blob BFS.
Own/excluded rects are never analyzed and never leave traces.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass
import math

import numpy as np

from .model import clamp01, rect_center, rects_match

CELL = 6                       # frame px per cell (48 desktop px at scale 8)
MAX_CELLS = 4096
MAX_BLOBS = 64
TRANSITION_FRAC = 0.60         # changed cells over this share => screen transition
SIG_RING = 6                   # recent signatures kept per cell
SIG_LEN = 17                   # 4x4 quantized luma sub-block + edge level
RECENT = 5                     # last-N change flags for motion detection
LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)
_SIG_IDX = np.linspace(0, CELL - 1, 4).astype(int)   # 4x4 sub-block sample


@dataclass
class Frame:
    rect: tuple                # (l, t, r, b) desktop px
    scale: int                 # desktop px per frame px
    rgb: np.ndarray            # uint8 [H, W, 3]
    t: float
    source: str = "tile"       # "tile" | "monitor"


@dataclass
class Blob:
    rect: tuple                # desktop px
    cells: tuple               # absolute desktop cell keys
    mean_change: float
    edge_density: float        # 0..1
    hue: int                   # 0..7
    area: float                # desktop px^2
    kind: str                  # "motion"|"novel"|"pattern"|"transition"
    novelty: float = 0.0
    prominence: float = 0.0    # contributes to `context`
    texty: bool = False        # thin-stroke change => OCR candidate

    @property
    def category(self) -> str:
        return {"novel": "novelty", "pattern": "pattern",
                "transition": "novelty"}.get(self.kind, "motion")


def _hue_bin(rgb) -> int:
    """Coarse 8-bin hue of an rgb triple."""
    r, g, b = (float(v) / 255.0 for v in rgb)
    mx, mn = max(r, g, b), min(r, g, b)
    if mx - mn < 0.08:
        return 0
    if mx == r:
        h = 60.0 * (((g - b) / (mx - mn)) % 6.0)
    elif mx == g:
        h = 60.0 * ((b - r) / (mx - mn) + 2.0)
    else:
        h = 60.0 * ((r - g) / (mx - mn) + 4.0)
    return int(h // 45.0) % 8


def _hue_bins_grid(cell_rgb: np.ndarray) -> np.ndarray:
    """Vectorized 8-bin hue for a (rows, cols, 3) mean-rgb grid."""
    c = cell_rgb.astype(np.float32) / 255.0
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    mx = np.maximum(r, np.maximum(g, b))
    mn = np.minimum(r, np.minimum(g, b))
    span = np.maximum(mx - mn, 1e-6)
    hr = 60.0 * (((g - b) / span) % 6.0)
    hg = 60.0 * ((b - r) / span + 2.0)
    hb = 60.0 * ((r - g) / span + 4.0)
    h = np.where(mx == r, hr, np.where(mx == g, hg, hb))
    return np.where(span < 0.08, 0, (h // 45.0).astype(np.int8) % 8)


class FrameAnalyzer:
    """Cell-grid change/novelty analysis over successive frames.

    History is SoA: `cells` maps absolute desktop cell keys -> slot in
    the fixed arrays (LRU bounded by MAX_CELLS); `free` holds evicted
    slots for reuse.
    """

    def __init__(self):
        self.cells: OrderedDict[tuple, int] = OrderedDict()
        self._free = deque()
        self._luma = np.zeros(MAX_CELLS, np.float32)
        self._edge = np.zeros(MAX_CELLS, np.float32)
        self._hue = np.zeros(MAX_CELLS, np.int8)
        self._ema = np.zeros(MAX_CELLS, np.float32)
        self._count = np.zeros(MAX_CELLS, np.float32)
        self._last_change = np.zeros(MAX_CELLS, np.float64)
        self._recent = np.zeros((MAX_CELLS, RECENT), bool)
        self._recent_pos = np.zeros(MAX_CELLS, np.int8)
        self._sigs = [deque() for _ in range(MAX_CELLS)]   # sig bytes FIFO
        self._sigsets = [set() for _ in range(MAX_CELLS)]  # bytes mirrors
        self._key_of = np.empty(MAX_CELLS, object)
        self._live = np.zeros(MAX_CELLS, bool)
        self._ver = np.zeros(MAX_CELLS, np.int64)  # bumped on alloc + drop
        self._tile_keys: OrderedDict[tuple, tuple] = OrderedDict()
        self._tile_idx: OrderedDict[tuple, tuple] = OrderedDict()
        self.frames_seen = 0

    def _key_grid(self, frame: Frame, rows: int, cols: int,
                  cell_px: float):
        """Absolute desktop cell keys for a tile origin, cached."""
        tid = (tuple(frame.rect), int(frame.scale), rows, cols)
        grid = self._tile_keys.get(tid)
        if grid is None:
            gxs = (np.floor((frame.rect[0]
                             + np.arange(cols) * cell_px) / cell_px)
                   .astype(np.int64))
            gys = (np.floor((frame.rect[1]
                             + np.arange(rows) * cell_px) / cell_px)
                   .astype(np.int64))
            grid = tuple(tuple((int(gxs[c]), int(gys[r]))
                               for c in range(cols))
                         for r in range(rows))
            self._tile_keys[tid] = grid
            if len(self._tile_keys) > 8:
                self._tile_keys.popitem(last=False)
        else:
            self._tile_keys.move_to_end(tid)
        return grid

    def _alloc(self, key):
        if self._free:
            slot = self._free.popleft()
        elif len(self.cells) < MAX_CELLS:
            slot = len(self.cells)
        else:
            _, slot = self.cells.popitem(last=False)
        self.cells[key] = slot
        self._key_of[slot] = key
        self._live[slot] = True
        self._ver[slot] += 1
        return slot

    @staticmethod
    def _masked(frame: Frame, rows: int, cols: int, cell_px: float,
                rects) -> np.ndarray:
        mask = np.zeros((rows, cols), dtype=bool)
        if not rects:
            return mask
        l0, t0 = frame.rect[0], frame.rect[1]
        for r in rects:
            c0 = int(max(0, math.floor((r[0] - l0) / cell_px)))
            c1 = int(min(cols, math.ceil((r[2] - l0) / cell_px)))
            r0 = int(max(0, math.floor((r[1] - t0) / cell_px)))
            r1 = int(min(rows, math.ceil((r[3] - t0) / cell_px)))
            if r1 > r0 and c1 > c0:
                mask[r0:r1, c0:c1] = True
        return mask

    def analyze(self, frame: Frame, own_rects=(), excluded_rects=(),
                sens: float = 0.6) -> list:
        rgb = np.asarray(frame.rgb)
        if rgb.ndim != 3 or rgb.shape[2] < 3:
            return []
        h, w = rgb.shape[0], rgb.shape[1]
        rows, cols = h // CELL, w // CELL
        if rows < 1 or cols < 1:
            return []
        self.frames_seen += 1
        scale = max(1, int(frame.scale))
        cell_px = float(CELL * scale)
        crop = rgb[:rows * CELL, :cols * CELL, :3].astype(np.float32)
        luma = crop @ LUMA
        blocks = luma.reshape(rows, CELL, cols, CELL)
        cell_luma = blocks.mean(axis=(1, 3))
        cell_rgb = crop.reshape(rows, CELL, cols, CELL, 3).mean(axis=(1, 3))
        edge = np.zeros_like(luma)
        edge[:-1, :] += np.abs(np.diff(luma, axis=0))
        edge[:, :-1] += np.abs(np.diff(luma, axis=1))
        cell_edge = edge.reshape(rows, CELL, cols, CELL).mean(axis=(1, 3))
        cell_hue = _hue_bins_grid(cell_rgb)
        masked = self._masked(frame, rows, cols, cell_px,
                              tuple(own_rects) + tuple(excluded_rects))
        thresh = 28.0 - 18.0 * clamp01(sens)

        # absolute desktop cell keys -> history slots; per-tile idx cache
        # validated by a slot version stamp (vectorized, no dict hits in
        # the steady state)
        tid = (tuple(frame.rect), int(frame.scale), rows, cols)
        keys = self._key_grid(frame, rows, cols, cell_px)
        cached = self._tile_idx.get(tid)
        if cached is None:
            idx = np.full((rows, cols), -1, np.int32)
            verc = np.zeros((rows, cols), np.int64)
            get = self.cells.get
            for r in range(rows):
                krow = keys[r]
                for c in range(cols):
                    slot = get(krow[c])
                    if slot is not None:
                        idx[r, c] = slot
                        verc[r, c] = self._ver[slot]
        else:
            idx, verc = cached
            known = idx >= 0
            stale = np.zeros((rows, cols), bool)
            stale[known] = self._ver[idx[known]] != verc[known]
            if stale.any():
                get = self.cells.get
                for r, c in np.argwhere(stale):
                    slot = get(keys[r][c])
                    idx[r, c] = -1 if slot is None else slot
                    verc[r, c] = 0 if slot is None else self._ver[slot]
        self._tile_idx[tid] = (idx, verc)
        self._tile_idx.move_to_end(tid)
        if len(self._tile_idx) > 8:
            self._tile_idx.popitem(last=False)

        valid = idx >= 0
        delta = np.zeros((rows, cols), np.float32)
        delta[valid] = np.abs(
            cell_luma[valid] - self._luma[idx[valid]])
        changed = (delta > thresh) & valid & ~masked
        n_changed = int(changed.sum())

        # screen transition: changed cells cover most of the tile
        if n_changed > TRANSITION_FRAC * rows * cols:
            victims = np.unique(idx[changed])
            live = victims[self._live[victims]]
            for slot in live.tolist():
                key = self._key_of[slot]
                if key is not None:
                    self.cells.pop(key, None)
            self._key_of[live] = None
            self._live[live] = False
            self._ver[live] += 1
            idx[changed] = -1
            self._free.extend(int(s) for s in live)
            return [Blob(rect=tuple(frame.rect), cells=(),
                         mean_change=float(delta[changed].mean()),
                         edge_density=0.0, hue=0,
                         area=float(frame.rect[2] - frame.rect[0])
                         * float(frame.rect[3] - frame.rect[1]),
                         kind="transition", novelty=0.3, prominence=0.4)]

        # first-seen cells get a slot but count as baseline, not change
        fresh = ~valid & ~masked
        if fresh.any():
            fpos = np.argwhere(fresh)
            fr, fc = fpos[:, 0], fpos[:, 1]
            for r, c in fpos:
                idx[r, c] = self._alloc(keys[r][c])
                verc[r, c] = self._ver[idx[r, c]]
            slots_f = idx[fr, fc]
            self._luma[slots_f] = cell_luma[fr, fc]
            self._edge[slots_f] = cell_edge[fr, fc]
            self._hue[slots_f] = _hue_bins_grid(
                cell_rgb[fr, fc][:, None])[:, 0]
            self._ema[slots_f] = 0.0
            self._count[slots_f] = 0.0
            self._last_change[slots_f] = frame.t
            self._recent[slots_f] = False
            self._recent_pos[slots_f] = 0
            for s in slots_f.tolist():
                self._sigs[s].clear()
                self._sigsets[s].clear()

        observed = valid & ~masked
        slots = idx[observed]
        changed_flat = changed[observed]
        # recent change flags (append current observation)
        pos = self._recent_pos[slots]
        self._recent[slots, pos] = changed_flat
        self._recent_pos[slots] = (pos + 1) % RECENT
        # change ema / count / stamps / current stats
        d = delta[observed]
        self._ema[slots] = np.where(changed_flat,
                                    0.7 * self._ema[slots] + 0.3 * d,
                                    0.9 * self._ema[slots])
        self._count[slots] = (self._count[slots] * 0.85
                              + changed_flat.astype(np.float32))
        self._last_change[slots[changed_flat]] = frame.t
        self._luma[slots] = cell_luma[observed]
        self._edge[slots] = cell_edge[observed]
        self._hue[slots] = _hue_bins_grid(cell_rgb[observed])

        # signatures: 4x4 quantized luma sub-block + edge level
        sub = blocks[:, _SIG_IDX, :, :][:, :, :, _SIG_IDX]
        sigs = np.concatenate(
            [(sub / 32.0).astype(np.int8).transpose(0, 2, 1, 3)
             .reshape(rows, cols, 16),
             np.minimum(cell_edge / 32.0, 7).astype(np.int8)[..., None]],
            axis=2)
        newness = np.zeros((rows, cols), bool)
        sigb = sigs.reshape(-1, SIG_LEN).tobytes()
        for r, c in np.argwhere(changed):
            i = int(idx[r, c])
            k = (r * cols + c) * SIG_LEN
            sb = sigb[k:k + SIG_LEN]
            ss = self._sigsets[i]
            q = self._sigs[i]
            newness[r, c] = sb not in ss
            if len(q) == SIG_RING:
                ss.discard(q.popleft())
            q.append(sb)
            ss.add(sb)

        # 8-connected blobs over the changed-cell grid; `lab` records
        # blob id per cell so per-blob aggregates stay vectorized
        blobs_idx = []
        lab = np.full((rows, cols), -1, np.int32)
        seen = np.zeros((rows, cols), bool)
        for r, c in np.argwhere(changed):
            if seen[r, c]:
                continue
            bid = len(blobs_idx)
            group = []
            stack = [(r, c)]
            seen[r, c] = True
            lab[r, c] = bid
            while stack:
                cr, cc = stack.pop()
                group.append((cr, cc))
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        if dr == 0 and dc == 0:
                            continue
                        nr, nc = cr + dr, cc + dc
                        if (0 <= nr < rows and 0 <= nc < cols
                                and changed[nr, nc] and not seen[nr, nc]):
                            seen[nr, nc] = True
                            lab[nr, nc] = bid
                            stack.append((nr, nc))
            blobs_idx.append(group)
            if len(blobs_idx) >= MAX_BLOBS:
                break

        out = []
        still = ~changed & ~masked & (idx >= 0)
        still_any = bool(still.any())
        still_mean = (float(cell_luma[still].mean())
                      if still_any else 0.0)
        if blobs_idx:
            nb = len(blobs_idx)
            cl = lab[changed]                      # blob id per cell
            cpos = np.argwhere(changed)
            inb = cl >= 0                          # cells past MAX_BLOBS
            cl, cpos = cl[inb], cpos[inb]
            cr_, cc_ = cpos[:, 0], cpos[:, 1]
            cnt = np.bincount(cl, minlength=nb).astype(np.float32)
            gchange = np.bincount(cl, weights=delta[cr_, cc_],
                                  minlength=nb) / cnt
            gedge = np.bincount(cl, weights=cell_edge[cr_, cc_],
                                minlength=nb) / cnt
            gluma = np.bincount(cl, weights=cell_luma[cr_, cc_],
                                minlength=nb) / cnt
            gnew = np.bincount(cl, weights=newness[cr_, cc_],
                               minlength=nb) / cnt
            mot = (self._recent[idx[cr_, cc_]].sum(axis=1) >= 3)
            gmot = np.bincount(cl, weights=mot, minlength=nb) / cnt
            minr = np.full(nb, rows); np.minimum.at(minr, cl, cr_)
            maxr = np.zeros(nb, int); np.maximum.at(maxr, cl, cr_)
            minc = np.full(nb, cols); np.minimum.at(minc, cl, cc_)
            maxc = np.zeros(nb, int); np.maximum.at(maxc, cl, cc_)
        for bid, group in enumerate(blobs_idx):
            gk = tuple(keys[r][c] for r, c in group)
            n = len(group)
            motion_ratio = float(gmot[bid])
            new_ratio = float(gnew[bid])
            if motion_ratio >= 0.6:
                kind = "motion"
            elif new_ratio >= 0.5:
                kind = "novel"
            else:
                kind = "pattern"
            strength = clamp01(float(gchange[bid]) / 64.0)
            newness_factor = new_ratio if kind == "novel" else (
                0.35 if kind == "pattern" else 1.0)
            novelty = clamp01(strength * (1.0 - motion_ratio)
                              * newness_factor)
            if kind == "motion":
                novelty = min(0.25, novelty)
            edge_density = clamp01(float(gedge[bid]) / 96.0)
            contrast = (abs(float(gluma[bid]) - still_mean) / 64.0
                        if still_any else 1.0)
            area_frac = n / float(rows * cols)
            prominence = clamp01(0.7 * clamp01(contrast)
                                 + 0.3 * min(1.0, area_frac / 0.05))
            out.append(Blob(
                rect=(float(minc[bid]) * cell_px + frame.rect[0],
                      float(minr[bid]) * cell_px + frame.rect[1],
                      (float(maxc[bid]) + 1) * cell_px + frame.rect[0],
                      (float(maxr[bid]) + 1) * cell_px + frame.rect[1]),
                cells=gk,
                mean_change=float(gchange[bid]),
                edge_density=edge_density,
                hue=int(cell_hue[group[0][0], group[0][1]]),
                area=n * cell_px * cell_px, kind=kind, novelty=novelty,
                prominence=prominence,
                texty=edge_density > 0.30 and n <= 24))
        return out

    def stats(self) -> dict:
        return {"cells": len(self.cells), "frames": self.frames_seen}


def window_events(prev_windows, cur_windows, focused_prev, focused_cur,
                  monitors=()) -> list:
    """Tier-1 observations from window geometry only — no pixels.

    A new rect (not matching any previous rect within 24 px / 10% size)
    is novelty; a focus switch to a different rect is context. Moved or
    resized windows are deliberately not novelty.
    """
    obs = []
    prev = [tuple(w) for w in (prev_windows or ())]
    cur = [tuple(w) for w in (cur_windows or ())]
    for r in cur:
        if any(rects_match(r, p) for p in prev):
            continue
        novelty = 0.5
        area = max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])
        mon = None
        cx, cy = rect_center(r)
        for m in monitors or ():
            if m[0] <= cx <= m[2] and m[1] <= cy <= m[3]:
                mon = m
                break
        mon_area = ((mon[2] - mon[0]) * (mon[3] - mon[1]) if mon
                    else 1920.0 * 1080.0)
        if 0 < area < 0.5 * mon_area:
            novelty += 0.2
        obs.append({"kind": "window", "category": "novelty", "rect": r,
                    "source": "window", "novelty": clamp01(novelty),
                    "context": 0.2})
    if focused_cur is not None:
        if focused_prev is None or not rects_match(tuple(focused_cur),
                                                 tuple(focused_prev)):
            obs.append({"kind": "focus", "category": "context",
                        "rect": tuple(focused_cur), "source": "focus",
                        "novelty": 0.0, "context": 0.6})
    return obs
