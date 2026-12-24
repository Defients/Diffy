import { ImageResponse } from "next/og";
import { BRAND_SILHOUETTE } from "@/lib/render/brand";
import { siteConfig } from "@/lib/site";

export const alt = "Dïffy v0.6.0 — Experimental, unfinished and buggy.";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";
export const dynamic = "force-static";

export default function OpenGraphImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          background: "#0D0A14",
          color: "#F4EEFC",
          padding: "72px",
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", maxWidth: 640 }}>
          <div style={{ fontSize: 25, letterSpacing: 3, color: "#48CAE4" }}>{`v${siteConfig.version} · EXPERIMENTAL`}</div>
          <div style={{ fontSize: 108, marginTop: 12 }}>Dïffy</div>
          <div style={{ fontSize: 36, color: "#C77DFF", marginTop: 8 }}>
            Your Desktop&apos;s Most Lovable Little Menace.
          </div>
          <div style={{ fontSize: 23, color: "#C9BDD9", marginTop: 24 }}>Unfinished. Buggy. Still becoming Dïffy.</div>
        </div>
        <div style={{ display: "flex", width: 330, height: 330, borderRadius: 999, border: "1px solid #59406d", padding: 12 }}>
          <svg width="306" height="306" viewBox="0 0 200 200">
            <defs><radialGradient id="skin" cx="43%" cy="33%" r="65%"><stop stopColor="#f4ceff" /><stop offset=".35" stopColor="#c480ff" /><stop offset=".7" stopColor="#8a3ffc" /><stop offset="1" stopColor="#492078" /></radialGradient></defs>
            <path d={BRAND_SILHOUETTE} fill="url(#skin)" stroke="#d5b2ff" strokeWidth="1" />
          </svg>
        </div>
      </div>
    ),
    { ...size },
  );
}
