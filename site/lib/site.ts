/**
 * Public site configuration.
 * Use the supplied installer destination. GitHub stays inactive until provided.
 */
export const siteConfig = {
  name: "Dïffy",
  asciiName: "Diffy",
  url: "https://diffy.pet",
  tagline: "Your Desktop's Most Lovable Little Menace.",
  description:
    "Dïffy v0.6.0 is a free, experimental desktop creature for Windows. This project is unfinished and buggy. Expect broken features and rough edges.",
  version: "0.6.0",
  releaseNotice: "This project is unfinished and buggy. Expect broken features and rough edges.",
  donationUrl: "https://paypal.me/deffy",
  githubRepositoryUrl: null as string | null,
  installerUrl: "https://diffy.pet/Diffy-v0.6.0.exe" as string | null,
  windows: "Windows 10 and Windows 11",
} as const;

export function isHttpsUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:";
  } catch {
    return false;
  }
}

export function githubHref(): string | null {
  const url = siteConfig.githubRepositoryUrl as string | null;
  if (!isHttpsUrl(url)) return null;
  const host = new URL(url).hostname;
  if (host !== "github.com" && host !== "www.github.com") return null;
  return url;
}

export function installerHref(): string | null {
  const url = siteConfig.installerUrl as string | null;
  return isHttpsUrl(url) ? url : null;
}
