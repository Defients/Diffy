import Link from "next/link";
import { githubHref, siteConfig } from "@/lib/site";

export function SiteFooter() {
  const github = githubHref();
  return (
    <footer className="mt-20 border-t border-white/5">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 px-5 py-10 text-sm text-muted sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="font-display text-xl text-ink">Dïffy</p>
          <p className="mt-2 text-sm text-lavender">v{siteConfig.version} · Experimental · Unfinished and buggy.</p>
          <p className="mt-1 max-w-sm">A browser demonstration of a Windows desktop creature. The glass is not the desktop.</p>
        </div>
        <nav aria-label="Footer" className="flex flex-wrap gap-x-4 gap-y-2">
          <Link href="/play" className="hover:text-ink">Play</Link>
          <Link href="/studio" className="hover:text-ink">Studio</Link>
          <Link href="/download" className="hover:text-ink">Get Dïffy</Link>
          <Link href="/privacy" className="hover:text-ink">Privacy</Link>
          <a href={siteConfig.donationUrl} target="_blank" rel="noopener noreferrer" className="hover:text-ink">
            ♡ Support Dïffy
          </a>
          {github ? (
            <a href={github} target="_blank" rel="noopener noreferrer" className="hover:text-ink">
              GitHub
            </a>
          ) : (
            <span>GitHub — Coming Soon</span>
          )}
        </nav>
      </div>
    </footer>
  );
}
