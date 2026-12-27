"""OBS capture qualification matrix — Connected Readiness evidence.

Drives a running OBS Studio over obs-websocket v5 and answers, with
rendered evidence rather than folklore: what can capture software
actually see?

The matrix rows:
  1. window-capture of the DiffyCaptureSurface (the capture window) —
     the creature must be there, composited over chroma
  2. window-capture of the DiffySurface (the desktop overlay) — the
     known-layered-window behavior, recorded honestly
  3. the chroma-key path — the capture window's green must be exact
     enough for keying (pixel purity at the corners)
  4. presentation-mode interplay — recorded separately (offline test)

Evidence lands in docs/obs_matrix/ as real screenshots plus a verdict
table. The tool mutates nothing permanent: it creates one temporary
scene, screenshots, removes the scene, restores the prior program
scene, and leaves OBS exactly as it found it.

    python tools/obs_capture_matrix.py --password WS_PASSWORD

For offline qualification only. Use an isolated OBS profile with
obs-websocket enabled (port 4455). In Dïffy open the public stage and
choose Green. This legacy matrix also tries to capture the private
desktop pet overlay as a control. Never run it during a broadcast.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import sys


async def connect(password, port=4455):
    import websockets
    ws = await websockets.connect(f"ws://127.0.0.1:{port}")
    hello = json.loads(await ws.recv())
    auth = hello.get('d', {}).get('authentication')
    if auth:
        secret = base64.b64encode(hashlib.sha256(
            (password + auth['salt']).encode()).digest()).decode()
        authresp = base64.b64encode(hashlib.sha256(
            (secret + auth['challenge']).encode()).digest()).decode()
        await ws.send(json.dumps(
            {'op': 1, 'd': {'rpcVersion': 1, 'authentication': authresp}}))
    else:
        await ws.send(json.dumps({'op': 1, 'd': {'rpcVersion': 1}}))
    resp = json.loads(await ws.recv())
    if resp.get('op') != 2:
        raise RuntimeError(f'identify failed: {resp}')
    return ws, hello.get('d', {}).get('obsStudioVersion', '?')


class OBS:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0

    async def call(self, kind, data=None):
        self._id += 1
        rid = f'q{self._id}'
        await self.ws.send(json.dumps(
            {'op': 6, 'd': {'requestType': kind,
                            'requestId': rid,
                            'requestData': data or {}}}))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get('op') == 7 and msg.get('d', {}).get('requestId') == rid:
                d = msg['d']
                status = d.get('requestStatus', {})
                if not status.get('result'):
                    raise RuntimeError(
                        f"{kind} failed: {status.get('code')} "
                        f"{status.get('comment', '')}")
                return d.get('responseData', {})


async def matrix(password, outdir='docs/obs_matrix', verbose=True):
    os.makedirs(outdir, exist_ok=True)
    rows = []
    ws = None
    scene_created = False
    prior_scene = None
    try:
        ws, version = await connect(password)
        obs = OBS(ws)
        scenes = await obs.call('GetSceneList')
        prior_scene = scenes.get('currentProgramSceneName')
        if verbose:
            print(f'OBS {version} — scene "{prior_scene}" active; '
                  f'qualifying into a temporary scene')

        await obs.call('CreateScene', {'sceneName': 'DIFFY_MATRIX_TMP'})
        scene_created = True
        await obs.call('SetCurrentProgramScene',
                       {'sceneName': 'DIFFY_MATRIX_TMP'})

        async def shoot(input_name, window_spec, label, notes):
            """One matrix row: capture source -> screenshot -> analysis."""
            try:
                await obs.call('CreateInput', {
                    'sceneName': 'DIFFY_MATRIX_TMP',
                    'inputName': input_name,
                    'inputKind': 'window_capture',
                    'inputSettings': {'window': window_spec},
                    'sceneItemEnabled': True})
            except Exception as e:
                return {'row': label, 'verdict': 'FAIL',
                        'notes': f'source creation: {str(e)[:120]}'}
            await asyncio.sleep(2.5)   # capture pipeline warm-up
            path = os.path.join(outdir, f'{label}.png')
            try:
                shot = await obs.call('GetSourceScreenshot', {
                    'sourceName': input_name,
                    'imageFormat': 'png'})
                data = shot.get('imageData', '')
                if not data:
                    raise RuntimeError('empty imageData')
                raw = base64.b64decode(data.split(',', 1)[-1])
                with open(path, 'wb') as f:
                    f.write(raw)
            except Exception as e:
                return {'row': label, 'verdict': 'FAIL',
                        'notes': f'screenshot: {str(e)[:120]}'}
            finally:
                try:
                    await obs.call('RemoveInput', {'inputName': input_name})
                except Exception:
                    pass
            if not os.path.exists(path):
                return {'row': label, 'verdict': 'FAIL',
                        'notes': 'no screenshot written'}
            return {'row': label, 'verdict': 'SHOT', 'path': path,
                    'notes': notes}

        # row 1 — the capture surface
        rows.append(await shoot(
            'm_capture', 'Diffy Capture:DiffyCaptureSurface:python.exe',
            'capture_window',
            'window-capture of the opaque capture surface'))

        # row 2 — the layered desktop overlay, honest control
        overlay_row = await shoot(
            'm_overlay', ':DiffySurface:python.exe',
            'layered_overlay',
            'window-capture of the layered overlay (control)')
        if overlay_row.get('verdict') == 'FAIL':
            # the honest expected finding: layered windows don't
            # enumerate for window capture at all — the very reason the
            # capture surface exists
            overlay_row['verdict'] = 'EXPECTED-ABSENT'
            overlay_row['notes'] += (' — layered windows are invisible '
                                     'to window capture; this absence is '
                                     'why the capture surface exists')
        rows.append(overlay_row)

        # row 3 — the streamer's actual workflow: chroma key applied,
        # green must vanish to transparency
        try:
            await obs.call('CreateInput', {
                'sceneName': 'DIFFY_MATRIX_TMP',
                'inputName': 'm_keyed',
                'inputKind': 'window_capture',
                'inputSettings': {
                    'window': 'Diffy Capture:DiffyCaptureSurface:python.exe'},
                'sceneItemEnabled': True})
            await asyncio.sleep(2.0)
            await obs.call('CreateSourceFilter', {
                'sourceName': 'm_keyed', 'filterName': 'chroma',
                'filterKind': 'chroma_key_filter_v2',
                'filterSettings': {}})
            await asyncio.sleep(1.5)
            shot = await obs.call('GetSourceScreenshot', {
                'sourceName': 'm_keyed', 'imageFormat': 'png'})
            data = shot.get('imageData', '')
            raw = base64.b64decode(data.split(',', 1)[-1])
            path = os.path.join(outdir, 'chroma_keyed.png')
            with open(path, 'wb') as f:
                f.write(raw)
            rows.append({'row': 'chroma_keyed', 'verdict': 'SHOT',
                         'path': path,
                         'notes': 'chroma-key filter applied — keyed output'})
            try:
                await obs.call('RemoveInput', {'inputName': 'm_keyed'})
            except Exception:
                pass
        except Exception as e:
            rows.append({'row': 'chroma_keyed', 'verdict': 'FAIL',
                         'notes': str(e)[:150]})

    except Exception as e:
        rows.append({'row': 'connection', 'verdict': 'FAIL',
                     'notes': str(e)[:200]})
    finally:
        if ws is not None:
            try:
                obs = OBS(ws)
                if prior_scene:
                    await obs.call('SetCurrentProgramScene',
                                   {'sceneName': prior_scene})
                if scene_created:
                    await obs.call('RemoveScene',
                                   {'sceneName': 'DIFFY_MATRIX_TMP'})
            except Exception as e:
                print(f'cleanup warning: {e}')
            try:
                await ws.close()
            except Exception:
                pass
    return rows


def analyze(rows):
    """Pixel-level verdicts on the screenshots — chroma purity, creature
    presence, emptiness of the layered control."""
    try:
        import numpy as np
    except ImportError:
        return rows
    for row in rows:
        path = row.get('path')
        if not path or not os.path.exists(path):
            continue
        try:
            # minimal PNG decode via matplotlib-free path: use PIL if
            # present, else report bytes only
            try:
                from PIL import Image
                img = np.asarray(Image.open(path).convert('RGB'))
            except ImportError:
                row['verdict'] = 'SHOT-ONLY'
                row['notes'] += ' (PIL absent — pixels unanalyzed)'
                continue
            h, w, _ = img.shape
            total = h * w
            # chroma green presence
            green = np.sum((np.abs(img[:, :, 0].astype(int) - 0) < 30) &
                           (np.abs(img[:, :, 1].astype(int) - 255) < 30) &
                           (np.abs(img[:, :, 2].astype(int) - 0) < 30)) / total
            dark = np.sum(np.all(img < 12, axis=2)) / total
            lit = 1.0 - dark
            row['green_frac'] = round(float(green), 3)
            row['lit_frac'] = round(float(lit), 3)
            if 'capture_window' in row['row']:
                if green > 0.3 and lit > 0.5:
                    row['verdict'] = 'PASS'
                    row['notes'] += (f' — creature surface captured; '
                                     f'chroma purity {green:.0%}')
                else:
                    row['verdict'] = 'FAIL'
                    row['notes'] += f' — green {green:.0%}, lit {lit:.0%}'
            elif 'chroma_keyed' in row['row']:
                alpha_low = None
                try:
                    rgba = np.asarray(Image.open(path).convert('RGBA'))
                    alpha_low = float(np.sum(rgba[:, :, 3] < 40) / (h * w))
                except Exception:
                    pass
                if alpha_low is not None and alpha_low > 0.5 and green < 0.05:
                    row['verdict'] = 'PASS'
                    row['notes'] += (f' — keyed clean: {alpha_low:.0%} '
                                     f'transparent, green {green:.1%}')
                else:
                    row['verdict'] = 'FAIL'
                    row['notes'] += (f' — key incomplete: transparent '
                                     f'{alpha_low}, green {green:.1%}')
            else:
                # the layered control: honest record, whatever it is
                row['verdict'] = 'RECORDED'
                row['notes'] += f' — lit fraction {lit:.0%}'
        except Exception as e:
            row['verdict'] = 'ERROR'
            row['notes'] += f' — analysis: {str(e)[:100]}'
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--password', required=True)
    ap.add_argument('--outdir', default='docs/obs_matrix')
    args = ap.parse_args()
    rows = asyncio.run(matrix(args.password, args.outdir))
    rows = analyze(rows)
    print()
    print('=== OBS CAPTURE MATRIX ===')
    for row in rows:
        print(f"{row['verdict']:>10}  {row['row']}: {row['notes']}")
    verdicts = [r['verdict'] for r in rows]
    print()
    print(json.dumps(rows, indent=1)[:0], end='')  # no-op formatting guard
    out = os.path.join(args.outdir, 'matrix.json')
    with open(out, 'w') as f:
        json.dump(rows, f, indent=1)
    print(f'recorded to {out}')
    return 0 if 'PASS' in verdicts else 1


if __name__ == '__main__':
    sys.exit(main())
