"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { playChirp, unlockChirps } from "@/lib/audio/chirps";
import { PERSONALITIES, PERSONALITY_IDS, type PersonalityId } from "@/lib/personalities";
import { SHOWCASE, showcaseById } from "@/lib/presets";
import { Creature, type CreatureEvent } from "@/lib/sim/creature";
import { CreaturePainter } from "@/lib/render/painter";
import { canvasContext, observeCanvas } from "@/lib/render/lifecycle";
import { THEMES, THEME_IDS, themeHex, type ThemeId } from "@/lib/themes";

type Variant = "hero" | "play" | "studio";
const DISCOVERY = [
  { id: "pet", label: "A little affection", hint: "Press and hold Dïffy gently to pet." },
  { id: "poke", label: "Questionable manners", hint: "Give Dïffy a quick tap to poke." },
  { id: "drag", label: "A stretchy situation", hint: "Press Dïffy, then drag it around." },
  { id: "beckon", label: "Come here, little menace", hint: "Tap an empty spot to call Dïffy over." },
  { id: "swirl", label: "One last twist", hint: "Circle your pointer around Dïffy, or press Spin." },
  { id: "personality", label: "Same body. New mood.", hint: "Choose another personality below." },
];
const MANNERS: Record<PersonalityId, string> = {
  chill: "Slow & settled", playful: "Curious & sociable", hyper: "Big moves. Often.", shy: "Gently, please.",
};

