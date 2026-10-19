"""Build Zwoop-icon.ico from Zwoop-icon.png — pure stdlib + numpy.

Pipeline:
  1. Decode the source PNG (8-bit, color type 2 or 6, non-interlaced).
  2. The artwork is a rounded square on a near-black surround: flood-fill
     that surround from the borders to synthesize an alpha channel, then
     feather the edge.
  3. Area-weighted downscale under premultiplied alpha to the standard
     Windows icon sizes.
  4. Write a multi-size .ico — BMP/DIB entries for <=64px (universal
     compatibility) and PNG entries for >=128px (Vista+).

Usage:  python tools/make_icon.py [src.png] [dst.ico]
"""

from __future__ import annotations

import os
import struct
import sys
import zlib

import numpy as np

SIZES_BMP = (16, 24, 32, 48, 64)
SIZES_PNG = (128, 256)
# Surround pixels are ~pure black (sum <= 4); the darkest in-artwork edge
# pixels sit at sum ~60. A threshold of 24 cuts mid-ramp on the rounded
# corner's anti-aliased edge.
SURROUND_LUMA = 24
FEATHER_PX = 2


# ------------------------------------------------------------ png decode
def read_png(path: str) -> np.ndarray:
    """Decode an 8-bit non-interlaced PNG -> (h, w, 4) uint8 RGBA."""
    data = open(path, "rb").read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat = 8, b""
    w = h = bit_depth = color_type = None
    while pos < len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        if ctype == b"IHDR":
            w, h, bit_depth, color_type, _, _, interlace = \
                struct.unpack(">IIBBBBB", chunk)
            if bit_depth != 8 or interlace != 0 or color_type not in (0, 2, 6):
                raise ValueError(
                    f"unsupported PNG: depth={bit_depth} ct={color_type} "
                    f"interlace={interlace}")
        elif ctype == b"IDAT":
            idat += chunk
        pos += 12 + length
        if ctype == b"IEND":
            break
    channels = {0: 1, 2: 3, 6: 4}[color_type]
    raw = zlib.decompress(idat)
    stride = w * channels + 1
    if len(raw) != h * stride:
        raise ValueError("PNG data truncated")

    out = np.zeros((h, w * channels), dtype=np.uint8)
    prev = np.zeros(w * channels, dtype=np.uint8)
    for y in range(h):
        row = np.frombuffer(
            raw[y * stride + 1:(y + 1) * stride], dtype=np.uint8).copy()
        f = raw[y * stride]
        if f == 0:
            pass
        elif f == 1:   # Sub — per-channel cumulative sum
            v = row.reshape(-1, channels).astype(np.uint16)
            row = (np.cumsum(v, axis=0) & 0xFF).astype(np.uint8).ravel()
        elif f == 2:   # Up
            row = ((row.astype(np.uint16) + prev) & 0xFF).astype(np.uint8)
        elif f == 3:   # Average — sequential (left + up)
            r = row.astype(np.uint16)
            p = prev.astype(np.uint16)
            for i in range(len(r)):
                a = r[i - channels] if i >= channels else 0
                r[i] = (r[i] + ((a + p[i]) >> 1)) & 0xFF
            row = r.astype(np.uint8)
        elif f == 4:   # Paeth — sequential
            r = row.astype(np.uint16)
            p = prev.astype(np.int32)
            for i in range(len(r)):
                a = r[i - channels] if i >= channels else 0
                b = p[i]
                c = p[i - channels] if i >= channels else 0
                pp = a + b - c
                pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                r[i] = (r[i] + (a if (pa <= pb and pa <= pc)
                                else (b if pb <= pc else c))) & 0xFF
            row = r.astype(np.uint8)
        else:
            raise ValueError(f"bad filter {f}")
        out[y] = row
        prev = row

    img = out.reshape(h, w, channels)
    if channels == 4:
        return img
    if channels == 3:
        return np.dstack([img, np.full((h, w), 255, np.uint8)])
    g = img[:, :, 0]
    return np.dstack([g, g, g, np.full((h, w), 255, np.uint8)])


# ------------------------------------------------- surround -> alpha
def surround_alpha(img: np.ndarray) -> np.ndarray:
    """Alpha channel: 0 for the near-black border surround, 255 for art,
    feathered over FEATHER_PX pixels at the boundary."""
    h, w = img.shape[:2]
    luma = img[:, :, :3].astype(np.int32).sum(axis=2)
    dark = luma < SURROUND_LUMA

    # Flood the outside region from the borders through `dark` pixels via
    # iterated 4-neighbour dilation restricted to `dark`. Converges in
    # ~(max surround depth) iterations — cheap on a boolean grid.
    m = np.zeros((h, w), dtype=bool)
    m[0, :] = dark[0, :]
    m[-1, :] = dark[-1, :]
    m[:, 0] |= dark[:, 0]
    m[:, -1] |= dark[:, -1]
    m &= dark
    while True:
        grow = m.copy()
        grow[1:, :] |= m[:-1, :]
        grow[:-1, :] |= m[1:, :]
        grow[:, 1:] |= m[:, :-1]
        grow[:, :-1] |= m[:, 1:]
        grow &= dark
        if (grow == m).all():
            break
        m = grow
    alpha = np.where(m, 0, 255).astype(np.float32)

    # Feather: separable box blur over the alpha only (radius FEATHER_PX).
    if FEATHER_PX > 0:
        for axis in (0, 1):
            pad = FEATHER_PX
            ap = np.pad(alpha, [(pad, pad) if a == axis else (0, 0)
                                for a in range(2)], mode="edge")
            # C[i] = sum(ap[:i]) with C[0] = 0 → window sum = C[k:] - C[:-k]
            zshape = list(ap.shape)
            zshape[axis] = 1
            cs = np.concatenate(
                [np.zeros(zshape, dtype=np.float64),
                 np.cumsum(ap, axis=axis, dtype=np.float64)], axis=axis)
            k = 2 * pad + 1
            if axis == 0:
                alpha = (cs[k:, :] - cs[:-k, :]) / k
            else:
                alpha = (cs[:, k:] - cs[:, :-k]) / k
    return alpha


