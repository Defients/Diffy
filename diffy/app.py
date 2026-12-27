"""DiffyApp — lifecycle and the main loop.

One thread owns everything: the Win32 message pump, the fixed-step
simulation accumulator, the TrailEngine, the rasterizer, window compositing,
and the non-blocking Trail Studio UI pump.
"""

from __future__ import annotations

import copy
import ctypes
import logging
import os
import subprocess
import time
import traceback

import numpy as np

from .identity import APP_ID, APP_NAME
from .config import (Config, PERSONALITIES, MOTION_STYLES, QUICK_MODES,
                     apply_quick_mode_overlay)
from .den.cast import FORMS as DEN_FORMS
from .creature.species import active_species, channels
from .sim.brain import Params
from .sim.telemetry import FrameProfiler
from .sim.world import Sim
from .voice import Voice
from .render.rasterizer import Rasterizer
from . import presentation
from .render.mood_glow import MoodGlow
from .render.debug_marks import DebugMarks
from .render.theme import (THEMES, normalize_hex_palette, random_palette,
                           set_custom_palette)
from .room import ExpressionRoom
from .trails.engine import TrailEngine
from .trails.presets import BUNDLED_PRESETS, PresetStore
from .trails.schema import QUALITY_BUDGETS, QUALITY_LEVELS
from .ui.trail_studio import TrailStudio
from .ui.ui_host import UIHost
from .ui.settings_bridge import SettingsBridge
from .platform_win.defs import (set_dpi_awareness, set_app_user_model_id,
                                user32, RECT, HWND_TOPMOST, SWP_NOMOVE,
                                SWP_NOSIZE, SWP_NOACTIVATE)
from .platform_win.monitors import build_region, Awareness, enum_monitors
from .platform_win.spatial import SpatialObserver
from .platform_win.overlay import (
    OverlayWindow,
    TrailOverlayWindow,
    pump_messages,
    wait_or_messages,
)
from .platform_win.input import cursor_pos, idle_seconds, left_button_down
from .platform_win.tray import TrayIcon, SEP
from .platform_win import autostart

log = logging.getLogger("diffy.app")

# tray command ids
CMD_PAUSE = 1
CMD_EXIT = 2
CMD_HIDDEN = 3
CMD_DEBUG = 4
CMD_OPENCFG = 5
CMD_AUTOSTART = 6
CMD_BENCH = 7
CMD_DEBUG_UI = 8
CMD_TRAIL_TOGGLE = 10
CMD_TRAIL_STUDIO = 11
CMD_TRAIL_CLEAR = 12
CMD_ADAPTIVE = 13
CMD_SPATIAL = 14
CMD_SPATIAL_AVOID = 15
CMD_INTERACT = 16
CMD_PRESENTATION = 17
CMD_VIEWERS = 18
CMD_END_STAGE = 19
CMD_VISIT = 20
CMD_LEAVE = 21
CMD_PASS = 22
CMD_PERS = 200
CMD_THEME = 300
CMD_FPS = 400
CMD_FX = 500
CMD_MON = 600
CMD_TRAIL_QUAL = 700
CMD_TRAIL_INT = 720
CMD_TRAIL_PRESET = 800
CMD_SIZE = 900
CMD_SIZE_SETTINGS = 910
CMD_THEME_RANDOM = 960
CMD_MOTION = 1000
CMD_ILEVEL = 1100
CMD_MIND = 1201
CMD_GLASSHOUSE = 1202

PERS_NAMES = ["chill", "playful", "hyper", "shy"]
MOTION_NAMES = ["minimal", "natural", "expressive", "theatrical"]
ILEVEL_NAMES = ["passive", "gentle", "playful", "interactive"]
THEME_NAMES = list(THEMES)   # menu order = palette declaration order
FPS_NAMES = [30, 60, 120]
FX_NAMES = [0, 1, 2]
INTENSITY_LEVELS = [("Low", 0.45), ("Medium", 0.85), ("High", 1.25)]
SIZE_PRESETS = [("Tiny", 0.5), ("Small", 0.75), ("Normal", 1.0),
                ("Large", 1.5), ("Giant", 2.0)]
# Creature overlay sizes (px). All divisible by the rasterizer res_scale (4).
VIEWPORT_BUCKETS = (192, 256, 320, 448, 576, 704, 880)
PRESET_IDS_ORDERED = list(BUNDLED_PRESETS.keys())


def _body_params(cfg, creature):
    """The same geometry on adoption, live transformation and restart."""
    from .creature.species import body_params
    branch = (getattr(creature, "evolution", None) or {}).get("branch")
    return body_params(active_species(cfg, creature), branch,
                       count=int(cfg.get("creature.particle_count", 13)),
                       radius=float(cfg.get("creature.base_radius", 31.0)))


def _companion_theme(cfg, creature):
    """Species colors are defaults. A deliberate palette survives a restart."""
    from .creature.species import species_spec
    from .evolution.forms import branch_spec

    selected = cfg.get("render.theme", "cosmos")
    species = getattr(creature, "species", None)
    if cfg.get("render.lock_colors", False):
        return selected
    if not species:
        preview = cfg.get("den.form") if cfg.get("den.enabled", False) else None
        return DEN_FORMS[preview]["theme"] if preview in DEN_FORMS else selected
    if cfg.get("render.theme_selected", False) or selected != "cosmos":
        return selected
    spec = branch_spec(creature.evolution.get("branch")) or species_spec(species)
    return (spec or {}).get("theme", selected)


