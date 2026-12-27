"""Returning friends across real TLS and local Windows profile boundaries."""
from __future__ import annotations

import json
from pathlib import Path
import secrets
import ssl
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from diffy.den.friends import Friend, FriendBook, RECENT, recollect
from diffy.den.pairing import CONTACTS, LOCAL, MOVES, REMEMBER, Link, Player, _encode, parse_invite
from diffy.den.playroom import Playroom
from diffy.den.settings import normalize_den


def wait(check):
    end = time.monotonic()+5
    while not check():
        if time.monotonic() > end:
            raise AssertionError("Playdate setup timed out")
        time.sleep(.01)


@unittest.skipUnless(getattr(ssl, "HAS_PSK", False), "requires TLS-PSK")
class Recognition(unittest.TestCase):
    def knock(self, a, b, left="piv", right="que"):
        host = Link.host(Player(left, True), LOCAL, contacts=a)
        self.addCleanup(host.close)
        wait(lambda: host.state == "inviting")
        invitation = host.code
        self.assertEqual(invitation.startswith(REMEMBER), a is not None)
        client = Link.join(Player(right), invitation, contacts=b)
        self.addCleanup(client.close)
        wait(lambda: host.state == "knock" and client.state == "waiting")
        self.assertIsNone(host.friend)
        self.assertIsNone(client.friend)
        self.assertIsNone(host.cast)
        return host, client

    def meet(self, *args):
        host, client = self.knock(*args)
        self.assertTrue(host.approve())
        wait(lambda: host.state == client.state == "playing")
        self.assertEqual(host.cast, client.cast)
        self.assertEqual(host.friend, client.friend)
        self.assertIsNone(host._contacts)
        self.assertIsNone(client._contacts)
        pair = host.friend
        client.close()
        wait(lambda: host.state == "disconnected")
        self.assertIsNone(host.friend)
        self.assertIsNone(client.friend)
        return pair

    def test_role_swap_evolution_and_same_species_stranger(self):
        a = self.meet((), ())
        self.assertEqual(len(a), 32)
        b = self.meet((a,), ())
        self.assertNotEqual(a, b)
        self.assertEqual(self.meet((b, a), (a,), "que.edge", "piv.lumen"), a)
        self.assertEqual(self.meet((b,), (a, b)), b)
        self.assertNotIn(self.meet((), (a, b)), (a, b))

    def test_both_owners_required_in_either_role(self):
        pair = (secrets.token_bytes(32),)
        self.assertIsNone(self.meet(pair, None))
        self.assertIsNone(self.meet(None, pair))
        self.assertIsNone(self.meet(None, None))

    def test_denied_even_if_already_known(self):
        pair = (secrets.token_bytes(32),)
        with patch("diffy.den.pairing._recognize") as recognize:
            a, b = self.knock(pair, pair)
            a.close()
            wait(lambda: b.state == "declined")
            recognize.assert_not_called()
            self.assertIsNone(b.friend)

    def test_wire_is_fresh_padded_and_has_no_pair_keys(self):
        original = ssl.SSLSocket.sendall
        frames = []

        def capture(sock, data, *args, **kwargs):
            frames.append(bytes(data))
            return original(sock, data, *args, **kwargs)

        keys = tuple(secrets.token_bytes(32) for _ in range(CONTACTS))
        with patch.object(ssl.SSLSocket, "sendall", capture):
            self.meet((), ())
            self.meet(keys[:1], keys[:1])
            self.meet(keys, keys[-1:])
        proofs = [f for f in frames if len(f) > 32]
        self.assertEqual([len(p) for p in proofs], [CONTACTS*32]*3)
        self.assertEqual(len(set(proofs)), 3)
        self.assertFalse(any(key in f for key in keys for f in frames))
        self.assertTrue(all(len(f) in (1, 32, CONTACTS*32) for f in frames))