# ------------------------------------------------------ resample (area)
def _axis_weights(in_n: int, out_n: int) -> np.ndarray:
    """(out_n, in_n) area-coverage weight matrix for box downscale."""
    edges = np.arange(out_n + 1, dtype=np.float64) * (in_n / out_n)
    W = np.zeros((out_n, in_n), dtype=np.float32)
    for j in range(out_n):
        lo, hi = edges[j], edges[j + 1]
        i0 = int(np.floor(lo))
        i1 = min(in_n, int(np.ceil(hi)))
        for i in range(i0, i1):
            W[j, i] = min(hi, i + 1) - max(lo, i)
    W /= W.sum(axis=1, keepdims=True)
    return W


def resize_rgba(rgba: np.ndarray, out: int) -> np.ndarray:
    """Area-weighted downscale to (out, out) under premultiplied alpha."""
    f = rgba.astype(np.float32)
    a = f[:, :, 3:4] / 255.0
    f[:, :, :3] *= a                       # premultiply
    Wy = _axis_weights(f.shape[0], out)
    Wx = _axis_weights(f.shape[1], out)
    f = np.einsum("jh,hwc->jwc", Wy, f)
    f = np.einsum("jw,hwc->hjc", Wx, f).transpose(1, 0, 2)
    out_a = f[:, :, 3:4]
    nz = out_a > 0
    rgb = np.zeros_like(f[:, :, :3])
    np.divide(f[:, :, :3], np.maximum(out_a / 255.0, 1e-6),
              out=rgb, where=nz)
    return np.dstack([np.clip(rgb, 0, 255),
                      np.clip(out_a, 0, 255)]).astype(np.uint8)


# ------------------------------------------------------------- png emit
def write_png_rgbx(rgba: np.ndarray) -> bytes:
    """Re-encode an (h, w, 4) array as a filter-0 PNG (for ico entries)."""
    h, w = rgba.shape[:2]

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        return (struct.pack(">I", len(payload)) + ctype + payload
                + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    rows = b"".join(b"\x00" + rgba[y].tobytes() for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(rows, 9))
            + chunk(b"IEND", b""))


# ------------------------------------------------------------- ico emit
def _bmp_entry(rgba: np.ndarray) -> bytes:
    """Classic 32bpp DIB icon image: BITMAPINFOHEADER (h doubled) + XOR
    pixels (bottom-up BGRA) + 1bpp AND mask (all zero = use XOR alpha)."""
    h, w = rgba.shape[:2]
    hdr = struct.pack("<IIIHHIIIIII",
                      40, w, h * 2, 1, 32, 0, w * h * 4, 0, 0, 0, 0)
    bgra = rgba[::-1, :, [2, 1, 0, 3]]          # bottom-up, RGBA->BGRA
    mask_row = ((w + 31) // 32) * 4
    mask = np.zeros(h * mask_row, dtype=np.uint8)
    return hdr + bgra.tobytes() + mask.tobytes()


def write_ico(images: list[tuple[int, np.ndarray]], dst: str) -> None:
    entries = []
    for size, rgba in images:
        if size in SIZES_PNG:
            payload = write_png_rgbx(rgba)
        else:
            payload = _bmp_entry(rgba)
        b = 0 if size >= 256 else size
        entries.append((b, payload))
    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    directory = b""
    for b, payload in entries:
        directory += struct.pack("<BBBBHHII", b, b, 0, 0, 1, 32,
                                 len(payload), offset)
        offset += len(payload)
    with open(dst, "wb") as f:
        f.write(header + directory + b"".join(p for _, p in entries))


# ---------------------------------------------------------------- main
def main() -> int:
    src = sys.argv[1] if len(sys.argv) > 1 else "Zwoop-icon.png"
    dst = sys.argv[2] if len(sys.argv) > 2 else "Zwoop-icon.ico"
    img = read_png(src)
    print(f"decoded {src}: {img.shape[1]}x{img.shape[0]}")
    img = img.copy()
    img[:, :, 3] = np.minimum(img[:, :, 3], surround_alpha(img))
    sizes = SIZES_BMP + SIZES_PNG
    images = [(s, resize_rgba(img, s)) for s in sizes]
    for s, r in images:
        opaque = int((r[:, :, 3] > 8).sum())
        print(f"  {s:>3}px  visible={opaque:>6}/{s * s}")
    write_ico(images, dst)
    print(f"wrote {dst} ({os.path.getsize(dst)} bytes, {len(images)} sizes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
