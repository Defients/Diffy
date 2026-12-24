import { describe, expect, it } from "vitest";
import { githubHref, installerHref, siteConfig } from "@/lib/site";

describe("site configuration", () => {
  it("keeps the donation destination exact", () => {
    expect(siteConfig.donationUrl).toBe("https://paypal.me/deffy");
  });

  it("keeps GitHub inactive and uses the supplied installer", () => {
    expect(siteConfig.githubRepositoryUrl).toBeNull();
    expect(siteConfig.installerUrl).toBe("https://diffy.pet/Diffy-v0.6.0.exe");
    expect(githubHref()).toBeNull();
    expect(installerHref()).toBe("https://diffy.pet/Diffy-v0.6.0.exe");
  });

  it("uses the Dïffy name and the public origin", () => {
    expect(siteConfig.name).toBe("Dïffy");
    expect(siteConfig.url).toBe("https://diffy.pet");
    expect(siteConfig.version).toBe("0.6.0");
  });
});
