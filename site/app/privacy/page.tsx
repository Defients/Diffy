import type { Metadata } from "next";
import type { ReactNode } from "react";
import { siteConfig } from "@/lib/site";

export const metadata: Metadata = {
  title: "Privacy",
  description:
    "What Dïffy reads on a Windows desktop, what stays off, and what this website does not do.",
  alternates: { canonical: "/privacy" },
};

export default function PrivacyPage() {
  return (
    <main className="mx-auto max-w-3xl px-5 py-10">
      <p className="text-xs tracking-[0.22em] text-cyan uppercase">Privacy</p>
      <h1 className="mt-3 font-display text-5xl">What Dïffy actually touches</h1>
      <p className="mt-4 text-lg text-muted">
        Dïffy v{siteConfig.version} is experimental, unfinished, and buggy. These notes describe the available desktop source and this website. Features and defaults in the distributed build may differ; these notes are not a guarantee of release behavior.
      </p>

      <Section title="This website">
        <p>
          diffy.pet draws a creature in your browser. It does not ask for a microphone, camera, account, or payment. The optional chirps are synthesized here after you unmute them. The PayPal link, {siteConfig.donationUrl}, is a normal outbound link. This site does not embed a checkout.
        </p>
      </Section>

      <Section title="The creature itself">
        <p>
          The body is a local simulation. Pausing, hiding, and Exit Dïffy stop or leave the overlay. Configuration is a JSON file in your user data folder. There is no account.
        </p>
      </Section>

      <Section title="Desktop geometry, on by default">
        <p>
          Spatial awareness starts enabled. It reads window rectangles, monitor work areas, the taskbar, and z-order, a few times a second, so Dïffy can avoid covering windows and settle on ledges. The observer&apos;s own contract says it does not read window titles, window text, or pixels. It uses window class names only to exclude Dïffy&apos;s own windows. It does not send that geometry anywhere by itself.
        </p>
        <p>
          Seeing which application is in front, and whether you are idle, are separate permissions. Both start off.
        </p>
      </Section>

      <Section title="Conversation, off by default">
        <p>
          The mind starts disabled. It does not ship a ready-made cloud assistant. The default endpoint is a local Ollama-compatible address, http://127.0.0.1:11434, and the model name starts empty. An OpenAI-compatible endpoint is also supported. Remote endpoints stay blocked until you turn on allow-remote, and a remote endpoint has to be HTTPS.
        </p>
        <p>
          Saved memory starts off. When persistence is on, memories are stored in a local SQLite file. The app is written to refuse credentials and a set of sensitive personal details. Retention defaults to 30 days in the mind settings. Trait changes are small, capped, and based on explicit phrases, not on a model deciding how you feel.
        </p>
        <p>
          Proactive comments start off. Quiet hours, if enabled, default to 22:00–09:00.
        </p>
      </Section>

      <Section title="Screen text, off by default">
        <p>
          Screen awareness is a separate switch, and it starts off. When it is on, a Windows UI Automation helper can read the foreground window&apos;s name and a bounded amount of its visible text. The source describes this as not taking screenshots, and not reading the clipboard, files, background windows, or browser history. Text that matches a short list of secret-shaped patterns is dropped. If a read is included in a prompt, that prompt goes to whatever model endpoint you configured. A remote endpoint would therefore receive it. With the defaults, there is no model call and no screen read.
        </p>
      </Section>

      <Section title="Hearing, off by default">
        <p>
          The microphone stays off unless you enable ears. Capture needs an optional audio package. Word cues need a second optional package and a Vosk model folder you place in the data directory. Without those, the feature reports itself unavailable.
        </p>
        <p>
          Prosody looks at pitch, brightness, and a few nonverbal sounds such as a whistle, clap, shush, hum, or laugh. It is not a full transcript. Word spotting is limited to a fixed cue list. The source keeps about a second and a half of features in memory, plus the current utterance&apos;s audio only while a spotter is active, and says that audio is not written to disk. Capture is suspended when Dïffy is paused, hidden, the session is locked, or quiet hours apply. This website never requests a microphone.
        </p>
      </Section>

      <Section title="Games, off by default">
        <p>
          Game awareness starts off, and it needs the foreground-app permission before it can notice a game at all. League of Legends is the one with a live feed: the game&apos;s own loopback API on this computer, 127.0.0.1 port 2999. That feed has no positions and no fog of war. Commentary can use champion, team, items, level, and monster timers. Summoner names are not placed in the commentary text. The connection does not verify Riot&apos;s certificate, because it is pinned to that loopback port only.
        </p>
        <p>
          VALORANT, Counter-Strike 2, Dota 2, and Overwatch 2 are recognized by the foreground process name. They do not have that live match feed. None of this is an official integration, and Dïffy is not affiliated with those games.
        </p>
      </Section>

      <Section title="Voice">
        <p>
          A synthesized voice exists and starts off. Calls are short tones rendered in memory, not recordings, and they are limited by cooldowns. The chirps on this website are a separate, muted-by-default browser sound.
        </p>
      </Section>

      <Section title="Journal and sharing">
        <p>
          An optional local journal exists and starts off. Its default span is 14 days. Sharing observations with a remote endpoint starts off.
        </p>
      </Section>
    </main>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-8">
      <h2 className="font-display text-3xl">{title}</h2>
      <div className="mt-3 space-y-3 text-muted">{children}</div>
    </section>
  );
}
