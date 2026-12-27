"""Discovery Journal and Glasshouse on the existing single Tk UIHost.

No database work or graph physics in Tk callbacks. The tree is also the
keyboard/text alternative to the decorative node map.
"""
from __future__ import annotations

import datetime
import math
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox

from ..learning.model import CATEGORIES, GESTURES, graph_nodes
from ..learning.settings import normalize_learning
from ..platform_win import nest_window as nw
from . import cosmotech
from . import nest_theme as T

SHAPES = {"episodic": "○", "semantic": "◆", "hypothesis": "△", "behavioral": "□", "dream": "✧"}


class Glasshouse:
    def __init__(self, host, runtime, on_forget=None):
        self.host, self.runtime = host, runtime
        self.on_forget = on_forget
        self.window = None
        self.is_open = False
        self._version = -1
        self._rows = {}
        self._shown = []
        self._selected = None
        self._dream_window = None
        self._next = 0.0
        self._motion = False
        self._phase = 0.0
        self._reduce_motion = True
        self._report_next = 0.0

    def hwnd(self):
        """Real top-level HWND — the frame wrapper, not the Tk client.

        `winfo_id()` returns the inner client window whose parent is the
        wm frame; every other companion surface reports the frame so own
        -window exclusion and click-away detection agree on identity."""
        return cosmotech.frame_hwnd(self.window) if self.is_open else 0

    def open(self):
        if self.is_open:
            self.window.deiconify()
            self.window.lift()
            return
        self.window, body = cosmotech.toplevel(
            self.host.acquire_root(), title="Dïffy · The Glasshouse",
            borderless=True, topmost=False, toolwindow=False,
            on_close=self.close_window, on_escape=self.close_window)
        w = self.window
        cosmotech.titlebar(w, body, title="THE GLASSHOUSE",
                           on_close=self.close_window,
                           on_minimize=w.iconify, maximizable=True)
        # Map once, centered inside the pointer's monitor work area.
        min_w, min_h = 900, 740
        try:
            cx, cy = w.winfo_pointerx(), w.winfo_pointery()
            _mon, work = nw.monitor_work_area(cx, cy)
            scale = nw.dpi_for_point(cx, cy) / 96
            ww = min(round(1060 * scale), work[2] - work[0])
            wh = min(round(780 * scale), work[3] - work[1])
            min_w = min(round(900 * scale), ww)
            min_h = min(round(740 * scale), wh)
            x, y = nw.clamp_inside(work, cx - ww // 2, cy - wh // 2,
                                   ww, wh)
            w.geometry(f"{ww}x{wh}+{x}+{y}")
        except Exception:
            w.geometry("1060x780")
        w.minsize(min_w, min_h)
        cosmotech.size_grip(w, body, min_w=min_w, min_h=min_h)
        self.is_open = True
        top = ttk.Frame(body, padding=14)
        top.pack(fill="x")
        ttk.Label(top, text="Small theories. Visible evidence. Room to change.").pack(side="right")
        # Reserve the status line before the notebook claims spare height.
        self.notice = ttk.Label(body, text="", wraplength=980, padding=(14, 6))
        self.notice.pack(side="bottom", fill="x")
        self.notice.bind("<Configure>", lambda e: self.notice.configure(
            wraplength=max(1, e.width - 34)))
        self.tabs = ttk.Notebook(body)
        self.tabs.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.journal = ttk.Frame(self.tabs, padding=10)
        self.map_page = ttk.Frame(self.tabs, padding=10)
        self.teach_page = ttk.Frame(self.tabs, padding=14)
        self.report_page = ttk.Frame(self.tabs, padding=14)
        self.controls = ttk.Frame(self.tabs, padding=14)
        for page, title in ((self.journal, "Discovery Journal"), (self.map_page, "Glasshouse"),
                            (self.teach_page, "Teach me"), (self.report_page, "Diff Report"), (self.controls, "Controls")):
            self.tabs.add(page, text=title)
        filters = ttk.Frame(self.journal)
        filters.pack(fill="x", pady=(0, 8))
        ttk.Label(filters, text="Search").pack(side="left")
        self._dream_window = None
        self.query = tk.StringVar()
        self.search = cosmotech.mk_entry(filters, self.query, 26)
        self.search.pack(side="left", padx=8)
        self.category = tk.StringVar(value="all")
        ttk.Combobox(filters, textvariable=self.category, state="readonly", width=14,
                     values=("all",) + CATEGORIES).pack(side="left")
        self.status_filter = tk.StringVar(value="all")
        ttk.Combobox(filters, textvariable=self.status_filter, state="readonly", width=13,
                     values=("all", "observed", "suspected", "confirmed", "corrected", "rejected", "imagined")).pack(side="left", padx=8)
        for v in (self.query, self.category, self.status_filter):
            v.trace_add("write", self._change_filter)
        cosmotech.button(filters, "Clear filters", self._clear_filters).pack(side="left", padx=6)
        w.bind("<Control-f>", lambda e: (self.tabs.select(self.journal), self.search.focus_set()))
        # Let the record list and evidence share whatever height is left.
        # Each scrolls independently, even on a short work area.
        records = ttk.Frame(self.journal)
        records.pack(fill="both", expand=True)
        records.columnconfigure(0, weight=1)
        records.rowconfigure(0, weight=5, uniform="records")
        records.rowconfigure(1, weight=6, uniform="records")
        self.tree = ttk.Treeview(records, columns=("status", "category", "content"),
                                 show="headings", selectmode="browse", height=2)
        for key, label, width in (("status", "Status", 95), ("category", "Kind", 90), ("content", "What Dïffy noticed / thinks", 640)):
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, minwidth=70)
        scroll = ttk.Scrollbar(records, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.bind("<<TreeviewSelect>>", self._select)
        self.tree.bind("<Return>", lambda e: self._why())
        self.detail = tk.Text(records, height=2, wrap="word", bg=T.C_PANEL, fg=T.C_TEXT,
                              insertbackground=T.C_CYAN, relief="flat", font=(T.FONT_MAIN, 10), padx=10, pady=8)
        detail_scroll = ttk.Scrollbar(records, command=self.detail.yview)
        self.detail.configure(yscrollcommand=detail_scroll.set)
        self.detail.grid(row=1, column=0, sticky="nsew", pady=8)
        detail_scroll.grid(row=1, column=1, sticky="ns", pady=8)
        actions = ttk.Frame(self.journal)
        actions.pack(fill="x")
        self._journal_actions = {}
        for i, (title, callback) in enumerate((("Confirm", lambda: self._feedback("confirm")),
            ("Correct…", self._correct), ("Reject", lambda: self._feedback("reject")), ("Why?", self._why),
            ("Forget", self._forget), ("Suppress subject", self._suppress), ("Link…", self._relate),
            ("Related →", self._related), ("Enjoyed gesture", lambda: self._feedback("positive")),
            ("Less of that", lambda: self._feedback("negative")),
            ("Undo gesture feedback", lambda: self.runtime.submit("undo_feedback", ident=self._selected)))):
            button = cosmotech.button(actions, title, callback)
            button.grid(row=i//5, column=i%5, sticky="ew", padx=2, pady=2)
            self._journal_actions[title] = button
        for i in range(5):
            actions.columnconfigure(i, weight=1)
        self.question_box = ttk.LabelFrame(self.journal, text="A question with a reason", padding=6)
        self.question_box.pack(fill="x", pady=(8, 0))
        self.question_text = ttk.Label(self.question_box, text="No question ready.", wraplength=890)
        self.question_text.pack(fill="x")
        self.question_text.bind("<Configure>", lambda e: self.question_text.configure(
            wraplength=max(1, e.width - 4)))
        q_actions = ttk.Frame(self.question_box)
        q_actions.pack(anchor="w")
        for label, action in (("Yes", "confirm"), ("No", "reject"), ("Later", "postpone"), ("Dismiss", "dismiss")):
            cosmotech.button(q_actions, label, lambda a=action: self._answer(a)).pack(side="left", padx=2)
        cosmotech.button(q_actions, "Disable questions", lambda: self._set("curiosity", "off")).pack(side="left")
        self._build_map()
        self._build_teaching()
        self._build_report()
        self._build_controls()
        self._version = -1
        self.refresh()
        w.deiconify()
        cosmotech.appwindow(w)

    def _build_map(self):
        bar = ttk.Frame(self.map_page)
        bar.pack(fill="x")
        ttk.Label(bar, text="○ experience   ◆ taught / known   △ theory   □ habit   ✧ imagined", wraplength=850).pack(side="left")
        cosmotech.button(bar, "Re-center", self._draw_map).pack(side="right")
        self.map_motion = tk.BooleanVar(value=False)
        mrow, _sw = cosmotech.toggle(
            bar, "Gentle motion", False,
            lambda on: (self.map_motion.set(on), self._draw_map()),
            bg=T.C_PANEL, wrap=90)
        mrow.pack(side="right", padx=8)
        self.map_label = ttk.Label(self.map_page, text="")
        self.map_label.pack(anchor="w", pady=8)
        self.canvas = tk.Canvas(self.map_page, background=T.C_BG, highlightthickness=1,
                                highlightbackground=T.C_BORDER, takefocus=True)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._draw_map())
        self.canvas.bind("<Button-1>", self._map_select)
        self.canvas.bind("<Left>", lambda e: self._map_key(-1))
        self.canvas.bind("<Right>", lambda e: self._map_key(1))
        self.canvas.bind("<Return>", lambda e: self._inspect(self._selected))
        cosmotech.button(self.map_page, "Inspect selected in Journal", lambda: self._inspect(self._selected)).pack(pady=6)
        ttk.Label(self.map_page, text="Click a fragment, or use Left / Right and Enter. Search and category filters in the Journal also filter this map.", wraplength=900).pack()

    def _build_teaching(self):
        p = self.teach_page
        ttk.Label(p, text="Teach me something", style="Header.TLabel").pack(anchor="w")
        ttk.Label(p, text="A deliberate lesson stays labeled as your teaching. It does not authorize any new observation.", wraplength=900).pack(anchor="w", pady=8)
        self.lesson = tk.Text(p, height=5, wrap="word", background=T.C_PANEL, foreground=T.C_TEXT,
                              insertbackground=T.C_CYAN, font=(T.FONT_MAIN, 11), padx=10, pady=10)
        self.lesson.pack(fill="x", pady=8)
        self.subject = tk.StringVar(value="lesson")
        ttk.Label(p, text="Subject / category to remember").pack(anchor="w")
        ttk.Entry(p, textvariable=self.subject).pack(fill="x", pady=6)
        ttk.Label(p, text="Optional gesture preference (choose one, then give feedback in the Journal)").pack(anchor="w")
        self.gesture = tk.StringVar(value="none")
        ttk.Combobox(p, values=("none",) + tuple(sorted(GESTURES)), textvariable=self.gesture, state="readonly").pack(anchor="w", pady=8)
        cosmotech.button(p, "Teach Dïffy", self._teach).pack(anchor="w", pady=8)
        ttk.Label(p, text="Use a gesture lesson for preferences such as ‘I like your wiggle.’ Text alone never changes operating-system controls or privacy settings.", wraplength=900).pack(anchor="w", pady=8)
        self.weave_button = cosmotech.button(p, "Weave an imagined dream from two memories", self._weave)
        self.weave_button.pack(anchor="w", pady=8)

    def _weave(self):
        settings = self.runtime.settings()
        if not settings["enabled"] or settings["paused"] or not settings["dreams"]:
            self.tabs.select(self.controls)
            self.notice.configure(text="To weave a dream, enable learning and local dream weaving, then unpause learning.")
            return
        if self.runtime.submit("dream"):
            self.tabs.select(self.journal)
            self._clear_filters()
            self.category.set("dream")
            self.refresh()
            self.notice.configure(text="Looking for two memories to weave…")

    def _build_report(self):
        ttk.Label(self.report_page, text="The Diff Report · last 7 days", style="Header.TLabel").pack(anchor="w")
        self.report_text = ttk.Label(self.report_page, text="", wraplength=900)
        self.report_text.pack(anchor="w", pady=10)
        self.report_tree = ttk.Treeview(self.report_page, columns=("group", "memory"), show="headings")
        self.report_tree.heading("group", text="What changed")
        self.report_tree.heading("memory", text="Inspect a stored discovery")
        self.report_tree.column("group", width=230)
        self.report_tree.column("memory", width=650)
        self.report_tree.pack(fill="both", expand=True)
        self.report_tree.bind("<Double-1>", lambda e: self._report_select())
        self.report_tree.bind("<Return>", lambda e: self._report_select())
        cosmotech.button(self.report_page, "Refresh on demand", self.refresh).pack(pady=4)
        cosmotech.button(self.report_page, "Inspect selected discovery", self._report_select).pack(pady=8)

    def _build_controls(self):
        """Controls page — a scrollable CosmoTech panel.

        The page carries every learning switch plus the budget comboboxes;
        at 900x740 minimum height the old fixed grid could clip the lower
        rows, so the whole sheet lives in a wheel-scrollable canvas."""
        p = self.controls
        cfg = self.runtime.cfg
        canvas = tk.Canvas(p, bg=T.C_BG, highlightthickness=0, bd=0)
        vsb = ttk.Scrollbar(p, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        canvas.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        inner = tk.Frame(canvas, bg=T.C_BG)
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: canvas.configure(
            scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(
            win_id, width=e.width))

        def _wheel(e):
            steps = max(1, round(abs(e.delta) / 120))
            canvas.yview_scroll(-steps if e.delta > 0 else steps, "units")
            return "break"
        canvas.bind("<MouseWheel>", _wheel)

        ttk.Label(inner, text="Learning belongs to you",
                  style="Header.TLabel").pack(
            anchor="w", pady=(0, 8))
        self.control_vars = {}
        toggles = (("enabled", "Enable learning from permitted sources"), ("paused", "Pause learning temporarily"),
            ("persist", "Keep future lessons and opted-in interactions on this computer"),
            ("sources.interaction", "Learn from deliberate creature interactions"),
            ("sources.app_activity", "Learn session patterns from existing application permission"),
            ("sources.idle_state", "Learn session patterns from existing idle-state permission"),
            ("adaptation", "Adapt gesture strength from explicit feedback"), ("animations", "Discovery gestures"),
            ("dreams", "Allow optional local dream weaving"), ("reports", "Refresh local periodic report while open"),
            ("streaming_safe", "Streaming-safe discovery presentation"))
        for key, title in toggles:
            row, sw = cosmotech.toggle(
                inner, title,
                bool(cfg.get("learning." + key, False)),
                lambda on, k=key: self._set(k, on),
                bg=T.C_BG, wrap=640)
            row.pack(anchor="w", fill="x", pady=3)
            self.control_vars[key] = sw
        self.control_choices = {}
        choices = (("curiosity", "Curiosity budget", ("off", "minimal", "balanced", "curious")),
            ("retention_days", "Retention days", (7, 14, 30, 90, 365)),
            ("cooldown_minutes", "Question cooldown minutes", (5, 15, 30, 60, 120)),
            ("session_questions", "Maximum questions per session", (0, 1, 2, 4, 8)))
        for key, title, values in choices:
            r = tk.Frame(inner, bg=T.C_BG)
            r.pack(anchor="w", fill="x", pady=4)
            ttk.Label(r, text=title, width=28, anchor="w").pack(
                side="left")
            var = tk.StringVar(value=str(cfg.get("learning." + key, values[0])))
            self.control_choices[key] = var
            cb = ttk.Combobox(r, textvariable=var, values=values, width=15,
                              state="readonly")
            cb.pack(side="left", padx=10)
            cb.bind("<<ComboboxSelected>>",
                    lambda e, k=key, v=var: self._set(k, v.get()))
        tk.Label(inner,
                 text="Overrides win over learning. Gesture strength: 0.5–1.5; blank restores learned value.",
                 wraplength=760, justify="left", bg=T.C_BG,
                 fg=T.C_MUTED).pack(anchor="w", pady=(12, 4))
        orow = tk.Frame(inner, bg=T.C_BG)
        orow.pack(anchor="w", fill="x", pady=2)
        self.override_gesture = tk.StringVar(value="WIGGLE")
        ttk.Combobox(orow, values=tuple(sorted(GESTURES)),
                     textvariable=self.override_gesture, state="readonly",
                     width=18).pack(side="left")
        self.override_value = tk.StringVar()
        cosmotech.mk_entry(orow, self.override_value, 10).pack(
            side="left", padx=10)
        cosmotech.button(orow, "Apply override", self._override).pack(
            side="left")
        buttons = tk.Frame(inner, bg=T.C_BG)
        buttons.pack(anchor="w", fill="x", pady=12)
        for label, cmd in (("Export learning", lambda: self.runtime.submit("export")),
            ("Reset gesture learning", lambda: self.runtime.submit("reset_behavior")),
            ("Clear all learning", self._clear),
            ("Remove suppressions", lambda: self._set("suppressed", []))):
            cosmotech.button(buttons, label, cmd).pack(side="left", padx=3)
        tk.Label(inner,
                 text="Persistence starts a new storage session; session-only lessons are not silently copied. Environmental evidence is always session-only. Exports contain the records you can inspect here. No learning data is sent to a service by this feature.",
                 wraplength=760, justify="left", bg=T.C_BG,
                 fg=T.C_MUTED).pack(anchor="w", pady=(4, 10))
        # Include labels and closed selectors so the entire page scrolls
        # without accidentally changing a preference under the pointer.
        widgets = [inner]
        while widgets:
            widget = widgets.pop()
            widgets.extend(widget.winfo_children())
            widget.bind("<MouseWheel>", _wheel)

    def _set(self, key, value):
        cfg = self.runtime.cfg
        cfg.set("learning." + key, value)
        cfg.data["learning"] = normalize_learning(cfg.get("learning"))
        cfg.save()
        self.runtime.sync_policy()
        self._version = -1
        self.refresh()

    def _override(self):
        values = dict(self.runtime.cfg.get("learning.behavior_overrides", {}))
        text = self.override_value.get().strip()
        try:
            if text:
                number = float(text)
                if not math.isfinite(number) or not 0.5 <= number <= 1.5:
                    raise ValueError()
                values[self.override_gesture.get()] = number
            else:
                values.pop(self.override_gesture.get(), None)
        except ValueError:
            messagebox.showerror("Gesture strength", "Enter a number from 0.5 to 1.5, or leave blank.", parent=self.window)
            return
        self._set("behavior_overrides", values)

    def _teach(self):
        content = self.lesson.get("1.0", "end").strip()
        from ..mind.memory import safe_memory
        try:
            content = safe_memory(content)
        except ValueError as e:
            messagebox.showerror("A small lesson", str(e), parent=self.window)
            return
        gesture = self.gesture.get()
        if self.runtime.submit("teach", content=content, subject=self.subject.get(), behavior="" if gesture == "none" else gesture):
            self.lesson.delete("1.0", "end")
            self.tabs.select(self.journal)

    def _select(self, event=None):
        selected = self.tree.selection()
        if selected:
            self._selected = selected[0]
            self._why()

    def _selection_actions(self, row):
        for title, button in self._journal_actions.items():
            enabled = bool(row)
            if row and row["category"] == "dream":
                enabled = title in ("Why?", "Forget", "Suppress subject", "Related →")
            button.configure(state="normal" if enabled else "disabled")

    def _why(self):
        row = self._rows.get(self._selected)
        if not row:
            return
        self._selection_actions(row)
        lines = [f"{SHAPES[row['category']]} {row['category'].title()} · {row['status'].title()}",
            "What Dïffy thinks / retained: " + row["content"],
            f"Evidence status: {row['confidence']:.0%}. This is a rule score, not a probability.",
            f"Source: {row['source']} · Scope: {row['scope']} · Origin: {row['origin']}",
            "What changes: " + row["effect"],
            "Gesture strength now: " + str(self.runtime.weight(row["behavior"])) if row["behavior"] else "",
            "Why / supporting observations:"]
        for e in row["evidence"]:
            when = datetime.datetime.fromtimestamp(e["at"]).isoformat(timespec="seconds")
            lines.append(f"• {when} · {e['source']}: {e['summary']} [{e['id']}]")
        for e in row["contradictions"]:
            lines.append("Contradiction: " + str(e.get("summary", "")))
        for h in row["history"]:
            lines.append(f"Feedback: {h['action']} · {h['detail']}")
        related = [self._rows[k]["summary"] for k in row["related"] if k in self._rows]
        if related:
            lines.append("Related: " + " / ".join(related))
        if row["category"] == "dream":
            lines = ["✦  Imagined constellation", "I wove this dream from two fragments.",
                     *("• " + text for text in related),
                     "The Den remembers that I dreamed without storing the words.",
                     "Use Related to inspect a source in the journal."]
            if self._dream_window:
                lines.insert(1, "From the time leading up to this invention.")
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", "\n".join(s for s in lines if s))
        self.detail.configure(state="disabled")

    def _feedback(self, action, content=""):
        if self._selected:
            self.runtime.submit("feedback", ident=self._selected, action=action, content=content)

    def _correct(self):
        row = self._rows.get(self._selected)
        if row:
            text = simpledialog.askstring("Correct Dïffy's understanding", "What should this say?", initialvalue=row["content"], parent=self.window)
            if text:
                self._feedback("correct", text)

    def _forget(self):
        if self._selected and messagebox.askyesno("Forget memory", "Delete this memory, its dream derivatives and relationship references? Chat and its recap are also cleared to prevent recall from previous responses.", parent=self.window):
            if self.on_forget:
                self.on_forget()
            self.runtime.submit("forget", ident=self._selected)
            self._selected = None

    def _suppress(self):
        row = self._rows.get(self._selected)
        if row:
            self._set("suppressed", self.runtime.cfg.get("learning.suppressed", []) + [row["subject"]])

    def _relate(self):
        if not self._selected:
            return
        target = simpledialog.askstring("Connect memories", "Enter a subject or words from the other memory:", parent=self.window)
        if not target:
            return
        matches = [r for r in self._rows.values() if r["category"] != "dream" and target.casefold() in (r["content"] + " " + r["subject"]).casefold() and r["id"] != self._selected]
        if len(matches) == 1:
            self.runtime.submit("relate", first=self._selected, second=matches[0]["id"])
        else:
            messagebox.showinfo("Connect memories", "Use more specific words to identify exactly one other memory.", parent=self.window)

    def _related(self):
        row = self._rows.get(self._selected)
        if row:
            for key in row["related"]:
                if key in self._rows:
                    self._inspect(key)
                    break

    def _change_filter(self, *_):
        self._dream_window = None
        self.refresh()

    def _clear_filters(self):
        self.query.set("")
        self.category.set("all")
        self.status_filter.set("all")

    def show_dreams(self, start, end):
        """Only the journal resolves sources. The Den receives no text or IDs."""
        self.tabs.select(self.journal)
        self.query.set("")
        self.category.set("dream")
        self.status_filter.set("imagined")
        self._dream_window = (start, end)
        self._selected = None
        self.refresh()
        rows = self.tree.get_children()
        if rows:
            self.tree.selection_set(rows[0])
            self._select()

    def _inspect(self, ident):
        if ident not in self._rows:
            return
        self.query.set("")
        self.category.set("all")
        self.status_filter.set("all")
        self.tabs.select(self.journal)
        self._selected = ident
        self.tree.selection_set(ident)
        self.tree.see(ident)
        self._why()

    def _answer(self, action):
        question = self.runtime.snapshot().get("question")
        if question:
            self.runtime.submit("question_response", ident=question["id"], action=action)

    def _clear(self):
        if messagebox.askyesno("Clear learning", "Delete all Glasshouse learning records and learned gesture feedback? Existing Mind chat and the old activity journal have separate clear controls.", parent=self.window):
            if self.on_forget:
                self.on_forget()
            self.runtime.submit("clear")

    def _report_select(self):
        selected = self.report_tree.selection()
        if selected:
            self._inspect(selected[0])

    def refresh(self):
        if not self.is_open:
            return
        snap = self.runtime.snapshot()
        self._rows = {r["id"]: r for r in snap["records"]}
        query, category, status = self.query.get().casefold(), self.category.get(), self.status_filter.get()
        rows = [r for r in self._rows.values() if (category == "all" or r["category"] == category)
                and (status == "all" or r["status"] == status)
                and (not query or query in (r["content"] + " " + r["subject"] + " " + r["source"]).casefold())]
        if self._dream_window:
            start, end = self._dream_window
            rows = [r for r in rows if start < r["created"] <= end]
        self._shown = sorted(rows, key=lambda r: (-r["updated"], r["id"]))
        self.tree.delete(*self.tree.get_children())
        for r in self._shown:
            self.tree.insert("", "end", iid=r["id"], values=(r["status"].title(), SHAPES[r["category"]] + " " + r["category"], r["summary"]))
        if self._selected and self.tree.exists(self._selected):
            self.tree.selection_set(self._selected)
            self._why()
        else:
            self._selected = None
            self._selection_actions(None)
            self.detail.configure(state="normal")
            self.detail.delete("1.0", "end")
            if self._dream_window and not rows:
                self.detail.insert("1.0", "No dream fragments from that time are available. "
                                   "The Den keeps only the fact that dreaming inspired the design.")
            self.detail.configure(state="disabled")
        question = snap.get("question")
        self.question_text.configure(text=question["text"] if question else "No question ready. Dïffy asks only about an evidence-backed uncertainty.")
        report = snap.get("report", {})
        self.report_text.configure(text=report.get("text", "No report yet."))
        self.report_tree.delete(*self.report_tree.get_children())
        for group, ids in report.get("groups", {}).items():
            for ident in ids:
                if ident in self._rows:
                    self.report_tree.insert("", "end", iid=ident, values=(group, self._rows[ident]["summary"]))
        self.notice.configure(text=(snap.get("warning") or snap.get("notice") or "Local learning · no model required")
                              + f" · {len(self._rows)} retained records · {snap['dropped']} dropped queue events")
        self._draw_map()

    def _draw_map(self):
        if not self.is_open or not hasattr(self, "canvas"):
            return
        canvas = self.canvas
        canvas.delete("all")
        rows, positions, hidden = graph_nodes(self._shown, 80)
        self._map_ids = [r["id"] for r in rows]
        width, height = max(200, canvas.winfo_width()), max(200, canvas.winfo_height())
        offset = 2 * math.sin(self._phase * 0.6) if self.map_motion.get() and not self._reduce_motion else 0
        for r in rows:
            x, y = positions[r["id"]]
            for related in r["related"]:
                if related in positions and r["id"] < related:
                    a, b = positions[related]
                    canvas.create_line(x*width+offset, y*height, a*width+offset, b*height, fill=T.C_BORDER)
        self._map_hits = []
        for r in rows:
            x, y = positions[r["id"]]
            x, y = x*width+offset, y*height
            size = 13 if r["id"] == self._selected else 10
            color = T.C_MUTED if r["status"] in ("rejected", "corrected") else (T.C_CYAN if r["status"] == "confirmed" else T.C_ACCENT_HI)
            # Confirmed fragments earn a quiet halo so "trusted" reads at a
            # glance without a legend round-trip.
            if r["status"] == "confirmed":
                canvas.create_oval(x-14, y-14, x+14, y+14,
                                   outline=T.C_CYAN, width=1)
            canvas.create_text(x, y, text=SHAPES[r["category"]], fill=color, font=(T.FONT_MAIN, size+7))
            # Dreams get a second small spark — they are imagined, never
            # evidence, and the badge keeps that visible on the map too.
            if r["category"] == "dream":
                canvas.create_text(x+14, y-14, text="·", fill=T.C_ACCENT_HI,
                                   font=(T.FONT_MAIN, 11))
            canvas.create_text(x, y+20, text=r["status"][:3] + " · " + r["subject"][:18], fill=T.C_TEXT, font=(T.FONT_MAIN, 8))
            if r["id"] == self._selected:
                canvas.create_oval(x-19,y-19,x+19,y+19, outline=T.C_CYAN, width=2)
                canvas.create_oval(x-23,y-23,x+23,y+23, outline=T.C_ACCENT, width=1)
            self._map_hits.append((r["id"], x, y))
        self.map_label.configure(text=f"{len(rows)} fragments shown · {hidden} additional records available through search. "
            + ("Teach a lesson to light the first fragment." if not rows else "Threads are explicit associations; dreams remain imagined."))

    def _map_select(self, event):
        if self._map_hits:
            ident, x, y = min(self._map_hits, key=lambda item: (item[1]-event.x)**2 + (item[2]-event.y)**2)
            if (x-event.x)**2 + (y-event.y)**2 < 1600:
                self._selected = ident
                self.canvas.focus_set()
                self._draw_map()

    def _map_key(self, delta):
        if self._map_ids:
            index = self._map_ids.index(self._selected) if self._selected in self._map_ids else -1
            self._selected = self._map_ids[(index + delta) % len(self._map_ids)]
            self._draw_map()

    def _ui_tick(self, now):
        if now < self._next:
            return
        self._next = now + 0.5
        self.runtime.poll()
        if self.runtime.version != self._version:
            self._version = self.runtime.version
            self.refresh()
        if self.runtime.cfg.get("learning.reports") and now >= self._report_next:
            self._report_next = now + 60
            self.refresh()
        if self.map_motion.get():
            try:
                from ..platform_win.nest_window import reduced_motion
                pref = self.runtime.cfg.get("nest.reduce_motion", "auto")
                self._reduce_motion = pref == "on" or (pref == "auto" and reduced_motion())
            except Exception:
                self._reduce_motion = True
            self._phase = now
            if not self._reduce_motion and self.tabs.select() == str(self.map_page):
                self._draw_map()

    def _tk_died(self):
        self.window = None
        self.is_open = False

    def close_window(self):
        if self.window is not None:
            try:
                self.window.destroy()
            except tk.TclError:
                pass
        self._tk_died()