export function CreatureStage({ variant, initialPersonality = "playful", initialTrail = "nebula_silk", onTrailChange }: {
  variant: Variant; initialPersonality?: PersonalityId; initialTrail?: string; onTrailChange?: (id: string) => void;
}) {
  const labelId = useId();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const simRef = useRef<Creature | null>(null);
  const painterRef = useRef<CreaturePainter | null>(null);
  const activePointer = useRef<number | null>(null);
  const [ready, setReady] = useState(false);
  const [personality, setPersonality] = useState<PersonalityId>(initialPersonality);
  const [theme, setTheme] = useState<ThemeId>("cosmos");
  const [size, setSize] = useState(variant === "hero" ? 1.7 : 1.3);
  const [glow, setGlow] = useState(2);
  const [opacity, setOpacity] = useState(0.92);
  const [trailId, setTrailId] = useState(showcaseById(initialTrail).id);
  const [sound, setSound] = useState(false);
  const [demo, setDemo] = useState(false);
  const [paused, setPaused] = useState(false);
  const [reduced, setReduced] = useState(false);
  const [seen, setSeen] = useState<string[]>([]);
  const [live, setLive] = useState("");
  const [panel, setPanel] = useState<"mood" | "look" | "trail">("mood");
  const paint = useRef({ theme, glow, opacity, trailId, sound, paused, size });
  paint.current = { theme, glow, opacity, trailId, sound, paused, size };

  useEffect(() => {
    const media = matchMedia("(prefers-reduced-motion: reduce)");
    const apply = () => {
      setReduced(media.matches);
      if (media.matches) { paint.current.paused = true; setPaused(true); }
      simRef.current?.setReducedMotion(media.matches);
      canvasRef.current?.dispatchEvent(new Event("habitat-change"));
    };
    apply();
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, []);

  useEffect(() => { simRef.current?.setPersonality(personality); }, [personality]);
  useEffect(() => { setTrailId(showcaseById(initialTrail).id); }, [initialTrail]);
  useEffect(() => { canvasRef.current?.dispatchEvent(new Event("habitat-change")); }, [paused, theme, glow, opacity, trailId, size]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const sim = new Creature(canvas.clientWidth || 640, canvas.clientHeight || 480, 11);
    sim.setPersonality(initialPersonality);
    sim.setReducedMotion(matchMedia("(prefers-reduced-motion: reduce)").matches);
    sim.setDemoListener(setDemo);
    simRef.current = sim;
    const painter = new CreaturePainter();
    painterRef.current = painter;
    const lite = matchMedia("(pointer: coarse)").matches || (navigator.hardwareConcurrency || 8) <= 4;
    let acc = 0;
    let appliedSize = 0;
    let initialized = false;
    const cleanup = observeCanvas(canvas, (dt, w, h, reduce) => {
      const resized = Math.abs(sim.w - w) > 1 || Math.abs(sim.h - h) > 1;
      sim.resize(w, h);
      const options = paint.current;
      const fitted = Math.min(options.size, Math.min(w, h) / 245);
      if (Math.abs(fitted - appliedSize) > 0.001) {
        sim.setSize(fitted);
        if (!appliedSize || options.paused || resized) sim.body.setScale(fitted, true);
        appliedSize = fitted;
      }
      sim.setReducedMotion(reduce);
      acc = Math.min(0.05, acc + dt);
      let steps = 0;
      while (!options.paused && acc >= 1 / 120 && steps < 6) {
        sim.step(1 / 120); acc -= 1 / 120; steps++;
      }
      for (const event of sim.consumeEvents()) {
        if (event.type === "wander") continue;
        const message = announce(event.type);
        if (message) setLive(prev => prev === message ? `${message}\u200b` : message);
        setSeen(prev => prev.includes(event.type) ? prev : [...prev, event.type]);
        if (options.sound && ["pet", "poke", "beckon", "swirl", "scare"].includes(event.type)) {
          playChirp(event.type as "pet" | "poke" | "beckon" | "swirl" | "scare");
        }
      }
      const ctx = canvasContext(canvas, w, h, lite);
      if (!ctx) return;
      painter.draw(ctx, w, h, sim.snapshot(), THEMES[options.theme], options.glow, options.opacity,
        variant === "hero" ? null : showcaseById(options.trailId), lite || reduce, reduce, dt);
      if (!initialized) { initialized = true; setReady(true); }
    }, {
      paused: () => paint.current.paused,
      onSuspend: () => {
        acc = 0;
        sim.cancelInteraction();
        activePointer.current = null;
      },
    });
    const cancel = () => { activePointer.current = null; sim.cancelInteraction(); };
    const release = (event: PointerEvent) => {
      if (activePointer.current !== event.pointerId) return;
      const rect = canvas.getBoundingClientRect();
      const x = event.clientX - rect.left, y = event.clientY - rect.top;
      sim.setPointer(x, y, false, x >= 0 && y >= 0 && x <= rect.width && y <= rect.height);
      activePointer.current = null;
    };
    const cancelPointer = (event: PointerEvent) => { if (activePointer.current === event.pointerId) cancel(); };
    window.addEventListener("blur", cancel);
    window.addEventListener("pointerup", release);
    window.addEventListener("pointercancel", cancelPointer);
    return () => {
      cleanup(); window.removeEventListener("blur", cancel);
      window.removeEventListener("pointerup", release);
      window.removeEventListener("pointercancel", cancelPointer);
      sim.setDemoListener(null); simRef.current = null;
    };
    // One simulation per mounted habitat; changing controls never reconstructs its body.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function pointer(event: React.PointerEvent<HTMLCanvasElement>, down: boolean) {
    const rect = event.currentTarget.getBoundingClientRect();
    const x = event.clientX - rect.left, y = event.clientY - rect.top;
    simRef.current?.setPointer(x, y, down, x >= 0 && y >= 0 && x <= rect.width && y <= rect.height);
  }
  function cancel() { activePointer.current = null; simRef.current?.cancelInteraction(); }
  function act(kind: "pet" | "poke" | "drag" | "beckon" | "swirl" | "reset" | "demo") {
    const sim = simRef.current;
    if (!sim || (paint.current.paused && kind !== "reset")) return;
    const rect = canvasRef.current?.getBoundingClientRect();
    if (rect && (rect.bottom < 80 || rect.top > innerHeight - 80)) canvasRef.current?.closest(".creature-stage")?.scrollIntoView({ block: "start", behavior: "instant" });
    if (kind === "pet") sim.playPet();
    else if (kind === "poke") sim.playPoke();
    else if (kind === "drag") sim.playDrag();
    else if (kind === "beckon") sim.playBeckon();
    else if (kind === "swirl") sim.playSwirl();
    else if (kind === "reset") { sim.reset(); painterRef.current?.clearTrail(); setLive("Back in one piece."); }
    else if (sim.demo) sim.stopDemo(); else sim.startDemo();
    if (paint.current.paused) canvasRef.current?.dispatchEvent(new Event("habitat-change"));
  }
  function onKeyDown(event: React.KeyboardEvent<HTMLElement>) {
    if (event.target !== event.currentTarget) return;
    const key = event.key.toLowerCase();
    const actions: Record<string, "pet" | "poke" | "drag" | "beckon" | "swirl" | "reset" | "demo"> = { p: "pet", k: "poke", m: "drag", b: "beckon", s: "swirl", r: "reset", d: "demo" };
    if (key === " ") setPaused(p => !p);
    else if (actions[key]) act(actions[key]);
    else if (key === "escape") { cancel(); simRef.current?.stopDemo(); }
    else if (event.key.startsWith("Arrow") && !paused) {
      const dir: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
      const vector = dir[event.key]; if (!vector) return;
      simRef.current?.playNudge(...vector);
    } else return;
    event.preventDefault();
  }
  const nextHint = DISCOVERY.find(item => !seen.includes(item.id));

  return (
    <div className={`creature-stage stage-${variant}`}>
      <div className="habitat-column">
        <section tabIndex={0} onKeyDown={onKeyDown} aria-describedby={labelId}
          aria-label="Interactive Dïffy habitat" className="terrarium">
          <div className="habitat-orbit" aria-hidden="true" />
          <span className="habitat-coordinate" aria-hidden="true">D / 01</span>
          {!ready && <img className="habitat-fallback" src="/diffy-silhouette.svg" alt="" />}
          <canvas ref={canvasRef} aria-hidden="true"
            onPointerDown={event => {
              if (paint.current.paused || !event.isPrimary || event.button !== 0 || activePointer.current !== null) return;
              activePointer.current = event.pointerId;
              event.currentTarget.setPointerCapture(event.pointerId); pointer(event, true);
            }}
            onPointerMove={event => {
              if (paint.current.paused || !event.isPrimary) return;
              if (activePointer.current !== null && activePointer.current !== event.pointerId) return;
              if (activePointer.current === null && event.buttons !== 0) return;
              if (activePointer.current === event.pointerId && event.buttons === 0) { cancel(); return; }
              pointer(event, activePointer.current === event.pointerId);
            }}
            onPointerUp={event => {
              if (activePointer.current !== event.pointerId) return;
              pointer(event, false); activePointer.current = null;
              if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
            }}
            onPointerCancel={event => { if (activePointer.current === event.pointerId) cancel(); }}
            onLostPointerCapture={() => { if (activePointer.current !== null) cancel(); }}
            onPointerLeave={() => { if (activePointer.current === null) simRef.current?.clearPointer(); }}
            onContextMenu={event => event.preventDefault()}
          />
          <div className="habitat-topline"><span className="status-dot" /> Browser creature <span className="habitat-mood">{PERSONALITIES[personality].label}</span></div>
          <div className="habitat-message" aria-hidden="true">
            <span>{paused ? "A moment of stillness." : live || "Oh. You’re interesting."}</span>
            <small>{paused ? "Resume whenever you’re ready" : "Soft body. Strong opinions."}</small>
          </div>
          <span className="habitat-floor" aria-hidden="true">a small corner of the cosmos</span>
        </section>
        <div className="discovery" id={labelId}>
          <span className="discovery-number" aria-hidden="true">{nextHint ? String(DISCOVERY.indexOf(nextHint) + 1).padStart(2, "0") : "✧"}</span>
          <div><strong>{nextHint?.label ?? "You two will get along."}</strong><p>{nextHint?.hint ?? "Keep exploring. Dïffy has nowhere else to be."}</p></div>
        </div>
        <div className="gesture-actions" aria-label="Creature actions">
          {([ ["Pet", "pet"], ["Poke", "poke"], ["Stretch", "drag"], ["Beckon", "beckon"], ["Spin", "swirl"] ] as const).map(([label, kind]) => (
            <Action key={kind} disabled={!ready || paused} onClick={() => act(kind)}>{label}</Action>
          ))}
          <Action disabled={!ready} onClick={() => act("reset")}>Reset</Action>
          <button type="button" disabled={!ready} aria-pressed={paused} onClick={() => {
            cancel(); simRef.current?.stopDemo(); setPaused(p => !p);
          }} className="quiet-action">{paused ? "▶ Resume" : "Ⅱ Pause"}</button>
          <button type="button" disabled={!ready} aria-pressed={sound} onClick={() => {
            if (!sound) unlockChirps(); setSound(v => !v);
          }} className="quiet-action">{sound ? "Sound on" : "Sound off"}</button>
        </div>
        {reduced && <p className="motion-note">Motion starts paused for your preference. Resuming keeps movement gentle.</p>}
        <p className="sr-only" aria-live="polite">{live}</p>
        <p className="sr-only">Press and hold Dïffy to pet, tap to poke, drag, or tap empty space to beckon. Focus the habitat: P pet, K poke, M stretch and release, B beckon, S spin, arrows nudge, R reset, D demo, Space pause, Escape cancel.</p>
      </div>
      <div className="stage-controls">
        {variant !== "hero" && <div className="control-tabs" role="group" aria-label="Creature settings">
          {([ ["mood", "Temperament"], ["look", "Appearance"], ["trail", "Trail"] ] as const).map(([id, label]) => <button type="button" disabled={!ready} key={id} aria-pressed={panel === id} onClick={() => {
            setPanel(id);
            if (matchMedia("(max-width: 720px)").matches) canvasRef.current?.closest(".creature-stage")?.scrollIntoView({ block: "start", behavior: "instant" });
          }}>{label}</button>)}
        </div>}
        {(variant === "hero" || panel === "mood") && <>
        <div className="control-heading"><span className="eyebrow">Current temperament</span><span aria-hidden="true">↘</span></div>
        <div className="personality-options" role="group" aria-label="Personality">
          {PERSONALITY_IDS.map((id, index) => <button key={id} type="button" disabled={!ready} aria-pressed={personality === id}
            onClick={() => {
              if (id !== personality) setSeen(prev => prev.includes("personality") ? prev : [...prev, "personality"]);
              setPersonality(id); setLive(`${PERSONALITIES[id].label}. ${PERSONALITIES[id].nest}`);
            }} className={`personality-option ${personality === id ? "selected" : ""}`}>
            <span className="temperament-mark" aria-hidden="true">{"·".repeat(index === 0 ? 1 : index === 1 ? 3 : index === 2 ? 5 : 2)}</span>
            <strong>{PERSONALITIES[id].label}</strong><small>{MANNERS[id]}</small>
          </button>)}
        </div>
        <p className="personality-description">{PERSONALITIES[personality].nest}</p>
        {variant !== "hero" &&
          <Action disabled={!ready || paused} onClick={() => act("demo")}>{demo ? "Stop demonstration" : "Play a demonstration"}</Action>
        }
        </>}
        {variant !== "hero" && panel === "look" && <div className="appearance-panel">
            <p className="eyebrow">Make it yours</p>
            <div className="appearance-fields">
              <label htmlFor={`${labelId}-size`}>Size <output>{Math.round(size * 100)}%</output><input id={`${labelId}-size`} aria-label="Size" aria-valuetext={`${Math.round(size * 100)} percent`} type="range" min={0.5} max={2} step={0.05} value={size} onChange={e => setSize(Number(e.target.value))} /></label>
              <label htmlFor={`${labelId}-glow`}>Glow <output>{Math.round(glow * 50)}%</output><input id={`${labelId}-glow`} aria-label="Glow" type="range" min={0} max={2} step={0.1} value={glow} onChange={e => setGlow(Number(e.target.value))} /></label>
              <label htmlFor={`${labelId}-opacity`}>Opacity <output>{Math.round(opacity * 100)}%</output><input id={`${labelId}-opacity`} aria-label="Opacity" type="range" min={0.45} max={1} step={0.01} value={opacity} onChange={e => setOpacity(Number(e.target.value))} /></label>
              <div className="theme-options" aria-label="Color themes">{THEME_IDS.map(id => <button key={id} type="button" aria-label={THEMES[id].name} aria-pressed={theme === id} title={THEMES[id].name} onClick={() => setTheme(id)} style={{ background: `linear-gradient(135deg, ${themeHex(THEMES[id].deep)}, ${themeHex(THEMES[id].core)})` }} />)}</div>
              <p className="motion-note">Size fits the habitat automatically.</p>
            </div>
        </div>}
        {variant !== "hero" && panel === "trail" && <>
          <label className="trail-select">A little light behind it
            <select value={trailId} onChange={e => { setTrailId(e.target.value); onTrailChange?.(e.target.value); }}>{SHOWCASE.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
          </label>
          <p className="motion-note">Drag to reveal the trail. These are browser adaptations of desktop effects.</p>
        </>}
        {variant === "hero" && <Link href="/play" className="text-link">More room for mischief <span aria-hidden="true">↗</span></Link>}
      </div>
    </div>
  );
}

function Action({ children, onClick, disabled = false }: { children: ReactNode; onClick: () => void; disabled?: boolean }) {
  return <button type="button" disabled={disabled} onClick={onClick} className="gesture-action">{children}</button>;
}
function announce(type: CreatureEvent["type"]): string {
  switch (type) {
    case "pet": return "That’s the spot.";
    case "poke": return "Hey! Questionable manners.";
    case "drag": return "A little stretchy situation.";
    case "release": return "Aaand… wobble.";
    case "beckon": return "You called?";
    case "swirl": return "A small cosmic whirl.";
    case "scare": return "Oh! Gently, please.";
    default: return "";
  }
}