class Rules(unittest.TestCase):
    def test_opt_in_requires_a_boolean_and_version_is_explicit(self):
        for invalid in (False, None, "on", 1, []):
            self.assertFalse(normalize_den({"remember_friends": invalid})["remember_friends"])
        self.assertTrue(normalize_den({"remember_friends": True})["remember_friends"])
        raw = (LOCAL, 44555, bytes(32))
        v2 = _encode(*raw, remember=True)
        self.assertEqual(parse_invite(v2), raw)
        for bad in (v2.replace("den2", "den1"), v2[:-1], "den2-"+_encode(*raw)[5:],
                    v2[:5]+"Z"+v2[6:]):
            self.assertRaises(ValueError, parse_invite, bad)
        self.assertRaises(ValueError, Link, Player("que"), True, [bytes(32)]*(CONTACTS+1))
        self.assertRaises(ValueError, Link, Player("que"), True, [b"bad"])

    def test_malformed_history_never_becomes_a_story(self):
        clean = dict(name="Que", form="que", visits=1, zi_visits=1,
                     recent=[dict(moves=["star"], zi=True)])
        self.assertEqual(Friend.parse("que", clean).visits, 1)
        for patch_data in (dict(form="name"), dict(name="owner"), dict(visits=True),
                           dict(zi_visits=2), dict(zi_visits=0), dict(recent=[]),
                           dict(recent=[dict(moves=["notes"], zi=True)]),
                           dict(recent=[dict(moves=["hop"], zi=True, notes="private")])):
            self.assertRaises(ValueError, Friend.parse, "que", dict(clean, **patch_data))

    def test_greeting_is_local_and_zi_only_recognizes_his_own_friends(self):
        outputs = []
        for welcome, zi in ((False, False), (True, False), (True, True)):
            room = Playroom((320, 240), (Player("piv", True), Player("que")), local=True)
            room.welcome, room.zi_welcome = welcome, zi
            for _ in range(7):
                room.advance(.25)
            frame = np.empty((240, 320, 4), np.uint8)
            room.render_into(frame, 1/60)
            outputs.append((frame.tobytes(), room._target(2), room.turn))
            self.assertIsNone(room.completed)
            for _ in range(11):
                room.advance(.25)
            self.assertEqual(room.completed, (0, "wave"))
        self.assertEqual(len(set(o[0] for o in outputs)), 3)
        np.testing.assert_array_equal(outputs[0][1], outputs[1][1])
        self.assertFalse(np.array_equal(outputs[1][1], outputs[2][1]))
        self.assertEqual(len(set(o[2] for o in outputs)), 1)


