"""Bounded foreground accessibility text, read only on the Mind worker.

No screenshots, clipboard, files, background windows or browser history. The
fixed Windows PowerShell/UIAutomation helper is isolated so a hung accessibility
provider can be killed without hanging the creature. Model text is never code.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

from ..mind.contracts import Cancelled


@dataclass(frozen=True)
class ScreenContext:
    title: str = ""
    text: str = ""
    status: str = "unavailable"

    @property
    def digest(self):
        return hashlib.sha256((self.title + "\n" + self.text).encode("utf-8", "replace")).hexdigest()


def sensitive_text(text):
    return bool(re.search(
        r"\b(password|passwd|api.?key|access.?token|private.?key|social.?security|credit.?card)\b"
        r"|\bBearer\s+[\w.\-]+|\b(?:\d[ -]?){13,19}\b|\b\d{3}-\d{2}-\d{4}\b"
        r"|\b(?:sk-|ghp_|github_pat_)[A-Za-z0-9_\-]{12,}", text, re.I))


# Only immutable application code is executed. Input contains numeric own-window
# exclusions, never user/model text. GetVisibleRanges avoids full-document reads.
SCREEN_SCRIPT = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$req = [Console]::In.ReadToEnd() | ConvertFrom-Json
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DiffyForeground {
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
 [DllImport("user32.dll")] public static extern int GetWindowLongW(IntPtr h, int index);
}
'@
function Result($status, $title = '', $text = '') {
 @{status=$status; title=$title; text=$text} | ConvertTo-Json -Compress
}
try {
 $handle = [DiffyForeground]::GetForegroundWindow()
 if ($handle -eq [IntPtr]::Zero) { Result 'unavailable'; exit }
 if ($req.expected_hwnd -and $handle.ToInt64() -ne [long]$req.expected_hwnd) { Result 'changed'; exit }
 [uint32]$owner = 0
 [void][DiffyForeground]::GetWindowThreadProcessId($handle, [ref]$owner)
 if (@($req.exclude_pids) -contains $owner -or @($req.exclude_hwnds) -contains $handle.ToInt64()) {
  Result 'own-window'; exit
 }
 $root = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
 if ($null -eq $root -or $root.Current.IsOffscreen) { Result 'unavailable'; exit }
 $bounds = $root.Current.BoundingRectangle
 $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
 $queue = New-Object System.Collections.Queue
 $queue.Enqueue(@($root, 0))
 $visible = New-Object System.Collections.ArrayList
 $scanned = 0
 while ($queue.Count -gt 0) {
  $entry = $queue.Dequeue()
  $element = $entry[0]; $depth = [int]$entry[1]
  $scanned++
  if ($scanned -gt 240) { Result 'too-complex'; exit }
  $current = $element.Current
  if ($current.IsOffscreen) { continue }
  $rect = $current.BoundingRectangle
  if ($rect.IsEmpty -or -not $rect.IntersectsWith($bounds)) { continue }
  $native = [IntPtr]::new([long]$current.NativeWindowHandle)
  $passwordStyle = ($native -ne [IntPtr]::Zero -and $current.ClassName -match 'EDIT' -and
    (([DiffyForeground]::GetWindowLongW($native, -16) -band 0x20) -ne 0))
  if ($current.IsPassword -or $passwordStyle) { Result 'protected'; exit }
  [void]$visible.Add($element)
  $child = $walker.GetFirstChild($element)
  if ($null -ne $child -and $depth -ge 12) { Result 'too-complex'; exit }
  while ($null -ne $child) {
   if ($queue.Count -ge 240) { Result 'too-complex'; exit }
   $queue.Enqueue(@($child, ($depth + 1)))
   $child = $walker.GetNextSibling($child)
  }
 }
 $builder = New-Object System.Text.StringBuilder
 $seen = New-Object 'System.Collections.Generic.HashSet[string]'
 foreach ($element in $visible) {
  if ($builder.Length -ge 4000) { break }
  $pattern = $null
  if ($element.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$pattern)) {
   foreach ($range in $pattern.GetVisibleRanges()) {
    $text = $range.GetText([Math]::Max(0, (4000 - $builder.Length)))
    if ($text -and $seen.Add($text)) { [void]$builder.AppendLine($text) }
    if ($builder.Length -ge 4000) { break }
   }
  } elseif ($element.Current.ControlType -eq [System.Windows.Automation.ControlType]::Text -or
      $element.Current.ClassName -match '^(WindowsForms10\.STATIC|Static$)') {
   $text = [string]$element.Current.Name
   if ($text.Length -gt 600) { $text = $text.Substring(0,600) }
   if ($text -and $seen.Add($text)) { [void]$builder.AppendLine($text) }
  }
 }
 if ([DiffyForeground]::GetForegroundWindow() -ne $handle) { Result 'changed'; exit }
 $title = [string]$root.Current.Name
 if ($title.Length -gt 160) { $title = $title.Substring(0,160) }
 $text = $builder.ToString()
 if ($text.Length -gt 4000) { $text = $text.Substring(0,4000) }
 if (-not $text.Trim()) { Result 'no-accessible-text'; exit }
 Result 'ok' $title $text
} catch { Result 'unavailable' }
'''


class ForegroundTextReader:
    def read(self, cancel, exclude_hwnds=(), *, exclude_pids=None, timeout=5, expected_hwnd=None):
        cancel.check()
        executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        if not executable.is_file():
            return ScreenContext(status="unsupported")
        request = json.dumps({"exclude_pids": list(exclude_pids) if exclude_pids is not None else [os.getpid()],
                              "exclude_hwnds": [int(h) for h in exclude_hwnds],
                              "expected_hwnd": int(expected_hwnd) if expected_hwnd else 0})
        encoded = base64.b64encode(SCREEN_SCRIPT.encode("utf-16-le")).decode("ascii")
        process = subprocess.Popen(
            [str(executable), "-NoProfile", "-NonInteractive", "-Mta", "-EncodedCommand", encoded],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        def interrupt():
            if process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass
        cancel.attach(interrupt)
        deadline = time.monotonic() + min(8, max(0.2, timeout))
        first = True
        try:
            while True:
                cancel.check()
                if time.monotonic() >= deadline:
                    return ScreenContext(status="timeout")
                try:
                    output, _errors = process.communicate(input=request.encode("utf-8") if first else None, timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    first = False
            cancel.check()
            if process.returncode or len(output) > 40000:
                return ScreenContext()
            try:
                result = json.loads(output.decode("utf-8-sig"))
                status, title, text = result.get("status"), result.get("title"), result.get("text")
                if status != "ok":
                    return ScreenContext(status=status if isinstance(status, str) else "unavailable")
                if not isinstance(title, str) or not isinstance(text, str):
                    return ScreenContext()
                title, text = title[:160], text[:4000]
                if sensitive_text(title + "\n" + text):
                    return ScreenContext(status="sensitive")
                return ScreenContext(title, text, "ok")
            except (ValueError, UnicodeError, AttributeError):
                return ScreenContext()
        finally:
            interrupt()
            try:
                process.communicate(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