class DiffyApp:
    def __init__(self, config: Config, open_studio_on_start: bool = False,
                 use_tray: bool = True):
        self.cfg = config
        self.open_studio_on_start = open_studio_on_start
        self.use_tray = use_tray
        self.running = False
        self.paused = False
        self.hidden = False
        self.debug = bool(config.get("debug", False))
        self.debug_marks = bool(config.get("debug_marks", False))
        self._marks = DebugMarks()      # world-space focus reticles
        self._dm_error_count = 0        # marks' own error island
        self._debug_rng = np.random.default_rng()  # debug actions only —
        # never the sim stream (rng fingerprints must not drift)
        self.debug_console = None       # built in setup
        self.region = None
        self.sim = None
        self.overlay = None
        self.capture_window = None
        self.stage = None
        self.stage_notice = ""
        self._stage_last = 0.
        self._capture_xy = None
        self._session_file = None
        self.trail_overlay = None
        self.raster = None
        self.preset_store = None
        self.trail_engine = None
        self.studio = None
        self.tray = None
        self.awareness = None
        self.spatial = None                 # Win32 observer (V1.3)
        self._prev_snap = None
        self._acc = 0.0
        self._last_frame_t = None
        self._fps_target = int(config.get("render.fps", 60))
        self._sim_h = 1.0 / int(config.get("sim.hz", 120))
        self._interpolate = bool(config.get("render.interpolate", True))
        self._monitor_sig = None
        self._monitor_next = 0.0
        self._bench = None
        self._hidden_since = None
        self._trail_error_count = 0
        self._shutdown_done = False
        self._last_vp_change = 0.0
        self._topmost_next = 0.0
        self._nest_broken = False         # Tk unavailable -> menu fallback
        # V1.6 — The Nest: shared Tk lifecycle + settings facade.
        self.ui_host = UIHost()
        self.bridge = None                # SettingsBridge (setup)
        self.nest = None                  # ControlNest (setup)
        self.settings_version = 0         # bumped on every live mutation
        self._own_hwnd_sig = None         # spatial exclusion signature
        self.frame_prof = FrameProfiler()  # honest frame telemetry (V1.3)
        self.mind = None
        self.difference = None
        self.voice = None               # built in setup; off until opted in
        self.learning = None
        self.glasshouse = None
        self.curiosity_inspector = None  # built in setup
        self.home_inspector = None       # built in setup
        self.ears = None                # opt-in hearing; built in setup
        self.event_interface = None     # opt-in audience endpoint
        self.music = None               # opt-in music ear; built in setup
        self.mood_glow = MoodGlow()     # opt-in adaptive orb coloring
        self.onboarding = None
        self.chat = None
        self.mind_settings = None
        self._mind_shortcut = None
        self._mind_next = 0.0
        self.games = None               # GameCommentator (setup)
        self.game_tips = None           # click-through HUD ticker
        self._games_next = 0.0
        self._gamecast_pending = None   # Moment awaiting a model line
        # DCE curiosity + stardust (opt-in; every piece survives alone)
        self.curiosity = None           # CuriosityEngine (setup)
        self.stardust = None            # StardustEngine (setup)
        self.sampler = None             # ScreenSampler (setup)
        self.ocr = None                 # OcrWorker (setup)
        self._cur_next = 0.0            # 10 Hz tick cadence
        self._cur_spatial = None        # last spatial snapshot routed
        self._capture_ok = False        # capture policy, refreshed per tick
        self._excl_sig = None           # exclusion-region signature
        self._sd_error_count = 0        # stardust's own error island
        self._sd_suppress = False
        self._sd_reduced = False
        self._sd_flags_next = 0.0
        self._sd_decay_emotion = "investigation"
        # PROJECT HOME — bounded memory of the creature's own places
        self.home = None                # HomeMap (setup)
        self._home_resting = False      # REST-edge tracker for the day log
        self._home_save_next = 0.0      # 30 s dirty-flush cadence
        # VITATRIX — the creature's autobiographical memory and its
        # persistent identity. Always constructed (they are the
        # creature's own life, not observations of the user's); the
        # experience book's enabled/persist gates come from config.
        self.experience = None          # ExperienceBook (setup)
        self.creature = None            # CreatureIdentity (setup)
        self._xp_bond_peak = 0          # highest bond_deepened level fed
        self._xp_game_since = 0.0       # wall time a game session began
        # THE DEN — the creature's physical home. Strictly opt-in: with
        # den.enabled false nothing here is even constructed.
        self.den = None                 # DenRuntime (setup, lazy)
        self._visit_link = None
        self._visit_phase = "idle"
        self._visit_note = ""
        self._friends = self._friend_visit = None
        self._friend_issue = ""
        self.den_window = None          # platform DenWindow (setup, lazy)
        self.den_chooser = None         # Tk chooser panel (ui/den_chooser)
        self._den_save_next = 0.0       # dirty-flush cadence
        self._expedition_last = 0.0     # wall time of the last trip
        self._expedition_eval_next = 0.0
        # The Expression Room: every channel's "can it express?" hold,
        # evaluated once per frame and shared. Probes stay lazy — this
        # first room costs nothing until something asks it.
        self._room = self._evaluate_room()

    # ------------------------------------------------------------ setup
    def _build_params(self) -> Params:
        b = self.cfg.data["behavior"]
        mo = self.cfg.data.get("motion", {})
        p = Params(
            activity=b["activity"], curiosity=b["curiosity"],
            shyness=b["shyness"], expressiveness=b["expressiveness"],
            preferred_distance=b["preferred_distance"],
            interest_radius=b["interest_radius"],
            scare_radius=b["scare_radius"],
            rest_after_idle=b["rest_after_idle"],
            maneuver_cooldown=b["maneuver_cooldown"],
            size_scale=self.cfg.get("creature.size", 1.0),
            adaptive=bool(b.get("adaptive", True)),
            spatial_avoid=bool(
                self.cfg.data.get("spatial", {}).get("avoid_windows", True)),
            interact=bool(
                self.cfg.data.get("interaction", {}).get("enabled", True)),
            interaction_level=str(
                self.cfg.data.get("interaction", {}).get("level", "playful")),
            anticipation=float(mo.get("anticipation", 0.7)),
            anticipation_time=float(mo.get("anticipation_time", 1.0)),
            follow_through=float(mo.get("follow_through", 0.7)),
            elasticity=float(mo.get("elasticity", 0.7)),
            recovery_softness=float(mo.get("recovery_softness", 0.5)),
            motion_style=str(mo.get("style", "expressive")),
            motion_per_maneuver=dict(mo.get("per_maneuver", {})),
        )
        # A reversible preview goes through the same layers and clamps
        # as adoption. Quick modes always have the last word.
        species = active_species(self.cfg, getattr(self, "creature", None))
        if species:
            from .creature.species import apply_species_baseline
            apply_species_baseline(p, species)
        # VITATRIX evolution — what the creature has become, composed
        # after species and before drift: deepening, never replacement.
        # Neutral for base-form and pre-adoption creatures alike, so
        # the behavioral fingerprints are untouched until a life has
        # actually ripened AND the owner has consented.
        try:
            _evo = getattr(getattr(self, "creature", None), "evolution", None)
            _branch = (_evo or {}).get("branch")
        except Exception:
            _branch = None
        if _branch:
            from .evolution.forms import apply_branch_baseline
            apply_branch_baseline(p, _branch)
        # VITATRIX individuality drift — the life lived since the last
        # reset, as bounded multipliers over species temperament. Below
        # the quick-mode layer for the same reason species is: the
        # owner's temporary intent rides on top of development. Neutral
        # by construction when nothing has been lived — and after every
        # drift reset, the configured personality shows exactly.
        try:
            xp = getattr(self, "experience", None)
            if xp is not None:
                for k, m in xp.drift().items():
                    if abs(m - 1.0) < 1e-9:
                        continue
                    try:
                        setattr(p, k, float(getattr(p, k)) * float(m))
                    except (TypeError, ValueError, AttributeError):
                        pass
                from .creature.species import clamp_params
                clamp_params(p)
        except Exception:
            pass
        # V1.6 quick modes ride on top of the configured personality as
        # a live overlay — config never sees them, so leaving the mode
        # restores the user's real personality verbatim.
        apply_quick_mode_overlay(
            p, self.cfg.get("nest.quick_mode", "roam"))
        return p

    def _build_region(self):
        pref = self.cfg.get("platform.monitor", "auto")
        if not self.cfg.get("platform.roam_monitors", True) and \
                pref == "auto":
            pref = 0
        self.region = build_region(pref)

    def setup(self):
        set_dpi_awareness()
        set_app_user_model_id(APP_ID)
        self._build_region()
        # IDENTITY — who this one is, loaded before anything that wears
        # it: the species shapes the body silhouette and the temperament
        # layer below. Continuity matters even before any adoption: the
        # individual exists from first run, so the record is written at
        # shutdown whether or not a species was ever chosen.
        try:
            from .creature.identity import CreatureIdentity
            self.creature = CreatureIdentity(
                os.path.join(os.path.dirname(os.path.abspath(
                    self.cfg.path)), "creature.json"))
        except Exception:
            log.exception("CREATURE identity failed to start — without it")
            self.creature = None
        p = self._build_params()
        bp = _body_params(self.cfg, self.creature)
        self._preview_key = active_species(self.cfg, self.creature)
        self.sim = Sim(self.region, p, body_params=bp)
        self.sim.glass.enabled = bool(self.cfg.get("diffy.glass", True))
        # HOME — the creature's own map of familiar places. Own-body
        # memory (perch/haunt notes) defaults on; window familiarity is
        # a separate opt-in; `home.persist` gates the file, not the
        # memory. The map lives beside config.json and never leaves it.
        self.home = None
        try:
            from .sim.home import HomeMap
            self.home = HomeMap(
                os.path.join(os.path.dirname(os.path.abspath(
                    self.cfg.path)), "home.json"),
                enabled=bool(self.cfg.get("diffy.home", True)
                             and self.cfg.get("home.enabled", True)))
            self.home.persist = bool(self.cfg.get("home.persist", True))
            self.home.fondness = bool(self.cfg.get("home.fondness", True))
            self.home.set_monitors(self.region.rects)
            self.sim.home = self.home    # one seam reaches brain + regard
        except Exception:
            log.exception("HOME subsystem failed to start — without it")
            self.home = None
        # EXPERIENCE — the creature's own autobiographical memory.
        # Defaults on because it observes nothing: every contextual
        # kind inherits its originating permission inside the book
        # itself (amendment 3), and the creature's own life needs no
        # one's consent but its owner's tolerance of a small file.
        try:
            from .experience.store import ExperienceBook
            self.experience = ExperienceBook(
                os.path.join(os.path.dirname(os.path.abspath(
                    self.cfg.path)), "experience.json"),
                enabled=bool(self.cfg.get("experience.enabled", True)))
            self.experience.persist = bool(
                self.cfg.get("experience.persist", True))
            # the bond thresholds already recorded survive as milestones
            # — the peak level never re-feeds after a restart
            peak = 0
            for row in self.experience.milestones():
                if row["kind"] == "bond_deepened":
                    try:
                        peak = max(peak, int(row["refs"].get("level", 0)))
                    except (TypeError, ValueError):
                        pass
            self._xp_bond_peak = peak
        except Exception:
            log.exception("EXPERIENCE subsystem failed to start — without it")
            self.experience = None
        # The Voice: synthesized calls on a guarded playback seam. Its rng
        # is the voice's own — nothing audible consumes simulation rng.
        self.voice = Voice(
            enabled=bool(self.cfg.get("voice.enabled", False)),
            volume=float(self.cfg.get("voice.volume", 0.45)),
            rng=np.random.default_rng())

        # Register the custom palette into THEMES["custom"] before any
        # consumer resolves a theme — creature AND theme-synced trails.
        set_custom_palette(self.cfg.get("render.custom_theme"))

        # World-space trail engine + persistent bounded trail overlay
        user_preset_dir = os.path.join(os.path.dirname(self.cfg.path), "presets")
        self.preset_store = PresetStore(user_dir=user_preset_dir)
        self.trail_engine = TrailEngine(
            self.cfg.get("render.trails"), preset_store=self.preset_store
        )
        self.trail_engine.match_body = bool(
            self.cfg.get("creature.match_trails", True))
        self.trail_overlay = TrailOverlayWindow(max_w=1600, max_h=1200)
        self.trail_overlay.create()

        # Creature viewport starts at the bucket the configured size needs;
        # it adapts at runtime on bucket transitions (hysteresis + cooldown).
        win = self._viewport_bucket(self._needed_viewport_diameter())
        self.overlay = OverlayWindow(win)
        self.overlay.create()

        is_legacy_preset = (
            self.trail_engine.enabled
            and self.trail_engine.active_preset.get("id") == "legacy_zwoop"
        )
        self.raster = Rasterizer(
            win, theme=_companion_theme(self.cfg, self.creature),
            effects=int(self.cfg.get("render.effects_level", 2)),
            opacity=float(self.cfg.get("render.opacity", 0.92)),
            trail=is_legacy_preset)
        self.raster.set_color_lock(
            bool(self.cfg.get("render.lock_colors", False)))
        log.info("creature viewport: %dpx (size %.2f)",
                 win, self.sim.body.size_scale)

        self.studio = TrailStudio(
            self.trail_engine.cfg,
            preset_store=self.preset_store,
            on_apply=self._on_studio_apply,
            on_commit=self._on_studio_commit,
            on_clear_trails=self._on_clear_trails,
            theme_name=self.raster.theme_name,
            body_state={
                "size": self.sim.body.size_scale,
                "match_trails": self.trail_engine.match_body,
                "theme": self.raster.theme_name,
                "opacity": self.raster.opacity,
                "palette": copy.deepcopy(
                    self.cfg.get("render.custom_theme", {})),
            },
            on_body_apply=self._on_body_apply,
            on_body_commit=self._on_body_commit,
            motion_state=copy.deepcopy(self.cfg.data.get("motion", {})),
            on_motion_apply=self._on_motion_apply,
            on_motion_commit=self._on_motion_commit,
            stats_provider=self._live_stats,
            expert_mode=bool(self.cfg.get("studio.expert_mode", True)),
            on_mode_change=self._on_studio_mode,
            host=self.ui_host,
        )
        # V1.6: one settings facade + one persistent control center on the
        # shared UI host — the Nest reuses the exact setter paths the
        # (fallback) tray menu dispatches to, so there is no second
        # configuration authority.
        self.bridge = SettingsBridge(self)
        try:
            from .ui.control_nest import ControlNest
            self.nest = ControlNest(self.bridge, self.ui_host)
        except Exception:
            self.nest = None
            self._nest_broken = True
            log.error("The Nest could not be initialized:\n%s",
                      traceback.format_exc())
        if self.nest is not None:
            self.ui_host.register(self.nest)
        self.ui_host.register(self.studio)
        # Mind is optional; a storage/provider/UI failure never removes the body.
        self.difference = None
        try:
            from .difference.engine import DifferenceEngine
            self.difference = DifferenceEngine(self.cfg)
            self.difference.glass_provider = self.sim.glass.explain_memory
        except Exception:
            log.exception("Difference engine unavailable; movement remains active")
        # DCE curiosity core — pure engine, no platform dependency; the
        # body survives without it
        try:
            from .curiosity.engine import CuriosityEngine
            self.curiosity = CuriosityEngine(
                lambda: self.cfg.get("curiosity", {}),
                data_dir=os.path.dirname(self.cfg.path), seed=11)
            self.curiosity.journal_enabled = \
                lambda: bool(self.cfg.get("diffy.journal_enabled"))
        except Exception:
            self.curiosity = None
            log.exception("Curiosity engine unavailable")
        # Stardust — expressive particle feedback, same isolation rule
        try:
            from .stardust.engine import StardustEngine
            self.stardust = StardustEngine(
                lambda: self.cfg.get("stardust", {}), seed=7)
        except Exception:
            self.stardust = None
            log.exception("Stardust engine unavailable")
        # Platform senses: low-res screen sampler + local OCR worker —
        # both opt-in and gated by the curiosity screen tiers
        try:
            from .platform_win.screen_sampler import ScreenSampler
            from .platform_win.ocr import OcrWorker
            self.sampler = ScreenSampler(
                self.region.rects,
                focused_rect=self._cur_focused_rect,
                creature_monitor=self._cur_creature_monitor,
                blocked=self._cur_blocked_rects,
                can_capture=self._cur_can_capture,
                crop_sink=self._on_ocr_crop)
            self.ocr = OcrWorker()
            self.ocr.start()
        except Exception:
            self.sampler = None
            self.ocr = None
            log.exception("Screen curiosity layer unavailable")
        try:
            from .games.commentator import GameCommentator
            self.games = GameCommentator(self.cfg)
        except Exception:
            log.exception("Game commentary unavailable; movement remains active")
        try:
            from .ui.game_tips import GameTips
            self.game_tips = GameTips(
                self.ui_host, self.cfg, self._chat_anchor)
            self.ui_host.register(self.game_tips)
        except Exception:
            self.game_tips = None
            log.exception("Game HUD tips unavailable; falling back to asides")
        try:
            from .mind.controller import DiffyMindController
            from .ui.chat_overlay import DiffyChatOverlay
            from .ui.mind_settings import MindSettings
            self.mind = DiffyMindController(self.cfg)
            self.mind.companion_provider = self.companion_profile
            self.mind.friend_provider = self.friend_rows
            self.mind.wish_provider = self.playdate_wish
            self.mind.plan_provider = self.playdate_plans
            self.mind.keepsake_provider = self.playdate_shelf
            if self.creature is not None:
                self.mind.sync_companion(self.creature.name, self.creature.species)
            self.sim.mind_bridge = self.mind.behavior
            self.chat = DiffyChatOverlay(
                self.mind, self.ui_host, self._chat_anchor, self.open_mind_settings,
                body_style=lambda: (self.raster.theme_name, self.sim.body.p.n_outer))
            self.mind_settings = MindSettings(self.mind, self.ui_host, self.open_conversation, self._chat_anchor)
            self.ui_host.register(self.chat)
            self.ui_host.register(self.mind_settings)
            self.overlay.on_hotkey = self.open_conversation
        except Exception:
            log.exception("Mind initialization unavailable; body remains active")
        if self.sim.mind_bridge is None:
            try:
                from .mind.behavior_bridge import DiffyBehaviorBridge
                self.sim.mind_bridge = DiffyBehaviorBridge()
            except Exception:
                log.exception("Expression bridge unavailable")
        if self.mind is not None and self.difference is not None:
            self.mind.observation_provider = self.difference.prompt_block
            self.mind.difference = self.difference
            self.difference.traits_provider = lambda: self.mind.personality.values
        try:
            from .learning.runtime import LearningRuntime
            from .ui.glasshouse import Glasshouse
            self.learning = LearningRuntime(self.cfg)
            self.learning.on_recall_changed = self._learning_changed
            self.glasshouse = Glasshouse(self.ui_host, self.learning, self._purge_learning_echoes)
            self.ui_host.register(self.glasshouse)
            if self.mind is not None:
                self.mind.learning = self.learning
            if self.sim.mind_bridge is not None:
                self.sim.mind_bridge.preference_provider = self.learning.weight
        except Exception:
            log.exception("Glasshouse unavailable; existing creature systems remain active")
        try:
            from .ui.curiosity_inspector import CuriosityInspector
            self.curiosity_inspector = CuriosityInspector(
                self.ui_host, self.bridge)
            self.ui_host.register(self.curiosity_inspector)
        except Exception:
            self.curiosity_inspector = None
            log.exception("Curiosity Inspector unavailable")
        try:
            from .ui.home_map import HomeMapInspector
            self.home_inspector = HomeMapInspector(
                self.ui_host, self.bridge)
            self.ui_host.register(self.home_inspector)
        except Exception:
            self.home_inspector = None
            log.exception("Home Map inspector unavailable")
        try:
            from .ui.debug_console import DebugConsole
            self.debug_console = DebugConsole(
                self.ui_host, self.bridge)
            self.ui_host.register(self.debug_console)
        except Exception:
            self.debug_console = None
            log.exception("Debug Console unavailable")
        # The Ears — opt-in ambient hearing. Built whether or not the
        # mind is up: heard cues still reach the body and the behavior
        # bridge, and every failure mode lands as honest status text.
        self.ears = None
        try:
            from .mind.ears import DiffyEars
            self.ears = DiffyEars(
                data_dir=os.path.dirname(self.cfg.path),
                sensitivity=float(self.cfg.get("ears.sensitivity", 0.5)),
                keywords=bool(self.cfg.get("ears.keywords", True)),
                device=self.cfg.get("ears.device", -1))
            self.ears.set_enabled(bool(self.cfg.get("ears.enabled", False)))
        except Exception:
            self.ears = None
            log.exception("Ears unavailable; the creature cannot hear")
        # The music ear — a second opt-in listener on a line of the
        # user's choosing (Stereo Mix / a cable / a mic near speakers).
        # It hears the song's groove, never which song; the heard cues
        # ride the same pathway as the ears'.
        self.music = None
        try:
            from .mind.music import MusicListener
            self.music = MusicListener(
                sensitivity=float(self.cfg.get("ears.sensitivity", 0.5)),
                device=self.cfg.get("ears.music_device", -1))
            self.music.set_enabled(bool(self.cfg.get("ears.music", False)))
        except Exception:
            self.music = None
            log.exception("Music ear unavailable; it cannot listen along")
        try:
            from .platform_win.autostart import migrate_startup_entry
            if self.cfg.default_profile:
                migrate_startup_entry()
        except Exception:
            log.exception("startup entry migration skipped")
        try:
            self._maybe_onboard()
        except Exception:
            log.exception("onboarding unavailable")
        self.awareness = Awareness(
            enabled=bool(self.cfg.get("platform.hide_on_fullscreen", True)))
        # V1.3 spatial awareness: read-only geometry observer feeding the
        # pure sim-side SpatialModel (no titles/text/pixels — rects only).
        spatial_cfg = self.cfg.data.get("spatial", {})
        self.spatial = SpatialObserver(
            enabled=bool(spatial_cfg.get("enabled", True)),
            interval=float(spatial_cfg.get("poll_interval", 0.5)),
            own_hwnds=(self.overlay.hwnd, self.trail_overlay.hwnd),
            monitor_rects=tuple(self.region.rects))
        self.sim.spatial.enabled = bool(spatial_cfg.get("enabled", True))
        self._spatial_avoid = bool(spatial_cfg.get("avoid_windows", True))
        # THE DEN — strictly opt-in. Constructed here only when enabled;
        # the settings setter can construct it later on the same path.
        # Faults degrade to no-Den, never touch the body.
        self._ensure_den()
        if self.den is not None and bool(self.cfg.get("den.open", False)):
            try:
                self.den.open(self.sim, self.region, self.region.rects)
            except Exception:
                log.exception("Den failed to open on launch")
        self._apply_form_visuals()
        if self.use_tray:
            self.tray = TrayIcon(
                on_command=self._on_command,
                on_click=self._on_menu_request,
                on_double=self.open_trail_studio,
                get_spec=self._fallback_menu_spec,
                on_menu=self._on_menu_request,
            )
            self._sync_tray()
            self.tray.create()
        self._monitor_sig = tuple((r.left, r.top, r.right, r.bottom)
                                  for r in enum_monitors())
        if self.open_studio_on_start:
            self.open_trail_studio()
        # No saved preference authorizes opening a public session.
        log.info("setup complete")

    def open_trail_studio(self, tab: str | None = None):
        if self._presentation_active():
            return
        if self.studio is not None:
            self.studio.open_window(tab)

    def _chat_anchor(self):
        return tuple(float(v) for v in self.sim.body.center), float(self.sim.body.p.ring_radius)

    def open_conversation(self):
        if self._presentation_active():
            log.info("presentation mode holds — conversation stays closed")
            return
        if self.chat is not None:
            try:
                self.chat.open_window()
            except Exception:
                log.exception("Could not open conversation")

    def open_mind_settings(self, tab="connection"):
        if self._presentation_active():
            log.info("presentation mode holds — mind settings stay closed")
            return
        if self.mind_settings is not None:
            try:
                self.mind_settings.open_window(tab)
            except Exception:
                log.exception("Could not open Mind settings")

    # ---- presentation mode ------------------------------------
    def _presentation_active(self) -> bool:
        """One question, one answer — read live so the toggle applies
        the moment it flips, in either direction."""
        return presentation.active(self.cfg)

    def _tick_presentation(self, now):
        """Enforcement, cheap: while the mode holds, no private window
        stays open no matter which path opened it — the bars in the
        open_* methods are the polite layer, this is the guarantee."""
        if now < getattr(self, "_present_next", 0.0):
            return
        self._present_next = now + 0.5
        if not self._presentation_active():
            return
        try:
            for name in presentation.PRIVATE_WINDOWS:
                surf = getattr(self, name, None)
                if surf is not None and getattr(surf, "is_open", False):
                    try:
                        surf.close_window()
                    except Exception:
                        pass
            # the aside toast is a separate transient window the chat
            # close does not own — and model text floating beside the
            # creature is the single most leak-prone pixel on the
            # desktop. It goes first, not eventually.
            chat = getattr(self, "chat", None)
            toast = getattr(chat, "_toast", None) if chat is not None else None
            if toast is not None:
                try:
                    toast.close_window()
                except Exception:
                    pass
                try:
                    chat._toast = None
                except Exception:
                    pass
        except Exception:
            pass

    def _tick_mind(self, now):
        if self.mind is None:
            return
        try:
            self.mind.tick(now)
            social = self._social_hold()
            shortcut = self.cfg.get("mind.shortcut", "Ctrl+Alt+Z")
            if shortcut != self._mind_shortcut:
                self._mind_shortcut = shortcut
                if not self.overlay.configure_chat_hotkey(shortcut):
                    self.mind.notice = "Chat shortcut is already in use. Choose another in Mind or use the tray footer."
                    self.mind._touch()
            if now >= self._mind_next:
                self._mind_next = now + 1.0
                from .platform_win.nest_window import reduced_motion
                pref = self.cfg.get("nest.reduce_motion", "auto")
                self.mind.behavior.reduced_motion = pref == "on" or (pref == "auto" and reduced_motion())
                opportunity = self.mind.scheduler.tick(now, self.cfg.get("mind", {}),
                    blocked=(not self.cfg.get("mind.enabled") or self.hidden or self.paused
                             or social or self._room.proactive()
                             or self._presentation_active()),
                    chatting=self.chat.is_open or self.mind.busy or self.mind_settings.is_open,
                    activity=self._initiative_activity())
                if opportunity:
                    self.mind.initiate(exclude_hwnds=self.ui_host.owned_hwnds())
            self._note_initiative_gate()
            can_show = (
                not self.chat.is_open and not self.hidden and not self.paused
                and not social
                and not self._presentation_active()
                and not self._room.proactive()
                and self.mind.scheduler.allowed(self.cfg.get("mind", {}))
            )
            if can_show:
                line = self.mind.take_initiative()
                if line:
                    self.chat.show_aside(
                        line,
                        on_dismiss=lambda: self.mind.scheduler.note_dismiss(time.perf_counter()))
                    self._remember_initiative(line)
        except Exception:
            # Rare failure isolation, not a per-frame model probe.
            log.exception("Mind tick failed")

    # ------------------------------------------------------ the nest
    def _sync_tray(self):
        """Only public state belongs in a shell tooltip, never a user name,
        private text, or observations. Changes come through _bump."""
        try:
            species = getattr(self.creature, "species", None)
            if self._presentation_active():
                status = "Click for presentation controls"
                if getattr(self, "stage", None):
                    status = "Stage  ·  Viewer commands " + ("on" if self.event_interface else "off")
                tip = f"{APP_NAME}  ·  Presenting\n{status}"
            else:
                labels = [APP_NAME]
                if species in DEN_FORMS:
                    labels.append(DEN_FORMS[species]["name"])
                if self.paused:
                    labels.append("Paused")
                if self.hidden:
                    labels.append("Hidden")
                if not self.paused and not self.hidden:
                    mode = self.cfg.get("nest.quick_mode", "roam")
                    labels.append(QUICK_MODES.get(mode, QUICK_MODES["roam"])["label"])
                destination = "quick controls" if self._nest_broken else "the Nest"
                tip = ("  ·  ".join(labels) + f"\nClick or right-click for {destination}"
                       "\nDouble-click for Trail Studio")
            if getattr(self, "_visit_phase", "idle") != "idle":
                label = "A friend is waiting" if self._visit_phase == "knock" else "Playdate"
                tip = f"{APP_NAME}  ·  {label}\nClick for controls or to leave"
            self.tray.update(tip, species, self.paused, self.hidden)
        except Exception:
            log.exception("Could not update the tray")

    def _on_menu_request(self, anchor=None):
        """Tray click — open (or raise) The Nest. The native menu only
        survives as an emergency fallback when Tk can't run. While the
        creature is presenting, the tray is the one guaranteed reach:
        the Nest is itself a private surface, so the mode is ended here."""
        if getattr(self, "_visit_phase", "idle") != "idle" and self.tray:
            actions = [("Playdate controls", CMD_VISIT, False)]
            if self._visit_phase == "playing":
                actions.append(("Pass the star", CMD_PASS, False))
            self.tray.show_menu([*actions, ("End playdate", CMD_LEAVE, False),
                                 SEP, ("Exit Dïffy", CMD_EXIT, False)])
            return
        if self._presentation_active():
            if self.tray is not None:
                self.tray.show_menu([
                    ("End stage and presentation" if getattr(self, "stage", None)
                     else "End presentation mode", CMD_PRESENTATION, False),
                    *self._stage_actions(),
                    SEP,
                    *self._tray_actions(),
                    SEP,
                    ("Exit Dïffy", CMD_EXIT, False),
                ])
            return
        self.open_nest(anchor)

    def open_nest(self, anchor=None):
        if self._presentation_active():
            log.info("presentation mode holds — the Nest stays closed "
                     "(toggle it off from the tray)")
            return
        if self._nest_broken or self.nest is None:
            if self.tray is not None:
                self.tray.show_menu(self._fallback_menu_spec())
            return
        try:
            self.nest.open_window(
                anchor=anchor if anchor is not None else cursor_pos())
        except Exception:
            log.error("Nest open failed — falling back to tray menu:\n%s",
                      traceback.format_exc())
            self._nest_broken = True
            if self.tray is not None:
                self._sync_tray()
                self.tray.show_menu(self._fallback_menu_spec())

    def close_nest(self):
        if self.nest is not None:
            self.nest.close_window(interact=False)

    def _stage_actions(self):
        if not getattr(self, "stage", None):
            return []
        return [("Stop viewer commands" if self.event_interface else "Allow viewer commands",
                 CMD_VIEWERS, False),
                ("Close stage · keep privacy on", CMD_END_STAGE, False)]

    def _tray_actions(self):
        return [
            ("Resume" if self.paused else "Pause", CMD_PAUSE, False),
            ("Show creature" if self.hidden else "Hide creature", CMD_HIDDEN, False),
        ]

    def _fallback_menu_spec(self):
        """Small native menu for when the Nest can't run."""
        te_on = bool(self.trail_engine and self.trail_engine.enabled)
        return [
            ("Dïffy  ·  Nest unavailable", None, None),
            SEP,
            *self._tray_actions(),
            ("Disable trails" if te_on else "Enable trails", CMD_TRAIL_TOGGLE, False),
            SEP,
            ("Trail Studio", CMD_TRAIL_STUDIO, False),
            ("Mind settings", CMD_MIND, False),
            ("Discovery journal", CMD_GLASSHOUSE, False),
            SEP,
            ("Debug console", CMD_DEBUG_UI, False),
            ("Open config folder", CMD_OPENCFG, False),
            SEP,
            ("Exit Dïffy", CMD_EXIT, False),
        ]

    def _on_studio_mode(self, expert: bool) -> None:
        """Studio Simple/Expert toggle -> persist the preference."""
        self.cfg.set("studio.expert_mode", bool(expert))
        self.cfg.save()

    # ------------------------------------------------------ body size
    def set_body_size(self, scale: float, instant: bool = False,
                      persist: bool = True) -> float:
        """Single entry point for runtime body-size changes (tray, studio,
        config). Smooth transition by default; persists when asked."""
        s = self.sim.set_size_scale(scale, instant=instant)
        if persist:
            self.cfg.set("creature.size", round(s, 3))
            self.cfg.save()
        if self.studio is not None:
            self.studio.sync_body_size(s)
        return s

    def _needed_viewport_diameter(self) -> float:
        """Px diameter the overlay needs for the current body. Worst case =
        ring at max_stretch + outer halo + metaball tail pad."""
        p = self.sim.body.p
        return (p.ring_radius * p.max_stretch
                + p.outer_radius * 1.4) * 2.0 + 40.0

    def _viewport_bucket(self, needed: float) -> int:
        for b in VIEWPORT_BUCKETS:
            if needed <= b:
                return b
        return VIEWPORT_BUCKETS[-1]

    VP_GROW_CD = 0.08    # growth is a correctness path — near-immediate
    VP_SHRINK_CD = 0.30  # shrink is cosmetic — longer cooldown prevents churn

    def _maybe_resize_viewport(self) -> None:
        """Bucketed dynamic viewport with asymmetric hysteresis.

        Growth uses a short cooldown: an undersized surface clips the body,
        so correctness beats realloc cost even on instant multi-bucket
        jumps. Shrinking waits for ample slack (<62% of current) plus a
        longer cooldown so smooth transitions don't churn the DIB.
        A failed resize is logged, not fatal — next frame retries.
        """
        if self.overlay is None:
            return
        needed = self._needed_viewport_diameter()
        cur = self.overlay.size
        grow = needed > cur
        shrink = (not grow) and needed < cur * 0.62
        if not grow and not shrink:
            return
        now = time.perf_counter()
        cd = self.VP_GROW_CD if grow else self.VP_SHRINK_CD
        if now - self._last_vp_change < cd:
            return
        bucket = self._viewport_bucket(needed)
        if bucket == cur:
            return
        try:
            if self.overlay.resize(bucket):
                self.raster.resize(bucket)
                self._last_vp_change = now
                log.info("creature viewport %d -> %d (need %.0f px)",
                         cur, bucket, needed)
        except Exception:
            log.error("viewport resize %d -> %d failed:\n%s",
                      cur, bucket, traceback.format_exc())

    def _on_studio_apply(self, new_trails_cfg: dict, new_preset: dict):
        """Live preview apply — updates the running engine only, no disk I/O.

        Slider drags route here every tick; keeping this cheap (no atomic
        JSON write/fsync) is what makes live preview responsive."""
        self.trail_engine.cfg = copy.deepcopy(new_trails_cfg)
        self.trail_engine.load_preset(copy.deepcopy(new_preset), clear_existing=False)
        if not self.trail_engine.enabled and self.trail_overlay:
            self.trail_overlay.set_visible(False)
        if self.raster:
            self.raster.trail_on = (
                self.trail_engine.enabled
                and new_preset.get("id") == "legacy_zwoop"
            )

    def _on_studio_commit(self, new_trails_cfg: dict, new_preset: dict):
        """Explicit commit — apply live AND persist atomically to disk."""
        self._on_studio_apply(new_trails_cfg, new_preset)
        self.cfg.data["render"]["trails"] = copy.deepcopy(new_trails_cfg)
        self.cfg.data["render"]["trail"] = bool(new_trails_cfg.get("enabled", True))
        self.cfg.save()

    def _live_stats(self) -> dict:
        """Snapshot of desktop performance for the Studio dashboard.

        Honest labels (V1.3): ``fps`` is the measured present-to-present
        rate (includes pacing); ``busy_ms`` is the work performed inside a
        frame. They are NOT the same number.
        """
        prof = self.trail_engine.profiler if self.trail_engine else None
        m = self.frame_prof.metrics()
        sub = m["subsystems_ms"]
        return {
            "frame_ms": m["busy_ms"],           # kept for back-compat
            "busy_ms": m["busy_ms"],
            "busy_p95_ms": m["busy_p95_ms"],
            "interval_ms": m["interval_ms"],
            "fps": m["real_fps"],
            "overruns": m["overruns"],
            "catchup_drops": m["catchup_drops"],
            "idle_fraction": m["idle_fraction"],
            "sim_ms": sub.get("sim", 0.0),
            "trail_step_ms": sub.get("trail", 0.0),
            "raster_ms": sub.get("raster", 0.0),
            "present_ms": sub.get("present", 0.0),
            "trail_ms": getattr(prof, "avg_render_ms", 0.0),
            "trail_p95": getattr(prof, "p95_render_ms", 0.0),
            "tier": getattr(prof, "effective_tier", "—"),
            "samples": getattr(prof, "active_samples", 0),
            "particles": getattr(prof, "active_particles", 0),
            "size": getattr(self.sim.body, "size_scale", 1.0) if self.sim else 1.0,
            "viewport": self.overlay.size if self.overlay else 0,
            "regard": (
                self.sim.brain.regard.mode
                if self.sim is not None and self.sim.brain.regard.enabled
                else ""),
        }

    def _on_body_apply(self, body: dict):
        """Live appearance preview — no disk write."""
        try:
            s = float(body.get("size", self.sim.body.size_scale))
            self.sim.set_size_scale(s)
            self.raster.opacity = float(
                np.clip(body.get("opacity", self.raster.opacity), 0.25, 1.0))
            # Compare against the rasterizer's LIVE theme, not saved config —
            # after previewing theme B, reverting to saved theme A must
            # still re-apply A (cfg was never written during preview).
            theme = str(body.get("theme", self.raster.theme_name))
            if isinstance(body.get("palette"), dict):
                # Refresh THEMES["custom"] even while another theme is
                # active — pre-edits land when Custom is later selected.
                set_custom_palette(body["palette"])
            if theme != self.raster.theme_name or theme == "custom":
                # "custom" always re-applies: the palette may have changed
                # under the same theme name.
                self.raster.set_theme(theme)
            self.trail_engine.match_body = bool(body.get("match_trails", True))
        except Exception as e:
            log.warning("body preview failed: %s", e)

    def _on_body_commit(self, body: dict):
        """Appearance commit — apply live AND persist atomically."""
        self._on_body_apply(body)
        self.cfg.set("creature.size",
                     round(float(self.sim.body.size_target), 3))
        self.cfg.set("creature.match_trails",
                     bool(self.trail_engine.match_body))
        theme = str(body.get("theme", "cosmos"))
        if theme != _companion_theme(self.cfg, getattr(self, "creature", None)):
            self.cfg.set("render.theme", theme)
            self.cfg.set("render.theme_selected", True)
        if isinstance(body.get("palette"), dict):
            self.cfg.set("render.custom_theme",
                         normalize_hex_palette(body["palette"]))
        self.cfg.set("render.opacity",
                     float(np.clip(body.get("opacity", 0.92), 0.25, 1.0)))
        self.cfg.save()

    def _on_motion_apply(self, mo: dict):
        """Motion-tab live preview — bind knobs to the running sim
        WITHOUT writing config (Apply commits)."""
        try:
            p = self.sim.brain.p
            for k in ("anticipation", "anticipation_time",
                      "follow_through", "elasticity", "recovery_softness"):
                if k in mo:
                    setattr(p, k, float(mo[k]))
            if "style" in mo:
                p.motion_style = str(mo["style"])
            if isinstance(mo.get("per_maneuver"), dict):
                p.motion_per_maneuver = dict(mo["per_maneuver"])
        except Exception as e:
            log.warning("motion preview failed: %s", e)

    def _on_motion_commit(self, mo: dict):
        """Motion commit — apply live AND persist to config."""
        for k in ("anticipation", "anticipation_time", "follow_through",
                  "elasticity", "recovery_softness", "style"):
            if k in mo:
                self.cfg.set(f"motion.{k}", mo[k])
        if isinstance(mo.get("per_maneuver"), dict):
            self.cfg.data["motion"]["per_maneuver"] = dict(mo["per_maneuver"])
        p_new = self._build_params()
        self.sim.p = self.sim.brain.p = p_new
        self.cfg.save()

    def _on_clear_trails(self):
        if self.trail_engine:
            self.trail_engine.clear()
        if self.trail_overlay:
            self.trail_overlay.set_visible(False)

    # ------------------------------------------------------------ loop
    def run(self):
        self.running = True
        log.info("Dïffy running")
        last = time.perf_counter()
        try:
            while self.running:
                if not pump_messages():
                    break
                now = time.perf_counter()
                dt_frame = min(now - last, 0.25)
                last = now
                # One room evaluation per frame: the Win32 hold probes
                # memoize inside it, so N channels cost ≤1 query each.
                self._room = self._evaluate_room()

                # V1.6: one coordinated UI cycle for every companion
                # window (Trail Studio + The Nest) — single Tk pump,
                # no competing mainloops.
                self.frame_prof.frame_begin(now)
                ui_started = time.perf_counter()
                self.ui_host.pump(now)
                self._tick_mind(now)
                self._tick_presentation(now)
                # A visit borrows the Den and suspends the private simulation.
                # No visitor input is fed to desktop perception or the brain.
                if self._tick_playdate(dt_frame):
                    budget = 1. / min(60, self._fps_target)
                    self.frame_prof.frame_end(time.perf_counter(), budget)
                    if not self._wait_frame_deadline(now + budget):
                        break
                    continue
                self._tick_events(now)
                self._tick_capture(now)
                self._tick_difference(now)
                self._tick_curiosity(now)
                self._tick_learning(now)
                self._tick_games(now)
                self._tick_ears(now)
                self._tick_mood_glow(now, dt_frame)
                self.frame_prof.record_subsystem("mind_ui", (time.perf_counter()-ui_started)*1000)
                # Own-window spatial exclusion: the creature must never
                # flee its own surfaces. The signature only changes when
                # a UI window opens/closes, so this is a cheap compare.
                if self.spatial is not None:
                    sig = ((self.overlay.hwnd if self.overlay else 0),
                           (self.trail_overlay.hwnd
                            if self.trail_overlay else 0),
                           (self.den_window.hwnd
                            if self.den_window is not None
                            and self.den_window.hwnd else 0)) + \
                        self.ui_host.owned_hwnds()
                    if sig != self._own_hwnd_sig:
                        self._own_hwnd_sig = sig
                        self.spatial.set_own_windows(*sig)

                # Monitor topology hotplug / resolution change check
                if now >= self._monitor_next:
                    self._monitor_next = now + 1.5
                    sig = tuple((r.left, r.top, r.right, r.bottom) for r in enum_monitors())
                    if sig != self._monitor_sig:
                        log.info("display layout changed -> rebuilding region")
                        self._monitor_sig = sig
                        self._build_region()
                        if self.den is not None and self.den.owns_region:
                            self.den.on_layout_change(
                                self.region.rects, self.sim, self.region)
                        else:
                            self.sim.region = self.region
                            self.sim.brain.region = self.region
                            self.sim.brain.waypoint = None
                            if self.den is not None:
                                self.den.on_layout_change(
                                    self.region.rects, self.sim,
                                    self.region)
                        if self.spatial is not None:
                            self.spatial.set_monitor_rects(self.region.rects)
                        if self.sampler is not None:
                            self.sampler.set_monitors(self.region.rects)
                        if self.home is not None:
                            self.home.set_monitors(self.region.rects)
                        if self.trail_engine:
                            self.trail_engine.notify_discontinuity()

                # HOME dirty flush — independent of the pause branch so
                # a paused creature still settles its file eventually.
                if self.home is not None and now >= self._home_save_next:
                    self._home_save_next = now + 30.0
                    try:
                        self.home.flush()
                    except Exception:
                        pass
                if self.experience is not None and \
                        now >= getattr(self, "_xp_save_next", 0.0):
                    self._xp_save_next = now + 30.0
                    try:
                        self.experience.sweep()
                        self.experience.flush()
                    except Exception:
                        pass

                if self.paused or self.hidden or self.awareness.poll(now):
                    self._sleep_step(now)
                    continue
                elif not self.overlay.visible:
                    self.overlay.set_visible(True)
                    if self.trail_engine:
                        self.trail_engine.notify_discontinuity()

                # ---- perception + fixed-step simulation ---------------
                t_sim = time.perf_counter()
                den = self.den
                if not (den is not None and den.cursor_caged()):
                    self.sim.feed_cursor(cursor_pos())
                self.sim.set_user_idle(idle_seconds())
                # V1.4: click edges route through the sim — only a click
                # inside the tactile contact radius is a poke; ambient
                # desktop clicks are the user's own work, not a jab.
                down = left_button_down()
                if den is not None and den.clicks_blocked():
                    down = False
                self.sim.feed_click(down)

                # V1.3: cadence-gated desktop observation -> spatial model
                if self.spatial is not None:
                    snap_sp = self.spatial.poll(now)
                    if snap_sp is not None:
                        self.sim.spatial.update(snap_sp)
                        # HOME window familiarity — strictly opt-in;
                        # the map keeps each window's center CELL only
                        if self.home is not None and \
                                self.cfg.get("home.windows_opt_in", False):
                            for w in snap_sp.windows:
                                self.home.note_window(w)
                            # a window the map knows comes back — one
                            # gentle glance (the map rate-limits it)
                            try:
                                for w in self.sim.spatial.appeared_windows():
                                    hit = self.home.familiar_window(w)
                                    if hit is not None:
                                        self.sim.brain.regard.notice(
                                            (hit[0], hit[1]), self.sim.t,
                                            salience=min(0.55,
                                                         0.30 + 0.30 * hit[2]))
                            except Exception:
                                pass

                self._acc += dt_frame
                n_steps = 0
                while self._acc >= self._sim_h and n_steps < 30:
                    self._prev_snap = self.sim.snapshot()
                    self.sim.step(self._sim_h)
                    self._acc -= self._sim_h
                    n_steps += 1
                self.frame_prof.record_subsystem(
                    "sim", (time.perf_counter() - t_sim) * 1000.0)
                if self._acc > self._sim_h * 30:
                    # long stall: drop backlog (counted as catch-up loss)
                    self.frame_prof.record_catchup(int(self._acc / self._sim_h))
                    self._acc = 0.0
                    if self.trail_engine:
                        self.trail_engine.notify_discontinuity()

                # Utterance intents the sim committed this frame — the
                # voice decides whether they are actually heard.
                self._drain_voice()

                # HOME day log — active seconds while awake, and one
                # rest counted per REST entry. Lives in the live branch
                # so a hidden/paused creature logs nothing.
                if self.home is not None:
                    resting = self.sim.brain.state.name == "REST"
                    try:
                        self.home.tick(dt_frame)
                        if resting != self._home_resting:
                            self._home_resting = resting
                            if resting:
                                self.home.note_rest()
                    except Exception:
                        pass

                # EXPERIENCE — the creature's own moments drain into
                # the autobiographical memory. Lives in the live branch
                # for the same reason the day log does.
                self._drain_experience()

                # THE DEN — step the world, compose its surface. The
                # creature's own sim is only read/staged through the
                # brain seams; a den fault never reaches the body.
                self._tick_den(now, dt_frame)

                # ---- render trails + creature ------------------------
                # Render pose = lerp(prev_step, cur_step, acc/h) — reads one
                # sim-step in the past but eliminates 8ms positional
                # quantization at render rates below the sim rate.
                self._sync_glass()
                snap = self.sim.snapshot()
                if self._interpolate and self._prev_snap is not None:
                    a = float(np.clip(self._acc / self._sim_h, 0.0, 1.0))
                    if 0.0 < a < 1.0:
                        snap = dict(snap)
                        prev = self._prev_snap
                        for k in ("pos", "vel", "center", "radius"):
                            snap[k] = prev[k] + (snap[k] - prev[k]) * a
                # voice shimmer hint — wall-clock playback state only;
                # the sim snapshot itself never carries renderer state
                if self.voice is not None:
                    vstate = self.voice.voice_state()
                    if vstate:
                        snap["voice"] = vstate
                t_tr = time.perf_counter()
                self._step_and_render_trails(dt_frame, snap)
                self.frame_prof.record_subsystem(
                    "trail", (time.perf_counter() - t_tr) * 1000.0)

                # Resize BEFORE composing the frame so a bucket transition
                # never produces a clipped frame.
                self._maybe_resize_viewport()
                frame = self.overlay.frame
                if frame is None:
                    # DIB lost (failed resize/GDI) — skip this frame rather
                    # than crash the loop; the resize path retries.
                    self._tick_bench()
                    if not wait_or_messages(4):
                        break
                    continue
                w = self.overlay.size
                cx, cy = snap["center"]
                origin = (cx - w / 2, cy - w / 2)
                try:
                    t_r = time.perf_counter()
                    self.raster.render(frame, snap, origin,
                                       dt=dt_frame, debug=self.debug)
                    if not (self.trail_engine and self.trail_engine.enabled):
                        from .impressions import composite_blooms
                        composite_blooms(
                            frame, origin,
                            [] if self._presentation_active()
                            else (snap.get("glass") or {}).get("blooms"))
                    self.frame_prof.record_subsystem(
                        "raster", (time.perf_counter() - t_r) * 1000.0)
                    # transformation dissolve: while a ceremony holds
                    # the light phases the creature frame itself dims —
                    # the body becomes the light that remakes it.
                    # Premultiplied: scaling the whole frame is exact.
                    try:
                        rt = getattr(self, "den", None)
                        if rt is not None:
                            al = float(getattr(rt, "creature_alpha", 1.0))
                            if al < 0.999:
                                np.multiply(frame, al, out=frame,
                                            casting="unsafe")
                    except Exception:
                        pass
                    t_p = time.perf_counter()
                    self.overlay.present(cx, cy)
                    self.frame_prof.record_subsystem(
                        "present", (time.perf_counter() - t_p) * 1000.0)
                    # Only a frame that actually reached the screen counts
                    # toward the presentation rate — a render exception
                    # must not fake a present into the real-FPS window.
                    self.frame_prof.presented(time.perf_counter())
                except Exception:
                    log.error("render failed:\n%s", traceback.format_exc())
                    time.sleep(0.1)

                # Keep the overlays at the head of the topmost band:
                # WS_EX_TOPMOST places a window in the band, but every
                # other topmost window (newly opened "always on top"
                # apps, flyouts) stacks above us until we re-assert.
                if now >= self._topmost_next:
                    self._topmost_next = now + 0.35
                    self._assert_topmost()

                self._tick_bench()

                # ---- pacing ------------------------------------------
                # Close the frame: busy = work measured since frame_begin.
                budget = 1.0 / self._fps_target
                self.frame_prof.frame_end(time.perf_counter(), budget)
                # UI messages may wake MsgWait early. Keep dispatching them,
                # but don't start another render before the frame deadline.
                if not self._wait_frame_deadline(now + budget):
                    break
        finally:
            self.shutdown()

    def _wait_frame_deadline(self, deadline):
        while self.running:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                return True
            if not wait_or_messages(0):
                return False
            # Short Python waits use Windows' high-resolution timer on supported
            # Python versions. MsgWait's millisecond rounding can otherwise add
            # a whole timer quantum when only a fraction of a millisecond remains.
            time.sleep(min(0.004, max(0, deadline-time.perf_counter())))
        return False

    def _assert_topmost(self):
        """Hoist the overlays to the top of the topmost z-order band.

        SetWindowPos(HWND_TOPMOST) on an already-topmost window raises it
        above all *other* topmost windows — a cheap no-op when we're
        already on top. The trail slots directly beneath the creature so
        both stay above everything else in the band."""
        ow = self.overlay
        if not (ow and ow.hwnd and ow.visible):
            return
        user32.SetWindowPos(ow.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        tw = self.trail_overlay
        if tw and tw.hwnd and tw.visible:
            user32.SetWindowPos(tw.hwnd, ow.hwnd, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        dw = self.den_window
        if dw is not None and dw.hwnd and dw.visible:
            user32.SetWindowPos(dw.hwnd, (tw.hwnd if tw and tw.hwnd
                                          else ow.hwnd), 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        # Interactive companion surfaces must remain legible above the body.
        for hwnd in self.ui_host.owned_hwnds():
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def _stardust_flags(self):
        """(suppress, reduced_motion) for stardust — cached ~0.25 s so
        the Win32 reduced-motion query stays off the render hot path."""
        now = time.perf_counter()
        if now >= self._sd_flags_next:
            self._sd_flags_next = now + 0.25
            try:
                sd_cfg = self.stardust.settings() \
                    if self.stardust is not None else {}
            except Exception:
                sd_cfg = {}
            focus = self.cfg.get("nest.quick_mode") == "focus"
            covered = self.paused or self.hidden or bool(
                self.awareness and self.awareness.should_hide)
            self._sd_suppress = bool(sd_cfg.get("suppress_focus", True)) \
                and (focus or self._game_live() or covered)
            try:
                from .platform_win.nest_window import reduced_motion
                pref = self.cfg.get("nest.reduce_motion", "auto")
                self._sd_reduced = pref == "on" or (
                    pref == "auto" and reduced_motion())
            except Exception:
                self._sd_reduced = False
        return self._sd_suppress, self._sd_reduced

    def _sd_fault(self, where):
        """Stardust's error island: own counter, disables itself at 5,
        never trails."""
        self._sd_error_count += 1
        log.error("stardust %s error (#%d):\n%s", where,
                  self._sd_error_count, traceback.format_exc())
        if self._sd_error_count >= 5:
            log.warning("disabling stardust after repeated errors")
            try:
                if self.stardust is not None:
                    self.stardust.clear()
            except Exception:
                pass

    def _dm_fault(self, where):
        """The reticles' error island: own counter, disables itself at
        5, never trails or stardust."""
        self._dm_error_count += 1
        log.error("debug marks %s error (#%d):\n%s", where,
                  self._dm_error_count, traceback.format_exc())
        if self._dm_error_count >= 5:
            log.warning("disabling debug marks after repeated errors")

    def _step_and_render_trails(self, dt_frame: float, snap: dict):
        if not self.trail_overlay:
            return
        sd = self.stardust if self._sd_error_count < 5 else None
        trails_on = (self.trail_engine is not None
                     and self.trail_engine.enabled)
        marks_on = bool(self.debug_marks) and self._dm_error_count < 5
        if not trails_on and sd is None and not marks_on:
            if self.trail_overlay.visible:
                self.trail_overlay.set_visible(False)
            return

        # stardust steps on its own error island — a particle fault can
        # never take down trails
        if sd is not None:
            try:
                suppress, reduced = self._stardust_flags()
                sd.step(dt_frame, snap, suppress=suppress,
                        reduced_motion=reduced)
            except Exception:
                self._sd_fault("step")
                if self._sd_error_count >= 5:
                    sd = None

        try:
            from .impressions import composite_blooms, expand_bounds
            blooms = ([] if self._presentation_active()
                      else (snap.get("glass") or {}).get("blooms") or [])
            q_bud = QUALITY_BUDGETS["balanced"]
            if self.trail_engine is not None:
                q_bud = QUALITY_BUDGETS.get(
                    self.trail_engine.profiler.effective_tier, q_bud)
            max_w = min(self.trail_overlay.max_w,
                        int(q_bud["max_surface_w"]))
            max_h = min(self.trail_overlay.max_h,
                        int(q_bud["max_surface_h"]))

            bbox = None
            if trails_on:
                self.trail_engine.step(
                    dt_frame, snap, region=self.region,
                    target_fps=self._fps_target)
                bbox = self.trail_engine.compute_active_bounds(
                    snap, max_w=max_w, max_h=max_h)
                bbox = expand_bounds(
                    bbox, snap.get("center"), blooms,
                    max_w=max_w, max_h=max_h)
            # union the stardust extent into the shared surface bounds
            if sd is not None:
                try:
                    bbox = sd.bounds(snap.get("center"), max_w, max_h,
                                     union_with=bbox)
                except Exception:
                    self._sd_fault("bounds")
                    if self._sd_error_count >= 5:
                        sd = None
            # focus reticles — the debug-marks layer rides the same
            # shared surface, on its own island like stardust
            pts = []
            if marks_on:
                try:
                    pts = self._marks.points(snap, self.sim)
                except Exception:
                    self._dm_fault("points")
                    pts = []
                if pts:
                    try:
                        bbox = self._marks.bounds(
                            pts, snap.get("center"), max_w, max_h,
                            union_with=bbox)
                    except Exception:
                        self._dm_fault("bounds")
            if bbox is None:
                if self.trail_overlay.visible:
                    self.trail_overlay.set_visible(False)
                return

            bx, by, bw, bh = bbox
            sub = self.trail_overlay.subframe(bw, bh)
            drew = False
            if trails_on:
                theme_name = self.raster.theme_name
                drew = self.trail_engine.render_into(
                    sub, (bx, by), snap, theme_name=theme_name)
                drew = composite_blooms(sub, (bx, by), blooms) or drew
            else:
                # the DIB is persistent — stardust/marks composite over
                # a clean buffer, never stale trail pixels
                sub.fill(0)
            # stardust renders last, still on its own error island
            if sd is not None:
                try:
                    drew = sd.render_into(sub, (bx, by)) or drew
                except Exception:
                    self._sd_fault("render")
            # reticles draw over everything else on the shared surface
            if marks_on and pts:
                try:
                    drew = self._marks.render_into(
                        sub, (bx, by), snap.get("t", 0.0)) or drew
                except Exception:
                    self._dm_fault("render")
            if drew:
                self.trail_overlay.present_rect(
                    bx, by, bw, bh, behind_hwnd=self.overlay.hwnd
                )
            elif self.trail_overlay.visible:
                self.trail_overlay.set_visible(False)
            self._trail_error_count = 0
        except Exception:
            self._trail_error_count += 1
            log.error("trail subsystem error (#%d):\n%s",
                      self._trail_error_count, traceback.format_exc())
            if self.trail_overlay.visible:
                self.trail_overlay.set_visible(False)
            if self.trail_engine is not None:
                self.trail_engine.clear()
            if self._trail_error_count >= 5:
                log.warning("disabling trails after repeated errors to protect desktop")
                if self.trail_engine is not None:
                    self.trail_engine.set_enabled(False)

    def _sleep_step(self, now):
        """Paused/hidden/suppressed: clear & hide overlays and keep process cheap."""
        if self.overlay.visible:
            self.overlay.set_visible(False)
        if self.trail_overlay and self.trail_overlay.visible:
            self.trail_overlay.set_visible(False)
        if self.den_window is not None and self.den_window.visible:
            self.den_window.set_visible(False)
        if self.trail_engine and self.trail_engine.has_active_visuals():
            self.trail_engine.clear()
        # keep the cursor tracker warm so resuming doesn't fake a "jerk"
        self.sim.feed_cursor(cursor_pos())
        # A sleeping creature does not call — stale intents are dropped,
        # not queued. The one exception is a live gamecast: its murmur
        # is spoken under the fullscreen game it covers, so purging the
        # seam here would mute every commentary line on arrival.
        if self.voice is not None and (
                self.paused or self.hidden
                or self.games is None or not self.games.covers_game()):
            self.voice.hush()
        self.sim.brain.utterances.clear()
        # Sleep periods are not "slow frames" — drop them from the
        # rate/cadence windows entirely.
        self.frame_prof.reset()
        # The wait also pumps messages. Honor a quit received here so that
        # paused, hidden and fullscreen-suppressed sessions still save.
        if not wait_or_messages(32 if getattr(self, "stage", None) else 120):
            self.running = False

    # ---- the den ------------------------------------------------------
    def _ensure_den(self):
        """Lazy, construct-in-try: with den.enabled false this is a
        no-op and stays one — zero cost means zero objects."""
        if self.den is not None or self.sim is None:
            return self.den
        if not self.cfg.get("den.enabled", False):
            return None
        try:
            from .den.runtime import DenRuntime
            from .den.store import DenStore
            store = DenStore(os.path.join(os.path.dirname(os.path.abspath(
                self.cfg.path)), "den.json"))
            rt = DenRuntime(store)
            rt.enabled = True
            rt.set_form_provider(lambda: self.cfg.get("den.form"))
            rt.set_creation_provider(self._creation_plan)
            rt.set_species_provider(
                lambda: getattr(getattr(self, "creature", None),
                                "species", None))
            rt.set_restock_provider(self._restock_kinds)
            rt.set_motif_resolver(self._motif_points_for)
            rt.set_keepsake_provider(self._keepsake_candidate)
            rt.set_presence_provider(self._owner_present)
            rt.set_ceremony_reform(self._evolution_reform)
            rt.teacher_provider = self._teaching_style
            self.den = rt
            try:
                from .platform_win.den_window import DenWindow
                w, h = rt.frame_size()
                self.den_window = DenWindow(w, h)
                self.den_window.create()
                if self.overlay is not None and self.overlay.hwnd:
                    self.den_window.place_below(self.overlay.hwnd)
            except Exception:
                log.exception("Den window unavailable — the world runs "
                              "headless, the body is unaffected")
                self.den_window = None
        except Exception:
            log.exception("Den subsystem failed to start — without it")
            self.den = None
            self.den_window = None
        return self.den

    # ------------------------------------------------------ playdates
    def _friend_gate(self):
        return bool(self.cfg.get("den.enabled", False) and self.creature
                    and self.cfg.get("experience.enabled", True)
                    and self.cfg.get("experience.persist", True)
                    and getattr(self, "experience", None) and self.experience.enabled
                    and self.experience.persist and not self._presentation_active())

    def _friend_book(self):
        if not self.cfg.get("den.remember_friends", False) or not self._friend_gate():
            return None
        if self._friends is None:
            try:
                from .den.friends import FriendBook
                path = os.path.join(os.path.dirname(self.cfg.path), "friends.json")
                self._friends = FriendBook(path, self.creature.cid)
            except Exception:
                self._friend_issue = "The friend book couldn’t open. Visits are temporary."
                return None
        if self._friends.blocked:
            self._friend_issue = "The friend book is unreadable. It hasn’t been replaced."
            return None
        return self._friends

    def friend_rows(self):
        """Private owner interface only. Never part of a prompt or general snapshot."""
        book = self._friend_book()
        return book.describe() if book else ()

    def playdate_plans(self):
        if (self._visit_phase != "idle" or self.stage or self.hidden or self.paused
                or not self.cfg.get("den.remember_friends", False)
                or self._keeping_space() or self._room._locked() is not False):
            return ()
        book = self._friend_book()
        return book.meetings() if book else ()

    def playdate_wish(self, *, zi_only=False, name=None):
        """A private Nest or Chat request. Never feed the initiative journal."""
        if (self._visit_phase != "idle" or self.stage or self.hidden or self.paused
                or not self.cfg.get("den.playdate_requests", True)
                or not self.cfg.get("den.remember_friends", False)
                or self._keeping_space() or self._room._locked() is not False):
            return None
        book = self._friend_book()
        return book.wish(self._stage_has_zi(), zi_only=zi_only, name=name) if book else None

    def playdate_shelf(self):
        book = self._friend_book()
        return book.shelf() if book else ()

    def _draw_friend_charm(self, frame):
        """Only the owner's private Den. Never part of playroom or stage frames."""
        if not self.cfg.get("den.remember_friends", False):
            return
        try:
            book = self._friend_book()
            design = book.hanging() if book else None
            if design:
                from .den.charms import hang
                h, w = frame.shape[:2]
                hang(frame, design, w*.17, h*.20, min(90, int(h*.25)), top=18)
        except Exception:
            self._friend_issue = "Couldn’t display the hanging keepsake."

    def _release_friends(self):
        self._friends = self._friend_visit = None
        self._friend_issue = ""
        mind = getattr(self, "mind", None)
        if mind and hasattr(mind, "clear_friend_reply"):
            mind.clear_friend_reply()

    def _erase_friends(self, name=None):
        if getattr(self, "_visit_phase", "idle") != "idle":
            self.end_playdate()
        if name is None:
            try:
                path = getattr(self.cfg, "path", None)
                if path:
                    os.remove(os.path.join(os.path.dirname(path), "friends.json"))
            except FileNotFoundError:
                pass
            except OSError:
                return False
        else:
            book = self._friend_book()
            if not book or not book.forget(name):
                return False
        self._release_friends()
        return True

    def manage_friends(self, action, value=None):
        if self._presentation_active() or self._visit_phase != "idle":
            return False
        if action == "remember" and type(value) is bool:
            if value and not self._friend_gate():
                return False
            self.cfg.set("den.remember_friends", value)
            self.cfg.save()
            self._release_friends()
            self._visit_note = ""
        elif action == "schedule":
            from .den.plans import Plan
            if not isinstance(value, tuple) or len(value) != 2:
                return False
            name, plan = value
            if plan is not None and (not isinstance(plan, Plan) or (plan.zi and not self._stage_has_zi())):
                return False
            book = self._friend_book()
            if not book or not book.schedule(name, plan):
                return False
            self._visit_note = ""
            if self.mind:
                self.mind.clear_friend_reply()
        elif action == "requests" and type(value) is bool:
            self._visit_note = ""
            self.cfg.set("den.playdate_requests", value)
            self.cfg.save()
            if self.mind:
                self.mind.clear_friend_reply()
        elif action in ("later", "skip"):
            wish = self.playdate_wish()
            if not wish or value != wish.name:
                return False
            if not self._friend_book().respond(value, action):
                return False
            self._visit_note = ""
            if self.mind:
                self.mind.clear_friend_reply()
        elif action in ("hang", "remove"):
            book = self._friend_book()
            if not book or not isinstance(value, tuple) or len(value) != 2:
                return False
            if not book.edit_keepsake(*value, action):
                self._visit_note = "Couldn’t update this keepsake. Check your data folder."
                self._bump()
                return False
            self._visit_note = ""
            if getattr(self, "mind", None):
                self.mind.clear_friend_reply()
        elif action in ("forget", "clear"):
            if action == "forget" and not isinstance(value, str):
                return False
            ok = self._erase_friends(value if action == "forget" else None)
            self._visit_note = ("Removed from this PC." if ok else
                                "Couldn’t remove that memory. The previous record is intact.")
            self._bump()
            return ok
        else:
            return False
        self._bump()
        return True

    def _meet_friend(self, link=None):
        self._friend_visit = None
        book = self._friend_book()
        if not book:
            return
        if link is not None and link.friend is None:
            self._friend_issue = "Temporary visit · Both owners must choose Remember friends."
            return
        room = self.den.playroom
        side = 1 if link and not link.hosting else 0
        visit = book.meet(room.players[1-side].form, room.players[side].zi,
                          pair=link.friend if link else None)
        if visit is None:
            self._friend_issue = "Your friend book is full. This visit is temporary."
            return
        self._friend_visit = visit
        room.welcome = bool(visit.before.visits)
        room.zi_welcome = bool(visit.zi and visit.before.zi_visits)
        if room.welcome:
            from .den.traditions import favorites
            prior = visit.before.describe()
            games = favorites(prior)
            pupil = favorites(prior, zi=True) if room.zi_welcome else ()
            # Only the private greeting uses this snapshot. Never schedule a
            # network turn, or teach a tradition by replaying its own hello.
            room.tradition = games[0].move if games else None
            room.zi_tradition = pupil[0].move if pupil else None

    def friend_state(self):
        enabled = bool(self.cfg.get("den.remember_friends", False))
        allowed = self._friend_gate()
        rows = self.friend_rows()
        visit = self._friend_visit if enabled and allowed else None
        return dict(enabled=enabled, allowed=allowed, rows=rows,
                    requests=self.cfg.get("den.playdate_requests", True),
                    wish=self.playdate_wish(), plans=self.playdate_plans(),
                    shelf=self.playdate_shelf() if self._visit_phase == "idle" else (),
                    kept=visit.kept if visit else (), full=bool(visit and visit.full),
                    issue=self._friend_issue if enabled and allowed else "",
                    prior=visit.before.describe() if visit else None,
                    zi=bool(visit and visit.zi), saved=bool(visit and visit.moves),
                    has_file=bool(self._visit_phase == "idle" and getattr(self.cfg, "path", None) and os.path.isfile(
                        os.path.join(os.path.dirname(self.cfg.path), "friends.json"))))

    def _visit_hold(self):
        if not self.cfg.get("den.enabled", False) or not self.den or not self.den.enabled:
            return "Enable the Den to invite a friend."
        if not self.den_window or not self.den_window.hwnd:
            return "The Den window is unavailable."
        if not getattr(self.creature, "species", None):
            return "Choose a companion first."
        if self.stage or self._presentation_active():
            return "Close the public stage and end presentation before a playdate."
        if self.paused or self.hidden or self._keeping_space():
            return "Your companion needs a quiet moment."
        if (self.den.ceremony or self.den.lesson or self.den.builder or self.den.pressing
                or self.den.state == "meet"):
            return "Wait for the current Den activity to finish."
        if self._room._locked() is not False:
            return "Unlock the desktop before a playdate."
        return ""

    def playdate_state(self):
        """Private Nest status. No credentials, addresses, peer names or IDs."""
        link = self._visit_link
        room = self.den.playroom if self.den else None
        state = {"phase": self._visit_phase, "notice": self._visit_note,
                 "zi": self._stage_has_zi(), "local": bool(room and room.local),
                 "hosting": bool(link and link.hosting)}
        if room:
            state.update(forms=tuple(p.form for p in room.players), trio=len(room.dots) == 3,
                         motif=room.motif if room.turn.move == "star" else room.turn.move,
                         lead=room.turn.side, move=room.turn.move, beat=room.beat)
        if link and self._visit_phase != "playing":
            state["seconds"] = max(0, int(link.expires-time.monotonic()))
        if self._visit_phase == "idle":
            state["hold"] = self._visit_hold()
        return state

    def playdate_action(self, action, value=None, *, zi=False):
        if action == "leave":
            self.end_playdate()
            return True
        if self._visit_phase != "idle" and self._visit_hold():
            self.end_playdate("The playdate stopped.")
            return False
        if action == "approve":
            return bool(self._visit_link and self._visit_link.approve())
        if action == "move":
            room = self.den.playroom if self.den else None
            return bool(room and (self._visit_link or room).suggest(value))
        if self._visit_phase != "idle" or self._visit_hold():
            return False
        try:
            from .den.pairing import FORMS, Link, Player
            form = self.creature.evolution.get("branch") or self.creature.species
            if form not in FORMS:
                return False
            me = Player(form, bool(zi and self._stage_has_zi()))
            self._friend_issue = ""
            book = self._friend_book()
            contacts = book.contacts() if book else None
            if action == "local" and value in FORMS[:3]:
                self.den.begin_playdate((me, Player(value)), local=True)
                self._meet_friend()
                self._visit_phase = "playing"
            elif action == "host":
                self._visit_link = Link.host(me, value, contacts=contacts)
                self._visit_phase = "opening"
            elif action == "join":
                self._visit_link = Link.join(me, value, contacts=contacts)
                self._visit_phase = "connecting"
            else:
                return False
            self._visit_note = ""
            self._bump()
            return True
        except Exception:
            # Never log the invitation or an exception containing a pasted value.
            self.end_playdate("Couldn’t start. Check the invitation or network and try again.")
            return False

    def end_playdate(self, note="Playdate ended. Your private Den is back."):
        link, self._visit_link = self._visit_link, None
        visit = getattr(self, "_friend_visit", None)
        if visit and visit.failed:
            note = "Couldn’t save the latest move. Earlier memories are intact."
        elif visit and visit.full:
            note = "Shelf full. Let a keepsake go in Our friends to make room."
        elif visit and visit.moves and note.startswith("Playdate ended."):
            note = ("Keepsake saved. Open Our friends to see it." if visit.kept else
                    "Playdate remembered. See Our friends for the story.")
        self._friend_visit = None
        self._friend_issue = ""
        self._visit_phase, self._visit_note = "idle", note
        if link:
            link.close()
        if self.den and self.den.playroom:
            self.den.playroom = None
            if self.den_window:
                self.den_window.set_visible(False)
            if self.trail_engine:
                self.trail_engine.notify_discontinuity()
        self._bump()

    def _tick_playdate(self, dt):
        if self._visit_phase == "idle":
            return False
        try:
            hold = self._visit_hold()
            if hold:
                self.end_playdate(hold)
                return False
            link = self._visit_link
            if link and link.state != self._visit_phase:
                phase = link.state
                finished = {
                    "declined": "The invitation was closed.",
                    "unavailable": "Connection unavailable. Check the private network and invite.",
                    "expired": "Time’s up. Start a new invitation to play again.",
                    "disconnected": "Your friend left or the connection was lost.",
                    "ended": "Playdate ended.",
                }
                if phase in finished:
                    self.end_playdate(finished[phase])
                    return False
                if phase == "playing":
                    self.den.begin_playdate(link.cast)
                    self._meet_friend(link)
                self._visit_phase = phase
                self._bump()
            if self._visit_phase != "playing":
                return False
            room = self.den.playroom
            if link:
                cue = link.poll()
                if cue:
                    room.begin(cue)
            if self.overlay.visible:
                self.overlay.set_visible(False)
            if self.trail_overlay and self.trail_overlay.visible:
                self.trail_overlay.set_visible(False)
            window = self.den_window
            origin = self.den.playdate_frame(window.frame, dt, self.region.rects)
            window.present(*origin)
            if not window.visible:
                window.set_visible(True)
            visit = getattr(self, "_friend_visit", None)
            if visit and room.completed:
                if not self._friend_book():
                    self.end_playdate("Memory settings changed. Visit ended.")
                    return False
                visit.complete(room.completed[1], room.finished_design)
                if self.mind:
                    self.mind.clear_friend_reply()
                room.finished_design = None
                room.completed = None
                if visit.failed:
                    self._friend_issue = "Couldn’t save the latest move. Earlier memories are intact."
            return True
        except Exception:
            self.end_playdate("Playdate interrupted. Your private Den is back.")
            return False

    def _owner_present(self):
        """The discovery surface's audience test: input in the last
        minute means someone is there to be shown. Never observed
        beyond the idle seconds the platform already exposes; a fault
        reads as absent — showing nobody costs nothing but honesty."""
        try:
            return float(idle_seconds()) < 60.0
        except Exception:
            return False

    # ------------------------------------------------- crystallization
    def _keepsake_candidate(self):
        """() -> (entry, texture, born) | None — the selection half of
        crystallization, composed where the experience book lives.

        Everything is derived: eligibility from the entry itself,
        uniqueness from crystallized entry ids, the cooldown from the
        youngest keepsake's born, the painting from the moment plus
        the treasury. Nothing here observes anything new — a moment
        that was permitted into the book may become an object; one
        that wasn't never existed."""
        try:
            xp = getattr(self, "experience", None)
            if xp is None or not getattr(xp, "enabled", False):
                return None
            rt = getattr(self, "den", None)
            toy = getattr(rt, "toy", None) if rt is not None else None
            if toy is None:
                return None
            import time as _time
            from .den.keepsake import next_candidate
            from .den.painting import paint
            last_born = None
            for k in toy.keepsakes:
                last_born = max(last_born or 0.0, float(k.born or 0.0))
            now = _time.time()
            released = []
            try:
                released = (rt.world or {}).get("keepsake_released") or []
            except Exception:
                released = []
            from .creature.profile import permitted_kind
            eligible = [row for row in xp.entries if permitted_kind(row["kind"], self.cfg)]
            pick = next_candidate(eligible, toy.keepsakes,
                                  now=now, last_born=last_born,
                                  released=released)
            if pick is None:
                return None
            pts = None
            try:
                key = (pick.get("refs") or {}).get("motif")
                if key:
                    pts = xp.motif(key)
            except Exception:
                pts = None
            texture = paint(pick, treasury_pts=pts)
            if not texture:
                return None
            return (pick, texture, now)
        except Exception:
            return None

    # ------------------------------------------------- the creative mind
    def _creation_species(self):
        """The effective maker: the adopted species, or the den form in
        a pre-adoption den (the legacy path — form was all there was)."""
        try:
            species = getattr(getattr(self, "creature", None),
                              "species", None)
        except Exception:
            species = None
        if species:
            return species
        try:
            form = self.cfg.get("den.form")
        except Exception:
            form = None
        return form if form in ("que", "piv", "glim") else None

    def _creation_plan(self, toy):
        """The Den asks what its resident would make. Everything the
        plan carries traces to a life: species affinities, the bench's
        physical truth, the treasury's traded lines, the census of
        moments lived, the history of things already standing.

        Legacy continuity: an unadopted pre-VITATRIX den keeps the
        exact piv/weather behavior it has always had — identity
        precedes creation, but what was already true stays true."""
        try:
            species = getattr(getattr(self, "creature", None),
                              "species", None)
        except Exception:
            species = None
        if not species:
            # the legacy policy exactly: piv form, no machine yet
            try:
                if self.cfg.get("den.form") == "piv" and \
                        toy.weather_piece() is None:
                    return {"blueprint": "weather_machine",
                            "materials": {"shard": 2, "ember": 1},
                            "motif": {"type": "arc", "key": None},
                            "params": {"warmth": 0.35, "pale": 0.4,
                                       "temper": 1.0},
                            "created": {}}
            except Exception:
                pass
            return None
        try:
            from .creature.create import plan_creation
            from .den.craft import MAX_INVENTIONS
            if len(toy.inventions) >= MAX_INVENTIONS:
                return None
            bench_kinds = [p.kind for p in toy.pieces]
            history = {inv.bp for inv in toy.inventions}
            treasury_keys = []
            from .creature.motivation import making_context, making_readiness
            book = getattr(self, "experience", None)
            inspiration, influences, _ = making_context(book, self.cfg, toy.inventions)
            if not making_readiness(adopted=True, counts=influences,
                                    materials=len(bench_kinds), history=len(toy.inventions),
                                    moments_at_last_make=0)["ready"]:
                return None
            seed = sum(inspiration.values())
            if book is not None and book.enabled:
                treasury_keys = sorted(book.motifs)
            try:
                home = getattr(self, "home", None)
                bond = float(home.bond_score()) if home is not None else 0.0
            except Exception:
                bond = 0.0
            seed += len(history) * 7
            import time as _time
            try:
                _evo = getattr(getattr(self, "creature", None),
                               "evolution", None)
                _branch = (_evo or {}).get("branch")
            except Exception:
                _branch = None
            return plan_creation(
                species, bench_kinds=bench_kinds,
                treasury_keys=treasury_keys, history=history,
                inspiration=inspiration, seed=seed, bond=bond,
                wall_t=_time.time(), branch=_branch, influences=influences)
        except Exception:
            log.exception("creation plan failed — the bench stays quiet")
            return None

    def _evolution_assessment(self):
        """The creature's ripening, honestly computed on demand —
        pure function of the book and the identity, no hidden state."""
        try:
            from .evolution.eligibility import evaluate
            book = getattr(self, "experience", None)
            cr = getattr(self, "creature", None)
            if not book or not book.enabled or not cr or not getattr(cr, "species", None):
                return None
            counts = dict(getattr(book, "counts", {}) or {})
            motifs = len(getattr(book, "motifs", {}) or {})
            return evaluate(cr.species, counts, motifs)
        except Exception:
            return None

    def _evolution_reform(self, branch):
        """The exact instant of transformation — the app owns what is
        bigger than the room: identity, memory, persistence, and the
        live re-application of everything the new form means."""
        try:
            from .evolution.forms import branch_spec
            spec = branch_spec(branch)
            cr = getattr(self, "creature", None)
            if spec is None or cr is None:
                return False
            # consent must actually be armed for THIS branch — the
            # ceremony cannot fire unprompted even by accident
            pending = (cr.evolution or {}).get("pending")
            if pending != branch or getattr(self, "_identity_error", ""):
                log.warning("reform refused: no consent for %s", branch)
                return False
            # Consent may survive a restart, but the witness must still be here.
            if getattr(getattr(self, "den", None), "ceremony", None) is not None and (
                    not self._owner_present() or getattr(self, "paused", False)
                    or getattr(self, "hidden", False) or self.cfg.get("presentation.enabled", False)):
                return False
            if not cr.commit(lambda candidate: candidate.complete_evolution(branch)):
                self._identity_error = "Couldn’t save the new form. Check storage, then withdraw and approve again."
                self._bump()
                return False
            self._identity_error = ""
            # the body — geometry composed from species x branch
            self._reform_body_live(spec)
            DiffyApp._apply_form_visuals(self)
            if getattr(self, "mind", None) is not None:
                self.mind.forget_context()
            # the milestone — significance 1.0, never expiring
            try:
                book = getattr(self, "experience", None)
                if book is not None:
                    book.note("evolution",
                              refs={"branch": str(branch)[:32],
                                    "species": str(cr.species or "")[:12]})
                    book.flush()
            except Exception:
                log.exception("evolution milestone filing failed")
            self._bump()
            log.info("Evolution completed for %s", branch)
            return True
        except Exception:
            log.exception("reform failed — the creature is unchanged")
            return False

    def _reform_body_live(self, spec):
        """The physical act: swap the sim's body for the evolved
        geometry, continuity of position and motion preserved."""
        try:
            if self.sim is None:
                return
            bp = _body_params(self.cfg, self.creature)
            self.sim.reform(bp)
        except Exception:
            log.exception("live body reformation failed")

    def _restock_kinds(self, n):
        """What the creature brings home: species-weighted material
        taste, deterministic per bench state — the den's own little
        geology of preference."""
        species = self._creation_species()
        weights = {"shard": 1.0, "ember": 1.0, "silk": 1.0}
        try:
            from .creature.species import species_spec
            spec = species_spec(species)
            if spec is not None:
                weights.update((spec.get("crafting") or {})
                               .get("materials") or {})
        except Exception:
            pass
        # deterministic cycling weighted by taste — no rng anywhere
        order = sorted(weights, key=lambda k: -weights[k])
        out = []
        i = 0
        while len(out) < n:
            out.append(order[i % len(order)])
            i += 1
        return out

    def _motif_points_for(self, key):
        """The bridge into the treasury: a motif key becomes the
        normalized contour the object redraws. Missing keys resolve to
        nothing — the object falls back on book-learned geometry."""
        book = getattr(self, "experience", None)
        if book is None or not book.enabled or not key:
            return None
        try:
            return book.motif(key)
        except Exception:
            return None

    def _apply_form_visuals(self):
        """Refresh every expression channel on preview, adoption and growth."""
        creature = getattr(self, "creature", None)
        key = active_species(self.cfg, creature)
        branch = (getattr(creature, "evolution", None) or {}).get("branch")
        timbre, taste = channels(key, branch)
        if getattr(self, "voice", None) is not None:
            self.voice.timbre = timbre
        if getattr(self, "curiosity", None) is not None:
            self.curiosity.taste = taste
        if (not getattr(creature, "species", None)
                and key != getattr(self, "_preview_key", None) and self.sim is not None):
            self._reform_body_live({})
        self._preview_key = key
        if self.sim is None:
            return
        try:
            p_new = self._build_params()
            self.sim.p = self.sim.brain.p = p_new
            self.sim.brain.ctx.enabled = p_new.adaptive
        except Exception:
            log.exception("form params rebuild failed")
        if getattr(self, "raster", None) is None:
            return
        try:
            theme = _companion_theme(self.cfg, self.creature)
            self.raster.set_theme(theme)
            studio = getattr(self, "studio", None)
            if studio is not None and not studio.unsaved_changes:
                studio.theme_name = theme
                studio.preview_creature.set_theme(theme)
                studio.working_body["theme"] = studio.committed_body["theme"] = theme
        except Exception:
            log.exception("form palette apply failed")

    def _maybe_ceremony(self, rt):
        """Consent armed + creature home + the owner watching + the
        room quiet -> the becoming begins. Every gate is honest: no
        consent no ceremony, no audience no theatre."""
        try:
            if (rt.ceremony is not None or rt.state != "home" or getattr(self, "paused", False)
                    or getattr(self, "hidden", False) or self.cfg.get("presentation.enabled", False)):
                return
            cr = getattr(self, "creature", None)
            if cr is None:
                return
            pending = (cr.evolution or {}).get("pending")
            if not pending:
                return
            if getattr(self, "_identity_error", "") or not self._owner_present():
                return
            from .evolution.forms import branch_spec
            spec = branch_spec(pending)
            if (spec is None or spec["species"] != cr.species
                    or pending in cr.evolution["attained"]):
                cr.commit(lambda candidate: candidate.set_pending(None))
                return
            rt.begin_ceremony(pending, spec, self.sim)
        except Exception:
            pass

    # ------------------------------------------- evolution surface API
    def evolution_state(self):
        """The Nest's honest window into development: the assessment,
        the clue tier, what has been attained, what (if anything)
        awaits consent. Data only — the UI owns the words."""
        try:
            cr = getattr(self, "creature", None)
            if cr is None or not getattr(cr, "adopted", False):
                return {"adopted": False}
            a = self._evolution_assessment()
            from .evolution.eligibility import clue_level, growth_hint
            from .evolution.forms import branch_spec
            attained = list((cr.evolution or {}).get("attained", []))
            expressed = (cr.evolution or {}).get("branch")
            pending = (cr.evolution or {}).get("pending")
            out = {"adopted": True,
                   "save_error": getattr(self, "_identity_error", ""),
                   "species": getattr(cr, "species", None),
                   "attained": attained,
                   "expressed": expressed,
                   "pending": pending,
                   "names": {},
                   "clue": 0, "ripe": False, "mean": 0.0}
            for key in set(attained + [expressed, pending,
                                       (a or {}).get("branch")]):
                if key:
                    spec = branch_spec(key)
                    if spec is not None:
                        out["names"][key] = {
                            "name": spec.get("name"),
                            "epithet": spec.get("epithet")}
            if a is not None and a.get("branch") not in attained:
                out["clue"] = clue_level(a)
                out["hint"] = growth_hint(a)
                out["ripe"] = bool(a.get("ripe"))
                out["mean"] = float(a.get("mean", 0.0))
                out["branch"] = a.get("branch")
            return out
        except Exception:
            return {"adopted": False}

    def consent_evolution(self, branch):
        """Arm the transformation — the conclusion of the Nest's
        two-step consent. Never ambiguous: only a ripe branch can be
        consented, only the exact branch keyed. Returns True when the
        consent actually armed."""
        try:
            cr = getattr(self, "creature", None)
            if cr is None:
                return False
            a = self._evolution_assessment()
            if not a or not a.get("ripe") or a.get("branch") != branch:
                return False
            if branch in (cr.evolution or {}).get("attained", []):
                return False          # already is — nothing to consent to
            if not cr.commit(lambda candidate: candidate.set_pending(branch)):
                return False
            self._identity_error = ""
            log.info("evolution consent armed for %s", branch)
            self._bump()
            return True
        except Exception:
            return False

    def decline_evolution(self):
        """Consent withdrawn — never punitive: the ripeness remains,
        the offer can be accepted later. The creature's becoming waits
        on the owner, always."""
        try:
            cr = getattr(self, "creature", None)
            if cr is not None and "pending" in (cr.evolution or {}):
                if not cr.commit(lambda candidate: candidate.set_pending(None)):
                    self._identity_error = "Withdrawal wasn’t saved. Retry before closing Dïffy."
                    self._bump()
                    return False
                self._identity_error = ""
                self._bump()
                return True
        except Exception:
            pass
        return False

    def express_form(self, branch):
        """Amendment 2: re-express any attained form — or None for the
        base species. Presentation follows development; development is
        never rewritten. The body re-forms live; no ceremony, because
        this is not a becoming — it is a remembering of shape."""
        try:
            cr = getattr(self, "creature", None)
            if cr is None:
                return False
            if branch is not None and not cr.supports(branch):
                return False
            if not cr.commit(lambda candidate: candidate.express(branch)):
                return False
            from .evolution.forms import branch_spec
            self._reform_body_live(branch_spec(branch) or {})
            DiffyApp._apply_form_visuals(self)
            if getattr(self, "mind", None) is not None:
                self.mind.forget_context()
            self._bump()
            return True
        except Exception:
            log.exception("express form failed")
            return False

    def _teaching_style(self, requested):
        cr = self.creature
        if (not cr or not cr.species or self.paused or self.hidden
                or self._presentation_active() or not self.cfg.get("den.enabled", False)
                or cr.evolution.get("pending") or self._keeping_space()):
            return None
        if not requested:
            if not self._owner_present() or self._room.desk_hold() or self._room.proactive():
                return None
            pref = self.cfg.get("nest.reduce_motion", "auto")
            from .platform_win.nest_window import reduced_motion
            if pref == "on" or (pref == "auto" and reduced_motion()):
                return None
        from .den.lessons import STYLES
        style = cr.evolution.get("branch") or cr.species
        if style not in STYLES:
            return None
        book = self.experience
        return style, book.count("taught_zi") if book and book.enabled else 0

    def den_lesson(self, key, solo=False):
        """An explicit invitation can open an enabled room, never enable one."""
        from .den.lessons import GESTURES
        rt = self.den
        if (getattr(self, "_visit_phase", "idle") != "idle"
                or not rt or not rt.enabled or not self._teaching_style(True)
                or (key != "invite" and key not in GESTURES)):
            return False
        toy = rt.stored_toy()
        if key == "invite":
            if not toy or not toy.inventions or rt.world.get("apprentice"):
                return False
        elif not rt.world.get("apprentice"):
            return False
        if rt.state == "closed" and not self.set_den_open(True):
            return False
        return rt.invite_apprentice() if key == "invite" else rt.request_lesson(key, solo)

    def _remember_lesson(self, event):
        # Each distinct gesture can influence growth once. A repeat, a room
        # reset or solo practice cannot manufacture extra milestones.
        from .den.lessons import GESTURES, STYLES
        _, key, style = event.split(":")
        book = self.experience
        if (not book or not book.enabled or key not in GESTURES or style not in STYLES
                or any(row["kind"] == "taught_zi" and row["refs"].get("gesture") == key
                       for row in book.milestones())):
            return
        if book.note("taught_zi", refs={"gesture": key, "form": style}):
            book.flush()
            self._bump()

    def _maybe_expedition(self, now, rt):
        """The creature decides to go make something. All the gates in
        order: the owner's permission, an adopted identity, a live
        making urge, the owner honestly away, expeditions paced. When
        every gate passes the commute begins — and what happens then is
        exactly what happens whenever the creature is home with a ready
        bench: the room's own machinery, no special magic."""
        import time as _time
        if (not self.cfg.get("den.enabled", False) or not rt.enabled or rt.state != "closed"
                or self.cfg.get("presentation.enabled", False) or getattr(self, "paused", False)
                or getattr(self, "hidden", False)):
            return
        if now < self._expedition_eval_next:
            return
        self._expedition_eval_next = now + 5.0     # evaluate at 0.2 Hz
        try:
            if not self.cfg.get("den.expeditions", True):
                return
        except Exception:
            return
        try:
            species = getattr(getattr(self, "creature", None),
                              "species", None)
        except Exception:
            species = None
        if not species:
            return                       # identity precedes creation
        book = getattr(self, "experience", None)
        if book is None or not getattr(book, "enabled", True):
            return
        try:
            from .den.craft import MAX_INVENTIONS
            from .creature.motivation import expedition_ready, making_context, making_readiness
            # Read the same validated objects an open room would see, without
            # instantiating actors, restocking or changing a closed room.
            from .den.objects import ToyWorld
            toy = rt.toy
            if toy is None:
                toy = ToyWorld.from_dict(*rt.world["size"], rt.world.get("toy") or {})
            history = len(toy.inventions)
            if history >= MAX_INVENTIONS:
                return
            materials = max(len(toy.pieces), 3)  # adopted rooms restock on open
            _, influences, made_at = making_context(book, self.cfg, toy.inventions)
            readiness = making_readiness(
                adopted=True, counts=influences, materials=materials, history=history,
                moments_at_last_make=0)
            idle = 0.0
            try:
                idle = float(idle_seconds())
            except Exception:
                idle = 0.0
            wall = _time.time()
            previous = max(self._expedition_last, rt.last_expedition if rt.last_expedition <= wall else 0,
                           made_at if 0 < made_at <= wall else 0)
            since_last = wall - previous if previous else 1e9
            if not expedition_ready(
                    readiness, idle_s=idle,
                    since_last_expedition=since_last,
                    first_expedition=not history and not previous):
                return
            if rt.expedition(self.sim, self.region, self.region.rects):
                self._expedition_last = wall
                rt.remember_expedition(wall)
                log.info("den: expedition — the creature went home "
                         "to make something (%s)",
                         readiness.get("why", ""))
        except Exception:
            log.exception("expedition evaluation failed — staying out")

    def _visit_creation(self, section):
        if self._presentation_active() or not self.cfg.get("den.enabled", False):
            return
        self.open_nest()
        if self.nest and self.nest.is_open:
            self.nest.show_den_story(section)

    def _creation_invitation(self, now, rt):
        """One non-activating invitation per return, never a chat turn."""
        if now < getattr(self, "_invite_check", 0.):
            return
        self._invite_check = now + 2.
        chat = self.chat
        if (not chat or chat.is_open or self._presentation_active() or
                not self.cfg.get("den.enabled", False) or not rt.enabled or
                not self.cfg.get("den.expeditions", True) or
                not self.experience or not self.experience.enabled or
                not self._owner_present() or self._room.desk_hold() or self._room.proactive() or
                getattr(getattr(chat, "_toast", None), "is_open", False) or
                getattr(self.mind, "busy", False) or rt.state == "meet" or rt.ceremony):
            return
        if self.nest and self.nest.is_open:
            if self.nest._view == "den":
                rt.seen(set(rt.unseen))
            return
        state = self.den_state()
        keys = set(rt.unseen)
        made = [i for i in state["inventions"] if i["iid"] in keys and i["made"]]
        kept = [k for k in state["keepsakes"] if k["kid"] in keys]
        if made:
            obj = made[-1]
            line = "I made a " + obj["blueprint"].replace("_", " ") + "."
            if obj.get("helper"):
                line += " " + obj["helper"] + " helped me."
            if kept:
                line += " I kept a little moment, too."
            section = "Inventions"
        elif kept:
            line = "I saved a little moment in the Den. Want to see it?"
            section = "Keepsakes"
        else:
            rt.seen(keys)  # the object was released or could not be recovered
            return
        if chat.show_aside(line, on_visit=lambda: self._visit_creation(section)):
            # Dismissal and timeout both count. A failed display is retryable.
            rt.seen(keys)

    def _tick_den(self, now, dt):
        rt = self.den
        if rt is None or not rt.enabled or not self.cfg.get("den.enabled", False):
            return
        try:
            self._maybe_ceremony(rt)
            if rt.ceremony is None:
                self._maybe_expedition(now, rt)
            rt.tick(now, dt, self.sim)
            for e in rt.events:
                log.info("den: %s", e)
                if e == "assembled" and self.experience is not None:
                    # the first making — the weather toy whole. A
                    # milestone wherever it happens in a creature's life.
                    self.experience.note("den_build")
                if e.startswith("keepsake:") and \
                        self.experience is not None:
                    # a moment became an object — the milestone closes
                    # the loop: the life remembers that remembering
                    # became physical. The ref is the origin entry id.
                    try:
                        eid = int(e.split(":", 1)[1])
                        self.experience.note(
                            "keepsake", time.time(),
                            refs={"entry": eid})
                    except Exception:
                        pass
                if e.startswith("made:") and self.experience is not None:
                    # every making is a milestone in the life — the
                    # object it produced carries the why in its own
                    # creation record; the memory marks that it happened
                    self.experience.note("invention")
                if e.startswith("taught_zi:"):
                    self._remember_lesson(e)
                if e == "apprentice_arrived" and self.experience is not None:
                    # the den attracted a little one — a relational
                    # milestone: the companion's home became someone's
                    # whole world
                    self.experience.note("apprentice_arrived")
                if e.startswith("build_assisted:") and \
                        self.experience is not None:
                    # the collaborative construction — small hands
                    # truly carried part of it. First one is a milestone
                    # by the store's own firstness rule.
                    self.experience.note("build_assisted")
            if self.experience is not None and any(
                    e.startswith(("made:", "keepsake:", "build_assisted:", "apprentice_arrived"))
                    for e in rt.events):
                self.experience.flush()
            rt.events.clear()
            if rt.chooser_requested:
                self._open_den_chooser()
            win = self.den_window
            if win is not None and win.frame is not None:
                origin = rt.origin()
                if rt.visible and origin is not None and not presentation.active(self.cfg):
                    rt.render_into(win.frame, dt)
                    self._draw_friend_charm(win.frame)
                    win.present(*origin)
                    if not win.visible:
                        win.set_visible(True)
                elif win.visible:
                    win.set_visible(False)
            if now >= self._den_save_next:
                self._den_save_next = now + 30.0
                rt.flush()
            if rt.unseen and getattr(self, "chat", None) is not None:
                self._creation_invitation(now, rt)
        except Exception:
            log.error("den tick failed:\n%s", traceback.format_exc())

    def _open_den_chooser(self):
        """The meet scene's choice moment — a small Tk panel on the
        shared UI host. Built lazily; never modal. Post-adoption there
        is nothing left to choose: the scene may replay for joy, but
        the choosing is done."""
        if self._presentation_active():
            return
        if self.den_chooser is not None and self.den_chooser.is_open:
            return
        if getattr(getattr(self, "creature", None), "adopted", False):
            if self.den is not None:
                self.den.skip_meet()
            return
        try:
            from .ui.den_chooser import DenChooser
            if self.den_chooser is None:
                self.den_chooser = DenChooser(
                    self.ui_host, self.bridge,
                    anchor=lambda: self.den.origin()
                    if self.den is not None else None)
                self.ui_host.register(self.den_chooser)
            self.den_chooser.show()
        except Exception:
            log.exception("den chooser unavailable")

    # -- settings-facing setters (the bridge's only path) ---------------
    def set_den_enabled(self, on=None) -> bool:
        cur = bool(self.cfg.get("den.enabled", False))
        new_on = (not cur) if on is None else bool(on)
        if new_on == cur:
            return cur
        if not new_on and getattr(self, "_visit_phase", "idle") != "idle":
            self.end_playdate()
        self.cfg.set("den.enabled", new_on)
        if not new_on:
            self.cfg.set("den.open", False)
            self._release_friends()
            chat = getattr(self, "chat", None)
            if getattr(chat, "_aside_visit", None) and getattr(chat, "_toast", None):
                chat._toast.close_window()
            if getattr(self, "mind", None) is not None:
                self.mind.forget_context(separate=True)
        self.cfg.save()
        if new_on:
            self._ensure_den()
            if self.den is not None:
                self.den.enabled = True
        elif self.den is not None:
            self.den.enabled = False
            self.den.close(self.sim)
            chooser = getattr(self, "den_chooser", None)
            if chooser is not None:
                chooser.close_window(interact=False)
            window = getattr(self, "den_window", None)
            if window is not None and window.visible:
                window.set_visible(False)
        self._apply_form_visuals()
        log.info("den enabled=%s", new_on)
        self._bump()
        return new_on

    def set_den_open(self, on=None) -> bool:
        """Open/close the Den now — and remember the intent across
        restarts. Opening is deliberate placement, never automatic."""
        if not self.cfg.get("den.enabled", False):
            return False
        if getattr(self, "_visit_phase", "idle") != "idle":
            self.end_playdate()
        new_on = (not bool(self.cfg.get("den.open", False))) \
            if on is None else bool(on)
        self._ensure_den()
        if self.den is None:
            return False
        if new_on:
            try:
                self.den.open(self.sim, self.region, self.region.rects)
            except Exception:
                log.exception("den open failed")
                return False
        else:
            self.den.close(self.sim)
        self.cfg.set("den.open", new_on)
        self.cfg.save()
        log.info("den open=%s", new_on)
        self._bump()
        return new_on

    def set_den_form(self, key) -> bool:
        """The costume path — presentation and temperament preview,
        reversible, never identity. Pre-adoption this is how the owner
        tries a temperament on; the actual choosing happens in the
        meeting. Post-adoption the rack is finished: the creature is
        who it is, and this method is an honest no-op."""
        if key is not None and key not in DEN_FORMS:
            return False
        if getattr(getattr(self, "creature", None), "adopted", False):
            log.info("den form ignored — the creature is already %s",
                     getattr(self.creature, "species", "?"))
            return False
        self.cfg.set("den.form", key)
        self.cfg.save()
        # The desktop preview leaves the Den invitation and its props alone.
        self._apply_form_visuals()
        log.info("den form=%s", key)
        self._bump()
        return True

    def rename_companion(self, name: str) -> bool:
        from .creature.identity import MAX_NAME
        if not self.creature or not isinstance(name, str):
            return False
        name = " ".join(name.split())
        if not name or len(name) > MAX_NAME:
            return False
        if name == self.creature.name:
            return True
        if not self.creature.commit(lambda candidate: candidate.rename(name)):
            return False
        if self.mind is not None:
            self.mind.sync_companion(self.creature.name, self.creature.species)
        self._bump()
        return True

    def adopt_species(self, key) -> bool:
        """The ceremony path — the meeting's two-step choice, and the
        ONLY way a species is ever chosen. One-way by identity design:
        persists immediately, retires the costume, records the first
        milestone of the creature's life as someone in particular."""
        creature = getattr(self, "creature", None)
        if creature is None or key not in DEN_FORMS:
            return False
        try:
            if not creature.commit(lambda candidate: candidate.adopt(key)):
                return False
        except Exception:
            log.exception("adoption failed")
            return False
        xp = getattr(self, "experience", None)
        if xp is not None:
            try:
                xp.note("adopted", refs={"species": key})
                xp.flush()
            except Exception:
                pass
        # the costume retires — subsumed, not contradicted: same animal
        try:
            self.cfg.set("den.form", None)
            self.cfg.save()
        except Exception:
            pass
        if self.den is not None:
            try:
                self.den.choose(key)
            except Exception:
                log.exception("den choose failed")
        if getattr(self, "mind", None) is not None:
            self.mind.sync_companion(creature.name, creature.species)
        if self.sim is not None:
            self._reform_body_live({})
        self._apply_form_visuals()
        log.info("ADOPTION: this creature is now %s", key)
        self._bump()
        return True

    def companion_profile(self) -> dict:
        """Private, on-demand view. Never called from the provider thread."""
        from .creature.profile import life_snapshot
        if self.creature is None or self._presentation_active():
            return {}
        den = self.den_state() if self.cfg.get("den.enabled", False) else {}
        return life_snapshot(self.creature, self.experience, den, self.cfg)

    def den_state(self) -> dict:
        """Inspectability for the Nest: what the Den is, honestly —
        including what has been made there and the story each thing
        tells. Stories are deterministic template prose over creation
        records; nothing is embellished and nothing private appears."""
        rt = self.den if self.cfg.get("den.enabled", False) else None
        toy = rt.stored_toy() if rt is not None else None
        inventions = []
        from .creature.profile import permitted_kind
        book = getattr(self, "experience", None)

        def available(kind):
            return bool(book and book.enabled and book.count(kind) and permitted_kind(kind, self.cfg))

        if toy is not None:
            import time as _time
            name = None
            adoption_t = None
            try:
                creature = getattr(self, "creature", None)
                name = getattr(creature, "name", None)
                adoption_t = getattr(creature, "born", None)
            except Exception:
                pass
            try:
                from .creature.story import age_phrase, creation_story
                from .den.actors.registry import APPRENTICES
                for inv in toy.inventions:
                    row = inv.to_dict()
                    created = row["created"]
                    helper = APPRENTICES.get(created.get("assisted_by"))
                    if created.get("species"):
                        created["species"] = created["species"].title()
                    # Lifetime counts pace the next trip. Only the changes
                    # that motivated THIS object belong in its story.
                    sources = {k: v for k, v in (created.get("influences") or {}).items()
                               if v and available(k)}
                    created["inspiration"] = sources if "influences" in created else {
                        k: v for k, v in (created.get("inspiration") or {}).items()
                        if available(k)}
                    woven = None
                    if sources.get("dream_woven"):
                        if inv.bp == "constellation_vessel":
                            woven = "constellation"
                        elif row["motif"].get("type") == "lattice":
                            woven = "lattice"
                    if (not self.cfg.get("experience.enabled", True)
                            or (row["motif"].get("type") == "traded" and
                                not self._motif_points_for(row["motif"].get("key")))):
                        row["motif"] = {}
                    inventions.append({
                        "blueprint": inv.bp, "iid": inv.iid,
                        "sources": list(sources), "woven": woven,
                        "made": bool(created.get("t")),
                        "helper": helper["name"] if helper else None,
                        "traded": row["motif"].get("type") == "traded",
                        "story": creation_story(
                            row, creature_name=name,
                            adoption_t=adoption_t),
                        "age": age_phrase((inv.created or {}).get("t"),
                                          _time.time()),
                    })
            except Exception:
                pass
        keepsakes = []
        if toy is not None:
            import time as _time
            try:
                from .creature.story import _KIND_PHRASES, age_phrase
                for k in toy.keepsakes:
                    kind = (k.origin or {}).get("kind")
                    basis = _KIND_PHRASES.get(kind) if available(kind) else None
                    phrase = "A keepsake of " + basis if basis else "A keepsake"
                    if basis and kind == "duet":
                        phrase = "A line from our duet"
                    keepsakes.append({
                        "kid": k.kid,
                        "kind": kind if basis else None,
                        "phrase": phrase,
                        "age": age_phrase(float(k.born or 0.0),
                                          _time.time()),
                        "shown": bool(k.shown),
                    })
            except Exception:
                pass
        apprentice = None
        if rt is not None:
            try:
                rec = (rt.world or {}).get("apprentice")
                if isinstance(rec, dict) and rec.get("key") == "zi":
                    from .den.actors import APPRENTICES
                    spec = APPRENTICES.get(str(rec["key"])) or {}
                    dev = (rt.apprentice.development
                           if rt.apprentice is not None
                           else rec.get("development") or {})
                    obs = dev.get("observations") or {}
                    # what he is learning, in the owner's language —
                    # the same vocabulary the mentorship director uses
                    watched = sorted(
                        (k for k, v in obs.items() if float(v) >= 1.0),
                        key=lambda k: -float(obs[k]))
                    stage_names = ("Watching closely", "Trying little imitations",
                                   "Ready to help", "Working alongside me")
                    from .den.actors.actor import stage_for
                    stage = stage_for(spec, dev)
                    apprentice = {
                        "key": str(rec["key"]),
                        "name": spec.get("name", str(rec["key"])),
                        "here": rt.apprentice is not None and rt.state == "home",
                        "lessons": {key: dict(value) for key, value in dev.get("lessons", {}).items()},
                        "activity": ((rt.lesson.key, "practice_now" if rt.lesson.solo else rt.lesson.phase)
                                     if rt.lesson else (rt.lesson_request[0], "waiting")
                                     if rt.lesson_request else rt.lesson_result),
                        "working": bool(rt.lesson or rt.lesson_request),
                        "holding": any(t.carried == "zi" and t.kind == "pickaxe" for t in toy.tools)
                                   if toy else False,
                        "stage": stage,
                        "stage_phrase": stage_names[stage],
                        "watched": watched[:4],
                        "harvests": int(dev.get("harvests", 0) or 0),
                        "assists": int(dev.get("assists", 0) or 0),
                        "fumbles": int(dev.get("fumbles", 0) or 0),
                        "arrived": float(rec.get("arrived") or 0.0),
                    }
            except Exception:
                apprentice = None
        return {
            "enabled": bool(self.cfg.get("den.enabled", False)),
            "open": bool(self.cfg.get("den.open", False)),
            "form": self.cfg.get("den.form"),
            "state": rt.state if rt is not None else "closed",
            "assembled": bool(toy and toy.is_assembled),
            "pieces": len(toy.pieces) if toy is not None else 0,
            "inventions": inventions,
            "keepsakes": keepsakes,
            "apprentice": apprentice,
            "can_invite": bool(rt and toy and toy.inventions and not apprentice
                               and getattr(self.creature, "species", None)),
            "expeditions": bool(self.cfg.get("den.expeditions", True)),
        }

    def discard_keepsake(self, kid) -> bool:
        """The owner lets a memory object go. The object leaves the
        room and the entry id joins the released list, so the moment
        never crystallizes again — but the memory ITSELF stays in the
        book: letting go of the object is not forgetting the moment.
        Owner-sovereign, immediate, persisted atomically."""
        rt = self.den
        if rt is None or rt.stored_toy() is None or not kid:
            return False
        try:
            target = None
            for k in rt.toy.keepsakes:
                if k.kid == kid:
                    target = k
                    break
            if target is None:
                return False
            rt.toy.keepsakes.remove(target)
            rt.seen({kid})
            eid = (target.origin or {}).get("entry_id")
            if eid is not None and rt.world is not None:
                rel = rt.world.setdefault("keepsake_released", [])
                if int(eid) not in rel:
                    rel.append(int(eid))
                    del rel[:-24]         # bounded — a small honest list
            rt._dirty = True
            rt._persist()
            log.info("keepsake %s released (entry %s)", kid, eid)
            try:
                self._bump()
            except Exception:
                pass          # a refresh hiccup never un-releases
            return True
        except Exception:
            log.exception("discard keepsake failed")
            return False

    def set_den_expeditions(self, on=None) -> bool:
        """The creature's license to go home and make things on its
        own initiative. Owner-sovereign like every permission; the
        Trust ledger mirrors it."""
        cur = bool(self.cfg.get("den.expeditions", True))
        new = (not cur) if on is None else bool(on)
        if new == cur:
            return cur
        self.cfg.set("den.expeditions", new)
        self.cfg.save()
        if not new and self.den is not None:
            self.den.seen(set(self.den.unseen))
        self._bump()
        return new

    def den_replay_meet(self) -> bool:
        if getattr(self, "_visit_phase", "idle") != "idle":
            return False
        if self.den is None or not self.cfg.get("den.enabled", False):
            return False
        chooser = getattr(self, "den_chooser", None)
        if chooser is not None and chooser.is_open:
            chooser.close_window(interact=False)
        return self.den.replay_meet()

    def den_reset(self) -> bool:
        """Forget the Den's world (toy, meet latch, placement) — the
        chosen form survives; it is config, the user's pick."""
        if self.den is None:
            return False
        if getattr(self, "_visit_phase", "idle") != "idle":
            self.end_playdate()
        if not self._erase_friends():
            return False
        self.den.reset(self.sim)
        if getattr(self, "mind", None):
            self.mind.forget_context(separate=True)
        self._bump()
        return True

    # ---- the voice ----------------------------------------------------
    def _evaluate_room(self):
        """One frame's shared hold evaluation. If the probe wiring
        itself ever fails, an empty probe set resolves every query to
        None and each consumer picks its historical failure side —
        the safest degradation available."""
        try:
            return ExpressionRoom.platform(self)
        except Exception:
            return ExpressionRoom(self, {})

    def _keeping_space(self) -> bool:
        """The hand's 'give me space' boundary — every companion layer
        yields to it, not just the brain's own motion."""
        brain = getattr(getattr(self, "sim", None), "brain", None)
        return bool(brain is not None and brain.keeping_space())

    def _game_live(self) -> bool:
        """A known game owns the foreground — regular companion chatter
        yields to the gamecast channel instead of competing with it."""
        games = getattr(self, "games", None)
        return bool(games is not None and games.covers_game())

    def _social_hold(self) -> bool:
        """A shared turn or asserted boundary is open — an asked-for
        'give me space', a live game, or an open exchange. These can be
        concurrent with any desk-level hold, so they are checked as
        independent booleans, not as one reason the room is held."""
        return self._room.social_hold()

    def _expression_hold(self) -> str:
        """One reason the room is held, or '' when the desk is open.

        A label for the single strongest hold — used where a channel
        needs to know *why* it is silent (the gamecast's own murmur
        asks only to skip the 'game' reason). Social-turn sources are
        reported last so 'game' means the game is the *only* hold.
        """
        return self._room.desk_hold()

    def _voice_blocked(self, ambient: bool, *, game: bool = True) -> bool:
        """Conservative silence — everything that can reasonably hold a
        call does. Ambient calls (the ones the creature started) also
        wait for a busy desktop; answers the hand just asked for don't
        hold for focus alone. `game=False` is the gamecast's own murmur
        asking not to silence itself."""
        return self._presentation_active() or self._room.voice_blocked(ambient, game=game)

    def audition_hold(self) -> str:
        """Manual calls follow the same hard silence gates as a reply."""
        if self.voice is None or not self.voice.available():
            return "Audio output unavailable"
        if not self.voice.enabled:
            return "Enable Voice to listen"
        if self.voice.volume <= .002:
            return "Raise call volume in Mind & voice"
        if self._presentation_active() or self._voice_blocked(ambient=False):
            return "Calls paused by quiet hours or privacy settings"
        return ""

    def audition_call(self, key, kind):
        if key not in DEN_FORMS:
            return "Unknown companion"
        reason = self.audition_hold()
        if reason:
            return reason
        timbre, _ = channels(key)
        if not self.voice.sample(kind, timbre, blocked=False):
            return "Couldn’t play that call. Try again."
        return ""

    def _drain_voice(self):
        if self.sim is None:
            return
        uts = self.sim.brain.utterances
        if not uts:
            return
        try:
            if self.voice is not None:
                self.voice.drain(
                    uts, blocked=self._voice_blocked(ambient=False),
                    ambient_blocked=self._voice_blocked(ambient=True),
                    on_utterance=self._on_utterance)
            else:
                # No voice seam — the glass still hears what was meant.
                while uts:
                    self._on_utterance(uts.popleft())
        except Exception:
            uts.clear()

    # ---- the ears -----------------------------------------------------
    def _ears_held(self) -> bool:
        """The privacy holds that suspend capture entirely — the same
        hard holds that silence the voice (paused, hidden, quiet mode,
        quiet hours, locked session). Social deference holds — a live
        game, focus mode, a busy desktop — don't apply: hearing you yell
        at the game is half the point."""
        return self._room.ears_held()

    def _tick_ears(self, now):
        """Drain the ears (and the music ear); route what was heard to
        body, bridge, mood.

        Heard cues are stimuli, not commands — the felt state shifts at
        `brain.hear`, a gesture is *requested* on the behavior bridge
        (priority 1, so it can lose to anything already playing), and a
        mood is *suggested* through the same gate a model reply uses.
        """
        ears, music = self.ears, self.music
        if ears is None and music is None:
            return
        try:
            held = self._ears_held()
            events = []
            if ears is not None:
                ears.set_held(held)
                events += ears.poll(now)
            if music is not None:
                music.set_held(held)
                events += music.poll(now)
            if events:
                sim = self.sim
                brain = getattr(sim, "brain", None) if sim is not None \
                    else None
                bridge = getattr(sim, "mind_bridge", None) \
                    if sim is not None else None
                try:
                    pos = np.asarray(cursor_pos(), dtype=float)
                except Exception:
                    pos = None
                from .mind.mood import MOOD_GESTURES
                for ev in events:
                    if ev.word:
                        self.mood_glow.hear_word(ev.word)
                    if brain is not None:
                        try:
                            # A beat answers from where the body is, not
                            # the hand — the groove has no direction.
                            brain.hear(
                                ev.kind, ev.intensity,
                                pos=None if ev.kind in ("beat", "music")
                                else pos)
                        except Exception:
                            pass
                    if ev.intent is not None and bridge is not None:
                        bridge.request(ev.intent, now, priority=1)
                    if self.mind is not None and ev.mood and \
                            self.mind.mood.suggest(
                                ev.mood, now, intensity=ev.intensity):
                        gesture = ev.intent or MOOD_GESTURES.get(ev.mood)
                        if gesture is not None and bridge is not None:
                            bridge.request(gesture, now, priority=1)
            if self.mind is not None:
                notes = []
                if ears is not None:
                    notes.append(ears.note(now))
                if music is not None:
                    notes.append(music.note(now))
                self.mind.hearing_note = "\n".join(
                    n for n in notes if n)
        except Exception:
            log.exception("Ears tick failed")

    def _tick_mood_glow(self, now, dt):
        """Adaptive orb coloring — off by default; when on, the glow's
        felt-state palette overrides the configured theme entirely.
        Turning it off restores the live theme exactly once."""
        r = self.raster
        if r is None:
            return
        glow = self.mood_glow
        # Color lock wins over the glow too — same off path, so a live
        # override is restored once and channels keep decaying.
        if not bool(self.cfg.get("render.mood_coloring", False)) or \
                bool(self.cfg.get("render.lock_colors", False)):
            if glow.applied:
                r.set_palette_override(None)
                glow.reset()
            else:
                glow.decay(dt)
            return
        try:
            st = self.mind.mood.tick(now) if self.mind is not None else None
            pal = glow.tick(
                now, dt,
                str(getattr(st, "name", "neutral") or "neutral"),
                float(getattr(st, "intensity", 0.0) or 0.0))
            r.set_palette_override(pal)
            glow.applied = True
        except Exception:
            pass

    def _on_utterance(self, ut):
        """A drained utterance's remembered mark reaches the glass —
        spoken or not, the words it carried are never lost."""
        if not isinstance(ut, dict) or (
                ut.get("mark_id") is None and not ut.get("fact")
                and not ut.get("label")):
            return
        glass = getattr(getattr(self, "sim", None), "glass", None)
        if glass is None or not bool(self.cfg.get("diffy.glass", True)):
            return
        try:
            glass.note_spoken(ut.get("mark_id"), now=self.sim.t,
                              label=ut.get("label") or "",
                              fact=ut.get("fact") or "")
        except Exception:
            pass
        # The whisper — a click-through line floating beside the mark.
        if self.game_tips is None or getattr(self, "paused", False) or \
                getattr(self, "hidden", False):
            return
        if self.cfg.get("mind.quiet") or self._keeping_space():
            return
        if self._room.whisper_held():
            return
        if ut.get("ambient") and (
                not self.cfg.get("diffy.speech", False)
                or self.cfg.get("nest.quick_mode") == "focus"
                or self._voice_blocked(ambient=True)):
            return
        label = str(ut.get("label") or "").strip()
        fact = str(ut.get("fact") or "").strip()
        if label and fact and fact.lower() != label.lower():
            line = f"{label} · {fact}"
        else:
            line = fact or label
        if not line:
            return
        if self._presentation_active():
            return
        try:
            self.game_tips.show(line[:220], priority=1,
                                pos=ut.get("pos"), life=4.2)
        except Exception:
            pass

    def set_presentation(self, v=None) -> bool:
        """Presentation mode — privacy scrubbing for streaming/recording.
        Live effect is immediate: every seam reads the flag fresh each
        frame; the enforcement tick closes what was already open."""
        v = (not bool(self.cfg.get("presentation.enabled", False))) \
            if v is None else bool(v)
        if not v and getattr(self, "stage", None):
            self.set_capture(False)
        if v and getattr(self, "_visit_phase", "idle") != "idle":
            self.end_playdate()
        self.cfg.set("presentation.enabled", v)
        if v:
            self._present_next = 0.
            self._tick_presentation(time.perf_counter())
            if getattr(self, "den_window", None) is not None:
                self.den_window.set_visible(False)
            if getattr(self, "voice", None) is not None:
                self.voice.hush()
            if getattr(self, "mind", None) is not None:
                self.mind.forget_context()
        self.cfg.save()
        log.info("presentation mode %s", "ON — private surfaces suppressed"
                 if v else "off")
        self._bump()
        return v

    # ------------------------------------------------- settings facade
    # V1.6: every live mutation lives behind a public method so The Nest,
    # the emergency tray menu, and future UIs share ONE path into the app.
    # Each returns the applied value (or False/None on rejection) and
    # bumps `settings_version`, which UI surfaces poll to stay in sync.

    def _bump(self) -> None:
        # getattr fallback keeps test-built partial apps (__new__) working
        self.settings_version = getattr(self, "settings_version", 0) + 1
        if getattr(self, "tray", None) is not None:
            self._sync_tray()

    def _sync_studio_flag(self) -> None:
        """Recompute Studio's dirty flag after an external commit so a
        synced field can't leave a phantom 'unsaved' state that would
        later revert the new value."""
        if self.studio is not None:
            try:
                self.studio.unsaved_changes = \
                    self.studio._compute_unsaved()
            except Exception:
                pass

    def request_exit(self) -> None:
        self.running = False
        self._bump()

    # ---- lifecycle --------------------------------------------------
    def set_paused(self, on=None) -> bool:
        self.paused = (not self.paused) if on is None else bool(on)
        if self.paused and getattr(self, "_visit_phase", "idle") != "idle":
            self.end_playdate()
        if self.paused and getattr(self, "stage", None):
            self.set_capture(False)
        log.info("paused=%s", self.paused)
        self._bump()
        return self.paused

    def set_hidden(self, on=None) -> bool:
        self.hidden = (not self.hidden) if on is None else bool(on)
        log.info("hidden=%s", self.hidden)
        self._bump()
        if self.hidden and getattr(self, "_visit_phase", "idle") != "idle":
            self.end_playdate()
        if self.hidden and getattr(self, "stage", None):
            self.set_capture(False)
        return self.hidden

    def set_debug(self, on=None) -> bool:
        self.debug = (not self.debug) if on is None else bool(on)
        self._bump()
        return self.debug

    def set_debug_marks(self, on=None) -> bool:
        self.debug_marks = (not self.debug_marks) if on is None \
            else bool(on)
        log.info("debug_marks=%s", self.debug_marks)
        self._bump()
        return self.debug_marks

    def set_debug_mode(self, on=None) -> bool:
        """Master GUI toggle: overlay marks + focus reticles + the
        Debug Console window, matching what `--debug` does at boot.
        ON is defined as both mark layers enabled."""
        on = (not (self.debug and self.debug_marks)) \
            if on is None else bool(on)
        logging.getLogger().setLevel(logging.DEBUG if on else logging.INFO)
        self.set_debug(on)
        self.set_debug_marks(on)
        if on:
            self.open_debug()
        elif self.debug_console is not None:
            try:
                self.debug_console.close_window()
            except Exception:
                pass
        return on

    # ---- audience events -----------------------------------------
    def _stop_events(self):
        iface, self.event_interface = self.event_interface, None
        if iface is not None:
            iface.close()
        if self._session_file is not None:
            try:
                self._session_file.unlink(missing_ok=True)
            except OSError:
                log.warning("Could not remove expired stage credentials")
            self._session_file = None
        if self.stage is not None:
            self.stage.reset_audience()

    def _tick_events(self, now):
        """A stage feed can never fall back to the private gesture bridge."""
        iface = self.event_interface
        if iface is None:
            return
        if getattr(self, "stage", None) is None and not getattr(iface, "_stage", False):
            # Legacy, non-stage integrations only accept the original five intents.
            bridge = getattr(self.sim, "mind_bridge", None)
            for _, gesture, priority, _ in iface.drain():
                if bridge:
                    bridge.request(gesture, now, priority=priority)
            return
        bridge = self.stage
        if not bridge or not iface.reachable or self.paused or self.hidden:
            self.set_events(False)
            return
        for name, _, _, stamp in iface.drain():
            if now - stamp <= 2.:
                bridge.request(name)

    def set_events(self, on=None) -> bool:
        want = self.event_interface is None if on is None else bool(on)
        self.stage_notice = ""
        if not want:
            self._stop_events()
        elif not self.stage or self.hidden or self.paused:
            self.stage_notice = "Open the stage before allowing viewer commands."
        elif self.event_interface is None:
            try:
                from .events.server import EventInterface, generate_token
                from .events.relay import session_path
                from .difference.store import atomic_json
                token = generate_token()
                port = int(self.cfg.get("events.port", 8471))
                iface = EventInterface(token, port, stage=True)
                if iface.start():
                    self.event_interface = iface
                    path = session_path(os.path.dirname(os.path.abspath(self.cfg.path)))
                    atomic_json(str(path), {"port": port, "token": token})
                    self._session_file = path
                else:
                    self.stage_notice = "Local port unavailable. Viewer commands stayed off."
            except Exception:
                self._stop_events()
                self.stage_notice = "Couldn’t connect the local bot. Viewer commands stayed off."
                log.exception("Stage listener unavailable")
        self._bump()
        return self.event_interface is not None

    # ---- public capture surface -----------------------------------
    def preview_stage_cue(self, cue: str) -> bool:
        if self.stage is None and not self.set_capture(True):
            return False
        return self.stage.request(cue)

    def _stage_has_zi(self):
        den = getattr(self, "den", None)
        if den is None or not self.cfg.get("den.enabled", False):
            return False
        record = getattr(den, "world", {}).get("apprentice")
        return (getattr(getattr(den, "apprentice", None), "key", None) == "zi" or
                isinstance(record, dict) and record.get("key") == "zi")

    def _make_stage(self):
        from .den.stage import Stage
        return Stage(int(self.cfg.get("capture.size", 480)),
                     self.cfg.get("capture.background", "opaque"),
                     species=active_species(self.cfg, self.creature),
                     branch=getattr(self.creature, "evolution", {}).get("branch"),
                     theme=_companion_theme(self.cfg, self.creature),
                     zi=self.cfg.get("capture.duo", True) and self._stage_has_zi())

    def _close_stage(self):
        self._stop_events()
        self.stage = None
        cw, self.capture_window = self.capture_window, None
        if cw is not None:
            try:
                cw.destroy()
            except Exception:
                log.exception("Could not close stage surface")

    def set_capture(self, on=None) -> bool:
        want = self.stage is None if on is None else bool(on)
        self.stage_notice = ""
        if not want:
            self._close_stage()
        elif self.hidden or self.paused:
            self.stage_notice = "Show and resume your companion to open the stage."
        elif getattr(self, "_visit_phase", "idle") != "idle":
            self.stage_notice = "End the playdate before opening a public stage."
        elif self.stage is None:
            try:
                from .platform_win.capture_window import CaptureWindow
                self.stage = self._make_stage()
                self.capture_window = cw = CaptureWindow(self.stage.size)
                if not cw.create():
                    raise RuntimeError("Cannot create stage window")
                cw.on_placed = self._capture_placed
                pos = self.cfg.get("capture.position", "bottom-right")
                cw.place(*(self._capture_xy or cw.corner_position(pos)))
                cw.present(self.stage.render(0.))
                cw.set_visible(True)
                self._stage_last = time.perf_counter()
            except Exception:
                log.exception("Stage setup failed")
                self._close_stage()
                self.stage_notice = "Stage unavailable. Viewer commands stayed off."
        self._bump()
        return self.stage is not None

    def _capture_placed(self, x, y):
        """A user drag lands — free placement remembers it."""
        try:
            self._capture_xy = (int(x), int(y))
            if self.cfg.get("capture.position", "") != "free":
                self.cfg.set("capture.position", "free")
                self.cfg.save()
        except Exception:
            pass

    def _tick_capture(self, now):
        stage = self.stage
        if stage is None:
            return
        cw = self.capture_window
        if not cw or not cw.hwnd or not cw.visible or self.hidden or self.paused:
            self.set_capture(False)
            return
        dt = now - self._stage_last
        if dt < 1/32:
            return
        self._stage_last = now
        try:
            start = time.perf_counter()
            stage.advance(dt)
            cw.present(stage.render(min(dt, .25)))
            self.frame_prof.record_subsystem("capture", (time.perf_counter()-start)*1000)
        except Exception:
            log.exception("Stage stopped after a frame fault")
            self.set_capture(False)
            self.stage_notice = "Stage closed. No viewer commands are active."

    def set_capture_spec(self, background=None, size=None, position=None, duo=None):
        previous = dict(self.cfg.get("capture") or {})
        if background in ("chroma", "opaque"):
            self.cfg.set("capture.background", background)
        if size in (320, 480, 640):
            self.cfg.set("capture.size", size)
        if type(duo) is bool:
            self.cfg.set("capture.duo", duo)
        if position in ("bottom-left", "bottom-right", "top-left", "top-right"):
            self.cfg.set("capture.position", position)
            self._capture_xy = None
        if self.cfg.get("capture") == previous:
            return
        self.cfg.save()
        if self.stage:
            if position:
                self.capture_window.place(*self.capture_window.corner_position(position))
            else:
                # New formats get a fresh surface. Never re-arm the bot implicitly.
                was_live = self.event_interface is not None
                self.set_capture(False)
                if self.set_capture(True) and was_live:
                    self.stage_notice = "Stage updated. Enable viewer commands again when ready."
        self._bump()

    def set_voice(self, on=None) -> bool:
        v = (not bool(self.cfg.get("voice.enabled", False))) \
            if on is None else bool(on)
        self.cfg.set("voice.enabled", v)
        self.cfg.save()
        if self.voice is not None:
            self.voice.enabled = v
            if not v:
                self.voice.hush()
        self._bump()
        return v

    def set_ears(self, on=None) -> bool:
        v = (not bool(self.cfg.get("ears.enabled", False))) \
            if on is None else bool(on)
        self.cfg.set("ears.enabled", v)
        self.cfg.save()
        if self.ears is not None:
            self.ears.set_enabled(v)
        log.info("ears=%s", v)
        self._bump()
        return v

    def set_ears_keywords(self, on=None) -> bool:
        v = (not bool(self.cfg.get("ears.keywords", True))) \
            if on is None else bool(on)
        self.cfg.set("ears.keywords", v)
        self.cfg.save()
        if self.ears is not None:
            self.ears.set_keywords(v)
        self._bump()
        return v

    def set_ears_device(self, spec) -> None:
        """Pick the capture source: input index, device name, or
        -1/"" for the system default. Persisted, applied live."""
        if isinstance(spec, str) and spec.strip():
            v = spec.strip()
        else:
            try:
                v = int(spec)
            except (TypeError, ValueError):
                v = -1
        self.cfg.set("ears.device", v)
        self.cfg.save()
        if self.ears is not None:
            self.ears.set_device(v)
        log.info("ears device=%r", v)
        self._bump()

    def set_ears_music(self, on=None) -> bool:
        v = (not bool(self.cfg.get("ears.music", False))) \
            if on is None else bool(on)
        self.cfg.set("ears.music", v)
        self.cfg.save()
        if self.music is not None:
            self.music.set_enabled(v)
        log.info("ears music=%s", v)
        self._bump()
        return v

    def set_ears_music_device(self, spec) -> None:
        """Pick the music line: input index, device name, or -1/"" for
        the system default. Persisted, applied live."""
        if isinstance(spec, str) and spec.strip():
            v = spec.strip()
        else:
            try:
                v = int(spec)
            except (TypeError, ValueError):
                v = -1
        self.cfg.set("ears.music_device", v)
        self.cfg.save()
        if self.music is not None:
            self.music.set_device(v)
        log.info("ears music device=%r", v)
        self._bump()

    def set_color_lock(self, on=None) -> bool:
        """Body & Appearance color lock — the configured theme/palette
        wins over every other recoloring (mood glow, glass stains,
        gold glints). The rasterizer enforces it per frame."""
        v = (not bool(self.cfg.get("render.lock_colors", False))) \
            if on is None else bool(on)
        self.cfg.set("render.lock_colors", v)
        if self.raster is not None:
            self.raster.set_color_lock(v)
            theme = _companion_theme(self.cfg, getattr(self, "creature", None))
            if self.raster.theme_name != theme:
                self._apply_form_visuals()
        self.cfg.save()
        log.info("lock_colors=%s", v)
        self._bump()
        return v

    def set_mood_coloring(self, on=None) -> bool:
        """Toggle adaptive mood coloring. Off restores the configured
        theme's colors on the next glow tick."""
        v = (not bool(self.cfg.get("render.mood_coloring", False))) \
            if on is None else bool(on)
        self.cfg.set("render.mood_coloring", v)
        self.cfg.save()
        log.info("mood_coloring=%s", v)
        self._bump()
        return v

    def ears_devices(self) -> list:
        if self.ears is None:
            return []
        try:
            return self.ears.list_devices()
        except Exception:
            return []

    def set_voice_volume(self, v, persist: bool = True) -> float:
        try:
            v = min(max(float(v), 0.0), 1.0)
        except (TypeError, ValueError):
            return float(self.cfg.get("voice.volume", 0.45))
        if self.voice is not None:
            self.voice.volume = v
        if persist:
            self.cfg.set("voice.volume", v)
            self.cfg.save()
        self._bump()
        return v

    def toggle_autostart(self) -> bool:
        autostart.set_enabled(not autostart.is_enabled())
        self._bump()
        return autostart.is_enabled()

    def open_config_folder(self) -> None:
        folder = os.path.dirname(self.cfg.path)
        os.makedirs(folder, exist_ok=True)
        subprocess.Popen(["explorer", folder])

    # ---- senses -----------------------------------------------------
    def set_adaptive(self, on=None) -> bool:
        v = (not bool(self.cfg.get("behavior.adaptive", True))) \
            if on is None else bool(on)
        self.cfg.set("behavior.adaptive", v)
        self.cfg.save()
        self.sim.p.adaptive = v
        self.sim.brain.ctx.enabled = v
        log.info("adaptive context %s", v)
        self._bump()
        return v

    def set_spatial_enabled(self, on=None) -> bool:
        v = (not bool(self.cfg.get("spatial.enabled", True))) \
            if on is None else bool(on)
        self.cfg.set("spatial.enabled", v)
        self.cfg.save()
        if self.spatial is not None:
            self.spatial.enabled = v
        self.sim.spatial.enabled = v
        if not v:
            self.sim.spatial.clear()
        log.info("spatial awareness %s", v)
        self._bump()
        return v

    def set_spatial_avoid(self, on=None) -> bool:
        v = (not bool(self.cfg.get("spatial.avoid_windows", True))) \
            if on is None else bool(on)
        self.cfg.set("spatial.avoid_windows", v)
        self.cfg.save()
        self.sim.p.spatial_avoid = v
        log.info("avoid windows %s", v)
        self._bump()
        return v

    def set_interact(self, on=None) -> bool:
        v = (not bool(self.cfg.get("interaction.enabled", True))) \
            if on is None else bool(on)
        self.cfg.set("interaction.enabled", v)
        self.cfg.save()
        self.sim.p.interact = v
        log.info("interaction playground %s", v)
        self._bump()
        return v

    def set_interaction_level(self, name: str) -> bool:
        if name not in ILEVEL_NAMES:
            return False
        self.cfg.set("interaction.level", name)
        p_new = self._build_params()
        self.sim.p = self.sim.brain.p = p_new
        self.cfg.save()
        log.info("interaction level=%s", name)
        self._bump()
        return True

    # ---- mind & motion ----------------------------------------------
    def set_personality(self, name: str) -> bool:
        if name not in PERSONALITIES:
            return False
        self.cfg.apply_personality(name)
        # sim.p and brain.p must remain the same object — downstream
        # writes (set_size_scale, spatial_avoid, adaptive) go through
        # sim.p; rebinding only brain.p silently orphans them.
        p_new = self._build_params()
        self.sim.p = self.sim.brain.p = p_new
        self.sim.brain.ctx.enabled = p_new.adaptive
        self.cfg.save()
        log.info("personality=%s", name)
        self._bump()
        return True

    def set_motion_style(self, name: str) -> bool:
        if name not in MOTION_STYLES:
            return False
        self.cfg.apply_motion_style(name)
        p_new = self._build_params()
        self.sim.p = self.sim.brain.p = p_new
        self.cfg.save()
        if self.studio:
            self.studio.sync_motion(self.cfg.data["motion"])
        log.info("motion style=%s", name)
        self._bump()
        return True

    def set_quick_mode(self, name: str) -> bool:
        """V1.6 creature experience mode — a live Params overlay, never
        a rewrite of the user's configured personality."""
        if name not in QUICK_MODES:
            return False
        self.cfg.set("nest.quick_mode", name)
        p_new = self._build_params()
        self.sim.p = self.sim.brain.p = p_new
        self.sim.brain.ctx.enabled = p_new.adaptive
        self.cfg.save()
        log.info("quick mode=%s", name)
        self._bump()
        return True

    # ---- body & appearance ------------------------------------------
    def set_opacity(self, v: float, persist: bool = True) -> float:
        """Live creature opacity [0.25, 1.0]; preview vs commit split."""
        try:
            v = float(v)
        except (TypeError, ValueError):
            return float(self.raster.opacity)
        v = float(np.clip(v, 0.25, 1.0))
        self.raster.opacity = v
        if self.studio is not None:
            self.studio.working_body["opacity"] = v
            self.studio.committed_body["opacity"] = v
            self._sync_studio_flag()
            if self.studio.is_open:
                self.studio._sync_body_widgets()
        if persist:
            self.cfg.set("render.opacity", v)
            self.cfg.save()
        self._bump()
        return v

    def set_match_trails(self, on=None) -> bool:
        v = (not self.trail_engine.match_body) \
            if on is None else bool(on)
        self.trail_engine.match_body = v
        if self.studio is not None:
            self.studio.working_body["match_trails"] = v
            self.studio.committed_body["match_trails"] = v
            self._sync_studio_flag()
            if self.studio.is_open:
                self.studio._sync_body_widgets()
        self.cfg.set("creature.match_trails", v)
        self.cfg.save()
        self._bump()
        return v

    def set_theme(self, name: str, *, selected: bool = True) -> bool:
        if name not in THEME_NAMES:
            return False
        self.cfg.set("render.theme", name)
        self.cfg.set("render.theme_selected", selected)
        if not selected:
            name = _companion_theme(self.cfg, getattr(self, "creature", None))
        self.raster.set_theme(name)
        if self.studio:
            self.studio.theme_name = name
            self.studio.preview_creature.set_theme(name)
            self.studio.working_body["theme"] = name
            self.studio.committed_body["theme"] = name
            self._sync_studio_flag()
        self.cfg.save()
        self._bump()
        return True

    def randomize_theme(self) -> dict:
        pal = random_palette()
        set_custom_palette(pal)
        self.cfg.set("render.custom_theme", pal)
        self.cfg.set("render.theme", "custom")
        self.cfg.set("render.theme_selected", True)
        self.raster.set_theme("custom")
        if self.studio:
            self.studio.theme_name = "custom"
            self.studio.preview_creature.set_theme("custom")
            self.studio.working_body["theme"] = "custom"
            self.studio.committed_body["theme"] = "custom"
            self.studio.working_body["palette"] = dict(pal)
            self.studio.committed_body["palette"] = dict(pal)
            self._sync_studio_flag()
        self.cfg.save()
        log.info("randomized custom palette: %s", pal)
        self._bump()
        return pal

    def set_effects_level(self, lvl: int) -> bool:
        try:
            lvl = int(lvl)
        except (TypeError, ValueError):
            return False
        if lvl not in FX_NAMES:
            return False
        self.raster.effects = lvl
        self.cfg.set("render.effects_level", lvl)
        self.cfg.save()
        self._bump()
        return True

    # ---- trails -------------------------------------------------------
    def set_trails_enabled(self, on=None) -> bool:
        new_on = (not self.trail_engine.enabled) \
            if on is None else bool(on)
        self.trail_engine.set_enabled(new_on)
        self.cfg.set("render.trails.enabled", new_on)
        if not new_on and self.trail_overlay:
            self.trail_overlay.set_visible(False)
        if self.studio:
            self.studio.sync_from_app(self.trail_engine.cfg)
        self.cfg.save()
        self._bump()
        return new_on

    def set_trails_adaptive(self, on=None) -> bool:
        """Adaptive wardrobe toggle — Dïffy picks the tail for the
        moment. Disabling rewears the configured preset immediately."""
        new_on = (not bool(self.trail_engine.cfg.get("adaptive", False))) \
            if on is None else bool(on)
        self.trail_engine.cfg["adaptive"] = new_on
        self.cfg.set("render.trails.adaptive", new_on)
        if not new_on:
            self.trail_engine.adaptive.release(self.trail_engine)
        if self.studio:
            self.studio.sync_from_app(self.trail_engine.cfg)
        self.cfg.save()
        self._bump()
        return new_on

    def clear_trails(self) -> None:
        self._on_clear_trails()
        self._bump()

    def set_trail_quality(self, q: str) -> bool:
        if q not in QUALITY_LEVELS:
            return False
        self.trail_engine.cfg["quality"]["preset"] = q
        self.cfg.set("render.trails.quality.preset", q)
        if self.studio:
            self.studio.sync_from_app(self.trail_engine.cfg)
        self.cfg.save()
        self._bump()
        return True

    def set_trail_intensity(self, v: float, persist: bool = True) -> float:
        """Global trail intensity — slider path: preview live (no disk
        write, no Studio widget churn), persist once on release."""
        try:
            v = float(v)
        except (TypeError, ValueError):
            return float(self.trail_engine.cfg.get(
                "global_intensity", 0.85))
        v = float(np.clip(v, 0.05, 2.0))
        self.trail_engine.cfg["global_intensity"] = v
        if persist:
            self.cfg.set("render.trails.global_intensity", v)
            if self.studio:
                self.studio.sync_from_app(self.trail_engine.cfg)
            self.cfg.save()
        self._bump()
        return v

    def set_trail_preset(self, pid: str) -> bool:
        """Switch the active trail preset (bundled or user). The engine
        keeps its discontinuity semantics — a preset change clears the
        existing strokes exactly like the old tray submenu did."""
        if self.preset_store is not None and \
                self.preset_store.get(pid) is None:
            log.warning("unknown trail preset %r", pid)
            return False
        p = self.trail_engine.load_preset(pid, clear_existing=True)
        self.cfg.set("render.trails.active_preset", p["id"])
        self.cfg.set("render.trails.custom_working", None)
        self.cfg.set("render.trails.recent_presets",
                     self.trail_engine.cfg["recent_presets"])
        self.raster.trail_on = (
            self.trail_engine.enabled and p["id"] == "legacy_zwoop")
        if self.studio:
            self.studio.sync_from_app(self.trail_engine.cfg, preset=p)
        self.cfg.save()
        self._bump()
        return True

    # ---- desktop & system ---------------------------------------------
    def set_fps(self, f: int) -> bool:
        try:
            f = int(f)
        except (TypeError, ValueError):
            return False
        if f not in FPS_NAMES:
            return False
        self._fps_target = f
        self.cfg.set("render.fps", f)
        self.cfg.save()
        self._bump()
        return True

    def set_monitor(self, sel) -> bool:
        """'auto' (roam) or a display index — persisted even when the
        display is briefly gone so the intent survives replug."""
        if sel != "auto":
            try:
                sel = int(sel)
            except (TypeError, ValueError):
                return False
            if not (0 <= sel < 16):
                return False
        self.cfg.set("platform.monitor", sel)
        self.cfg.save()
        self._build_region()
        self.sim.region = self.region
        self.sim.brain.region = self.region
        self.sim.brain.waypoint = None
        if self.spatial is not None:
            self.spatial.set_monitor_rects(self.region.rects)
        if self.trail_engine:
            self.trail_engine.notify_discontinuity()
        self._bump()
        return True

    def set_hide_on_fullscreen(self, on=None) -> bool:
        v = (not bool(self.cfg.get("platform.hide_on_fullscreen", True))) \
            if on is None else bool(on)
        self.cfg.set("platform.hide_on_fullscreen", v)
        self.cfg.save()
        if self.awareness is not None:
            self.awareness.enabled = v
        self._bump()
        return v

    # ------------------------------------------------------------- tray
    def _on_command(self, cid):
        if cid == CMD_LEAVE:
            self.end_playdate()
            return
        if cid == CMD_PASS:
            self.playdate_action("move", "star")
            return
        if cid == CMD_VISIT:
            self.open_nest()
            if self.nest and self.nest.is_open:
                self.nest.show_den_story("Playdates")
            return
        if cid == CMD_GLASSHOUSE:
            self.open_glasshouse()
            return
        if cid == CMD_MIND:
            self.open_mind_settings()
            return
        """Command dispatch — used by the emergency fallback menu and any
        future native command surface. Every branch routes to the same
        public methods the Nest uses."""
        if cid == CMD_EXIT:
            self.request_exit()
        elif cid == CMD_PAUSE:
            self.set_paused()
        elif cid == CMD_VIEWERS:
            self.set_events()
        elif cid == CMD_END_STAGE:
            self.set_capture(False)
        elif cid == CMD_PRESENTATION:
            self.set_presentation()
        elif cid == CMD_HIDDEN:
            self.set_hidden()
        elif cid == CMD_DEBUG:
            self.set_debug()
        elif cid == CMD_DEBUG_UI:
            self.open_debug()
        elif cid == CMD_AUTOSTART:
            self.toggle_autostart()
        elif cid == CMD_OPENCFG:
            self.open_config_folder()
        elif cid == CMD_TRAIL_STUDIO:
            self.open_trail_studio()
        elif cid == CMD_ADAPTIVE:
            self.set_adaptive()
        elif cid == CMD_SPATIAL:
            self.set_spatial_enabled()
        elif cid == CMD_SPATIAL_AVOID:
            self.set_spatial_avoid()
        elif cid == CMD_INTERACT:
            self.set_interact()
        elif cid == CMD_TRAIL_TOGGLE:
            self.set_trails_enabled()
        elif cid == CMD_TRAIL_CLEAR:
            self.clear_trails()
        elif CMD_TRAIL_QUAL <= cid < CMD_TRAIL_QUAL + len(QUALITY_LEVELS):
            self.set_trail_quality(QUALITY_LEVELS[cid - CMD_TRAIL_QUAL])
        elif CMD_TRAIL_INT <= cid < CMD_TRAIL_INT + len(INTENSITY_LEVELS):
            self.set_trail_intensity(
                INTENSITY_LEVELS[cid - CMD_TRAIL_INT][1])
        elif CMD_TRAIL_PRESET <= cid < CMD_TRAIL_PRESET + len(PRESET_IDS_ORDERED):
            self.set_trail_preset(PRESET_IDS_ORDERED[cid - CMD_TRAIL_PRESET])
        elif CMD_SIZE <= cid < CMD_SIZE + len(SIZE_PRESETS):
            self.set_body_size(SIZE_PRESETS[cid - CMD_SIZE][1])
        elif cid == CMD_SIZE_SETTINGS:
            self.open_trail_studio("appearance")
        elif CMD_PERS <= cid < CMD_PERS + len(PERS_NAMES):
            self.set_personality(PERS_NAMES[cid - CMD_PERS])
        elif CMD_MOTION <= cid < CMD_MOTION + len(MOTION_NAMES):
            self.set_motion_style(MOTION_NAMES[cid - CMD_MOTION])
        elif CMD_ILEVEL <= cid < CMD_ILEVEL + len(ILEVEL_NAMES):
            self.set_interaction_level(ILEVEL_NAMES[cid - CMD_ILEVEL])
        elif cid == CMD_THEME_RANDOM:
            self.randomize_theme()
        elif CMD_THEME <= cid < CMD_THEME + len(THEME_NAMES):
            self.set_theme(THEME_NAMES[cid - CMD_THEME])
        elif CMD_FPS <= cid < CMD_FPS + len(FPS_NAMES):
            self.set_fps(FPS_NAMES[cid - CMD_FPS])
        elif CMD_FX <= cid < CMD_FX + len(FX_NAMES):
            self.set_effects_level(FX_NAMES[cid - CMD_FX])
        elif CMD_MON <= cid < CMD_MON + 16:
            sel = "auto" if cid == CMD_MON else cid - CMD_MON - 1
            self.set_monitor(sel)

    def _tick_difference(self, now):
        if self.difference is None or now < getattr(self, "_diff_next", 0.0):
            return
        self._diff_next = now + 0.5
        try:
            from .platform_win.monitors import _exclusive_fullscreen, _session_locked
            from .platform_win.nest_window import reduced_motion
            pref = self.cfg.get("nest.reduce_motion", "auto")
            reduced = pref == "on" or (pref == "auto" and reduced_motion())
            focus = self.cfg.get("nest.quick_mode") == "focus"
            quiet = bool(self.cfg.get("mind.quiet"))
            chatting = bool(self.chat is not None and self.chat.is_open)
            space = self._keeping_space()
            game = self._game_live()
            brain = getattr(getattr(self, "sim", None), "brain", None)
            exchange = bool(brain is not None and brain.exchange_open())
            social = space or game or exchange
            try:
                covered = _session_locked() or _exclusive_fullscreen()
            except Exception:
                covered = True
            bridge = getattr(self.sim, "mind_bridge", None) if self.sim is not None else None
            if bridge is not None:
                bridge.gain = float(self.cfg.get("diffy.reaction", 0.65) or 0.65)
            decision = self.difference.tick(
                perf_now=now, focus=focus, hidden=self.hidden, paused=self.paused,
                speech_blocked=covered or self.hidden or self.paused or chatting
                    or social,
                reduced_motion=reduced or focus or social, quiet=quiet,
                quiet_start=int(self.cfg.get("mind.quiet_start", 22)),
                quiet_end=int(self.cfg.get("mind.quiet_end", 9)),
                # A live turn holds consideration itself — the journal
                # stays quiet and the observation is weighed again when
                # the turn ends. A covered game is not a turn: it only
                # mutes expression; the bookkeeping keeps watching.
                hold_expression=exchange)
            if not decision:
                return
            learning = getattr(self, "learning", None)
            if learning is not None:
                learning.difference(decision, time.time())
            self._press_glass(decision)
            # A decision worth expressing earns the softest call the
            # voice owns — the awareness channel's quiet murmur.
            if self.voice is not None and decision.get("action") in \
                    ("express", "remark", "offer"):
                self.voice.say(
                    "murmur",
                    blocked=self._voice_blocked(ambient=False),
                    ambient_blocked=self._voice_blocked(ambient=True))
            gesture = decision.get("gesture")
            if gesture is not None and bridge is not None and decision.get("action") in (
                    "express", "journal", "remark", "offer"):
                bridge.request(gesture, now, priority=int(decision.get("priority") or 0))
            text = decision.get("text") or ""
            if text and decision.get("action") in ("remark", "offer") and self.chat is not None and not self.chat.is_open:
                category = decision.get("category") or ""
                self.chat.show_aside(
                    text,
                    on_dismiss=lambda c=category: self.difference.dismiss(c),
                    on_silence=self._silence_companion)
        except Exception:
            log.exception("Difference tick failed")

    # -------------------------------------------------- curiosity (DCE)
    def _cur_focused_rect(self):
        """Focused window rect for the sampler's per-cycle tile."""
        snap = self.spatial.latest if self.spatial is not None else None
        if snap is not None and snap.focused is not None:
            f = snap.focused
            return (f.left, f.top, f.right, f.bottom)
        try:
            hwnd = user32.GetForegroundWindow()
            if hwnd:
                rc = RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                    return (rc.left, rc.top, rc.right, rc.bottom)
        except Exception:
            pass
        return None

    def _cur_creature_monitor(self):
        """Region index of the monitor under the creature."""
        if self.sim is None or self.region is None:
            return None
        try:
            cx, cy = self.sim.body.center
            for i, r in enumerate(self.region.rects):
                if r.left <= cx <= r.right and r.top <= cy <= r.bottom:
                    return i
        except Exception:
            pass
        return None

    def _cur_own_rects(self):
        """Rects that are ours — never sampled, never OCR'd."""
        out = []
        try:
            if self.overlay is not None and self.sim is not None:
                cx, cy = self.sim.body.center
                half = self.overlay.size * 0.5
                out.append((float(cx - half), float(cy - half),
                            float(cx + half), float(cy + half)))
            tr = getattr(self.trail_overlay, "last_rect", None)
            if tr and tr[2] > 0 and tr[3] > 0:
                out.append((float(tr[0]), float(tr[1]),
                            float(tr[0] + tr[2]), float(tr[1] + tr[3])))
            for hwnd in self.ui_host.owned_hwnds():
                rc = RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                    out.append((float(rc.left), float(rc.top),
                                float(rc.right), float(rc.bottom)))
        except Exception:
            pass
        return out

    def _cur_blocked_rects(self):
        """own rects + configured exclusion regions (sampler masking)."""
        cfg_c = self.cfg.get("curiosity", {}) or {}
        excl = (cfg_c.get("exclusions") or {}).get("regions") or ()
        return self._cur_own_rects() + [tuple(r) for r in excl]

    def _cur_can_capture(self):
        """The sampler consults this every cycle — the 10 Hz tick owns
        the policy computation so the worker stays syscall-free."""
        return bool(self._capture_ok)

    def _on_ocr_crop(self, cid, w, h, bgra, origin):
        if self.ocr is not None:
            self.ocr.submit(cid, w, h, bgra, origin)

    def _sync_capture(self, can_capture, numbers):
        if self.sampler is not None:
            if can_capture and not self.sampler.running:
                self.sampler.start()
            elif not can_capture and self.sampler.running:
                self.sampler.stop()
        if self.ocr is not None:
            self.ocr.set_enabled(can_capture and numbers)

    def _curiosity_policy(self):
        """The capture gate, shared by the tick and the sampler's own
        per-cycle check. Returns (can_capture, numbers, covered, locked,
        game_live, fg_app)."""
        cfg_c = self.cfg.get("curiosity", {}) or {}
        enabled = bool(cfg_c.get("enabled", True))
        screen = cfg_c.get("screen") or {}
        watch = bool(screen.get("watch"))
        numbers = bool(screen.get("numbers"))
        in_games = bool(screen.get("in_games"))
        excl_apps = {str(a) for a in
                     (cfg_c.get("exclusions") or {}).get("apps") or ()}
        locked, covered = self._room.capture_pair()
        game = self._game_live()
        fg_app = None
        if enabled and not covered:
            try:
                from .difference.windows import read_foreground_app
                # exclusion gating only — the app id is never stored
                fg_app = read_foreground_app()
            except Exception:
                fg_app = None
        fg_excluded = fg_app is not None and fg_app in excl_apps
        can = bool(enabled and watch and not covered
                   and not fg_excluded and (in_games or not game))
        return can, numbers, covered, locked, game, fg_app

    def _tick_curiosity(self, now):
        if (self.curiosity is None and self.stardust is None) \
                or now < self._cur_next:
            return
        self._cur_next = now + 0.1                    # 10 Hz
        try:
            cfg_c = self.cfg.get("curiosity", {}) or {}
            enabled = bool(cfg_c.get("enabled", True)) \
                and self.curiosity is not None
            can, numbers, covered, locked, game, fg_app = \
                self._curiosity_policy()
            can = can and enabled
            self._capture_ok = can
            self._sync_capture(can, numbers)

            sd = self.stardust if self._sd_error_count < 5 else None
            # exclusions changed -> drop residue/constellations there
            excl = (cfg_c.get("exclusions") or {}).get("regions") or ()
            sig = tuple(sorted(tuple(float(v) for v in r)
                               for r in excl))
            if sig != self._excl_sig:
                self._excl_sig = sig
                if sd is not None:
                    try:
                        sd.clear_in(excl)
                    except Exception:
                        pass

            self._tick_stardust_activity(now)

            # stardust self-curiosity: a glance at its own residue —
            # expression only, never a DCE candidate
            if sd is not None:
                try:
                    suppress, _red = self._stardust_flags()
                    brain = getattr(self.sim, "brain", None)
                    if not suppress and not covered and brain is not None \
                            and not brain.busy_embodied():
                        pt = sd.self_target(
                            now, (float(self.sim.body.center[0]),
                                  float(self.sim.body.center[1])))
                        if pt is not None:
                            brain.attend(pt, 0.3, "glance", kind="self")
                            sd.burst("discovery", pt, 0.15, 1.0,
                                     kind="self")
                except Exception:
                    pass

            eng = self.curiosity
            if eng is None or not enabled:
                return

            # ------------------------------ inputs -----------------
            snap_sp = (self.spatial.latest
                       if self.spatial is not None else None)
            if snap_sp is not None:
                windows = [(w.left, w.top, w.right, w.bottom)
                           for w in snap_sp.windows]
                focused = ((snap_sp.focused.left, snap_sp.focused.top,
                            snap_sp.focused.right,
                            snap_sp.focused.bottom)
                           if snap_sp.focused is not None else None)
                if snap_sp is not self._cur_spatial and sd is not None:
                    try:
                        sd.update_anchors(windows)
                    except Exception:
                        pass
                self._cur_spatial = snap_sp
            else:
                windows, focused = (), None
            perc = self.sim.last_percept
            cursor = None if perc.cursor_pos is None else (
                float(perc.cursor_pos[0]), float(perc.cursor_pos[1]))
            cvel = (0.0, 0.0) if perc.cursor_vel is None else (
                float(perc.cursor_vel[0]), float(perc.cursor_vel[1]))
            frames = self.sampler.latest() \
                if self.sampler is not None else ()
            ocr_words = self.ocr.results() \
                if (self.ocr is not None and can and numbers) else ()
            brain = self.sim.brain
            if locked:
                bs = "locked"
            elif self.paused:
                bs = "paused"
            elif self.hidden:
                bs = "hidden"
            else:
                bs = brain.state.name.lower()
            events = eng.tick(
                now, cursor=cursor, cursor_vel=cvel,
                creature_pos=(float(self.sim.body.center[0]),
                              float(self.sim.body.center[1])),
                windows=windows, focused=focused,
                own_rects=self._cur_own_rects(),
                foreground_app=fg_app, brain_state=bs,
                brain_busy=brain.busy_embodied() or brain.exchange_open(),
                energy=float(brain.ctx.energy),
                user_idle_s=float(perc.user_idle_s),
                focus_mode=self.cfg.get("nest.quick_mode") == "focus",
                game_live=game, covered=covered,
                reduced_motion=self._stardust_flags()[1],
                frames=frames, ocr_words=ocr_words)
            # crops the engine wants OCR'd, rate-limited by the worker
            if can and numbers and self.sampler is not None:
                for rect in eng.ocr_requests():
                    self.sampler.request_crop(rect)
            self._route_curiosity_events(events, now)
            while brain.curiosity_done:
                _cid, outcome = brain.curiosity_done.popleft()
                eng.investigation_done(now, outcome)
            self._drain_curiosity_journal()
        except Exception:
            log.exception("Curiosity tick failed")

    def _tick_stardust_activity(self, now):
        """Drive the ambient activity palette: the director's emotion
        wins; otherwise brain state maps, else decay toward 0.3."""
        sd = self.stardust
        if sd is None or self._sd_error_count >= 5:
            return
        try:
            eng = self.curiosity
            emotion = eng.emotion if eng is not None else ""
            if emotion:
                self._sd_decay_emotion = emotion
                sd.set_activity(emotion, 1.0)
                return
            brain = getattr(self.sim, "brain", None)
            if brain is not None and brain.state.name == "REST":
                self._sd_decay_emotion = "rest"
                sd.set_activity("rest", 1.0)
            elif brain is not None and brain.state.name == "PERFORM" \
                    and float(self.sim.body.speed) > 600.0:
                self._sd_decay_emotion = "excitement"
                sd.set_activity("excitement", 1.0)
            else:
                # nothing asserted: the last mood lingers, fading to 0.3
                cur = float(getattr(sd, "activity_strength", 0.3))
                sd.set_activity(self._sd_decay_emotion,
                                max(0.3, cur * 0.985))
        except Exception:
            pass

    def _drain_curiosity_journal(self):
        eng = self.curiosity
        if eng is None or self.difference is None:
            return
        while eng.journal_out:
            entry = eng.journal_out.popleft()
            try:
                self.difference.journal_store.add(
                    entry, now=time.time(),
                    retention_days=int(
                        self.cfg.get("diffy.journal_days", 14)))
            except Exception:
                log.exception("curiosity journal write failed")

    def _route_curiosity_events(self, events, now):
        """One seam: curiosity events -> stardust expression + brain
        attention. Preview events touch stardust only — never the
        brain, never the journal."""
        from .curiosity import events as ev
        sd = self.stardust if self._sd_error_count < 5 else None
        brain = getattr(self.sim, "brain", None)
        center = (0.0, 0.0)
        if self.sim is not None:
            center = (float(self.sim.body.center[0]),
                      float(self.sim.body.center[1]))
        snap_sp = self._cur_spatial
        windows = [(w.left, w.top, w.right, w.bottom)
                   for w in snap_sp.windows] if snap_sp else ()
        for e in events or ():
            if e.preview or e.topic in (
                    ev.SELECTED, ev.BURST, ev.RESIDUE,
                    ev.CONSTELLATION, ev.EMOTION):
                self._route_stardust_event(e, sd, center, windows)
            elif e.topic == ev.IMPULSE and not e.preview:
                if brain is not None:
                    point = e.pos
                    if point is None and e.rect is not None:
                        point = ((e.rect[0] + e.rect[2]) * 0.5,
                                 (e.rect[1] + e.rect[3]) * 0.5)
                    if point is not None:
                        brain.attend(point, e.salience,
                                     mode=e.detail.get("mode", "glance"),
                                     kind=e.category, cid=e.cid)
            elif e.topic == ev.INVESTIGATE_END and not e.preview:
                # a real investigation that actually arrived — the
                # creature looked at the world and something was there.
                xp = getattr(self, "experience", None)
                if xp is not None and \
                        e.detail.get("outcome") in ("arrived", "done") and \
                        e.detail.get("mode") == "investigate" and \
                        float(e.confidence or 0.0) >= 0.4:
                    # wall-clock book, perf_counter event base —
                    # stamp at note time; routing delay is milliseconds
                    xp.note("discovery", time.time(),
                            refs={"category": str(e.category)[:24]}
                            if e.category else None)

    def _route_stardust_event(self, e, sd, center, windows):
        if sd is None:
            return
        from .curiosity import events as ev
        try:
            if e.topic == ev.SELECTED:
                # the perk-up beat — a small burst on the creature
                sd.burst(e.emotion or "investigation", center,
                         0.3 * e.salience, e.confidence,
                         preview=e.preview)
            elif e.topic == ev.BURST:
                pos = e.pos
                if pos is None and e.rect is not None:
                    pos = ((e.rect[0] + e.rect[2]) * 0.5,
                           (e.rect[1] + e.rect[3]) * 0.5)
                if pos is None:
                    pos = center
                d = float(np.hypot(pos[0] - center[0],
                                   pos[1] - center[1]))
                if d > 520.0:
                    # far targets read at the creature, 90 px toward it
                    pos = (center[0] + (pos[0] - center[0]) / d * 90.0,
                           center[1] + (pos[1] - center[1]) / d * 90.0)
                sd.burst(e.emotion or "wonder", pos, e.salience,
                         e.confidence, preview=e.preview)
            elif e.topic == ev.RESIDUE:
                if e.rect is None:
                    return
                cx = (e.rect[0] + e.rect[2]) * 0.5
                cy = (e.rect[1] + e.rect[3]) * 0.5
                anchor = None
                for w in windows:
                    if w[0] <= cx <= w[2] and w[1] <= cy <= w[3]:
                        anchor = w
                        break
                sd.residue(e.rect, e.emotion or "investigation",
                           e.salience, anchor=anchor)
            elif e.topic == ev.CONSTELLATION:
                pts = e.detail.get("points") or ()
                if pts:
                    sd.constellation(pts, e.detail.get("strengths"))
            elif e.topic == ev.EMOTION:
                if e.emotion:
                    self._sd_decay_emotion = e.emotion
                    sd.set_activity(e.emotion, 1.0)
        except Exception:
            self._sd_fault("event")

    # ------------------------------------------------------ gamecast
    def open_glasshouse(self, *, invention=None):
        if self.glasshouse is None or self._presentation_active():
            return
        if invention is None:
            self.glasshouse.open()
            return
        # The Den keeps no Glasshouse IDs. Show only permitted fragments
        # from the period that fed this design, never the newest by default.
        sources = next((i["sources"] for i in self.den_state()["inventions"]
                        if i["iid"] == invention), ())
        if "dream_woven" not in sources:
            return
        times = {inv.iid: inv.created.get("t", 0) for inv in self.den.stored_toy().inventions}
        end = times[invention]
        start = max((t for t in times.values() if t < end), default=0)
        self.glasshouse.open()
        self.glasshouse.show_dreams(start, end)

    def open_curiosity_inspector(self):
        if self.curiosity_inspector is not None:
            self.curiosity_inspector.open()

    def open_home_map(self):
        if self.home_inspector is not None:
            self.home_inspector.open()

    def open_debug(self):
        if self.debug_console is not None:
            self.debug_console.open()

    def debug_data(self) -> dict:
        """One merged, sanitized dict for the Debug Console — the UI
        never reaches into the engines. Every source sits behind its
        own guard so an absent or failed subsystem reports as
        unavailable instead of poisoning the page."""
        d = {"now": time.time(), "paused": bool(self.paused),
             "hidden": bool(self.hidden), "marks": bool(self.debug),
             "marks_on": bool(self.debug_marks),
             # nothing is actually drawn while asleep — report the live
             # on-screen set, not the last-computed one
             "reticles": ([dict(p) for p in
                           getattr(self._marks, "last_points", ())]
                          if self.debug_marks and not self.paused
                          and not self.hidden else [])}
        sim = self.sim
        d["sim_t"] = getattr(sim, "t", None)
        snap = {}
        if sim is not None:
            try:
                snap = sim.snapshot() or {}
            except Exception:
                snap = {}
        d["snap"] = snap

        body = getattr(sim, "body", None)
        perc = getattr(sim, "last_percept", None)
        d["perception"] = {
            "cursor": (None if perc is None or perc.cursor_pos is None
                       else (float(perc.cursor_pos[0]),
                             float(perc.cursor_pos[1]))),
            "cspeed": float(getattr(perc, "cursor_speed", 0.0) or 0.0),
            "dist": float(getattr(perc, "dist_cursor", 0.0) or 0.0),
            "idle": float(getattr(perc, "user_idle_s", 0.0) or 0.0),
            "contact": getattr(perc, "contact", "none"),
            "lmb": bool(getattr(perc, "lmb_down", False)),
            "sudden": bool(getattr(perc, "cursor_sudden", False)),
        }
        obs = getattr(self, "spatial", None)
        latest = getattr(obs, "latest", None)
        d["observer"] = {
            "enabled": bool(getattr(obs, "enabled", False)),
            "interval": float(getattr(obs, "interval", 0.0) or 0.0),
            "latest_age": (None if latest is None else
                           round(time.perf_counter() -
                                 float(getattr(latest, "t", 0.0)), 1)),
        }
        brain = getattr(sim, "brain", None)
        d["brain_x"] = {
            "t_state": float(getattr(brain, "t_state", 0.0) or 0.0),
            "t_since_maneuver": float(
                getattr(brain, "t_since_maneuver", 0.0) or 0.0),
            "attention_left": float(
                getattr(brain, "attention_left", 0.0) or 0.0),
            "energy_debt": float(
                getattr(brain, "energy_debt", 0.0) or 0.0),
            "busy": bool(brain is not None and brain.busy_embodied()),
            "exchange": bool(brain is not None and brain.exchange_open()),
            "waiting": bool(brain is not None and brain.waiting_for_line()),
            "events_pending": (0 if brain is None else
                               len(brain.events)),
            "events_posted": (0 if brain is None else
                              brain.events.posted_total),
            "utterances": (0 if brain is None else
                           len(brain.utterances)),
            "learning_events": (0 if brain is None else
                                len(brain.learning_events)),
            "curiosity_done": ([] if brain is None else
                               list(brain.curiosity_done)),
            "interest": (None if brain is None or
                         getattr(brain, "_interest", None) is None else {
                "point": (float(brain._interest["point"][0]),
                          float(brain._interest["point"][1])),
                "salience": float(brain._interest["salience"]),
                "kind": str(brain._interest.get("kind", "")),
                "age": float(brain.t - brain._interest.get("t", brain.t)),
            }),
            "history": ([] if brain is None else list(brain.history)),
            "log": ([] if brain is None else
                    [(round(float(t), 1), str(m))
                     for t, m in list(brain.log)[-14:]]),
        }
        try:
            m = self.frame_prof.metrics()
            m["fps_target"] = self._fps_target
            m["interpolate"] = bool(self._interpolate)
            m["viewport"] = getattr(self.overlay, "size", 0)
            d["perf"] = m
        except Exception:
            d["perf"] = {}
        room = {}
        try:
            r = self._room
            locked, covered = r.capture_pair()
            room = {
                "desk_hold": r.desk_hold() or "open",
                "social_hold": bool(r.social_hold()),
                "voice_answer": bool(r.voice_blocked(ambient=False)),
                "voice_ambient": bool(r.voice_blocked(ambient=True)),
                "ears": bool(r.ears_held()),
                "whisper": bool(r.whisper_held()),
                "gamecast": bool(r.gamecast_blocked()),
                "proactive": bool(r.proactive()),
                "locked": bool(locked), "covered": bool(covered),
            }
        except Exception:
            pass
        d["room"] = room
        d["subsystems"] = self._debug_subsystems()
        d["cfg"] = {
            "personality": self.cfg.get("behavior.personality", "natural"),
            "quick_mode": self.cfg.get("nest.quick_mode", "roam"),
            "motion_style": self.cfg.get("motion.style", "expressive"),
            "ilevel": self.cfg.get("interaction.level", "playful"),
            "theme": getattr(getattr(self, "raster", None), "theme_name", self.cfg.get("render.theme", "cosmos")),
            "fps": self._fps_target,
            "monitor": self.cfg.get("platform.monitor", 0),
        }
        return d

    def _debug_subsystems(self) -> list:
        """Fixed-order status rows for the console's subsystem table.
        `present` marks the object existing at all; `status`/`detail`
        stay short and honest — never raw payloads."""
        app = self
        rows = []

        def row(rid, label, present, status, detail="", dot=""):
            rows.append({"id": rid, "label": label,
                         "present": bool(present), "status": status,
                         "detail": detail, "dot": dot})

        te = app.trail_engine
        te_err = app._trail_error_count >= 5
        row("trails", "Trails", te is not None,
            ("error" if te_err else
             "on" if te is not None and te.enabled else "off"),
            (f"{te.profiler.effective_tier}"
             if te is not None and te.enabled else ""))
        sd = app.stardust
        sd_err = app._sd_error_count >= 5
        sd_live = (sd is not None
                   and getattr(sd, "_live", np.zeros(0)).any())
        row("stardust", "Stardust", sd is not None,
            ("error" if sd_err else
             "off" if sd is None else
             "live" if sd_live else "idle"))
        cur = app.curiosity
        cur_detail = ""
        if cur is not None:
            try:
                cur_detail = cur.status()
            except Exception:
                cur_detail = ""
        row("curiosity", "Curiosity", cur is not None,
            "live" if cur is not None else "off", cur_detail)
        row("sampler", "Screen sampler", app.sampler is not None,
            "on" if getattr(app, "_capture_ok", False) else "held")
        row("ocr", "OCR", app.ocr is not None,
            "on" if app.ocr is not None else "off")
        row("home", "Home map", app.home is not None,
            "live" if app.home is not None else "off")
        row("glass", "Glass", getattr(app.sim, "glass", None) is not None,
            "live" if getattr(app.sim, "glass", None) is not None
            else "off")
        v = app.voice
        vs = {}
        if v is not None:
            try:
                vs = v.voice_state() or {}
            except Exception:
                vs = {}
        row("voice", "Voice", v is not None,
            ("on" if v is not None and
             getattr(v, "enabled", False) else "off"),
            ("active" if vs.get("active") else ""))
        e = app.ears
        row("ears", "Ears", e is not None,
            ("on" if e is not None and
             getattr(e, "enabled", False) else "off"))
        mu = app.music
        row("music", "Music ear", mu is not None,
            ("on" if mu is not None and
             getattr(mu, "enabled", False) else "off"))
        row("mind", "Mind", app.mind is not None,
            "live" if app.mind is not None else "off")
        row("difference", "Difference", app.difference is not None,
            "live" if app.difference is not None else "off")
        row("learning", "Learning", app.learning is not None,
            "live" if app.learning is not None else "off")
        g = app.games
        row("games", "Games", g is not None,
            ("commentating" if g is not None and
             getattr(g, "covers_game", lambda: False)() else
             ("live" if g is not None else "off")))
        row("awareness", "Awareness", app.awareness is not None,
            "live" if app.awareness is not None else "off")
        row("marks", "Focus reticles", True,
            ("error" if app._dm_error_count >= 5 else
             "on" if app.debug_marks else "off"),
            f"{len(getattr(app._marks, 'last_points', []))} marks")
        return rows

    def debug_action(self, name: str, arg=None) -> dict:
        """Debug Console actions — each one rides a real creature path
        (event bus, percept flags, state transitions) rather than
        poking internals sideways. Every action is guarded; the answer
        is always a status dict the console can show."""
        try:
            if name == "marks":
                return {"ok": True, "msg": f"sprite marks "
                        f"{'on' if self.set_debug() else 'off'}"}
            if name == "reticles":
                return {"ok": True, "msg": f"reticles "
                        f"{'on' if self.set_debug_marks() else 'off'}"}
            if name == "debug_mode":
                return {"ok": True, "msg": f"debug mode "
                        f"{'on' if self.set_debug_mode() else 'off'}"}
            if name == "stardust":
                self.stardust_preview(arg or "wonder")
                return {"ok": True, "msg": f"stardust:{arg or 'wonder'}"}
            if name == "clear_trails":
                self._on_clear_trails()
                return {"ok": True, "msg": "trails cleared"}
            sim = self.sim
            if sim is None:
                return {"ok": False, "msg": "no sim"}
            brain = sim.brain
            if name == "poke":
                from .sim.events import PRI_TOUCH
                brain.events.post("poke", sim.t, pos=sim.body.center,
                                  source="debug", priority=PRI_TOUCH,
                                  ttl=0.8)
                return {"ok": True, "msg": "poke posted"}
            if name == "startle":
                sim.last_percept.cursor_sudden = True
                return {"ok": True, "msg": "startle flagged"}
            if name == "attend":
                pt = sim.last_percept.cursor_pos
                if pt is None:
                    pt = sim.body.center + np.array([120.0, -80.0])
                ok = brain.attend(pt, 0.9, "study")
                return {"ok": bool(ok),
                        "msg": "studying" if ok else "attend refused"}
            if name == "hear":
                ok = brain.hear(arg or "clap", 0.8,
                                pos=sim.last_percept.cursor_pos)
                return {"ok": bool(ok),
                        "msg": f"heard:{arg or 'clap'}"
                        if ok else "hearing refused"}
            if name == "rest":
                from .sim.brain import State
                brain._enter(State.REST)
                return {"ok": True, "msg": "resting"}
            if name == "wake":
                from .sim.brain import State
                brain._enter(State.WANDER)
                return {"ok": True, "msg": "wandering"}
            if name == "maneuver":
                from .sim import steering as st
                from .sim.brain import State
                if arg not in st.REGISTRY:
                    return {"ok": False, "msg": f"unknown maneuver:{arg}"}
                kw = {"scale": brain.p.size_scale}
                if arg == "peek" and \
                        sim.last_percept.cursor_pos is not None:
                    kw["at"] = sim.last_percept.cursor_pos
                m = st.REGISTRY[arg](sim.body.center, self._debug_rng,
                                     brain.region, **kw)
                brain._enter(State.PERFORM, maneuver=m, source="debug")
                return {"ok": True, "msg": f"maneuver:{arg}"}
            if name == "refill_energy":
                brain.ctx.energy = 1.0
                return {"ok": True, "msg": "energy=1.0"}
            if name == "reset_habituation":
                brain.ctx.habit_exp.clear()
                return {"ok": True, "msg": "habituation cleared"}
            if name == "speak":
                brain.utterances.append(
                    {"kind": arg or "coo", "tempo": 1.0,
                     "ambient": False})
                return {"ok": True, "msg": f"speak:{arg or 'coo'}"}
            if name == "clear_glass":
                sim.glass.clear()
                return {"ok": True, "msg": "glass cleared"}
            return {"ok": False, "msg": f"unknown action:{name}"}
        except Exception as e:
            return {"ok": False, "msg": f"{name} failed: {e}"}

    def home_data(self) -> dict:
        """One merged dict for the Home Map page — the UI never
        touches the map. Everything here is already kind/cell/fond —
        no coordinates exist at this layer to leak."""
        data = {"windows_opt_in": bool(
            self.cfg.get("home.windows_opt_in", False))}
        home = self.home
        if home is not None:
            try:
                data.update(home.describe())
            except Exception:
                log.exception("home describe failed")
        try:
            ctx = self.sim.brain.ctx
            data["warmth"] = round(float(ctx.home_warmth), 4)
        except Exception:
            pass
        return data

    def curiosity_inspector_data(self) -> dict:
        """One merged dict for the Curiosity Inspector — the UI never
        touches engines directly. Privacy: every source row is already
        geometry/kinds/ratios; no screen text or raw values exist at
        this layer."""
        data = {}
        eng = self.curiosity
        if eng is not None:
            try:
                data.update(eng.inspector())
            except Exception:
                log.exception("curiosity inspector read failed")
        sd = self.stardust
        if sd is not None:
            try:
                data["stardust"] = sd.stats()
            except Exception:
                data["stardust"] = {}
        smp = self.sampler
        if smp is not None:
            try:
                data["sampler"] = smp.stats()
            except Exception:
                data["sampler"] = {}
        ocr = self.ocr
        if ocr is not None:
            try:
                data["ocr"] = ocr.stats()
            except Exception:
                data["ocr"] = {}
        cur = self.cfg.get("curiosity", {})
        data["persist"] = bool(
            isinstance(cur, dict) and cur.get("persist"))
        return data

    def _learning_changed(self):
        """Withdraw old recall immediately, including a reply in flight."""
        if self.mind is not None:
            self.mind.forget_context(separate=True)
        self._bump()

    def _record_dreams(self):
        learning = self.learning
        if learning is None or not hasattr(learning, "take_dreams"):
            return
        stamps = learning.take_dreams()
        book = self.experience
        if not stamps or book is None or not book.enabled:
            return
        from .creature.profile import permitted_kind
        if not permitted_kind("dream_woven", self.cfg):
            return
        # The book independently checks its permissions. This can be the
        # very first tick, before the brain's normal experience drain.
        book.set_permissions({**book.permissions,
                              "learning.enabled": bool(self.cfg.get("learning.enabled", False))})
        for stamp in stamps:
            book.note("dream_woven", stamp)
        book.flush()
        self._bump()

    def _purge_learning_echoes(self):
        """Recall may have reached chat; clear its derivatives before forgetting."""
        mind = getattr(self, "mind", None)
        if mind is not None:
            mind.forget_context()
            mind.store.clear_history()
            mind._touch()
        glass = getattr(getattr(self, "sim", None), "glass", None)
        if glass is not None:
            glass.clear()

    def _drain_experience(self):
        """Move the brain's autobiographical moments into the book.

        Runs in the live branch only — a hidden/paused creature is not
        living moments worth remembering. Permission inheritance is
        refreshed every drain: gates that close mid-session close for
        the very next moment. Fault-guarded like every feed seam: a
        memory must never hurt the creature."""
        xp = self.experience
        brain = getattr(getattr(self, "sim", None), "brain", None)
        if xp is None or brain is None:
            return
        try:
            xp.set_permissions({
                "curiosity.enabled": bool(
                    self.cfg.get("curiosity.enabled", True)),
                "learning.enabled": bool(
                    self.cfg.get("learning.enabled", False)),
                "games.enabled": bool(
                    self.cfg.get("games.enabled", False)),
                "diffy.permissions.app_activity": bool(
                    self.cfg.get("diffy.permissions.app_activity", False)),
            })
            from .experience.model import normalize_contour
            wall = time.time()
            sim_t = float(self.sim.t)
            while brain.experience_events:
                kind, stamp, motif = brain.experience_events.popleft()
                try:
                    t_wall = wall - max(0.0, sim_t - float(stamp))
                except (TypeError, ValueError):
                    t_wall = wall
                refs = {}
                if motif is not None:
                    pts = normalize_contour(motif)
                    if pts is not None:
                        key = xp.note_motif(pts, t_wall)
                        if key is not None:
                            refs["motif"] = key
                xp.note(kind, t_wall, refs=refs)
            # the bond thresholds — each level feeds once, ever. Decay
            # and re-crossing is weather; the first deepening is history.
            home = getattr(self, "home", None)
            if home is not None and self._xp_bond_peak < 4:
                try:
                    score = home.bond_score()
                    level = (4 if score >= 1.0 else 3 if score >= 0.75
                             else 2 if score >= 0.5 else
                             1 if score >= 0.25 else 0)
                    if level > self._xp_bond_peak:
                        self._xp_bond_peak = level
                        xp.note("bond_deepened", wall, refs={"level": level})
                except Exception:
                    pass
            # freshness bookkeeping LAST — a fault here must never
            # starve the feeding above. A landed moment (from any feed)
            # bumps the version so an open ledger repaints.
            try:
                if getattr(self, "_xp_seen_id", 0) and \
                        xp._next_id != self._xp_seen_id:
                    self._bump()
                    # development is live: the drift layer reads counts,
                    # so a landed moment reshapes temperament at once.
                    # Moments are rare by design — this rebuild costs
                    # what a settings change costs, a few times a day.
                    if self.sim is not None:
                        p_new = self._build_params()
                        self.sim.p = self.sim.brain.p = p_new
                self._xp_seen_id = xp._next_id
            except Exception:
                pass
        except Exception:
            pass

    def _tick_learning(self, now):
        learning = getattr(self, "learning", None)
        if learning is None or now < getattr(self, "_learning_next", 0.0):
            return
        self._learning_next = now + 0.5
        learning.poll()
        self._record_dreams()
        policy = learning.settings()
        brain = self.sim.brain
        capture = policy["enabled"] and not policy["paused"] and policy["sources"]["interaction"]
        brain.learning_capture = capture
        while brain.learning_events:
            eid, kind, stamp = brain.learning_events.popleft()
            if capture:
                learning.interaction(kind, eid, time.time() - max(0, self.sim.t - stamp))
        try:
            from .platform_win.monitors import _exclusive_fullscreen, _session_locked
            from .platform_win.nest_window import reduced_motion
            from .difference.model import in_quiet_hours
            pref = self.cfg.get("nest.reduce_motion", "auto")
            reduced = pref == "on" or (pref == "auto" and reduced_motion())
            blocked = (self.hidden or self.paused or self.cfg.get("mind.quiet")
                or self.cfg.get("nest.quick_mode") == "focus" or self._keeping_space()
                or self._game_live() or brain.exchange_open()
                or (self.chat is not None and self.chat.is_open)
                or _session_locked() or _exclusive_fullscreen()
                or in_quiet_hours(int(self.cfg.get("mind.quiet_start", 22)),
                    int(self.cfg.get("mind.quiet_end", 9)), time.localtime().tm_hour))
        except Exception:
            blocked, reduced = True, True
        bridge = getattr(self.sim, "mind_bridge", None)
        event = learning.take_event(blocked=blocked or reduced)
        if blocked:
            if getattr(self, "_learning_expressing", False) and bridge is not None:
                bridge.cancel()
            self._learning_expressing = False
            return
        if event and bridge is not None and now - getattr(self, "_learning_last_expression", -100) >= 12:
            from .mind.contracts import AnimationIntent
            intents = {"discovery_created": AnimationIntent.CURIOUS_HOVER,
                "hypothesis_confirmed": AnimationIntent.HAPPY_HOP,
                "belief_corrected": AnimationIntent.THOUGHTFUL_IDLE,
                "dream_motif_ready": AnimationIntent.SLEEPY_DRIFT}
            intent = intents.get(event["kind"])
            if intent is not None:
                self._learning_expressing = bridge.request(intent, now, priority=0)
                self._learning_last_expression = now
                if self._learning_expressing:
                    categories = {"discovery_created": "learning_discovery",
                        "hypothesis_confirmed": "learning_confirmed", "belief_corrected": "learning_correction",
                        "dream_motif_ready": "learning_dream"}
                    if event["kind"] == "dream_motif_ready":
                        # a dream presses as a true constellation — the
                        # little sky it imagined — and coos soft asleep
                        self.sim.glass.press_constellation(
                            self.sim.body.center, self.sim.t,
                            fact="Inspect this dream constellation in the Glasshouse.",
                            signature="learning:" + event["id"])
                        if self.voice is not None:
                            brain.utterances.append(
                                {"kind": "coo", "tempo": 0.85,
                                 "ambient": True})
                    else:
                        self.sim.glass.press_difference(category=categories[event["kind"]],
                            action="express", score=0.5, fact="Inspect this learning event in the Glasshouse.",
                            signature="learning:" + event["id"], pos=self.sim.body.center, t=self.sim.t)
        question = learning.ready_question()
        if (question and self.chat is not None
                and not self._presentation_active()
                and question["id"] != getattr(self, "_learning_question", None)):
            self._learning_question = question["id"]
            text = ("I have a little theory to check. It is waiting in the Glasshouse Journal."
                    if policy["streaming_safe"] else question["text"])
            self.chat.show_aside(text,
                on_dismiss=lambda i=question["id"]: learning.submit("question_response", ident=i, action="dismiss"),
                on_silence=lambda: self._disable_learning_questions())
            learning.submit("question_response", ident=question["id"], action="shown")
        if (policy["dreams"] and brain.state.name == "REST" and
                now >= getattr(self, "_learning_next_dream", 0)):
            self._learning_next_dream = now + 600
            learning.submit("dream")

    def _disable_learning_questions(self):
        self.cfg.set("learning.curiosity", "off")
        self.cfg.save()
        if self.learning is not None:
            self.learning.sync_policy()

    def _tick_games(self, now):
        if self.games is None or now < getattr(self, "_games_next", 0.0):
            return
        self._games_next = now + 0.5
        try:
            if not self.cfg.get("games.enabled", False):
                self.games.tick(now, None, blocked=True)
                return
            perms = self.cfg.get("diffy.permissions") or {}
            if not perms.get("app_activity"):
                self.games.tick(now, None, blocked=True)
                self.games.status_text = \
                    "Game mode needs the Application in front permission."
                return
            # The engine's observation is the app's — one sensor, one
            # permission. A paused awareness stops detection entirely.
            app_id = None
            if self.difference is not None and not self.cfg.get("diffy.paused"):
                app_id = self.difference.session.get("current_app")
            # A finished model line (or its fallback) is delivered before
            # new moments are considered.
            if self._gamecast_pending is not None and self.mind is not None:
                line = self.mind.take_gamecast()
                if line:
                    self._speak_gamecast(line, self._gamecast_pending,
                                         model_line=True)
                    self._gamecast_pending = None
                elif getattr(self.mind, "gamecast_failed", False):
                    self.mind.gamecast_failed = False
                    self._speak_gamecast(
                        self.games.fallback_line(self._gamecast_pending),
                        self._gamecast_pending, model_line=False)
                    self._gamecast_pending = None
            live = bool(self.games.covers_game())
            if live and not getattr(self, "_xp_game_live", False):
                self._xp_game_since = time.time()
            elif not live and getattr(self, "_xp_game_live", False):
                xp = getattr(self, "experience", None)
                since = getattr(self, "_xp_game_since", 0.0)
                if xp is not None and since > 0.0 and \
                        time.time() - since >= 600.0:
                    xp.note("game_session", time.time(),
                            refs={"minutes": round(
                                (time.time() - since) / 60.0, 1)})
                self._xp_game_since = 0.0
            self._xp_game_live = live
            blocked = self._gamecast_blocked() \
                or self._gamecast_pending is not None
            moment = self.games.tick(now, app_id, blocked=blocked)
            if moment is None:
                return
            if self.mind is not None and self.mind.commentate(
                    self.games.build_prompt(moment),
                    brief=self.games.brief()):
                self._gamecast_pending = moment
            else:
                self._speak_gamecast(
                    self.games.fallback_line(moment), moment,
                    model_line=False)
        except Exception:
            log.exception("Game commentary tick failed")

    def _gamecast_blocked(self):
        """Everything that should hold a commentary line.

        A full-screen window only blocks when it is *not* the game being
        commentated — the game covering its monitor is the whole point.
        """
        return self._room.gamecast_blocked()

    def _speak_gamecast(self, text, moment, *, model_line):
        text = (text or "").strip()[:600]
        if not text or self.cfg.get("mind.quiet"):
            return
        if not model_line and moment is not None:
            bridge = getattr(self.sim, "mind_bridge", None) \
                if self.sim is not None else None
            if bridge is not None:
                from .mind.mood import MOOD_GESTURES
                gesture = MOOD_GESTURES.get(getattr(moment, "mood", ""))
                if gesture is not None:
                    bridge.request(gesture, time.perf_counter(), priority=1)
        if self.voice is not None:
            self.voice.say(
                "murmur",
                blocked=self._voice_blocked(ambient=False),
                # The murmur IS the gamecast channel — it doesn't hold
                # for the game it belongs to.
                ambient_blocked=self._voice_blocked(ambient=True,
                                                  game=False))
        # Live match lines ride the click-through HUD ticker pinned to
        # the game screen — nothing anchors to the creature and nothing
        # waits for a click mid-fight. Outside a match (lobby, client,
        # or the HUD opted out) the interactive aside still applies.
        hud = (self.game_tips is not None
               and self.games is not None
               and self.games.phase == "match"
               and bool(self.cfg.get("games.hud", True)))
        if hud:
            self.game_tips.show(
                text, priority=getattr(moment, "priority", 0))
        elif self.chat is not None and not self.chat.is_open:
            self.chat.show_aside(
                text,
                on_dismiss=self.games.note_dismiss,
                on_silence=self._silence_companion)
        self._journal_gamecast(text, moment)

    def _journal_gamecast(self, text, moment):
        """A spoken commentary line belongs in the journal the person can open."""
        if not self.cfg.get("diffy.journal_enabled"):
            return
        journal = getattr(getattr(self, "difference", None),
                          "journal_store", None)
        if journal is None:
            return
        try:
            days = int(self.cfg.get("diffy.journal_days", 14) or 14)
        except (TypeError, ValueError):
            days = 14
        evidence = {}
        if moment is not None:
            evidence = {"kind": moment.kind}
            if moment.game_time:
                evidence["game_time"] = int(moment.game_time)
            game = getattr(self.games, "game", None)
            if game is not None:
                evidence["game"] = game.label
        try:
            journal.add({
                "category": "gamecast",
                "observation": getattr(moment, "text", "") or text,
                "what_changed": "A game moment was worth a line.",
                "confidence": "High",
                "commentary": text,
                "action": "Remark",
                "source": "Game commentary",
                "kind": "observed",
                "evidence": evidence,
            }, now=time.time(), retention_days=days)
        except Exception:
            log.exception("Could not keep a gamecast in the journal")

    def set_game_setting(self, key, value):
        if key not in ("enabled", "live_data", "hud", "chatty"):
            return False
        self.cfg.set("games." + key, value)
        from .games.settings import normalize_games
        self.cfg.data["games"] = normalize_games(self.cfg.data.get("games"))
        self.cfg.save()
        self._bump()
        return self.cfg.get("games." + key)

    _INITIATIVE_GATES = (
        "Initiative is off.",
        "Quiet mode is holding messages.",
        "Choose a model before Dïffy can start a message.",
        "A full-screen app or quiet time is holding messages.",
        "Initiative is on.",
    )

    def _note_initiative_gate(self):
        """Keep the visible status honest while a thought is still waiting."""
        mind = self.mind
        status = mind.initiative_status
        if status not in self._INITIATIVE_GATES and not str(status).startswith("Initiative is on"):
            return
        if not self.cfg.get("mind.proactive"):
            text = "Initiative is off."
        elif self.cfg.get("mind.quiet") or mind.scheduler.silenced:
            text = "Quiet mode is holding messages."
        elif not self.cfg.get("mind.model"):
            text = "Choose a model before Dïffy can start a message."
        else:
            from .platform_win.mind_attention import proactive_blocked
            if proactive_blocked():
                text = "A full-screen app or quiet time is holding messages."
            else:
                minutes = int(getattr(mind.scheduler, "gap_minutes", 0) or self.cfg.get("mind.proactive_minutes", 5) or 5)
                if self.cfg.get("mind.proactive_auto", True):
                    text = f"Initiative is on. Auto pace, about {minutes} minutes."
                else:
                    text = f"Initiative is on. Every {minutes} minutes."
        if text != mind.initiative_status:
            log.info("initiative: %s", text)
            mind.initiative_status = text

    def _initiative_activity(self) -> dict:
        """Mouse idle and recent foreground changes. No keystrokes, no titles."""
        idle_s = 0.0
        try:
            idle_s = float(idle_seconds())
        except Exception:
            idle_s = 0.0
        speed = 0.0
        percept = getattr(getattr(self, "sim", None), "last_percept", None)
        if percept is not None:
            try:
                speed = float(getattr(percept, "cursor_speed", 0.0) or 0.0)
            except (TypeError, ValueError):
                speed = 0.0
        switches = 0
        diff = getattr(self, "difference", None)
        if diff is not None and self.cfg.get("diffy.permissions.app_activity"):
            try:
                now = float(diff.clock())
                switches = sum(1 for stamp in diff.switches if now - 120.0 <= float(stamp) <= now)
            except Exception:
                switches = 0
        return {"idle_s": idle_s, "mouse_speed": speed, "switches": switches}

    def _remember_initiative(self, line: str):
        """A spoken initiative belongs in the journal the person can open."""
        if not line or not self.cfg.get("diffy.journal_enabled"):
            return
        journal = getattr(getattr(self, "difference", None), "journal_store", None)
        if journal is None:
            return
        try:
            days = int(self.cfg.get("diffy.journal_days", 14) or 14)
        except (TypeError, ValueError):
            days = 14
        try:
            journal.add({
                "category": "initiative",
                "observation": line,
                "what_changed": "Dïffy chose to speak.",
                "confidence": "High",
                "commentary": "",
                "action": "Remark",
                "source": "Local initiative",
                "kind": "observed",
                "evidence": {},
            }, now=time.time(), retention_days=days)
        except Exception:
            log.exception("Could not keep an initiative in the journal")

    def _silence_companion(self):
        self.cfg.set("mind.quiet", True)
        self.cfg.set("diffy.speech", False)
        self.cfg.save()
        self._bump()
        if self.mind is not None:
            self.mind.scheduler.silenced = True

    def _maybe_onboard(self):
        if self._presentation_active() or self.cfg.get("diffy.onboarded"):
            return
        from .ui.onboarding import Onboarding
        self.onboarding = Onboarding(self)
        self.ui_host.register(self.onboarding)
        self.onboarding.open_window()

    def apply_onboarding(self, choice, permissions=None):
        self.cfg.set("diffy.onboarded", True)
        if choice == "conversation":
            self.cfg.set("mind.enabled", True)
        elif choice == "awareness":
            selected = permissions or {}
            self.cfg.set("diffy.permissions", {
                "app_activity": bool(selected.get("app_activity")),
                "idle_state": bool(selected.get("idle_state")),
            })
            self.cfg.set("diffy.journal_enabled", bool(selected.get("journal")))
            self.cfg.set("diffy.speech", bool(selected.get("speech")))
        self.cfg.save()
        self._bump()

    def set_permission(self, name, on):
        if name not in ("app_activity", "idle_state"):
            return False
        perms = dict(self.cfg.get("diffy.permissions") or {})
        perms[name] = bool(on)
        self.cfg.set("diffy.permissions", perms)
        learning = getattr(self, "learning", None)
        if learning is not None:
            learning.sync_policy()
        if not on and self.difference is not None:
            self.difference.clear_history()
        if not on and getattr(self, "mind", None) is not None:
            self.mind.forget_context(separate=True)
        self.cfg.save()
        self._bump()
        return True

    def set_diffy(self, key, value):
        allowed = {
            "speech", "journal_enabled", "paused", "commentary", "intrusion",
            "reaction", "journal_days", "onboarded", "share_observations_remote",
            "glass", "home",
        }
        if key not in allowed:
            return False
        self.cfg.set("diffy." + key, value)
        from .difference.settings import normalize_diffy
        self.cfg.data["diffy"] = normalize_diffy(self.cfg.data.get("diffy"))
        self.cfg.save()
        if ((key in ("share_observations_remote", "journal_enabled") and not value)
                or (key == "paused" and value)):
            if getattr(self, "mind", None) is not None:
                self.mind.forget_context(separate=True)
        if key == "glass":
            glass = getattr(getattr(self, "sim", None), "glass", None)
            if glass is not None:
                glass.enabled = bool(self.cfg.get("diffy.glass"))
        if key == "home" and self.home is not None:
            self.home.enabled = bool(self.cfg.get("home.enabled", True)) and \
                bool(self.cfg.get("diffy.home", True))
        self._bump()
        return self.cfg.get("diffy." + key)

    # --------------------------------------------- curiosity / stardust
    def set_curiosity(self, key, value, persist: bool = True):
        """Write one curiosity knob — dotted subkeys like
        "weights.novelty" or "screen.watch" — normalized, persisted.
        Any personality knob (not enabled/learning/persist/journal/
        screen.*/exclusions) marks the preset custom. persist=False is
        the slider-preview path: the live settings dict updates (the
        engine reads it every tick) but nothing hits disk until the
        commit call."""
        from .curiosity.settings import normalize_curiosity
        cur = normalize_curiosity(self.cfg.get("curiosity"))
        parts = str(key).split(".")
        node = cur
        for p in parts[:-1]:
            node = node.get(p)
            if not isinstance(node, dict):
                return False
        leaf = parts[-1]
        if leaf not in node:
            return False
        node[leaf] = value
        cur = normalize_curiosity(cur)
        if parts[0] not in ("enabled", "learning", "persist", "journal",
                            "screen", "exclusions", "preset", "schema"):
            cur["preset"] = "custom"
        self.cfg.data["curiosity"] = cur
        if key == "enabled" and not value and getattr(self, "mind", None) is not None:
            self.mind.forget_context(separate=True)
        if persist:
            self.cfg.save()
        self._bump()
        out = cur
        for p in parts:
            out = out.get(p) if isinstance(out, dict) else None
        return out

    def apply_curiosity_preset(self, name):
        from .curiosity.settings import apply_curiosity_preset as _ap
        cur = _ap(self.cfg.get("curiosity"), str(name))
        if cur.get("preset") != str(name):
            return False
        self.cfg.data["curiosity"] = cur
        self.cfg.save()
        self._bump()
        return True

    def set_stardust(self, key, value, persist: bool = True):
        """Write one stardust knob — dotted ("palettes.wonder",
        "quality"), normalized, persisted. persist=False previews live
        without a disk write (slider drag); the commit call persists."""
        from .stardust.settings import normalize_stardust
        cur = normalize_stardust(self.cfg.get("stardust"))
        parts = str(key).split(".")
        node = cur
        for p in parts[:-1]:
            node = node.get(p)
            if not isinstance(node, dict):
                return False
        leaf = parts[-1]
        # palette names may be new keys; every other knob must exist
        if leaf not in node and parts[0] != "palettes":
            return False
        node[leaf] = value
        cur = normalize_stardust(cur)
        self.cfg.data["stardust"] = cur
        if persist:
            self.cfg.save()
        self._bump()
        out = cur
        for p in parts:
            out = out.get(p) if isinstance(out, dict) else None
        return out

    def set_home(self, key, value, persist: bool = True):
        """Write one home knob — enabled | persist | windows_opt_in |
        fondness — normalized and persisted. The live map picks it up
        immediately; persist=False previews without a disk write."""
        if key not in ("enabled", "persist", "windows_opt_in", "fondness"):
            return False
        self.cfg.set("home." + key, bool(value))
        from .sim.home import normalize_home
        self.cfg.data["home"] = normalize_home(self.cfg.data.get("home"))
        if persist:
            self.cfg.save()
        home = self.home
        if home is not None:
            if key == "enabled":
                home.enabled = bool(self.cfg.get("home.enabled", True)) and \
                    bool(self.cfg.get("diffy.home", True))
            elif key == "persist":
                home.persist = bool(self.cfg.get("home.persist", True))
            elif key == "fondness":
                home.fondness = bool(self.cfg.get("home.fondness", True))
            # windows_opt_in is read at feed time — nothing to push
        self._bump()
        return self.cfg.get("home." + key)

    def set_experience(self, key, value, persist: bool = True):
        """Write one experience knob — enabled | persist — normalized
        and persisted. The live book picks it up immediately."""
        if key not in ("enabled", "persist"):
            return False
        if not value:
            if getattr(self, "_visit_phase", "idle") != "idle":
                self.end_playdate()
            if getattr(self, "_friends", None) is not None:
                self._release_friends()
        self.cfg.set("experience." + key, bool(value))
        from .experience.settings import normalize_experience
        self.cfg.data["experience"] = normalize_experience(
            self.cfg.data.get("experience"))
        if persist:
            self.cfg.save()
        xp = self.experience
        if xp is not None:
            if key == "enabled":
                xp.enabled = bool(self.cfg.get("experience.enabled", True))
            elif key == "persist":
                xp.persist = bool(self.cfg.get("experience.persist", True))
        if key == "enabled" and not value:
            if getattr(self, "learning", None) is not None:
                self.learning.separate_book()
            if getattr(self, "mind", None) is not None:
                self.mind.forget_context(separate=True)
        self._bump()
        return self.cfg.get("experience." + key)

    def forget_experience(self):
        """Total erasure in one call — entries, counts, motifs, file.
        The bond-peak tracker goes with it: a forgotten life may be
        lived again from the beginning."""
        if getattr(self.cfg, "path", None) and not self._erase_friends():
            return False
        if self.experience is not None:
            try:
                self.experience.forget()
            except Exception:
                pass
        self._xp_bond_peak = 0
        try:
            rt = getattr(self, "den", None)
            if rt is None and getattr(self.cfg, "path", None):
                # An owner can erase the book with the room switched off.
                path = os.path.join(os.path.dirname(self.cfg.path), "den.json")
                if os.path.isfile(path):
                    from .den.runtime import DenRuntime
                    from .den.store import DenStore
                    rt = DenRuntime(DenStore(path))
            if rt is not None:
                rt.forget_inspiration()
        except Exception:
            log.exception("could not detach Den objects from the old book")
        if getattr(self, "learning", None) is not None:
            self.learning.separate_book()
        if getattr(self, "mind", None) is not None:
            self.mind.forget_context(separate=True)
        self._bump()
        return True

    def experience_data(self):
        """Inspectable experience state for the Nest — describe() plus
        the live gates. Degrades honestly when the book is absent."""
        data = {"available": False,
                "enabled": bool(self.cfg.get("experience.enabled", True)),
                "persist": bool(self.cfg.get("experience.persist", True))}
        xp = self.experience
        if xp is not None:
            try:
                data.update(xp.describe())
                data["available"] = True
                data["stats"] = xp.stats()
            except Exception:
                pass
        return data

    def reset_drift(self):
        """Re-zero individuality without erasing memory — the creature
        keeps its whole life and starts developing from here. Params
        rebuild immediately so the configured personality shows."""
        xp = self.experience
        if xp is not None:
            try:
                xp.reset_drift()
                xp.flush()
            except Exception:
                pass
        try:
            if self.sim is not None:
                p_new = self._build_params()
                self.sim.p = self.sim.brain.p = p_new
        except Exception:
            pass
        self._bump()
        return True

    def drift_data(self):
        """Inspectable individuality rows for the Trust ledger."""
        xp = self.experience
        if xp is None:
            return {"available": False, "rows": {}}
        try:
            return {"available": True, "rows": xp.drift_rows()}
        except Exception:
            return {"available": False, "rows": {}}

    def creature_data(self):
        """Inspectable identity state for the Nest — who this one is."""
        c = self.creature
        if c is None:
            return {"available": False, "adopted": False,
                    "species": None, "name": "Dïffy"}
        try:
            data = c.describe()
            data["available"] = True
            return data
        except Exception:
            return {"available": False, "adopted": False,
                    "species": None, "name": "Dïffy"}

    def pause_home(self, paused: bool = True):
        """Session hold on the home map — notes, ticks, and reads all
        quiet until released. A runtime flag, never persisted."""
        if self.home is not None:
            self.home.paused = bool(paused)
        return bool(paused)

    def forget_home(self):
        """Total erasure in one call — live anchors, the day log, the
        bond, and the file. The session haunt buffer goes with it."""
        if self.home is not None:
            try:
                self.home.forget()
            except Exception:
                pass
        try:
            self.sim.brain.regard.haunts.clear()
        except Exception:
            pass
        self._bump()
        return True

    def curiosity_feedback(self, action, cid=None):
        """more/less/ignore_region/forget/reset — forwarded to the
        engine; ignore_region also persists the rect to exclusions."""
        eng = self.curiosity
        if eng is not None:
            try:
                eng.feedback(action, cid)
            except Exception:
                log.exception("curiosity feedback failed")
        if action == "ignore_region":
            rect = eng.last_ignored if eng is not None else None
            if rect is not None:
                from .curiosity.settings import normalize_curiosity
                cur = normalize_curiosity(self.cfg.get("curiosity"))
                regions = cur["exclusions"]["regions"]
                row = [float(v) for v in rect]
                if row not in regions:
                    regions.append(row)
                    cur = normalize_curiosity(cur)
                    self.cfg.data["curiosity"] = cur
                    self.cfg.save()
        self._bump()
        return True

    def add_curiosity_exclusion_app(self, app_id=None):
        """Exclude an app (None = the current foreground app) from
        curiosity gating — sanitized, persisted."""
        if app_id is None:
            try:
                from .difference.windows import read_foreground_app
                app_id = read_foreground_app()
            except Exception:
                app_id = None
        from .difference.model import sanitize_app_id
        app_id = sanitize_app_id(app_id)
        if not app_id:
            return False
        from .curiosity.settings import normalize_curiosity
        cur = normalize_curiosity(self.cfg.get("curiosity"))
        apps = cur["exclusions"]["apps"]
        if app_id not in apps:
            apps.append(app_id)
            cur = normalize_curiosity(cur)
            self.cfg.data["curiosity"] = cur
            self.cfg.save()
        self._bump()
        return True

    def remove_curiosity_exclusion(self, kind, index):
        """Drop exclusions.apps[i] or exclusions.regions[i]."""
        from .curiosity.settings import normalize_curiosity
        cur = normalize_curiosity(self.cfg.get("curiosity"))
        lst = cur["exclusions"].get(str(kind))
        if not isinstance(lst, list):
            return False
        try:
            lst.pop(int(index))
        except (IndexError, ValueError, TypeError):
            return False
        cur = normalize_curiosity(cur)
        self.cfg.data["curiosity"] = cur
        self.cfg.save()
        self._bump()
        return True

    def stardust_preview(self, kind):
        """Playground: fire a stardust effect at the creature — direct
        engine call, so it is preview by construction (never learned,
        journaled, or attended)."""
        kind = str(kind)
        sd = self.stardust
        if sd is None:
            return False
        from .curiosity.events import EMOTIONS
        if self.sim is not None:
            center = (float(self.sim.body.center[0]),
                      float(self.sim.body.center[1]))
        else:
            center = (0.0, 0.0)
        try:
            if kind in EMOTIONS:
                sd.burst(kind, center, 0.8, 1.0, preview=True)
            elif kind == "residue":
                rect = (center[0] - 90, center[1] - 60,
                        center[0] + 90, center[1] + 60)
                sd.residue(rect, "wonder", 0.8)
            elif kind == "constellation":
                pts = [(center[0] - 110, center[1] + 40),
                       (center[0], center[1] - 80),
                       (center[0] + 110, center[1] + 40)]
                sd.constellation(pts, [1.0, 0.8, 0.6])
            else:
                return False
        except Exception:
            self._sd_fault("preview")
            return False
        return True

    def _sync_glass(self):
        """Live glass switch and how loudly the marks are drawn."""
        glass = getattr(getattr(self, "sim", None), "glass", None)
        if glass is None:
            return
        glass.enabled = bool(self.cfg.get("diffy.glass", True))
        reduced = False
        try:
            from .platform_win.nest_window import reduced_motion
            pref = self.cfg.get("nest.reduce_motion", "auto")
            reduced = pref == "on" or (pref == "auto" and reduced_motion())
        except Exception:
            reduced = self.cfg.get("nest.reduce_motion") == "on"
        if self.cfg.get("nest.quick_mode") == "focus":
            reduced = True
        glass.visual = 0.22 if reduced else 1.0

    def _press_glass(self, decision):
        """A kept difference presses the glass where it was noticed —
        at the focused window's edge for app patterns, beside the hand
        for quiet ones, at the creature itself otherwise."""
        if self.hidden or self.paused or not decision:
            return
        glass = getattr(getattr(self, "sim", None), "glass", None)
        if glass is None:
            return
        from .impressions import difference_site
        body = tuple(float(v) for v in self.sim.body.center)
        cur = None
        try:
            cur = cursor_pos()
        except Exception:
            pass
        focused = None
        sp = getattr(self.sim, "spatial", None)
        if sp is not None and sp.fresh():
            focused = getattr(sp, "focused", None)
        site = difference_site(str(decision.get("category") or ""),
                               cursor=cur, focused=focused, body=body)
        if site is None:
            site = body
        try:
            site = self.region.project_inside(site[0], site[1], radius=30.0)
        except Exception:
            pass
        glass.press_difference(
            category=decision.get("category"),
            action=decision.get("action"),
            score=decision.get("score"),
            fact=decision.get("fact") or "",
            signature=decision.get("signature") or "",
            pos=site,
            t=self.sim.t,
        )

    def set_tuning(self, name, value):
        tuning = dict(self.cfg.get("diffy.tuning") or {})
        if name not in tuning and name not in (
                "curiosity", "mischief", "playfulness", "chattiness",
                "helpfulness", "caution", "assertiveness"):
            return False
        tuning[name] = value
        self.cfg.set("diffy.tuning", tuning)
        from .difference.settings import normalize_diffy
        self.cfg.data["diffy"] = normalize_diffy(self.cfg.data.get("diffy"))
        self.cfg.save()
        self._bump()
        return True

    # ------------------------------------------------------------ utils
    def _tick_bench(self):
        if self._bench is None:
            return
        n, t0 = self._bench
        self._bench = (n + 1, t0)
        if n and n % 600 == 0:
            log.info("bench: %d frames in %.1fs (%.1f fps)",
                     n, time.perf_counter() - t0, n / (time.perf_counter() - t0))

    def shutdown(self):
        """Idempotent teardown — safe to call twice (loop finally + signal)."""
        if self._shutdown_done:
            return
        self._shutdown_done = True
        log.info("shutting down")
        if getattr(self, "_visit_phase", "idle") != "idle":
            self.end_playdate()
        if self.stage is not None or self.event_interface is not None:
            self.set_capture(False)
        learning = getattr(self, "learning", None)
        if learning is not None:
            learning.close()
            self._record_dreams()
        if self.voice is not None:
            try:
                self.voice.hush()
            except Exception:
                pass
        if self.ears is not None:
            try:
                self.ears.close()
            except Exception:
                pass
        if self.music is not None:
            try:
                self.music.close()
            except Exception:
                pass
        if self.difference is not None:
            try:
                self.difference.shutdown()
            except Exception:
                log.exception("Difference shutdown failed")
        if self.sampler is not None:
            try:
                self.sampler.stop()
            except Exception:
                log.exception("Screen sampler shutdown failed")
        if self.ocr is not None:
            try:
                self.ocr.shutdown()
            except Exception:
                log.exception("OCR worker shutdown failed")
        if self.curiosity is not None:
            try:
                self.curiosity.shutdown()
            except Exception:
                log.exception("Curiosity shutdown failed")
        if self.home is not None:
            try:
                self.home.flush()
            except Exception:
                pass
        if self.experience is not None:
            try:
                self.experience.flush()
            except Exception:
                pass
        if self.creature is not None:
            try:
                self.creature.save()
            except Exception:
                pass
        if self.den is not None:
            try:
                self.den.shutdown(self.sim)
            except Exception:
                log.exception("Den shutdown failed")
        if self.den_window is not None:
            try:
                self.den_window.destroy()
            except Exception as e:
                log.warning("den window cleanup: %s", e)
        if self.games is not None:
            try:
                self.games.shutdown()
            except Exception:
                log.exception("Game commentary shutdown failed")
        if self.mind is not None:
            try:
                self.mind.shutdown()
            except Exception:
                log.exception("Mind shutdown failed")
        try:
            self.ui_host.shutdown()
        except Exception:
            pass
        try:
            self.cfg.save()
        except Exception:
            pass
        try:
            if self.tray:
                self.tray.destroy()
                self.tray = None
        except Exception as e:
            log.warning("tray cleanup: %s", e)
        try:
            if self.trail_overlay:
                self.trail_overlay.destroy()
        except Exception as e:
            log.warning("trail overlay cleanup: %s", e)
        try:
            if self.overlay:
                self.overlay.destroy()
        except Exception as e:
            log.warning("overlay cleanup: %s", e)


# Historical import/API compatibility; both names construct the same creature.
ZwoopApp = DiffyApp
