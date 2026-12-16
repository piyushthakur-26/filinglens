import { ImageResponse } from "next/og";

export const alt = "FilingLens — verified answers from Indian annual reports";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpengraphImage() {
  const green = "#34d399";
  return new ImageResponse(
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
        padding: 72,
        background: "linear-gradient(135deg, #0f1214 0%, #10201a 100%)",
        color: "#f1f3f5",
        fontFamily: "sans-serif",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 20 }}>
        <svg width="64" height="64" viewBox="0 0 32 32" fill="none">
          <circle cx="14" cy="14" r="9.5" stroke={green} strokeWidth="2.5" />
          <path d="M21 21l6.5 6.5" stroke={green} strokeWidth="2.8" strokeLinecap="round" />
          <rect x="9.5" y="14.5" width="2.4" height="4" rx="0.6" fill={green} />
          <rect x="12.8" y="11.5" width="2.4" height="7" rx="0.6" fill={green} />
          <rect x="16.1" y="9" width="2.4" height="9.5" rx="0.6" fill={green} />
        </svg>
        <div style={{ fontSize: 48, fontWeight: 700, display: "flex" }}>
          Filing<span style={{ color: green }}>Lens</span>
        </div>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
        <div style={{ fontSize: 64, fontWeight: 700, lineHeight: 1.1, maxWidth: 980 }}>
          Ask Indian annual reports. Get verified, cited answers.
        </div>
        <div style={{ fontSize: 30, color: "#a7b0ba", maxWidth: 980 }}>
          An agent that plans, searches, does the maths in code and checks every number against its page.
        </div>
      </div>
      <div style={{ display: "flex", gap: 16, fontSize: 24, color: "#a7b0ba" }}>
        {["Page-level citations", "Numbers verified", "Says “I don’t know”"].map((t) => (
          <div
            key={t}
            style={{
              border: "1px solid #2b3a34",
              borderRadius: 12,
              padding: "10px 18px",
              color: green,
              display: "flex",
            }}
          >
            {t}
          </div>
        ))}
      </div>
    </div>,
    size,
  );
}