@unittest.skipUnless(sys.platform == "win32", "Windows user protection")
class BookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"friends.json"
        self.book = self.reopen()

    def reopen(self):
        return FriendBook(self.path, "owner-a")

    def test_only_completed_moves_and_one_visit_per_session(self):
        self.book.meet("glim", True).complete("private note")
        self.assertFalse(self.path.exists())
        v = self.book.meet("glim", True)
        for move in ("wave", "star", "wave", "bow"):
            v.complete(move)
        self.assertEqual(self.reopen().describe()[0]["recent"], ((("wave", "star", "bow"), True),))
        self.assertEqual(self.reopen().describe()[0]["visits"], 1)
        self.assertEqual(self.reopen().contacts(), ())
        self.book.meet("glim", False).complete("loop")
        row = self.reopen().describe()[0]
        self.assertEqual((row["visits"], row["zi_visits"]), (2, 1))
        self.assertIn("caught", recollect([row], zi=True))
        self.assertIn("orbit", recollect([row]))

    def test_local_and_two_network_friends_never_merge(self):
        left, right = secrets.token_bytes(32), secrets.token_bytes(32)
        for pair in (None, left, right):
            self.book.meet("que", False, pair=pair).complete("star")
        rows = self.reopen().describe()
        self.assertEqual(len({r["name"] for r in rows}), 3)
        self.assertEqual(len(self.reopen().contacts()), 2)
        self.assertEqual(set(rows[0]), {"name", "form", "local", "visits", "zi_visits", "recent"})
        self.assertNotIn(left.hex(), self.path.read_text())
        self.assertNotIn('"star"', self.path.read_text())
        self.book.meet("que.edge", True, pair=left).complete("hop")
        current = self.reopen().describe()[0]
        self.assertEqual(current["name"], rows[1]["name"])
        self.assertEqual((current["visits"], current["form"]), (2, "que.edge"))
        self.assertTrue(self.book.forget(current["name"]))
        self.assertEqual(self.reopen().contacts(), (right,))
        self.assertTrue(self.book.forget())
        self.assertFalse(self.path.exists())

    def test_bounded_and_full_book_does_not_evict_friends(self):
        for i in range(CONTACTS):
            self.book.meet("piv", False, pair=bytes([i])*32).complete("hop")
        self.assertIsNone(self.book.meet("piv", True, pair=secrets.token_bytes(32)))
        for i in range(9):
            self.book.meet("que", i % 2 == 0).complete(MOVES[i%5])
        book = self.reopen()
        self.assertEqual(len(book.contacts()), CONTACTS)
        row = book.describe()[0]
        self.assertEqual((row["visits"], row["zi_visits"], len(row["recent"])), (9, 5, RECENT))

    def test_wrong_profile_corrupt_file_and_explicit_erasure(self):
        self.book.meet("que", True).complete("star")
        other = FriendBook(self.path, "different-owner")
        self.assertTrue(other.blocked)
        self.assertEqual(other.describe(), ())
        self.assertIsNone(other.contacts())
        for content in (b"broken", b'{"schema":55}', b'{"schema":1,"sealed":"bad"}', bytes(70000)):
            self.path.write_bytes(content)
            book = self.reopen()
            self.assertTrue(book.blocked)
            self.assertIsNone(book.meet("piv", False))
            self.assertEqual(self.path.read_bytes(), content)
            self.assertTrue(book.forget())
            self.assertFalse(self.path.exists())

    def test_failed_save_cannot_claim_new_memory_or_erase_an_old_one(self):
        visit = self.book.meet("que", True)
        visit.complete("hop")
        with patch("diffy.den.friends.atomic_json", side_effect=OSError("disk full")):
            visit.complete("bow")
            self.assertTrue(visit.failed)
            self.assertEqual(self.book.describe(), self.reopen().describe())
            self.assertEqual(visit.moves, ("hop",))
        with patch.object(Path, "unlink", side_effect=PermissionError):
            self.assertFalse(self.book.forget("Que"))
        self.assertEqual(self.book.describe(), self.reopen().describe())


