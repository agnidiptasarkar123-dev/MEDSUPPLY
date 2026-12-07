import { useId } from "react";

export function MedSupplyMark({ size = 38 }: { size?: number }) {
  const maskId = `ms-cross-${useId().replace(/:/g, "")}`;
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 128 128"
      aria-hidden="true"
      style={{ flexShrink: 0, display: "block" }}
    >
      <defs>
        <mask id={maskId}>
          <rect width="128" height="128" fill="var(--brand-cross-cut)" />
          <rect
            x="54"
            y="42"
            width="20"
            height="44"
            rx="4"
            fill="var(--brand-mask-hide)"
          />
          <rect
            x="42"
            y="54"
            width="44"
            height="20"
            rx="4"
            fill="var(--brand-mask-hide)"
          />
        </mask>
      </defs>
      <g mask={`url(#${maskId})`}>
        <path
          d="M64 16 C40 16 18 32 16 56 C15 69 22 80 34 84 C47 88 54 74 64 64 Z"
          fill="var(--accent-warm)"
        />
        <path
          d="M16 56 C14 82 32 110 62 112 C69 112 72 96 66 80 C60 66 36 62 16 56 Z"
          fill="var(--rose)"
        />
        <path
          d="M64 16 C92 16 114 38 112 64 C111 76 102 82 88 78 C74 74 66 56 64 16 Z"
          fill="var(--accent)"
          fillOpacity="0.62"
        />
        <path
          d="M62 112 C94 114 114 90 112 64 C96 58 76 62 66 76 C58 88 56 106 62 112 Z"
          fill="var(--accent)"
        />
      </g>
      <path
        d="M31 74 Q42 94 58 98"
        fill="none"
        stroke="var(--brand-cross-cut)"
        strokeWidth="2.5"
        strokeLinecap="round"
      />
      <path
        d="M84 36 Q99 50 96 72 Q91 89 72 96"
        fill="none"
        stroke="var(--brand-cross-cut)"
        strokeWidth="2.75"
        strokeLinecap="round"
      />
      <circle cx="31" cy="74" r="4" fill="var(--brand-cross-cut)" />
      <circle cx="84" cy="36" r="4" fill="var(--brand-cross-cut)" />
      <circle cx="96" cy="72" r="4.5" fill="var(--brand-cross-cut)" />
      <circle cx="72" cy="96" r="3.5" fill="var(--brand-cross-cut)" />
    </svg>
  );
}

export function MedSupplyLogo({
  tone = "inherit",
  markSize = 40,
}: {
  tone?: "inherit" | "on-dark";
  markSize?: number;
}) {
  const titleColor = tone === "on-dark" ? "var(--login-ink)" : "var(--ink)";
  const subColor =
    tone === "on-dark" ? "var(--login-ink-muted)" : "var(--ink-muted)";
  return (
    <div style={{ display: "inline-flex", alignItems: "center", gap: "12px" }}>
      <MedSupplyMark size={markSize} />
      <div>
        <div
          style={{
            fontFamily: "var(--font-display)",
            fontSize: markSize > 42 ? "1.65rem" : "1.2rem",
            fontWeight: 600,
            lineHeight: 1.1,
            color: titleColor,
            letterSpacing: "-0.02em",
          }}
        >
          MedSupply
        </div>
        <div
          style={{
            fontFamily: "var(--font-sans)",
            fontSize: "0.8rem",
            fontWeight: 500,
            color: subColor,
          }}
        >
          Clinical Intelligence
        </div>
      </div>
    </div>
  );
}
