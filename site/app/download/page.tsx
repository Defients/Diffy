import type { Metadata } from "next";
import Link from "next/link";
import { githubHref, installerHref, siteConfig } from "@/lib/site";

export const metadata: Metadata = {
  title: "Get Dïffy",
  description:
    siteConfig.description,
  alternates: { canonical: "/download" },
};

export default function DownloadPage() {
  const installer = installerHref();
  const github = githubHref();
  return (
    <main className="mx-auto max-w-3xl px-5 py-10">
      <p className="text-xs tracking-[0.22em] text-cyan uppercase">Windows desktop</p>
      <h1 className="mt-3 font-display text-5xl">Dïffy is free.</h1>
      <p className="release-notice"><strong>v{siteConfig.version} · Experimental</strong>{siteConfig.releaseNotice}</p>
      <p className="mt-4 text-lg text-muted">
        It is a desktop creature for {siteConfig.windows}. It is not a subscription, and this page will never put a payment in front of it.
      </p>

      <section className="mt-8 rounded-3xl border border-white/10 bg-plum/50 p-6">
        <h2 className="font-display text-3xl">Download</h2>
        {installer ? (
          <a
            href={installer}
            className="mt-4 inline-block rounded-full bg-violet px-5 py-2.5 text-sm text-white"
          >
            Download v{siteConfig.version} — Free
          </a>
        ) : (
          <p className="mt-3 text-muted">
            A public installer is not published yet. When an official build has a real address, the button will appear here and nowhere else on the way to the file. Nothing on this site asks you to turn security off, wait through a timer, or create an account.
          </p>
        )}
        <p className="mt-4 text-sm text-muted">
          Experimental Windows build v{siteConfig.version}. Code signing has not been verified; this site does not claim a signature, an antivirus result, or a download count.
        </p>
      </section>

      <section className="mt-10">
        <h2 className="font-display text-3xl">What you are installing</h2>
        <ul className="mt-4 space-y-3 text-muted">
          <li>A creature drawn in a layered window over the Windows desktop, with a system-tray control called The Nest.</li>
          <li>You can pause it, hide it, and exit it. Exit is named Exit Dïffy. Fullscreen apps can hide it, and that option starts on.</li>
          <li>It can roam monitors or stay on one. Launching at login is off until you opt in.</li>
          <li>Settings live in your user data folder, under Diffy, in config.json.</li>
          <li>To run from source you need Python 3.10 or newer and numpy. The command is <code className="text-ink">python -m diffy</code>. Optional hearing needs extra packages that the app runs without.</li>
        </ul>
      </section>

      <section className="mt-10">
        <h2 className="font-display text-3xl">On by default, and not</h2>
        <div className="mt-4 grid gap-6 sm:grid-cols-2">
          <div>
            <h3 className="text-ink">Already on</h3>
            <p className="mt-2 text-sm text-muted">
              The body, trails, and a geometry-only view of the desktop: window rectangles, work areas, and the taskbar, so it can perch and avoid covering windows. That observer does not read titles, text, or pixels. It uses window class names only to ignore Dïffy&apos;s own windows.
            </p>
          </div>
          <div>
            <h3 className="text-ink">Off until you ask</h3>
            <p className="mt-2 text-sm text-muted">
              Local conversation, saved memory, screen text, the microphone, game awareness, the synthesized voice, and start-on-login. Foreground-app and idle permissions also start off.{" "}
              <Link href="/privacy" className="text-cyan underline-offset-4 hover:underline">Privacy notes</Link>.
            </p>
          </div>
        </div>
      </section>

      <section className="mt-10">
        <h2 className="font-display text-3xl">Source</h2>
        {github ? (
          <a href={github} target="_blank" rel="noopener noreferrer" className="mt-3 inline-block text-cyan underline-offset-4 hover:underline">
            View source on GitHub
          </a>
        ) : (
          <p className="mt-3 text-muted">GitHub — Coming Soon. The project is not presented here as public source until an official repository exists.</p>
        )}
      </section>

      <section className="mt-12 border-t border-white/10 pt-8">
        <h2 className="font-display text-3xl">Love Dïffy? Keep the mischief alive.</h2>
        <p className="mt-3 text-muted">
          Dïffy is free to enjoy. If this little creature has brightened your desktop, you can support its continued development. The link leaves this site. It never opens on its own.
        </p>
        <a
          href={siteConfig.donationUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-5 inline-block rounded-full border border-white/15 px-5 py-2.5 text-sm text-ink hover:border-lavender/50"
        >
          ♡ Support Dïffy
        </a>
      </section>
    </main>
  );
}
