/** Short synthesized calls. Nothing is recorded. The desktop voice stays off unless the app enables it; this is a browser cousin, muted until asked. */

type Kind = "pet" | "poke" | "beckon" | "swirl" | "scare";

let context: AudioContext | null = null;
let last = 0;

export function unlockChirps(): void {
  const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctx) return;
  if (!context) context = new Ctx();
  if (context.state === "suspended") void context.resume();
}

export function playChirp(kind: Kind): void {
  if (!context || context.state !== "running") return;
  const now = context.currentTime;
  if (now - last < 0.18 && kind !== "poke") return;
  last = now;
  const master = context.createGain();
  master.gain.value = 0.07;
  master.connect(context.destination);

  const voice = voiceFor(kind);
  const osc = context.createOscillator();
  const gain = context.createGain();
  osc.type = "sine";
  osc.frequency.setValueAtTime(voice.from, now);
  osc.frequency.exponentialRampToValueAtTime(Math.max(40, voice.to), now + voice.dur);
  gain.gain.setValueAtTime(0.0001, now);
  gain.gain.exponentialRampToValueAtTime(voice.gain, now + 0.02);
  gain.gain.exponentialRampToValueAtTime(0.0001, now + voice.dur);
  osc.connect(gain);
  gain.connect(master);
  osc.start(now);
  osc.stop(now + voice.dur + 0.02);
}

function voiceFor(kind: Kind): { from: number; to: number; dur: number; gain: number } {
  switch (kind) {
    case "pet":
      return { from: 280, to: 340, dur: 0.22, gain: 0.9 };
    case "poke":
      return { from: 520, to: 360, dur: 0.11, gain: 0.7 };
    case "scare":
      return { from: 640, to: 300, dur: 0.14, gain: 0.55 };
    case "beckon":
      return { from: 360, to: 540, dur: 0.26, gain: 0.6 };
    case "swirl":
      return { from: 420, to: 620, dur: 0.2, gain: 0.5 };
  }
}