@unittest.skipUnless(sys.platform == "win32", "Windows app")
class OwnerControls(unittest.TestCase):
    def setUp(self):
        from diffy.app import DiffyApp
        from diffy.config import Config
        from diffy.creature.identity import CreatureIdentity
        from diffy.experience.store import ExperienceBook
        from diffy.ui.settings_bridge import SettingsBridge
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.path = folder / "friends.json"
        cfg = Config(str(folder / "config.json"))
        cfg.set("den.enabled", True)
        self.app = app = DiffyApp(cfg, use_tray=False)
        app.creature = CreatureIdentity()
        app.creature.adopt("piv")
        app.experience = ExperienceBook(str(folder / "experience.json"))
        self.controls = SettingsBridge(app)
        self.assertFalse(app._friend_book())
        self.assertTrue(self.controls.manage_friends("remember", True))
        app._friend_book().meet("que", True, pair=secrets.token_bytes(32)).complete("star")

    def test_pause_does_not_delete_but_forget_works_while_off(self):
        self.assertEqual(len(self.controls.friend_state()["rows"]), 1)
        self.assertTrue(self.controls.manage_friends("remember", False))
        self.assertFalse(self.app.friend_rows())
        self.assertTrue(self.path.exists())
        self.assertTrue(self.controls.manage_friends("remember", True))
        self.assertEqual(len(self.app.friend_rows()), 1)
        for gate in ("enabled", "persist"):
            self.app.set_experience(gate, False)
            self.assertFalse(self.app.friend_rows())
            self.assertFalse(self.controls.manage_friends("remember", True))
            self.app.set_experience(gate, True)
            self.assertEqual(len(self.app.friend_rows()), 1)
        self.app.cfg.set("den.enabled", False)
        self.assertEqual(self.app.friend_rows(), ())
        self.assertTrue(self.controls.manage_friends("clear"))
        self.assertFalse(self.path.exists())

    def test_forget_everything_and_den_reset_clear_friends(self):
        self.assertTrue(self.app.forget_experience())
        self.assertFalse(self.path.exists())
        self.app._friend_book().meet("glim", False).complete("bow")
        self.app.den = Mock()
        self.assertTrue(self.app.den_reset())
        self.assertFalse(self.app.friend_rows())
        self.assertFalse(self.path.exists())

    def test_book_projection_is_not_in_generic_status_or_presentations(self):
        app = self.app
        name = app.friend_rows()[0]["name"]
        self.assertNotIn(name, json.dumps(app.playdate_state()))
        self.assertNotIn(name, json.dumps(app.companion_profile()))
        app.cfg.set("presentation.enabled", True)
        self.assertFalse(app.friend_rows())
        self.assertFalse(self.controls.manage_friends("clear"))
        self.assertTrue(self.path.exists())

    def test_memory_revocation_cancels_invite(self):
        app = self.app
        app._visit_phase = "inviting"
        app._visit_link = link = Mock()
        app.set_experience("persist", False)
        link.close.assert_called_once()
        self.assertIsNone(app._visit_link)
        self.assertIsNone(app._friends)
        self.assertEqual(app._visit_phase, "idle")

    def test_chat_answers_never_enter_model_history_or_outgoing_requests(self):
        from diffy.mind.controller import DiffyMindController
        app = self.app
        app.cfg.set("mind.persist", True)
        app.cfg.set("mind.model", "fixture")
        provider = Mock()
        app.mind = mind = DiffyMindController(app.cfg, provider=provider)
        self.addCleanup(mind.shutdown)
        mind.friend_provider = app.friend_rows
        mind.companion_provider = app.companion_profile
        name = app.friend_rows()[0]["name"]
        mind.store.add_message("user", "unrelated note")
        original = mind.store.history()
        for endpoint in ("http://127.0.0.1:11434", "https://example.invalid/v1"):
            app.cfg.set("mind.endpoint", endpoint)
            for q in ("Who did we play with?", "Who are Zi’s friends?", "What was our last playdate?",
                      f"Do you remember {name}?", f"Does Zi remember {name}?"):
                self.assertTrue(mind.send(q))
                self.assertIn(name, mind.friend_turn[1])
                self.assertEqual(mind.store.history(), original)
            request = json.dumps(mind._context("Hello.", True))
            self.assertNotIn(name, request)
            self.assertNotIn("playdate", request)
        provider.stream.assert_not_called()
        self.assertTrue(self.controls.manage_friends("forget", name))
        self.assertIsNone(mind.friend_turn)
        self.assertEqual(mind.store.history(), original)
        self.assertTrue(mind.send("Who did we play with?"))
        self.assertNotIn(name, mind.friend_turn[1])

    def test_visiting_zi_is_not_misremembered_as_the_resident(self):
        app = self.app
        room = Playroom((320, 240), (Player("piv", False), Player("que", True)))
        app.den = SimpleNamespace(playroom=room)
        link = SimpleNamespace(hosting=True, friend=secrets.token_bytes(32))
        app._meet_friend(link)
        self.assertFalse(app._friend_visit.zi)
        app._friend_visit.complete("wave")
        app._meet_friend(link)
        self.assertTrue(room.welcome)
        self.assertFalse(room.zi_welcome)
        self.assertEqual(app.friend_rows()[0]["zi_visits"], 0)


if __name__ == "__main__":
    unittest.main()
