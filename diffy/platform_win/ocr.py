"""Local Windows OCR worker for the curiosity numbers watcher.

PRIVACY CONTRACT: crops arrive as in-memory BGRA from the screen
sampler; the only thing that leaves this module is the OCR result the
caller already asked for. Text is never logged, never written to disk,
never sent anywhere.

One persistent hidden PowerShell process
(``-NoProfile -NonInteractive -EncodedCommand``, CREATE_NO_WINDOW) hosts
``Windows.Media.Ocr`` — no runtime dependency on python.net or WinRT
bindings. Requests are single JSON lines on stdin; results are single
JSON lines on stdout, parsed by a reader thread while a control thread
enforces the rate limits: at most 1 request in flight, >= 0.8 s between
sends, <= 40 per minute. A 3 s silence is a hang: the process is killed
and restarted with exponential backoff; more than 3 restarts in 10
minutes reports "OCR unavailable" instead of churning.
"""

from __future__ import annotations

import base64
import json
import logging
import os
from pathlib import Path
import struct
import subprocess
import threading
import time
from collections import deque

log = logging.getLogger("diffy.ocr")

_MIN_GAP_S = 0.8               # between sends
_MAX_PER_MIN = 40
_TIMEOUT_S = 3.0               # a silent request is a hung engine
_MAX_RESTARTS = 3
_RESTART_WINDOW_S = 600.0
_QUEUE_MAX = 2                 # newest wins
_RESULTS_MAX = 512

PS_SCRIPT = r'''
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
  $null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
  $null=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime]
  $null=[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
  $asTask=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
  function Await($op,[Type]$t){ $task=$asTask.MakeGenericMethod($t).Invoke($null,@($op)); $task.Wait(); $task.Result }
  $engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
  if ($null -eq $engine) { '{"id":0,"status":"no-engine"}'; exit }
  '{"id":0,"status":"ready"}'
  [Console]::Out.Flush()
  while (($line = [Console]::In.ReadLine()) -ne $null) {
    $id = -1
    try {
      $req = $line | ConvertFrom-Json
      $id = [long]$req.id
      $bytes = [Convert]::FromBase64String([string]$req.bmp)
      $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
      $writer = New-Object Windows.Storage.Streams.DataWriter($stream)
      $writer.WriteBytes($bytes)
      $null = Await ($writer.StoreAsync()) ([uint32])
      $stream.Seek(0)
      $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
      $bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
      $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
      $words = New-Object 'System.Collections.Generic.List[object]'
      foreach ($l in $res.Lines) {
        foreach ($w in $l.Words) {
          $r = $w.BoundingRect
          $words.Add(@([string]$w.Text, [double]$r.X, [double]$r.Y,
                       [double]$r.Width, [double]$r.Height))
        }
      }
      (@{id=$id; status='ok'; words=[object[]]$words.ToArray()} |
        ConvertTo-Json -Compress -Depth 4)
    } catch {
      (@{id=$id; status='error'} | ConvertTo-Json -Compress)
    }
    [Console]::Out.Flush()
  }
} catch { '{"id":0,"status":"error"}' }
'''


def bmp_encode(w: int, h: int, bgra: bytes) -> bytes:
    """32-bit BI_RGB BMP: positive height = bottom-up rows, so `bgra`
    must already be bottom-up (the sampler's crop layout)."""
    row = w * 4
    assert len(bgra) == row * h
    size = 54 + len(bgra)
    head = struct.pack("<2sIHHI", b"BM", size, 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 32, 0, len(bgra),
                       2835, 2835, 0, 0)
    return head + info + bgra


