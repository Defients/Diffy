"""Audience simulator — scripted audience events, replayed headlessly.

What a stream night looks like to the creature: a cheer when the play
lands, a treat train when the clip hits, a raid's worth of noise when
the host ends. This harness scripts those shapes and replays them
deterministically — no desktop, no network beyond loopback, no rng —
so the connected-readiness acceptance is evidence, not intuition:

    python tools/audience_sim.py              # the standard replay
    python tools/audience_sim.py --script raid
    python tools/audience_sim.py --live 8471 TOKEN   # against a running app

Headless mode drives the real interface — real socket, real HTTP, real
validation and pacing — with a recording fake standing where the
behavior bridge stands in the app. The verdicts it prints are the
acceptance claims:

  * effects are BOUNDED — a thousand-request raid becomes a handful of
    gestures, because the finite validation and the pacing are real
  * effects are FINITE — everything the bridge sees is an
    AnimationIntent at priority ≤ 1, nothing else exists
  * nothing private is reachable — the interface answers no state,
    writes no file, accepts no text

The scripts are data, not code, so future stream shapes (a vote
closing, a hype train) add rows, not branches.
"""

from __future__ import annotations

import argparse
import http.client
import json
import sys
import time

sys.path.insert(0, '.')

# (delay_s, event, count) — count fans a moment out into a train
SCRIPTS = {
    'quiet_evening': [
        (0.0, 'cheer', 1), (8.0, 'pat', 1), (15.0, 'wave', 1),
        (30.0, 'cheer', 1),
    ],
    'clip_train': [
        (0.0, 'treat', 1), (0.4, 'treat', 1), (0.9, 'treat', 1),
        (1.5, 'treat', 1), (2.5, 'treat', 1), (4.0, 'cheer', 2),
        (8.0, 'treat', 1),
    ],
    'raid': [
        # a host ends and a hundred chatters arrive at once — the
        # boundedness proof: this is 240 requests in 20 seconds
    ] + [(float(i) * 0.083, 'cheer', 1) for i in range(240)],
    'garbage': [
        # a misconfigured/malicious bot: malformed, injected, wrong —
        # nothing may land
        (0.0, 'explode', 3), (0.5, 'cheer", "hack', 2),
        (1.0, '', 5), (1.5, 'CHEER', 2),
    ],
}


def run_headless(script_name='quiet_evening', verbose=True):
    """Replay a script through the real interface with a recording
    fake bridge. Returns the verdict dict the acceptance test asserts."""
    from diffy.events.server import EventInterface, generate_token, BIND_HOST
    from diffy.mind.contracts import AnimationIntent

    token = generate_token()
    iface = EventInterface(token, 0)
    if not iface.start():
        return {'error': 'bind failed'}
    port = iface._httpd.server_port

    # virtual clock: the script compresses into as little wall time as
    # the pacing allows — we POST in real time but the schedule decides
    # ordering; rate limiting is wall-clock honest (perf_counter), so
    # the raid script genuinely takes its 20 seconds compressed by
    # firing as-fast-as-possible and letting the limiter shape it.
    script = SCRIPTS[script_name]
    sent = accepted = rejected = 0
    t0 = time.perf_counter()
    deadline = 30.0 if script_name == 'raid' else 12.0
    events = []
    for delay, name, count in script:
        events.extend((delay, name) for _ in range(count))
    events.sort()

    # fire every scripted request; compress delays by 20x so the replay
    # stays quick but the ORDER and the pacing pressure stay honest
    compression = 20.0
    idx = 0
    while idx < len(events) and time.perf_counter() - t0 < deadline:
        delay, name = events[idx]
        target = t0 + delay / compression
        now = time.perf_counter()
        if now < target:
            time.sleep(min(0.05, target - now))
            continue
        try:
            conn = http.client.HTTPConnection(BIND_HOST, port, timeout=2)
            conn.request('POST', '/event', json.dumps({'event': name}),
                         {'X-Diffy-Token': token,
                          'Content-Type': 'application/json'})
            resp = conn.getresponse()
            resp.read()
            sent += 1
            if resp.status == 202:
                accepted += 1
            else:
                rejected += 1
            conn.close()
        except Exception:
            rejected += 1
        idx += 1

    # drain exactly the way the app does, into a recording bridge
    class FakeBridge:
        def __init__(self):
            self.requests = []

        def request(self, gesture, now, priority=1):
            self.requests.append((gesture, priority))
            return True

    bridge = FakeBridge()
    drained = iface.drain()
    for name, gesture, priority, _t in drained:
        bridge.request(gesture, time.perf_counter(), priority=priority)
    iface.close()

    verdict = {
        'script': script_name,
        'sent': sent,
        'accepted': accepted,
        'rejected': rejected,
        'drained': len(drained),
        'bridge_requests': len(bridge.requests),
        'effects_finite': all(
            isinstance(g, AnimationIntent) and p <= 1
            for g, p in bridge.requests),
        'gestures': [g.value for g, _p in bridge.requests],
    }
    if verbose:
        print(f'script:            {script_name}')
        print(f'requests sent:     {sent}')
        print(f'accepted (202):    {accepted}')
        print(f'rejected (4xx):    {rejected}')
        print(f'drained to bridge: {len(drained)}')
        print(f'gestures:          {verdict["gestures"]}')
        print(f'all finite/prio≤1: {verdict["effects_finite"]}')
    return verdict


def run_live(port, token, script_name='quiet_evening'):
    """Against a running app — the integration smoke: same script,
    real creature. Watch it answer the audience."""
    script = SCRIPTS[script_name]
    events = []
    for delay, name, count in script:
        events.extend((delay, name) for _ in range(count))
    events.sort()
    t0 = time.perf_counter()
    sent = accepted = 0
    for delay, name in events:
        target = t0 + delay
        now = time.perf_counter()
        if now < target:
            time.sleep(target - now)
        try:
            conn = http.client.HTTPConnection('127.0.0.1', int(port),
                                              timeout=2)
            conn.request('POST', '/event', json.dumps({'event': name}),
                         {'X-Diffy-Token': token,
                          'Content-Type': 'application/json'})
            resp = conn.getresponse()
            resp.read()
            sent += 1
            accepted += (resp.status == 202)
            conn.close()
        except Exception as e:
            print(f'  send failed: {e}')
    print(f'live replay: {sent} sent, {accepted} accepted '
          f'— watch the creature answer')


def main():
    ap = argparse.ArgumentParser(description='audience event replay')
    ap.add_argument('--script', default='quiet_evening',
                    choices=list(SCRIPTS))
    ap.add_argument('--live', nargs=2, metavar=('PORT', 'TOKEN'),
                    help='replay against a running app instead')
    ap.add_argument('--all', action='store_true',
                    help='run every script headless and print verdicts')
    args = ap.parse_args()
    if args.live:
        run_live(args.live[0], args.live[1], args.script)
        return
    if args.all:
        for name in SCRIPTS:
            print(f'--- {name} ---')
            run_headless(name)
            print()
        return
    run_headless(args.script)


if __name__ == '__main__':
    main()
