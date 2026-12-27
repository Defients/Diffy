"""The private invitation and play controls on the Nest's Den page."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox

import numpy as np

from ..den import plans
from ..den.pairing import LOCAL, REMEMBER, parse_invite
from ..den.charms import MOTIFS, jewel
from ..den.playroom import MOVE_NAMES, constellation, title
from ..den.traditions import favorites
from . import nest_theme as T
from .portraits import accent, photo, portrait


class Playdates:
    def __init__(self, parent, nest):
        self.nest, self.bridge = nest, nest.bridge
        self.u = nest._u
        self.frame = tk.Frame(parent, bg=T.C_CARD, padx=self.u(12), pady=self.u(9))
        self.frame.pack(fill="x", padx=self.u(14))
        self.active = False
        self.mode = "home"
        self.layout = None
        self.buttons = {}
        self.zi = True
        self.next_tick = 0.
        self.code = None
        self._last_turn = None
        self.selected = None
        self.piece = 0
        self.response = ""
        self.status = self.preview = self.detail = None

    def _text(self, text, color=T.C_MUTED, bold=False):
        label = tk.Label(self.frame, text=text, fg=color, bg=T.C_CARD, bd=0, anchor="w",
                         font=self.nest._f(10 if bold else 9.5, "semi" if bold else "normal"),
                         justify="left", wraplength=self.u(444))
        label.pack(fill="x", pady=(self.u(2), self.u(4)))
        return label

    def _row(self):
        row = tk.Frame(self.frame, bg=T.C_CARD)
        row.pack(fill="x", pady=self.u(3))
        return row

    def _button(self, row, key, text, command, kind="normal"):
        b = self.nest._action(row, text, command, width=40, height=32, size=12,
                              kind=kind, bg=row.cget("bg"))
        b.pack(side="left", expand=True, fill="x", padx=self.u(2))
        self.buttons[key] = b
        return b

    def _show(self, mode):
        self.mode = mode
        if mode != "review":
            self.code = None
        self.layout = None
        self.sync()
        self.frame.update_idletasks()
        self.nest._jump_to("Playdates")

    def _act(self, key, value=None):
        ok = self.bridge.playdate_action(key, value, zi=self.zi)
        self.code = None
        self.response = ""
        self.mode = "home"
        self.nest._refresh_all()
        if key == "move" and self.detail:
            text = "Requested · " + MOVE_NAMES[value] if ok else "A move is already waiting."
            self.detail.configure(text=text)

    def _review(self):
        code = self.entry.get().strip()
        self.entry.delete(0, "end")
        try:
            self.address = parse_invite(code)[0]
        except (TypeError, ValueError):
            self.status.configure(text="That invite doesn’t look right. Paste the complete code.",
                                  fg=T.C_WARN)
            return
        self.code = code
        self._show("review")

    def _copy(self):
        code = self.bridge.playdate_code()
        try:
            if code:
                self.frame.clipboard_clear()
                self.frame.clipboard_append(code)
                self.detail.configure(text="Copied. Send it privately to just one friend.")
                return
        except tk.TclError:
            pass
        self.detail.configure(text="Couldn’t copy. Check that the invite is still open.")

    def _toggle_zi(self):
        self.zi = not self.zi
        self.buttons["zi"].display(text="✓   Include Zi" if self.zi else "Include Zi", active=self.zi)

    def show_keepsakes(self):
        state = self.bridge.playdate_state()
        if state["phase"] == "idle":
            self._show("friends" if self.bridge.friend_state()["rows"] else "home")
        else:
            self.nest._jump_to("Playdates")

    def _forget(self, name=None):
        subject = f"{name} and their playdates" if name else "all friends and playdates"
        if messagebox.askyesno("Forget playdates?",
                              f"Remove {subject} from this PC? This cannot be undone. "
                              "Your friend controls their own copy.",
                              parent=self.nest.win, default="no"):
            self.bridge.manage_friends("forget" if name else "clear", name)
            self.selected = None
            self._show("home")

    def _memory_controls(self, memory):
        if memory["issue"]:
            self._text(memory["issue"], T.C_WARN)
        if memory["allowed"]:
            self._text("Keep nicknames, games, traditions and keepsakes on this PC. "
                       "Both owners must opt in for a network visit.")
        else:
            self._text("Enable the Den, experience and saving in Trust to remember friends.")
        row = self._row()
        if memory["enabled"] or memory["allowed"]:
            on = memory["enabled"]
            def toggle():
                self.bridge.manage_friends("remember", not on)
                self._show("home")
            button = self._button(row, "remember", ("✓   " if on else "") + "Remember friends", toggle)
            button.display(active=on)
        if memory["rows"]:
            self._button(row, "friends", f"Our friends   ·   {len(memory['rows'])}",
                         lambda: self._show("friends"))
        elif memory["has_file"]:
            self._button(row, "erase", "Erase saved friends", self._forget, "exit")

        if memory["enabled"] and memory["allowed"]:
            requests = memory["requests"]
            def toggle_requests():
                self.response = ""
                self.bridge.manage_friends("requests", not requests)
                self._show("home")
            label = ("✓   " if requests else "") + "Ask for another playdate"
            self._button(self._row(), "requests", label, toggle_requests).display(active=requests)
            self._text("After two days apart, a request can appear in the Nest. Only you can send an invite.")

    def _wish(self, wish, rows):
        self.response = ""
        friend = next(row for row in rows if row["name"] == wish.name)
        form = friend["form"].split(".")[0]
        panel = tk.Frame(self.frame, bg=T.C_BG, padx=self.u(10), pady=self.u(9))
        panel.pack(fill="x", pady=self.u(3))
        art = tk.Label(panel, bg=T.C_BG, bd=0)
        art.image = portrait(art, form, self.u(92), self.u(58), bg=T.C_BG)
        art.configure(image=art.image)
        art.pack(side="left", padx=(0, self.u(10)))
        tk.Label(panel, text="A little request", fg=accent(form), bg=T.C_BG,
                 font=self.nest._f(10, "semi")).pack(anchor="w")
        tk.Label(panel, text=wish.message, fg=T.C_TEXT, bg=T.C_BG, justify="left",
                 wraplength=self.u(315), font=self.nest._f(10)).pack(anchor="w")
        if not wish.local_form:
            self._text("Share a fresh invite privately. Your friend will need to accept.")
        def respond(action):
            if not self.bridge.manage_friends(action, wish.name):
                messagebox.showerror("Playdates", "Couldn’t save your choice. Please try again.",
                                     parent=self.nest.win)
            else:
                self.response = ("Requests paused for a day." if action == "later" else
                                 "No more requests for this friend until you play again.")
            self._show("home")
        row = self._row()
        if wish.local_form:
            self._button(row, "plan", "Play with " + wish.name,
                         lambda: self._act("local", wish.local_form), "primary")
        else:
            self._button(row, "plan", "Plan invite", lambda: self._show("host"), "primary")
        self._button(row, "later", "Tomorrow", lambda: respond("later"))
        self._button(row, "skip", "Skip this time", lambda: respond("skip"), "exit")

        self._button(self._row(), "schedule", "Pick a time with " + wish.name,
                     lambda: self._edit_time(wish.name))

    def _edit_time(self, name):
        self.selected = name
        self._show("calendar")

    def _calendar(self, friend, state):
        name = friend["name"]
        current = next((m for m in state["memory"]["plans"] if m.name == name), None)
        self._text(f"Plan a playdate with {name}", T.C_ACCENT_HI, True)
        self._text("Use local time (YYYY-MM-DD HH:MM) or paste a UTC time.")
        self.when = tk.Entry(self.frame, bg=T.C_BG, fg=T.C_TEXT, insertbackground=T.C_TEXT,
                             font=self.nest._f(13, "semi"), relief="flat", exportselection=False,
                             highlightthickness=1, highlightcolor=T.C_CYAN, highlightbackground=T.C_BORDER)
        self.when.pack(fill="x", ipady=self.u(7))
        def pick(minute):
            self.when.delete(0, "end")
            self.when.insert(0, plans.local_text(minute))
            self.when.selection_range(0, "end")
            self.when.event_generate("<<Picked>>")
        pick(current.plan.minute if current else plans.now_minute()+60)
        row = self._row()
        for label, minutes in (("In 15 min", 15), ("In an hour", 60), ("In a day", 1440)):
            self._button(row, "plus"+str(minutes), label, lambda n=minutes: pick(plans.now_minute()+n))
        if state["zi"]:
            self.zi = current.plan.zi if current else self.zi
            button = self._button(self._row(), "zi", "✓   Include Zi" if self.zi else "Include Zi",
                                  self._toggle_zi)
            button.display(active=self.zi)
        if not friend["local"]:
            self._text("Save a reminder on this PC. You can copy just the time for your friend to review. "
                       "A fresh invite is still needed to play.")
        feedback = self._text("", T.C_CYAN)
        def review(*_):
            try:
                minute = plans.parse_time(self.when.get())
                plans.Plan(minute, False)
                if minute <= plans.now_minute():
                    raise ValueError("Choose a time in the future.")
                if any(m.name != name and m.plan.minute == minute for m in state["memory"]["plans"]):
                    raise ValueError("Another playdate is already set for that minute.")
            except ValueError as error:
                feedback.configure(text=str(error), fg=T.C_WARN)
                return
            feedback.configure(text=plans.local_text(minute)+" local   ·   "+plans.share_time(minute),
                               fg=T.C_CYAN)
            return minute

        def save():
            minute = review()
            if minute is None:
                return
            value = plans.Plan(minute, bool(self.zi and state["zi"]))
            if self.bridge.manage_friends("schedule", (name, value)):
                self.response = ""
                self._show("home")
            else:
                feedback.configure(text="Couldn’t save this plan. Check the time and try again.", fg=T.C_WARN)
        self.when.bind("<<Picked>>", review)
        self.when.bind("<KeyRelease>", lambda _: review() if self.when.get() else None)
        def paste(_):
            try:
                text = self.when.clipboard_get().strip()
                plans.parse_time(text)
            except (tk.TclError, ValueError):
                self.when.delete(0, "end")
                feedback.configure(text="Paste only a date and time, never an invitation code.", fg=T.C_WARN)
                return "break"
            self.when.delete(0, "end")
            self.when.insert(0, text)
            review()
            return "break"
        self.when.bind("<<Paste>>", paste)
        self.when.bind("<Return>", lambda _: save())
        self.when.focus_set()
        review()
        row = self._row()
        self._button(row, "save_time", "Save new time" if current else "Save time", save, "primary")
        self._button(row, "back", "Back", lambda: self._show("home"))

    def _meeting(self, meeting, state):
        name = meeting.name
        plan = meeting.plan
        due = meeting.status == "Time to play"
        panel = tk.Frame(self.frame, bg=T.C_BG, padx=self.u(10), pady=self.u(9))
        panel.pack(fill="x", pady=self.u(4))
        date = plans.local_text(plan.minute)
        stamp = tk.Frame(panel, bg=T.C_CARD_SEL, width=self.u(87), height=self.u(67))
        stamp.pack(side="left", padx=(0, self.u(11)))
        stamp.pack_propagate(False)
        for text, size, color in ((date[-5:], 15, T.C_TEXT), ("LOCAL", 8, T.C_CYAN)):
            tk.Label(stamp, text=text, fg=color, bg=T.C_CARD_SEL,
                     font=self.nest._f(size, "semi")).pack(expand=True)
        def line(text, color, size):
            tk.Label(panel, text=text, fg=color, bg=T.C_BG, justify="left", wraplength=self.u(317),
                     font=self.nest._f(size, "semi")).pack(anchor="w")
        line(meeting.status+"   ·   "+meeting.when.partition("  ·")[0], T.C_CYAN if due else T.C_ACCENT_HI, 9)
        line("With "+name+(" and Zi" if plan.zi else ""), T.C_TEXT, 12)
        line("Let’s "+meeting.activity+" together.", "#FFD595", 9)

        def cancel():
            if messagebox.askyesno("Cancel playdate?", "Remove this plan from your PC? "
                                   "Your friend’s own reminder won’t change.",
                                   parent=self.nest.win, default="no"):
                if not self.bridge.manage_friends("schedule", (name, None)):
                    messagebox.showerror("Playdates", "Couldn’t remove the plan.", parent=self.nest.win)
                self._show("home")

        def start(mode):
            self.zi = plan.zi and state["zi"]
            if mode == "local":
                self._act("local", meeting.local_form)
            else:
                self._show(mode)
        if due:
            row = self._row()
            if meeting.local_form:
                self._button(row, "meet", "Play with "+name, lambda: start("local"), "primary")
            else:
                self._button(row, "meet", "Create invite", lambda: start("host"), "primary")
                self._button(row, "meet_join", "Join with invite", lambda: start("join"))
        row = self._row()
        self._button(row, "change_"+name, "Reschedule", lambda: self._edit_time(name))
        if not meeting.local_form and meeting.status in ("Planned", "Starting soon"):
            def copy_time():
                try:
                    self.frame.clipboard_clear()
                    self.frame.clipboard_append(plans.share_time(plan.minute))
                    hint.configure(text="Only the UTC time was copied. Share it privately.")
                except tk.TclError:
                    hint.configure(text="Couldn’t copy the time.")
            self._button(row, "time_"+name, "Copy time", copy_time)
            hint = self._text("Your friend can paste the time in Pick a time. Changes stay on this PC.")
        self._button(row, "cancel_"+name, "Cancel plan", cancel, "exit")

    def _shelf(self, name, items):
        if not items:
            self._text("Pass the star on your next visit to make a keepsake.")
            return
        self.piece %= len(items)
        item = items[self.piece]

        def browse(offset):
            self.piece += offset
            self._show("friend")

        def edit(action):
            if action == "remove" and not messagebox.askyesno(
                    "Let this keepsake go?", f"Remove this {item.design.title} from your PC? "
                    "The visit and your friend’s copy will stay.", parent=self.nest.win, default="no"):
                return
            if not self.bridge.manage_friends(action, (name, item)):
                messagebox.showerror("Keepsakes", "Couldn’t update this keepsake. Your shelf is unchanged.",
                                     parent=self.nest.win)
            self._show("friend")

        panel = tk.Frame(self.frame, bg=T.C_BG, padx=self.u(6), pady=self.u(6))
        panel.pack(fill="x", pady=self.u(6))
        art = tk.Label(panel, bg=T.C_BG, bd=0)
        icon = jewel(item.design, self.u(100))
        bg = np.array(T.hex_to_rgb255(T.C_BG))
        rgb = icon[..., 2::-1] + (1-icon[..., 3:]/255.)*bg
        art.image = photo(art, np.clip(rgb, 0, 255).astype(np.uint8))
        art.configure(image=art.image)
        art.pack(side="left", padx=self.u(4))
        info = tk.Frame(panel, bg=T.C_BG)
        info.pack(side="left", fill="both", expand=True)
        def label(text, color, size):
            tk.Label(info, text=text, fg=color, bg=T.C_BG, anchor="w",
                     font=self.nest._f(size, "semi")).pack(fill="x")
        label(f"Keepsakes   ·   {self.piece+1} of {len(items)}", T.C_MUTED, 9)
        label(item.design.title, "#FFD595", 13)
        makers = f"Zi and {name}" if item.zi else name
        label(f"Visit {item.visit} with {makers}   ·   {MOVE_NAMES[item.design.motif]}", T.C_TEXT, 9)
        controls = tk.Frame(info, bg=T.C_BG)
        controls.pack(fill="x", pady=self.u(3))
        self._button(controls, "hang", "Take down" if item.hanging else "Hang in Den",
                     lambda: edit("hang"), "primary")
        self._button(controls, "remove", "Let go", lambda: edit("remove"), "exit")
        if len(items) > 1:
            row = self._row()
            self._button(row, "older", "‹   Previous", lambda: browse(-1))
            self._button(row, "newer", "Next   ›", lambda: browse(1))
        self._text(f"Ask in Chat, “What did we make with {name}?”")

    def _tradition(self, friend):
        games = favorites(friend)
        if not games:
            self._text("Play the same game on two visits to give this friend a special hello.")
            return
        first = games[0]
        pupil = favorites(friend, zi=True)
        panel = tk.Frame(self.frame, bg=T.C_BG, padx=self.u(8), pady=self.u(8))
        panel.pack(fill="x", pady=self.u(4))
        art = tk.Label(panel, bg=T.C_BG, bd=0)
        w, h = self.u(100), self.u(70)
        bg = np.empty((h, w, 4), np.uint8)
        bg[:] = (*reversed(T.hex_to_rgb255(T.C_BG)), 255)
        constellation(bg, first.move, w/2, h/2, w/143., .40)
        art.image = photo(art, bg[..., 2::-1].copy())
        art.configure(image=art.image)
        art.pack(side="left", padx=self.u(4))

        def line(text, color, size=9):
            tk.Label(panel, text=text, bg=T.C_BG, fg=color, anchor="w", justify="left",
                     font=self.nest._f(size, "semi"), wraplength=self.u(315)).pack(fill="x")

        line(f"Our hello   ·   {first.title}", T.C_ACCENT_HI, 11)
        line(f"{MOVE_NAMES[first.move]} on {first.visits} recent visits", T.C_TEXT)
        if pupil:
            zi = pupil[0]
            line(f"Zi’s favorite   ·   {MOVE_NAMES[zi.move]}   ·   {zi.visits} visits", T.C_CYAN)
        elif friend["zi_visits"]:
            line("Zi is still finding his favorite.", T.C_CYAN)
        if len(games) > 1:
            line("We also play   ·   " + "  /  ".join(MOVE_NAMES[g.move] for g in games[1:]), T.C_MUTED)
        self._text(f"Ask in Chat, “What’s our tradition with {friend['name']}?”")

    def _album(self, memory):
        def choose(name):
            self.piece = 0
            self.selected = name
            self._show("friend")

        def card(row):
            name = row["name"]
            form = row["form"].split(".")[0]
            line = self._row()
            thumb = tk.Label(line, bg=T.C_CARD, bd=0)
            thumb.art = portrait(thumb, form, self.u(92), self.u(58), bg=T.C_CARD)
            thumb.configure(image=thumb.art)
            thumb.pack(side="left")
            text = tk.Frame(line, bg=T.C_CARD)
            text.pack(side="left", padx=self.u(8))
            label = "On this PC" if row["local"] else title(row["form"])
            tk.Label(text, text=f"{name}   ·   {label}", fg=accent(form), bg=T.C_CARD,
                     font=self.nest._f(10, "semi")).pack(anchor="w")
            count, zi = row["visits"], row["zi_visits"]
            detail = f"{count} playdate{'s' if count != 1 else ''}   ·   {zi} with Zi"
            charms = sum(owner == name for owner, _ in memory["shelf"])
            if charms:
                detail += f"   ·   {charms} kept"
            tk.Label(text, text=detail, fg=T.C_MUTED, bg=T.C_CARD,
                     font=self.nest._f(9)).pack(anchor="w")
            if self.mode == "friends":
                games = favorites(row)
                if games:
                    tk.Label(text, text=games[0].title, fg=T.C_ACCENT_HI, bg=T.C_CARD,
                             font=self.nest._f(9, "semi")).pack(anchor="w")
                action = tk.Frame(line, width=self.u(94), height=self.u(32), bg=T.C_CARD)
                action.pack(side="right")
                action.pack_propagate(False)
                self._button(action, "see_"+name, "See story", lambda: choose(name))
        rows = memory["rows"]
        friend = next((r for r in rows if r["name"] == self.selected), None)
        if self.mode == "friend" and friend:
            card(friend)
            scheduled = any(m.name == self.selected for m in memory["plans"])
            self._button(self._row(), "schedule", "Reschedule" if scheduled else "Pick a time",
                         lambda: self._edit_time(friend["name"]))
            from ..den.friends import recollect
            self._tradition(friend)
            self._shelf(friend["name"], [k for n, k in memory["shelf"] if n == friend["name"]])
            self._text(recollect([friend]), T.C_ACCENT_HI)
            self._text("Our playdates", T.C_TEXT, True)
            for i, (moves, zi) in enumerate(friend["recent"]):
                label = ("Last visit" if not i else f"Visit {friend['visits']-i}") + (" with Zi" if zi else "")
                self._text(label + "   ·   " + "  /  ".join(MOVE_NAMES[m] for m in moves),
                           T.C_ACCENT_HI if not i else T.C_MUTED)
            row = self._row()
            self._button(row, "back", "Our friends", lambda: self._show("friends"))
            self._button(row, "forget", "Forget " + friend["name"],
                         lambda: self._forget(friend["name"]), "exit")
        else:
            self.mode = "friends"
            self._text("Our friends", T.C_TEXT, True)
            self._text("These nicknames belong to this PC. Ask in Chat, “Who did we play with?”")
            self._button(self._row(), "back", "Back to playdates", lambda: self._show("home"))
            for row in rows:
                card(row)
            self._button(self._row(), "erase", "Forget all friends and playdates", self._forget, "exit")

    def _idle(self, state):
        memory = state["memory"]
        if self.mode == "calendar":
            friend = next((r for r in memory["rows"] if r["name"] == self.selected), None)
            if friend:
                self._calendar(friend, state)
                return
            self.mode = "home"
        if self.mode in ("friends", "friend"):
            if memory["rows"]:
                self._album(memory)
                return
            self.mode = "home"
        if state.get("notice"):
            self._text(state["notice"], T.C_ACCENT_HI)
        if state.get("hold"):
            self.mode = "home"
            self.code = None
            self._text(state["hold"])
            if memory["has_file"]:
                self._memory_controls(memory)
            return
        if self.mode == "home":
            for meeting in memory["plans"]:
                self._meeting(meeting, state)
            if memory["wish"]:
                self._wish(memory["wish"], memory["rows"])
            elif self.response and memory["enabled"] and memory["allowed"] and memory["requests"]:
                self._text(self.response, T.C_ACCENT_HI)
            self._text("Invite a dot on this PC", T.C_TEXT, True)
            row = self._row()
            for form in ("que", "piv", "glim"):
                cell = tk.Frame(row, bg=T.C_CARD)
                cell.pack(side="left", fill="x", expand=True)
                tile = tk.Label(cell, bg=T.C_CARD, bd=0, cursor="hand2")
                tile.art = portrait(tile, form, self.u(121), self.u(57), bg=T.C_CARD)
                tile.configure(image=tile.art)
                tile.pack(fill="x")
                line = tk.Frame(cell, bg=T.C_CARD)
                line.pack(fill="x")
                btn = self._button(line, form, title(form), lambda f=form: self._act("local", f))
                tile.bind("<Button-1>", btn.invoke)
            if state["zi"]:
                b = self._button(self._row(), "zi", "✓   Include Zi" if self.zi else "Include Zi",
                                 self._toggle_zi)
                b.display(active=self.zi)
            self._text("Play with a friend", T.C_TEXT, True)
            self._text("Use a private network and a one-time invite. Both owners must agree. "
                       "No desktop, names, chat or memories are shared.")
            row = self._row()
            self._button(row, "host", "Invite a friend", lambda: self._show("host"), "primary")
            self._button(row, "join", "Join a friend", lambda: self._show("join"))
            self._memory_controls(memory)
            return
        self.status = self._text("A private visit", T.C_ACCENT_HI, True)
        self._text("Your friend will see your dot’s form and moves" +
                   (" and Zi" if self.zi and state["zi"] else "") +
                   ". Both PCs see each other’s network address. Visits last up to 30 minutes.")
        if self.mode != "join":
            remember = (memory["enabled"] and memory["allowed"] and not memory["issue"]
                        and (self.mode == "host" or self.code.startswith(REMEMBER)))
            self._text("Remember friends is on. Both owners must opt in for recognition."
                       if remember else "Temporary visit. Neither app will remember this playdate.",
                       T.C_ACCENT_HI)
        if self.mode == "host":
            self._text("Choose the address your friend can reach. This opens one temporary "
                       "listener. Keep the code private and never forward a router port.")
            for ip in self.bridge.playdate_addresses():
                label = "This PC only" if ip == LOCAL else "Private network  ·  " + ip
                self._button(self._row(), ip, label, lambda addr=ip: self._act("host", addr))
        elif self.mode == "join":
            self._text("Paste your friend’s invitation. Review it before connecting.")
            self.entry = tk.Entry(self.frame, bg=T.C_BG, fg=T.C_TEXT, show="•",
                                  exportselection=False, insertbackground=T.C_TEXT,
                                  relief="flat", highlightthickness=1, highlightcolor=T.C_CYAN,
                                  highlightbackground=T.C_BORDER, font=self.nest._f(10),
                                  validate="key", validatecommand=(
                                      self.frame.register(lambda s: len(s) <= 64), "%P"))
            self.entry.pack(fill="x", ipady=self.u(6), pady=self.u(5))
            self.entry.bind("<Return>", lambda _: self._review())
            self.entry.focus_set()
            self._button(self._row(), "review", "Review invite", self._review, "primary")
        else:
            destination = "This PC" if self.address == LOCAL else self.address
            self._text("Request a visit to " + destination + " only if you trust the sender.")
            self._button(self._row(), "request", "Request visit",
                         lambda: self._act("join", self.code), "primary")
        self._button(self._row(), "back", "Back", lambda: self._show("home"))

    def _draw(self, state):
        for child in self.frame.winfo_children():
            child.destroy()
        self.buttons.clear()
        self.status = self.preview = self.detail = self.greeting = None
        phase = state["phase"]
        if phase == "idle":
            self._idle(state)
            return
        self.code = None
        self.status = self._text("", T.C_ACCENT_HI, True)
        if phase == "playing":
            self._last_turn = None
            self.preview = tk.Label(self.frame, bg=T.C_CARD, bd=0)
            self.preview.pack(pady=self.u(3))
            memory = state["memory"]
            prior = memory["prior"]
            if memory["issue"]:
                self._text(memory["issue"], T.C_WARN)
            elif prior:
                name = prior["name"]
                if prior["visits"]:
                    who = "We both remember" if memory["zi"] and prior["zi_visits"] else "I remember"
                    moves = prior["recent"][0][0]
                    games = favorites(prior)
                    pupil = favorites(prior, zi=True) if memory["zi"] else ()
                    favorite = games[0].move if games else ("star" if "star" in moves else moves[-1])
                    greeting = f"{who} {name}!   ·   Visit {prior['visits']+1}"
                    if games:
                        greeting += "   ·   " + games[0].title
                    self.greeting = self._text(greeting, T.C_ACCENT_HI, True)
                    self.greeting_text = greeting
                    buttons = self._row()
                    different = pupil and pupil[0].move != favorite
                    label = "Play our favorite" if games else "Play it again"
                    if different:
                        label = "My pick"
                    self._button(buttons, "again", label+"   ·   "+MOVE_NAMES[favorite],
                                 lambda: self._act("move", favorite))
                    if different:
                        move = pupil[0].move
                        self._button(buttons, "zi_again", "Zi   ·   "+MOVE_NAMES[move],
                                     lambda m=move: self._act("move", m))
                else:
                    self._text(f"New friend   ·   {name}   ·   {('First move saved' if memory['saved'] else 'Finish a move to remember')}",
                               T.C_ACCENT_HI)
            self.crafting = self._text("", "#FFD595")
            self.detail = self._text("Choose the next move or let them take turns.")
            for choices in (("star", "wave"), ("hop", "loop", "bow")):
                row = self._row()
                for move in choices:
                    self._button(row, move, MOVE_NAMES[move], lambda m=move: self._act("move", m))
        elif phase == "inviting":
            self.detail = self._text("Copy this one-time code and send it privately. "
                                     "It includes your address and key. Clipboard history may keep a copy.")
            self._button(self._row(), "copy", "Copy private invite", self._copy, "primary")
        elif phase == "knock":
            self._text("Someone with the code is waiting. Confirm with your friend before "
                       "letting them in. No dot has crossed yet.")
            self._button(self._row(), "approve", "Let them in", lambda: self._act("approve"), "primary")
        elif phase in ("connecting", "waiting"):
            self._text("The host must let you in before any forms or moves are exchanged.")
        label = {"playing": "End playdate", "knock": "Decline"}.get(phase, "Cancel")
        self._button(self._row(), "leave", label, lambda: self._act("leave"), "exit")

    def sync(self):
        if not hasattr(self.bridge, "playdate_state"):
            return
        state = self.bridge.playdate_state()
        memory = state["memory"] = self.bridge.friend_state()
        phase = state["phase"]
        self.active = phase != "idle"
        layout = (phase, self.mode, state.get("zi"), state.get("hold"), state.get("notice"),
                  memory["enabled"], memory["allowed"], memory["issue"], memory["has_file"],
                  memory["requests"], memory["wish"] if self.mode == "home" else None,
                  memory["plans"] if self.mode in ("home", "friend") else None,
                  memory["saved"], memory["rows"] if phase == "idle" else None, memory["shelf"])
        if layout != self.layout:
            self.layout = layout
            self._draw(state)
        if phase == "playing":
            left, right = map(title, state["forms"])
            cast = left + ("   ·   Zi   ·   " if state["trio"] else "   ·   ") + right
            label = "Here" if state["local"] else ("You’re left" if state["hosting"] else "You’re right")
            self.status.configure(text=f"{cast}     /     {label}")
            motif = state["motif"]
            charm = MOTIFS[motif]
            if memory["issue"]:
                hint = "New keepsakes stay here for this visit."
            elif memory["full"]:
                hint = "Shelf full · Let a keepsake go after the visit."
            elif any(k.design.motif == motif for k in memory["kept"]):
                hint = f"{charm} saved   ·   Try another move before the next pass."
            else:
                hint = (f"Making a {charm} together" if state["move"] == "star" else
                        f"Pass the star to make a {charm}")
                if not memory["prior"]:
                    hint += "   ·   This visit only"
            if self.greeting is not None and memory["saved"]:
                prior = memory["prior"]
                games = favorites(memory["rows"][0])
                old = favorites(prior)
                line = self.greeting_text
                if games and (not old or games[0].move != old[0].move):
                    line = f"Next time with {prior['name']}   ·   {games[0].title}"
                if self.greeting["text"] != line:
                    self.greeting.configure(text=line)
            if self.crafting["text"] != hint:
                self.crafting.configure(text=hint)
            if state["beat"] != self._last_turn:
                self._last_turn = state["beat"]
                leader = right if state["lead"] else left
                if left == right:
                    leader += " on the right" if state["lead"] else " on the left"
                self.detail.configure(text=f"{leader} leads  ·  Choose a move for the next turn.")
            for move in MOVE_NAMES:
                self.buttons[move].display(active=move == state["move"])
            frame = self.bridge.playdate_preview()
            if frame is not None:
                h, w = frame.shape[:2]
                factor = min(self.u(350)/w, self.u(165)/h)
                yy = np.linspace(0, h-1, int(h*factor), dtype=int)
                xx = np.linspace(0, w-1, int(w*factor), dtype=int)
                pixels = frame[yy[:, None], xx]
                pixels[~pixels.any(axis=2)] = T.hex_to_rgb255(T.C_CARD)
                self.preview.art = photo(self.preview, pixels)
                self.preview.configure(image=self.preview.art)
        elif self.active:
            names = {"opening": "Opening a private invite", "inviting": "Invite ready",
                     "connecting": "Connecting", "waiting": "Waiting for your friend",
                     "knock": "A friend is at the door"}
            self.status.configure(text=f"{names.get(phase, 'Waiting')}   ·   {state.get('seconds', 0)} s")

    def tick(self, now):
        if now >= self.next_tick:
            self.next_tick = now + (.09 if self.active else .5)
            self.sync()
