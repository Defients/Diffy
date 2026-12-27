"""SettingsBridge — the single front door between The Nest and DiffyApp.

Design rules
  * The Nest never writes `cfg` or `sim` directly — every mutation goes
    through a DiffyApp method (the same methods the fallback tray menu
    dispatches to), so Nest / Studio / tray can never silently disagree.
  * Discrete controls apply once and persist once. Continuous controls
    (sliders) preview without disk writes and persist on release.
  * `version` is a monotone counter the app bumps on every mutation —
    the UI polls it cheaply instead of subscribing to ad-hoc events.
  * Quick modes are a live Params overlay (`config.apply_quick_mode_overlay`),
    so the user's personality/motion config is never rewritten.
  * Studio transaction policy: external commits write through to the
    Studio's committed state and scope-aligned working state
    (last-writer-wins); the Studio's own unsaved edits on OTHER fields
    are preserved, and its dirty flag is recomputed honestly.
"""

from __future__ import annotations

import copy
import logging
import random

from ..config import QUICK_MODES, QUICK_MODE_NAMES
from ..render.theme import THEMES, rgb01_to_hex

log = logging.getLogger("diffy.ui.bridge")

STATE_LABELS = {
    "WANDER": "Wandering",
    "CURIOUS": "Curious",
    "EVADE": "Shying away",
    "STARTLE": "Startled",
    "PERFORM": "Performing",
    "RECOVER": "Settling",
    "REST": "Resting",
}

INTERACTION_LEVELS = ("passive", "gentle", "playful", "interactive")
FPS_TARGETS = (30, 60, 120)
SIZE_MIN_UI, SIZE_MAX_UI = 0.5, 2.0
INTENSITY_MIN, INTENSITY_MAX = 0.10, 1.50


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


