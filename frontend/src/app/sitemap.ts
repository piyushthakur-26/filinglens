import type { MetadataRoute } from "next";

import { SITE_URL } from "@/lib/config";

export default function sitemap(): MetadataRoute.Sitemap {
  return ["", "/research", "/evals", "/about"].map((p) => ({
    url: `${SITE_URL}${p}`,
    changeFrequency: "weekly",
  }));
}