class OcrWorker:
    """Bounded, rate-limited dispatcher around the PowerShell OCR host.

    `submit(id, w, h, bgra, origin)` queues a crop (bottom-up BGRA);
    `results()` drains `(text, (x, y, w, h))` words already offset into
    desktop coordinates. Disabled workers accept nothing and drop their
    queue, which is how the app pauses OCR (numbers off, hidden, ...).
    """

    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self._enabled = True
        self._queue = deque(maxlen=_QUEUE_MAX)
        self._results = deque(maxlen=_RESULTS_MAX)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._proc = None
        self._reader = None
        self._ctrl = None
        self._in_flight = None       # (id, sent_t, origin)
        self._last_send = -1e9
        self._sends = deque(maxlen=_MAX_PER_MIN)
        self._restarts = deque()
        self._backoff_until = 0.0
        self._status = "idle"
        self.latency_ms = 0.0        # last request round trip

    # ----------------------------------------------------- lifecycle
    def start(self):
        if self._ctrl is not None and self._ctrl.is_alive():
            return
        self._stop.clear()
        self._ctrl = threading.Thread(
            target=self._ctrl_loop, name="diffy-ocr-ctrl", daemon=True)
        self._ctrl.start()

    def shutdown(self, timeout=3.0):
        self._stop.set()
        self._kill()
        for t in (self._ctrl, self._reader):
            if t is not None and t.is_alive():
                t.join(timeout)
        self._ctrl = self._reader = None
        self._status = "off"

    def set_enabled(self, on: bool):
        with self._lock:
            self._enabled = bool(on)
            if not self._enabled:
                self._queue.clear()

    @property
    def status(self) -> str:
        return self._status

    def stats(self) -> dict:
        now = self._clock()
        with self._lock:
            reads = sum(1 for t in self._sends if now - t <= 60.0)
            queued = len(self._queue)
        return {"status": self._status,
                "queued": queued,
                "in_flight": self._in_flight is not None,
                "latency_ms": round(self.latency_ms, 1),
                "reads_min": reads}

    # --------------------------------------------------------- API
    def submit(self, req_id, w, h, bgra, origin) -> bool:
        """Queue a crop; `bgra` is bottom-up (sampler crop layout)."""
        with self._lock:
            if not self._enabled or "unavailable" in self._status:
                return False
            try:
                bmp = bmp_encode(int(w), int(h), bytes(bgra))
            except Exception:
                return False
            self._queue.append((int(req_id), int(w), int(h),
                                base64.b64encode(bmp).decode("ascii"),
                                (float(origin[0]), float(origin[1]))))
        return True

    def results(self) -> list:
        """Drain `(text, (x, y, w, h))` words in desktop coordinates."""
        with self._lock:
            out = list(self._results)
            self._results.clear()
        return out

    # -------------------------------------------------- ctrl thread
    def _ctrl_loop(self):
        while not self._stop.is_set():
            now = self._clock()
            if self._proc is None or self._proc.poll() is not None:
                self._in_flight = None
                if "unavailable" in self._status:
                    self._stop.wait(0.5)
                    continue
                if now < self._backoff_until:
                    self._status = "restarting"
                    self._stop.wait(0.1)
                    continue
                self._spawn()
            if self._in_flight is not None:
                _id, sent, _origin = self._in_flight
                if now - sent > _TIMEOUT_S:
                    self._note_restart(now)
                    self._kill()
                    continue
            self._maybe_send(now)
            self._stop.wait(0.05)
        self._kill()

    def _note_restart(self, now):
        self._restarts.append(now)
        while self._restarts and now - self._restarts[0] > \
                _RESTART_WINDOW_S:
            self._restarts.popleft()
        n = len(self._restarts)
        if n > _MAX_RESTARTS:
            self._status = "OCR unavailable"
            self._backoff_until = float("inf")
            log.warning("OCR unavailable after %d restarts", n)
        else:
            self._status = "restarting"
            self._backoff_until = now + min(60.0, 2.0 ** n)

    def _maybe_send(self, now):
        with self._lock:
            if not self._enabled or self._in_flight is not None or \
                    not self._queue or self._proc is None:
                return
            if now - self._last_send < _MIN_GAP_S:
                return
            while self._sends and now - self._sends[0] > 60.0:
                self._sends.popleft()
            if len(self._sends) >= _MAX_PER_MIN:
                return
            # newest wins — stale crops describe a screen already gone
            req = self._queue.pop()
            self._queue.clear()
        req_id, w, h, b64, origin = req
        line = (json.dumps({"id": req_id, "w": w, "h": h, "bmp": b64},
                           separators=(",", ":")) + "\n").encode("ascii")
        try:
            self._proc.stdin.write(line)
            self._proc.stdin.flush()
        except Exception:
            self._note_restart(now)
            self._kill()
            return
        self._sends.append(now)
        self._last_send = now
        self._in_flight = (req_id, now, origin)
        self._status = "ok"

    # ------------------------------------------------- proc plumbing
    def _spawn(self):
        exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / \
            "System32/WindowsPowerShell/v1.0/powershell.exe"
        if not exe.is_file():
            self._status = "OCR unavailable"
            self._backoff_until = float("inf")
            return
        enc = base64.b64encode(PS_SCRIPT.encode("utf-16-le")).decode()
        try:
            self._proc = subprocess.Popen(
                [str(exe), "-NoProfile", "-NonInteractive", "-Mta",
                 "-EncodedCommand", enc],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            self._proc = None
            self._note_restart(self._clock())
            return
        self._status = "warming"
        self._reader = threading.Thread(
            target=self._read_loop, args=(self._proc,),
            name="diffy-ocr-reader", daemon=True)
        self._reader.start()

    def _kill(self):
        p = self._proc
        self._proc = None
        self._in_flight = None
        if p is not None:
            try:
                p.kill()
            except OSError:
                pass
            for pipe in (p.stdin, p.stdout):
                try:
                    pipe.close()
                except Exception:
                    pass
            try:
                p.wait(timeout=1.0)
            except Exception:
                pass

    def _read_loop(self, proc):
        try:
            for raw in iter(proc.stdout.readline, b""):
                if self._stop.is_set() or proc is not self._proc:
                    return
                try:
                    msg = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                status = msg.get("status")
                if status == "no-engine":
                    self._status = \
                        "OCR unavailable (no recognizer language)"
                    self._backoff_until = float("inf")
                    continue
                if status == "ready":
                    self._status = "ok"
                    continue
                self._resolve(msg)
        except Exception:
            pass
        finally:
            # EOF: the process died — the ctrl loop notices poll()
            if self._status == "warming":
                self._status = "restarting"

    def _resolve(self, msg):
        flight = self._in_flight
        if flight is None or msg.get("id") != flight[0]:
            return
        req_id, sent, origin = flight
        self._in_flight = None
        self.latency_ms = (self._clock() - sent) * 1000.0
        if msg.get("status") != "ok":
            return
        ox, oy = origin
        ws = msg.get("words") or []
        # PowerShell array quirks can nest one level deeper — unwrap to
        # a flat list of [text, x, y, w, h] word entries
        while (len(ws) == 1 and isinstance(ws[0], list) and ws[0]
               and isinstance(ws[0][0], list)):
            ws = ws[0]
        words = []
        for w in ws:
            try:
                text, x, y, ww, hh = w[0], float(w[1]), float(w[2]), \
                    float(w[3]), float(w[4])
            except (TypeError, IndexError, ValueError):
                continue
            words.append((str(text), (x + ox, y + oy, ww, hh)))
        if words:
            with self._lock:
                self._results.extend(words)