class SettingsBridge:
    """Typed facade over DiffyApp for The Nest (and future UIs)."""

    def __init__(self, app):
        self.app = app
        self._surprise_snapshot = None

    # ---------------------------------------------------------- reads
    def version(self) -> int:
        return int(getattr(self.app, "settings_version", 0))

    def get(self, dotted: str, default=None):
        return self.app.cfg.get(dotted, default)

    def live_portrait(self):
        """A single render snapshot with the current body colors."""
        if self.app.sim is None or self.app.raster is None:
            return None
        raster = self.app.raster
        return self.app.sim.snapshot(), raster.theme_name, raster.opacity

    def snapshot(self) -> dict:
        """One coherent read of everything the Nest renders.

        Values come from the LIVE objects (sim / engine / raster), not
        from re-parsing config — the panel always shows truth, never a
        stale copy.
        """
        app = self.app
        cfg = app.cfg
        te = app.trail_engine
        tcfg = te.cfg if te else {}
        sim = app.sim
        ctx = sim.brain.ctx.as_dict() if sim is not None else {}
        state = sim.brain.state.name if sim is not None else "WANDER"
        try:
            monitors = [f"Display {i}" for i in
                        range(len(app.region.rects))] \
                if app.region is not None else []
        except Exception:
            monitors = []
        presets = []
        try:
            if app.preset_store is not None:
                presets = [{
                    "id": p["id"],
                    "name": p.get("name", p["id"]),
                    "category": p.get("category", ""),
                    "builtin": bool(p.get("builtin", False)),
                    "perf": p.get("performance_class", "light"),
                } for p in app.preset_store.list_all()]
        except Exception as e:
            log.warning("preset list failed: %s", e)
        active_pid = tcfg.get("active_preset", "nebula_silk")
        active_name = active_pid
        for p in presets:
            if p["id"] == active_pid:
                active_name = p["name"]
                break
        worn_src = getattr(te, "active_preset", None) if te is not None else None
        worn_id = str(worn_src.get("id", active_pid)) \
            if isinstance(worn_src, dict) else active_pid
        worn_name = worn_id
        for p in presets:
            if p["id"] == worn_id:
                worn_name = p["name"]
                break
        games = getattr(app, "games", None)
        # DCE: normalized settings + live engine status, never pixels
        curiosity = {}
        try:
            from ..curiosity.settings import normalize_curiosity
            curiosity = normalize_curiosity(cfg.get("curiosity"))
            eng = getattr(app, "curiosity", None)
            curiosity["status"] = (eng.status() if eng is not None
                                   else "Curiosity unavailable.")
        except Exception:
            curiosity = {"status": "Curiosity unavailable."}
        home = {}
        try:
            from ..sim.home import normalize_home
            home = normalize_home(cfg.get("home"))
            hm = getattr(app, "home", None)
            if hm is not None:
                home["paused"] = bool(hm.paused)
        except Exception:
            home = {"enabled": True, "persist": True,
                    "windows_opt_in": False, "fondness": True,
                    "paused": False}
        experience = {}
        try:
            from ..experience.settings import normalize_experience
            experience = normalize_experience(cfg.get("experience"))
            xp = getattr(app, "experience", None)
            if xp is not None:
                experience["stats"] = xp.stats()
        except Exception:
            experience = {"enabled": True, "persist": True, "stats": {}}
        creature = {}
        try:
            c = getattr(app, "creature", None)
            if c is not None:
                creature = c.describe()
                from ..evolution.forms import branch_spec
                form = branch_spec(creature.get("evolution", {}).get("branch"))
                creature["form_name"] = form["name"] if form else None
        except Exception:
            creature = {}
        stardust = {}
        try:
            from ..stardust.settings import normalize_stardust
            stardust = normalize_stardust(cfg.get("stardust"))
            sd = getattr(app, "stardust", None)
            stardust["stats"] = sd.stats() if sd is not None else {}
            stardust["disabled_by_errors"] = \
                getattr(app, "_sd_error_count", 0) >= 5
        except Exception:
            stardust = {"stats": {}}
        from ..platform_win import autostart as _as
        try:
            auto = _as.is_enabled()
        except Exception:
            auto = bool(cfg.get("autostart", False))
        measured_fps = 0.0
        try:
            measured_fps = float(app.frame_prof.metrics().get("real_fps", 0.0))
        except Exception:
            pass
        size = 1.0
        try:
            size = float(sim.body.size_target)
        except Exception:
            pass
        return {
            "paused": bool(app.paused),
            "hidden": bool(app.hidden),
            "debug": bool(app.debug),
            "debug_marks": bool(getattr(app, "debug_marks", False)),
            "debug_mode": bool(app.debug and
                               getattr(app, "debug_marks", False)),
            "state": state,
            "state_label": self.duet_status() or STATE_LABELS.get(state, state.title()),
            "duet_status": self.duet_status(),
            "ctx": ctx,
            "quick_mode": str(cfg.get("nest.quick_mode", "roam")),
            "pinned": bool(cfg.get("nest.pinned", False)),
            "personality": str(cfg.get("personality", "playful")),
            "motion_style": str(cfg.get("motion.style", "expressive")),
            "adaptive": bool(cfg.get("behavior.adaptive", True)),
            "spatial": bool(cfg.get("spatial.enabled", True)),
            "avoid_windows": bool(cfg.get("spatial.avoid_windows", True)),
            "interact": bool(cfg.get("interaction.enabled", True)),
            "ilevel": str(cfg.get("interaction.level", "playful")),
            "size": size,
            "theme": str(getattr(getattr(app, "raster", None), "theme_name",
                                 cfg.get("render.theme", "cosmos"))),
            "n_outer": getattr(getattr(getattr(sim, "body", None), "p", None), "n_outer", None),
            "themes": [n for n in THEMES],
            "opacity": float(getattr(app.raster, "opacity", 0.92))
            if app.raster is not None else 0.92,
            "effects": int(getattr(app.raster, "effects", 2))
            if app.raster is not None else 2,
            "fps_target": int(app._fps_target),
            "fps_measured": measured_fps,
            "trails_enabled": bool(tcfg.get("enabled", True)),
            "trail_adaptive": bool(tcfg.get("adaptive", False)),
            "trail_adaptive_status": (
                getattr(te, "adaptive", None).status()
                if getattr(te, "adaptive", None) is not None else ""),
            "trail_worn_id": worn_id,
            "trail_worn_name": worn_name,
            "trail_preset": active_pid,
            "trail_preset_name": active_name,
            "trail_quality": str(tcfg.get("quality", {}).get(
                "preset", "balanced")),
            "trail_intensity": float(tcfg.get("global_intensity", 0.85)),
            "trail_favorites": list(tcfg.get("favorites", [])),
            "trail_recents": list(tcfg.get("recent_presets", [])),
            "presets": presets,
            "monitor": cfg.get("platform.monitor", "auto"),
            "monitors": monitors,
            "autostart": auto,
            "hide_on_fullscreen": bool(
                cfg.get("platform.hide_on_fullscreen", True)),
            "match_trails": bool(
                getattr(te, "match_body", True)),
            "app_activity": bool((cfg.get("diffy.permissions") or {}).get("app_activity")),
            "idle_state": bool((cfg.get("diffy.permissions") or {}).get("idle_state")),
            "awareness_paused": bool(cfg.get("diffy.paused")),
            "speech": bool(cfg.get("diffy.speech")),
            "journal_enabled": bool(cfg.get("diffy.journal_enabled")),
            "journal_days": int(cfg.get("diffy.journal_days", 14) or 14),
            "intrusion": str(cfg.get("diffy.intrusion", "normal")),
            "reduce_motion": str(cfg.get("nest.reduce_motion", "auto")),
            "commentary": str(cfg.get("diffy.commentary", "occasional")),
            "quiet": bool(cfg.get("mind.quiet")),
            "games": bool(cfg.get("games.enabled", False)),
            "games_live": bool(cfg.get("games.live_data", True)),
            "games_hud": bool(cfg.get("games.hud", True)),
            "games_chatty": str(cfg.get("games.chatty", "normal")),
            "game_status": str(getattr(games, "status_text", "") or "")
            if games is not None else "",
            "voice": bool(cfg.get("voice.enabled", False)),
            "voice_volume": float(cfg.get("voice.volume", 0.45)),
            "ears": bool(cfg.get("ears.enabled", False)),
            "presentation": bool(cfg.get("presentation.enabled", False)),
            "capture": getattr(app, "stage", None) is not None,
            "events": getattr(app, "event_interface", None) is not None,
            "stage_notice": getattr(app, "stage_notice", ""),
            "stage_zi": (app.stage.zi is not None if getattr(app, "stage", None)
                         else getattr(app, "_stage_has_zi", lambda: False)()),
            "stage_spec": dict(cfg.get("capture") or {}),
            "ears_keywords": bool(cfg.get("ears.keywords", True)),
            "ears_device": cfg.get("ears.device", -1),
            "ears_devices": [(i, n) for i, n in self.ears_devices()],
            "ears_status": str(getattr(getattr(app, "ears", None),
                                      "status_text", "Ears unavailable.")
                                 or "Ears unavailable."),
            "ears_music": bool(cfg.get("ears.music", False)),
            "ears_music_device": cfg.get("ears.music_device", -1),
            "music_status": str(getattr(getattr(app, "music", None),
                                        "status_text",
                                        "Music ear unavailable.")
                                or "Music ear unavailable."),
            "mood_coloring": bool(cfg.get("render.mood_coloring", False)),
            "color_lock": bool(cfg.get("render.lock_colors", False)),
            # The status line only speaks while the glow actually owns
            # the palette — off or color-locked, "feeling warmth" would
            # be a lie.
            "mood_glow_status": (
                str(getattr(getattr(app, "mood_glow", None),
                            "status", lambda: "")() or "")
                if cfg.get("render.mood_coloring", False)
                and not cfg.get("render.lock_colors", False) else ""),
            "glass": bool(cfg.get("diffy.glass", True)),
            "glass_line": self.glass_line(),
            "journal_preview": self.journal_preview(),
            "journal_count": self.journal_count(),
            "initiative_status": self.initiative_status(),
            "companion_status": self.companion_status(),
            "learning_enabled": bool(cfg.get("learning.enabled", False)),
            "learning_records": self._learning_records(),
            "learning_question": self._learning_question(),
            "curiosity": curiosity,
            "home": home,
            "experience": experience,
            "creature": creature,
            "stardust": stardust,
        }

    def _learning_records(self) -> int:
        learning = getattr(self.app, "learning", None)
        if learning is None:
            return 0
        try:
            return len(learning.snapshot()["records"])
        except Exception:
            return 0

    def _learning_question(self) -> bool:
        learning = getattr(self.app, "learning", None)
        if learning is None:
            return False
        try:
            return bool(learning.ready_question())
        except Exception:
            return False

    # ------------------------------------------------------- lifecycle
    def toggle_pause(self) -> bool:
        return self.app.set_paused(None)

    def toggle_hidden(self) -> bool:
        return self.app.set_hidden(None)

    def toggle_trails(self) -> bool:
        return self.app.set_trails_enabled(None)

    def toggle_trails_adaptive(self) -> bool:
        return self.app.set_trails_adaptive(None)

    def open_trail_studio(self, tab: str | None = None) -> None:
        self.app.open_trail_studio(tab)

    def open_mind_settings(self, tab="connection") -> None:
        self.app.open_mind_settings(tab)

    def open_conversation(self) -> None:
        self.app.open_conversation()

    def request_exit(self) -> None:
        self.app.request_exit()

    # --------------------------------------------------- mind & motion
    def set_personality(self, name: str) -> bool:
        return self.app.set_personality(name)

    def set_motion_style(self, name: str) -> bool:
        return self.app.set_motion_style(name)

    def set_interaction_level(self, name: str) -> bool:
        return self.app.set_interaction_level(name)

    def toggle_adaptive(self) -> bool:
        return self.app.set_adaptive(None)

    def toggle_spatial(self) -> bool:
        return self.app.set_spatial_enabled(None)

    def toggle_avoid_windows(self) -> bool:
        return self.app.set_spatial_avoid(None)

    def toggle_interact(self) -> bool:
        return self.app.set_interact(None)

    # -------------------------------------------------------- voice
    def audition_call(self, key, kind) -> str:
        try:
            return self.app.audition_call(key, kind)
        except Exception:
            return "Audio output unavailable"

    def audition_hold(self) -> str:
        try:
            return self.app.audition_hold()
        except Exception:
            return "Audio output unavailable"

    def stop_audition(self):
        voice = getattr(self.app, "voice", None)
        if voice is not None:
            voice.stop_sample()

    def toggle_voice(self) -> bool:
        return self.app.set_voice(None)

    # -------------------------------------------------------- presentation
    def toggle_presentation(self) -> bool:
        return self.app.set_presentation(None)

    # -------------------------------------------------------- connected
    def toggle_capture(self) -> bool:
        return self.app.set_capture(None)

    def set_capture_spec(self, background=None, size=None, position=None, duo=None):
        self.app.set_capture_spec(background=background, size=size,
                                  position=position, duo=duo)

    def toggle_events(self) -> bool:
        return self.app.set_events(None)

    def stage_cue(self, cue: str):
        return self.app.preview_stage_cue(cue)

    # -------------------------------------------------------- ears
    def toggle_ears(self) -> bool:
        return self.app.set_ears(None)

    def toggle_ears_keywords(self) -> bool:
        return self.app.set_ears_keywords(None)

    def set_ears_device(self, spec) -> None:
        self.app.set_ears_device(spec)

    def toggle_ears_music(self) -> bool:
        return self.app.set_ears_music(None)

    def set_ears_music_device(self, spec) -> None:
        self.app.set_ears_music_device(spec)

    def toggle_mood_coloring(self) -> bool:
        return self.app.set_mood_coloring(None)

    def ears_devices(self) -> list:
        fn = getattr(self.app, "ears_devices", None)
        return fn() if callable(fn) else []

    def preview_voice_volume(self, v: float) -> float:
        return self.app.set_voice_volume(v, persist=False)

    def commit_voice_volume(self, v: float) -> float:
        return self.app.set_voice_volume(v, persist=True)

    # -------------------------------------------------- body & look
    def preview_size(self, scale: float) -> float:
        """Live size preview — no disk write (slider drag)."""
        return self.app.set_body_size(scale, persist=False)

    def commit_size(self, scale: float) -> float:
        return self.app.set_body_size(scale, persist=True)

    def set_theme(self, name: str) -> bool:
        return self.app.set_theme(name)

    def randomize_theme(self) -> dict:
        return self.app.randomize_theme()

    def preview_opacity(self, v: float) -> float:
        return self.app.set_opacity(v, persist=False)

    def commit_opacity(self, v: float) -> float:
        return self.app.set_opacity(v, persist=True)

    def set_effects(self, lvl: int) -> bool:
        return self.app.set_effects_level(lvl)

    def toggle_match_trails(self) -> bool:
        return self.app.set_match_trails(None)

    def toggle_color_lock(self) -> bool:
        return self.app.set_color_lock(None)

    # -------------------------------------------------- trails
    def set_trail_preset(self, pid: str) -> bool:
        return self.app.set_trail_preset(pid)

    def preview_intensity(self, v: float) -> float:
        return self.app.set_trail_intensity(v, persist=False)

    def commit_intensity(self, v: float) -> float:
        return self.app.set_trail_intensity(v, persist=True)

    def set_trail_quality(self, q: str) -> bool:
        return self.app.set_trail_quality(q)

    def clear_trails(self) -> None:
        self.app.clear_trails()

    # ------------------------------------------------- desktop/system
    def set_fps(self, f: int) -> bool:
        return self.app.set_fps(f)

    def set_monitor(self, sel) -> bool:
        return self.app.set_monitor(sel)

    def toggle_autostart(self) -> bool:
        return self.app.toggle_autostart()

    def toggle_debug(self) -> bool:
        return self.app.set_debug(None)

    def toggle_hide_on_fullscreen(self) -> bool:
        return self.app.set_hide_on_fullscreen(None)

    def open_config_folder(self) -> None:
        self.app.open_config_folder()

    # ----------------------------------------------------- quick mode
    def quick_mode(self) -> str:
        return str(self.app.cfg.get("nest.quick_mode", "roam"))

    def set_quick_mode(self, name: str) -> bool:
        return self.app.set_quick_mode(name)

    # --------------------------------------------------- curiosity
    def set_curiosity(self, key, value):
        return self.app.set_curiosity(key, value)

    def preview_curiosity(self, key, value):
        """Slider-drag path: live update, no disk write."""
        return self.app.set_curiosity(key, value, persist=False)

    def commit_curiosity(self, key, value):
        return self.app.set_curiosity(key, value, persist=True)

    def apply_curiosity_preset(self, name):
        return self.app.apply_curiosity_preset(name)

    def curiosity_feedback(self, action, cid=None):
        return self.app.curiosity_feedback(action, cid)

    def add_curiosity_exclusion_app(self, app_id=None):
        return self.app.add_curiosity_exclusion_app(app_id)

    def remove_curiosity_exclusion(self, kind, index):
        return self.app.remove_curiosity_exclusion(kind, index)

    def set_stardust(self, key, value):
        return self.app.set_stardust(key, value)

    def preview_stardust(self, key, value):
        """Slider-drag path: live update, no disk write."""
        return self.app.set_stardust(key, value, persist=False)

    def commit_stardust(self, key, value):
        return self.app.set_stardust(key, value, persist=True)

    def stardust_preview(self, kind):
        return self.app.stardust_preview(kind)

    def curiosity_inspector(self) -> dict:
        """Merged inspector dict for the Curiosity Inspector — engine
        + stardust + sampler + OCR status. UI never touches engines."""
        try:
            return self.app.curiosity_inspector_data()
        except Exception:
            return {}

    def open_curiosity_inspector(self):
        self.app.open_curiosity_inspector()

    # ------------------------------------------------------------- home
    def set_home(self, key, value):
        return self.app.set_home(key, value)

    def pause_home(self, paused: bool = True) -> bool:
        try:
            return bool(self.app.pause_home(bool(paused)))
        except Exception:
            return bool(paused)

    def forget_home(self) -> bool:
        try:
            return bool(self.app.forget_home())
        except Exception:
            return False

    def home_data(self) -> dict:
        """HomeMap.describe() + warmth — UI never touches the map."""
        try:
            return self.app.home_data()
        except Exception:
            return {}

    def open_home_map(self):
        try:
            self.app.open_home_map()
        except Exception:
            pass

    def data_files(self) -> list:
        """The trust audit — what exists on disk beside the config and
        what each file honestly is. Read-only; sizes in bytes; missing
        files reported absent rather than invented."""
        import os
        root = os.path.dirname(os.path.abspath(self.app.cfg.path))
        honest = {
            "config.json": "Your settings — every switch in this panel.",
            "creature.json": "Who it is: species, name, when its life began. Nothing about you.",
            "experience.json": "Its autobiographical memory — kinds of moments, never content.",
            "home.json": "Familiar places as kind-prefixed cells. Never coordinates, titles or pixels.",
            "friends.json": "Windows-protected visits, plans, request times and pair keys on this PC.",
            "den.json": "Its home world — the den's own local pieces, never desktop coordinates.",
            "journal.json": "Difference entries — app-use facts, only because the journal is on.",
            "awareness.json": "Bounded app-use baselines the difference engine compares against.",
            "character.json": "Counted presentation quirks — observations, not approved facts.",
            "curiosity.json": "Learned interests as abstract feature keys — only because persist is on.",
            "mind.sqlite3": "Conversation memories you approved, and the learning tables.",
        }
        rows = []
        for name, blurb in sorted(honest.items()):
            path = os.path.join(root, name)
            present = os.path.exists(path)
            size = 0
            if present:
                try:
                    size = os.path.getsize(path)
                except OSError:
                    pass
            rows.append({"name": name, "present": present,
                         "size": size, "blurb": blurb})
        presets = os.path.join(root, "presets")
        if os.path.isdir(presets):
            try:
                count = sum(1 for f in os.listdir(presets)
                            if f.endswith(".json"))
            except OSError:
                count = 0
            rows.append({"name": "presets/", "present": True,
                         "size": count,
                         "blurb": "Your custom trail presets."})
        return rows

    def reset_drift(self) -> bool:
        try:
            return bool(self.app.reset_drift())
        except Exception:
            return False

    def drift_data(self) -> dict:
        try:
            return self.app.drift_data()
        except Exception:
            return {"available": False, "rows": {}}

    # ---------------------------------------------------- experience
    def set_experience(self, key, value):
        try:
            return self.app.set_experience(key, value)
        except Exception:
            return False

    def forget_experience(self) -> bool:
        try:
            return bool(self.app.forget_experience())
        except Exception:
            return False

    def experience_data(self) -> dict:
        try:
            return self.app.experience_data()
        except Exception:
            return {}

    def rename_companion(self, name: str) -> bool:
        return bool(self.app.rename_companion(name))

    def companion_profile(self) -> dict:
        try:
            return self.app.companion_profile()
        except Exception:
            return {}

    def creature_data(self) -> dict:
        try:
            return self.app.creature_data()
        except Exception:
            return {"available": False, "adopted": False,
                    "species": None, "name": "Dïffy"}

    # ------------------------------------------------------ evolution
    def evolution_state(self) -> dict:
        try:
            return self.app.evolution_state()
        except Exception:
            return {"adopted": False}

    def consent_evolution(self, branch) -> bool:
        return bool(self.app.consent_evolution(branch))

    def decline_evolution(self) -> bool:
        return bool(self.app.decline_evolution())

    def express_form(self, branch) -> bool:
        return bool(self.app.express_form(branch))

    # ---------------------------------------------------------- welcome
    def apply_onboarding(self, choice: str, permissions: dict | None = None) -> None:
        self.app.apply_onboarding(choice, permissions)

    def open_companions(self) -> bool:
        """Show the comparison without opening the Den or choosing a species."""
        self.app.open_nest()
        nest = self.app.nest
        if nest is None or not nest.is_open:
            return False
        nest.show_companions()
        return True

    # ------------------------------------------------------------- den
    def meeting_token(self):
        den = self.app.den
        return getattr(den, "director", den)

    def den_meeting_pending(self) -> bool:
        den = self.app.den
        return bool(den is not None and getattr(den, "enabled", True)
                    and den.chooser_requested and not getattr(
                        getattr(self.app, "creature", None), "adopted", False))

    def skip_den_meeting(self) -> None:
        if self.app.den is not None:
            self.app.den.skip_meet()

    def set_den_enabled(self, on=None) -> bool:
        try:
            return bool(self.app.set_den_enabled(on))
        except Exception:
            return False

    def set_den_open(self, on=None) -> bool:
        try:
            return bool(self.app.set_den_open(on))
        except Exception:
            return False

    def adopt_species(self, key) -> bool:
        try:
            # Closing or replaying the Den invalidates an open invitation,
            # including a confirm click still queued in the UI pump.
            if not self.den_meeting_pending():
                return False
            return bool(self.app.adopt_species(key))
        except Exception:
            return False

    def set_den_form(self, key) -> bool:
        try:
            return bool(self.app.set_den_form(key))
        except Exception:
            return False

    def den_portrait(self, key):
        """Resolve a requested object's picture only on the private Den page."""
        app = self.app
        if app.den is None or not app.den.enabled or app._presentation_active():
            return None
        try:
            return app.den.portrait(key, allow_memories=bool(
                app.experience and app.experience.enabled and app.cfg.get("experience.enabled", True)))
        except Exception:
            return None  # stories are still readable without the thumbnail

    def den_state(self) -> dict:
        try:
            return self.app.den_state()
        except Exception:
            return {}

    def discard_keepsake(self, kid) -> bool:
        return bool(self.app.discard_keepsake(kid))

    def set_den_expeditions(self, on=None) -> bool:
        try:
            return bool(self.app.set_den_expeditions(on))
        except Exception:
            return False

    def den_lesson(self, key: str, solo: bool = False) -> bool:
        try:
            return bool(self.app.den_lesson(key, solo))
        except Exception:
            return False

    def playdate_state(self):
        return self.app.playdate_state()

    def playdate_plans(self):
        return self.app.playdate_plans()

    def playdate_wish(self):
        return self.app.playdate_wish()

    def friend_state(self):
        return self.app.friend_state()

    def manage_friends(self, action, value=None):
        return self.app.manage_friends(action, value)

    def playdate_action(self, action, value=None, *, zi=False):
        return self.app.playdate_action(action, value, zi=zi)

    def playdate_addresses(self):
        from ..den.pairing import LOCAL, interfaces
        return [LOCAL, *interfaces()]

    def playdate_code(self):
        # Explicit Copy only. Never include the invite in a Nest snapshot.
        link = self.app._visit_link
        if link and link.state == "inviting" and not self.app._visit_hold():
            return link.code
        return ""

    def playdate_preview(self):
        room = self.app.den.playroom if self.app.den else None
        if room and room.preview is not None:
            return room.preview
        return None

    def den_replay_meet(self) -> bool:
        try:
            return bool(self.app.den_replay_meet())
        except Exception:
            return False

    def den_reset(self) -> bool:
        try:
            return bool(self.app.den_reset())
        except Exception:
            return False

    def den_forms(self) -> list[dict]:
        """The cast, for chooser/Nest rendering — names, blurbs and
        theme hues only; never params internals."""
        try:
            from ..den.cast import FORMS
            from ..render.theme import THEMES
            out = []
            for key, spec in FORMS.items():
                cols = THEMES.get(spec["theme"], {})
                mid = cols.get("mid", (0.7, 0.7, 0.7))
                out.append({"id": key, "name": spec["name"],
                            "blurb": spec["blurb"],
                            "theme": spec["theme"],
                            "hex": rgb01_to_hex(mid)})
            return out
        except Exception:
            return []

    # ------------------------------------------------------------ debug
    def open_debug(self):
        try:
            self.app.open_debug()
        except Exception:
            pass

    def toggle_debug_marks(self) -> bool:
        try:
            return bool(self.app.set_debug_marks(None))
        except Exception:
            return False

    def toggle_debug_mode(self) -> bool:
        """Master debug switch — marks + reticles + console."""
        try:
            return bool(self.app.set_debug_mode(None))
        except Exception:
            return False

    def debug_marks(self) -> bool:
        return bool(getattr(self.app, "debug_marks", False))

    def debug_data(self) -> dict:
        """Merged sanitized console dict — {} when unavailable."""
        try:
            return self.app.debug_data()
        except Exception:
            return {}

    def debug_action(self, name, arg=None) -> dict:
        try:
            return self.app.debug_action(name, arg)
        except Exception:
            return {"ok": False, "msg": "unavailable"}

    def quick_modes(self) -> list[dict]:
        return [{"id": k, "label": QUICK_MODES[k]["label"],
                 "desc": QUICK_MODES[k]["desc"]}
                for k in QUICK_MODE_NAMES]

    # ------------------------------------------------------- pinning
    def set_pinned(self, on: bool) -> None:
        self.app.cfg.set("nest.pinned", bool(on))
        self.app.cfg.save()

    # --------------------------------------------------- surprise me
    _SURPRISE_KEYS = (
        "personality", "motion.style", "render.theme", "render.theme_selected",
        "render.custom_theme", "render.effects_level",
        "creature.size", "render.trails.active_preset",
        "render.trails.custom_working", "render.trails.global_intensity",
    )

    def surprise(self) -> dict:
        """Bounded creative randomize — appearance/trails/motion only.

        Never touches autostart, monitors, fps, debug, spatial, or
        interaction toggles. Snapshots the affected keys first so one
        click of Revert restores the exact prior look.
        """
        app = self.app
        rng = random.SystemRandom()
        if self._surprise_snapshot is None:
            self._surprise_snapshot = {
                k: copy.deepcopy(app.cfg.get(k)) for k in
                self._SURPRISE_KEYS}

        themes = [n for n in THEMES if n != "custom"]
        self.set_theme(rng.choice(themes))
        presets = [p["id"] for p in self.snapshot()["presets"]]
        if presets:
            self.set_trail_preset(rng.choice(presets))
        self.set_motion_style(rng.choice(
            ("minimal", "natural", "expressive", "theatrical")))
        self.set_effects(rng.choice((1, 2)))
        self.commit_intensity(
            _clamp(rng.uniform(0.55, 1.20), INTENSITY_MIN, INTENSITY_MAX))
        self.commit_size(rng.choice((0.75, 1.0, 1.0, 1.25, 1.5)))
        return {"theme": str(app.cfg.get("render.theme")),
                "preset": str(app.cfg.get("render.trails.active_preset")),
                "motion": str(app.cfg.get("motion.style")),
                "size": float(app.cfg.get("creature.size", 1.0))}

    @property
    def can_revert_surprise(self) -> bool:
        return self._surprise_snapshot is not None

    def revert_surprise(self) -> bool:
        """Restore the pre-surprise state for the affected keys only."""
        snap = self._surprise_snapshot
        if snap is None:
            return False
        app = self.app
        self._surprise_snapshot = None
        app.set_theme(str(snap.get("render.theme", "cosmos")),
                      selected=bool(snap.get("render.theme_selected")))
        pid = snap.get("render.trails.active_preset")
        if pid:
            self.set_trail_preset(str(pid))
        mo = snap.get("motion.style")
        if mo:
            self.set_motion_style(str(mo))
        pers = snap.get("personality")
        if pers:
            self.set_personality(str(pers))
        self.set_effects(int(snap.get("render.effects_level", 2)))
        self.commit_intensity(
            float(snap.get("render.trails.global_intensity", 0.85)))
        self.commit_size(float(snap.get("creature.size", 1.0)))
        pal = snap.get("render.custom_theme")
        if isinstance(pal, dict):
            app.cfg.set("render.custom_theme",
                        copy.deepcopy(pal))
            app.cfg.save()
        return True

    def duet_status(self) -> str:
        brain = getattr(getattr(self.app, "sim", None), "brain", None)
        if getattr(brain, "keeping_space", lambda: False)():
            return "Giving you space"
        if getattr(getattr(brain, "remember_gesture", None), "active", False):
            return "Watching that impression"
        glass = getattr(brain, "glass", None)
        if glass is not None and glass.shared_target() is not None:
            impression = glass.shared_impression()
            if impression is not None and impression.form == "trace" and \
                    impression.phrase is not None and \
                    impression.phrase is getattr(getattr(brain, "duet", None), "offered", None) and \
                    getattr(brain, "waiting_for_line", lambda: False)():
                return "Remembering a line — your turn"
            return "Remembering together"
        if getattr(brain, "_pointout_mark", None) is not None:
            return "It found something on the glass"
        if getattr(getattr(brain, "duet", None), "listening", False):
            return "Watching your line"
        if getattr(getattr(brain, "state", None), "name", "") == "PERFORM":
            source = getattr(getattr(getattr(brain, "intent_arb", None),
                                     "active", None), "source", "")
            if source in ("gesture_after_you", "offer"):
                if getattr(getattr(brain, "duet", None), "offered_motif", False):
                    return "It brings back a line"
                if getattr(getattr(brain, "duet", None), "offered_riff", False):
                    return "Riffing on your line"
                return ("It offers a line" if source == "offer"
                        else "Offering you a line")
            if source == "gesture_echo":
                rd = getattr(getattr(brain, "duet", None),
                             "last_reading", None)
                bt = float(getattr(brain, "t", 0.0))
                if isinstance(rd, dict) and bt - float(rd.get("t", -1e9)) < 8.0:
                    if float(rd.get("score", 1.0)) < 0.16:
                        return "It heard its line — faithful"
                    if float(rd.get("score", 1.0)) < 0.30:
                        return "It heard a cousin of its line"
                return "You echoed its line"
            if getattr(getattr(brain, "maneuver", None), "name", "") == "duet":
                return "Answering your line"
        if getattr(brain, "waiting_for_line", lambda: False)():
            if getattr(getattr(brain, "duet", None), "offered_motif", False):
                return "A line returns — your turn"
            if getattr(getattr(brain, "duet", None), "offered_riff", False):
                return "It changed the line — your turn"
            return "Your turn"
        return ""

    def companion_status(self) -> str:
        app = self.app
        parts = []
        diffy = getattr(app, "difference", None)
        if diffy is not None:
            parts.append(getattr(diffy, "status_text", ""))
        mind = getattr(app, "mind", None)
        if mind is not None:
            if mind.busy:
                parts.append("Thinking")
            elif mind.status.connected:
                parts.append("Model connected")
            elif app.cfg.get("mind.enabled"):
                parts.append("Model offline")
            if app.cfg.get("mind.quiet") or not app.cfg.get("diffy.speech"):
                parts.append("Quiet")
        games = getattr(app, "games", None)
        if games is not None and getattr(games, "phase", "idle") != "idle":
            parts.append(getattr(games, "status_text", ""))
        glass = getattr(getattr(app, "sim", None), "glass", None)
        if glass is not None:
            parts.append(glass.hint())
        return " · ".join(part for part in parts if part)[:180]

    def journal_count(self) -> int:
        diffy = getattr(self.app, "difference", None)
        if diffy is None:
            return 0
        return len(diffy.journal_store.entries)

    def journal_preview(self) -> str:
        diffy = getattr(self.app, "difference", None)
        if diffy is None:
            return ""
        rows = diffy.journal_store.list(limit=1)
        if rows:
            text = rows[0].get("observation") or "A journal entry."
            return text[:180]
        if not self.app.cfg.get("diffy.journal_enabled"):
            return "The journal is not recording."
        perms = self.app.cfg.get("diffy.permissions") or {}
        if not perms.get("app_activity") and not perms.get("idle_state"):
            return "Journal is ready. Turn on noticing and it will start keeping what Dïffy sees."
        return "Journal is recording. Nothing kept yet."

    def initiative_status(self) -> str:
        mind = getattr(self.app, "mind", None)
        if mind is None:
            return ""
        return str(getattr(mind, "initiative_status", "") or "")

    def glass_line(self) -> str:
        glass = getattr(getattr(self.app, "sim", None), "glass", None)
        if glass is None:
            return ""
        return glass.line()

    def clear_glass(self) -> bool:
        glass = getattr(getattr(self.app, "sim", None), "glass", None)
        if glass is not None:
            glass.clear()
        self.app._bump()
        return True

    def awareness_blurb(self) -> str:
        diffy = getattr(self.app, "difference", None)
        if diffy is None:
            return "Awareness is unavailable."
        return diffy.status_text

    def toggle_permission(self, name):
        current = bool((self.app.cfg.get("diffy.permissions") or {}).get(name))
        return self.app.set_permission(name, not current)

    def toggle_diffy(self, key):
        return self.app.set_diffy(key, not bool(self.app.cfg.get("diffy." + key)))

    def set_diffy(self, key, value):
        return self.app.set_diffy(key, value)

    def set_reduce_motion(self, value):
        if value not in ("auto", "on", "off"):
            return False
        self.app.cfg.set("nest.reduce_motion", value)
        self.app.cfg.save()
        self.app._bump()
        return True

    # --------------------------------------------------- game commentary
    def toggle_games(self):
        current = bool(self.app.cfg.get("games.enabled", False))
        return self.app.set_game_setting("enabled", not current)

    def toggle_games_live_data(self):
        current = bool(self.app.cfg.get("games.live_data", True))
        return self.app.set_game_setting("live_data", not current)

    def toggle_games_hud(self):
        current = bool(self.app.cfg.get("games.hud", True))
        return self.app.set_game_setting("hud", not current)

    def set_game_chatty(self, name):
        return self.app.set_game_setting("chatty", name)

    def toggle_quiet(self):
        if self.app.mind is None:
            return self.app.set_diffy("speech", False)
        quiet = not bool(self.app.cfg.get("mind.quiet"))
        self.app.mind.configure(quiet=quiet)
        self.app._bump()
        return quiet

    def trait_rows(self):
        mind = getattr(self.app, "mind", None)
        if mind is not None:
            return [{"name": trait.name, "value": trait.value, "baseline": trait.baseline}
                    for trait in mind.personality.traits()]
        from ..mind.personality import PROFILE
        return [{"name": name, "value": value, "baseline": value}
                for name, value in PROFILE.baselines.items()]

    def quirk_rows(self):
        diffy = getattr(self.app, "difference", None)
        if diffy is None:
            return []
        return diffy.quirks.rows()

    def set_quirk(self, quirk_id, disabled):
        diffy = getattr(self.app, "difference", None)
        if diffy is None:
            return False
        return diffy.quirks.set_disabled(quirk_id, disabled)

    def reset_character(self):
        mind = getattr(self.app, "mind", None)
        if mind is not None:
            mind.personality.reset()
        diffy = getattr(self.app, "difference", None)
        if diffy is not None:
            diffy.quirks.reset()
        self.app.cfg.set("diffy.dismissals", {})
        self.app.cfg.save()
        self.app._bump()
        return True

    def clear_awareness(self):
        diffy = getattr(self.app, "difference", None)
        if diffy is not None:
            diffy.clear_history()
        if getattr(self.app, "mind", None) is not None:
            self.app.mind.forget_context(separate=True)
        self.app._bump()
        return True

    def journal_entries(self):
        diffy = getattr(self.app, "difference", None)
        if diffy is None:
            return []
        return diffy.journal_store.list(limit=40)

    def open_dreams(self, iid):
        self.app.open_glasshouse(invention=iid)

    def open_glasshouse(self):
        self.app.open_glasshouse()

    def delete_journal(self, entry_id):
        diffy = getattr(self.app, "difference", None)
        if diffy is None:
            return False
        ok = diffy.journal_store.delete(entry_id)
        self.app._bump()
        return ok

    def clear_journal(self):
        diffy = getattr(self.app, "difference", None)
        if diffy is not None:
            diffy.clear_journal()
        self.app._bump()
        return True

    def export_journal(self):
        diffy = getattr(self.app, "difference", None)
        if diffy is None:
            return ""
        import os
        path = os.path.join(os.path.dirname(self.app.cfg.path), "journal-export.md")
        folder = os.path.dirname(path)
        os.makedirs(folder, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(diffy.journal_store.export_markdown())
        os.replace(tmp, path)
        return path


def theme_swatch_hexes(theme_name: str) -> list[str]:
    """5 hex colors for a theme — used by the Nest's swatch tiles."""
    t = THEMES.get(theme_name)
    if not t:
        return []
    return [rgb01_to_hex(t[k]) for k in ("deep", "mid", "core", "rim", "spark")]


def quality_label(q: str) -> str:
    return {"eco": "Eco", "balanced": "Balanced", "high": "High",
            "ultra": "Ultra", "auto": "Auto"}.get(q, q.title())
