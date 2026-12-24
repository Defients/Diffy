import type { Metadata } from "next";
import Link from "next/link";
import { CreatureStage } from "@/components/creature/CreatureStage";
import { PersonalityLab } from "@/components/creature/PersonalityLab";
import { TrailSketch } from "@/components/studio/TrailSketch";
import { SHOWCASE } from "@/lib/presets";
import { BRAND_SILHOUETTE } from "@/lib/render/brand";
import { siteConfig } from "@/lib/site";

export const metadata: Metadata = { alternates: { canonical: "/" } };

export default function HomePage() {
  return <main className="home-page">
    <section className="living-hero page-width">
      <div className="hero-copy">
        <p className="eyebrow"><span className="status-dot" /> A little life on your desktop</p>
        <h1>Dïffy<span aria-hidden="true">.</span></h1>
        <p className="hero-tagline">Your Desktop&apos;s Most Lovable Little <em>Menace.</em></p>
        <p className="release-notice"><strong>v{siteConfig.version} · Experimental</strong>{siteConfig.releaseNotice}</p>
        <p className="hero-description">Soft body. Curious spirit. Absolutely no sense of personal space. Meet the little creature that makes your Windows desktop feel a little more alive.</p>
        <div className="hero-actions"><Link href="/download" className="primary-link">Get Dïffy — Free <span aria-hidden="true">↗</span></Link><Link href="/play" className="secondary-link">Enter the playground</Link></div>
        <p className="hero-footnote">For Windows · Free download · No account</p>
        <div className="hero-aside"><span aria-hidden="true">↳</span><p>This one lives in your browser.<br /><strong>Go on. Say hello.</strong></p></div>
      </div>
      <CreatureStage variant="hero" />
    </section>
    <div className="habitat-caption page-width"><span>01 / An introduction to a peculiar little organism</span><span>Physics, with feelings. <span aria-hidden="true">↓</span></span></div>

    <section className="page-width section-block touch-story">
      <div className="section-heading"><div><p className="eyebrow">A body that answers back</p><h2>Squishy physics.<br /><em>Questionable manners.</em></h2></div><p>One weighted core. Twelve little particles. A web of springs. Every stretch, flinch, and wobble happens in the moment.</p></div>
      <div className="touch-cards">
        <article><div className="gesture-drawing pet-drawing" aria-hidden="true"><img src="/diffy-silhouette.svg" alt="" /><span className="touch-point">↓</span><i /><i /></div><span className="eyebrow">01 / Press & hold</span><h3>A soft spot for you.</h3><p>Hold gently on Dïffy. The near side reaches back and its body relaxes into the attention.</p></article>
        <article><div className="gesture-drawing poke-drawing" aria-hidden="true"><img src="/diffy-silhouette.svg" alt="" /><span className="touch-point">↘</span><span className="poke-lines">╱<br />╲</span></div><span className="eyebrow">02 / A quick tap</span><h3>Excuse you.</h3><p>A poke earns a whole-body flinch, then a springy wobble back into shape. It has opinions.</p></article>
        <article><div className="gesture-drawing drag-drawing" aria-hidden="true"><img src="/diffy-silhouette.svg" alt="" /><span className="touch-point">↗</span><span className="drag-path" /></div><span className="eyebrow">03 / Take it for a stretch</span><h3>A little clingy.</h3><p>Press, move, release. The core follows your hand; the skin stretches behind and settles when you let go.</p></article>
      </div>
      <p className="motion-note">Gesture illustrations above; try the real responses in the habitat or <Link href="/play" className="text-link">playground ↗</Link>.</p>
    </section>

    <section className="page-width section-block">
      <div className="section-heading"><div><p className="eyebrow">Four ways to be a little menace</p><h2>Same creature.<br /><em>Different manners.</em></h2></div><p>Some come running. Some need a moment. Give each personality the same invitation and watch what happens.</p></div>
      <PersonalityLab />
    </section>

    <section className="trail-story section-block"><div className="page-width">
      <div className="section-heading"><div><p className="eyebrow">Leave a little light behind</p><h2>Even the mischief<br /><em>has an afterglow.</em></h2></div><div><p>Violet silk. Forked lightning. A scattering of stardust. Find the trail that feels like your Dïffy.</p><Link href="/studio" className="text-link">Step into Trail Studio ↗</Link></div></div>
      <div className="home-trails">{[SHOWCASE[0], SHOWCASE[2], SHOWCASE[7]].map(p => <Link className="home-trail" href={`/play?trail=${p.id}`} key={p.id}><TrailSketch preset={p} /><span>{p.name}</span><small>{p.collection} ↗</small></Link>)}</div>
      <p className="motion-note">Eight interactive browser adaptations. All 25 desktop presets in the studio catalog.</p>
    </div></section>

    <section className="page-width section-block desktop-story">
      <div className="desktop-illustration">
        <span className="eyebrow">A home between your windows</span>
        <svg viewBox="0 0 520 330" role="img" aria-label="Illustration of Dïffy perched on an abstract window edge">
          <defs><radialGradient id="perch-body" cx="45%" cy="30%"><stop stopColor="#f4ceff" /><stop offset=".55" stopColor="#ac65ff" /><stop offset="1" stopColor="#5a248c" /></radialGradient></defs>
          <rect x="48" y="96" width="355" height="190" rx="14" fill="#161223" stroke="#a88dc240" />
          <path d="M48 128H403" stroke="#a88dc230" /><circle cx="66" cy="112" r="3" fill="#c77dff" /><circle cx="78" cy="112" r="3" fill="#c77dff66" />
          <rect x="124" y="184" width="336" height="120" rx="12" fill="#20182d" stroke="#c2a8dd55" />
          <path d="M144 220H266M144 235H314M144 250H235" stroke="#c9bdd930" strokeWidth="4" strokeLinecap="round" />
          <ellipse cx="352" cy="181" rx="67" ry="9" fill="#c77dff18" />
          <path d={BRAND_SILHOUETTE} transform="translate(260 42) scale(.9 .72)" fill="url(#perch-body)" />
          <path d="M425 77Q467 72 468 113" fill="none" stroke="#48cae477" strokeDasharray="3 6" /><text x="399" y="60" fill="#c9bdd9" fontSize="13">found a perch.</text>
        </svg>
        <p className="motion-note">An illustrated perch, not a Windows application screenshot.</p>
      </div>
      <div><p className="eyebrow">The real one has more room</p><h2>Your desktop.<br /><em>A little less ordinary.</em></h2><p className="section-intro">The Windows creature floats beside your work and perches on window edges. Pause it, hide it, or send it home from The Nest, its system tray controls.</p>
        <div className="optional-note"><span aria-hidden="true">✧</span><p><strong>Curiosity comes with boundaries.</strong> Conversation needs a model endpoint you configure, typically a local model. Hearing, screen text, saved memory, and game awareness start off. League of Legends has a live local feed; other supported games have more limited recognition.</p></div>
        <Link href="/privacy" className="text-link">Read what Dïffy actually touches ↗</Link>
      </div>
    </section>

    <section className="page-width closing-note section-block"><span className="eyebrow">A small creature. A brighter desktop.</span><h2>Let a little<br /><em>mischief in.</em></h2><p>Dïffy is free. If it makes your day a little better, helping keep the mischief alive is entirely up to you.</p><div className="hero-actions"><Link href="/download" className="primary-link">Get Dïffy — Free ↗</Link><a href={siteConfig.donationUrl} target="_blank" rel="noopener noreferrer" className="text-link">♡ Support Dïffy</a></div><small>Free Windows installer. No payment or account required.</small></section>
  </main>;
}
