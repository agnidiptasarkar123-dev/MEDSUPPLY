import type { ReactNode } from "react";

export function EmptyIllustration({
  variant = "calm",
}: {
  variant?: "calm" | "network" | "audit";
}) {
  if (variant === "network") {
    return (
      <svg
        width="120"
        height="88"
        viewBox="0 0 120 88"
        aria-hidden="true"
        style={{ display: "block", marginBottom: "8px" }}
      >
        <path
          d="M18 58C10 38 28 14 54 16C79 18 108 32 104 54C100 76 26 78 18 58Z"
          fill="#FF9F6B"
          fillOpacity="0.22"
        />
        <circle cx="34" cy="48" r="10" fill="#6B3FA0" fillOpacity="0.78" />
        <circle
          cx="84"
          cy="34"
          r="10"
          fill="#F4A6B8"
          stroke="#6B3FA0"
          strokeWidth="2"
        />
        <path
          d="M44 45L74 37"
          stroke="#5E4F63"
          strokeWidth="2.5"
          strokeDasharray="4 4"
        />
      </svg>
    );
  }
  if (variant === "audit") {
    return (
      <svg
        width="120"
        height="88"
        viewBox="0 0 120 88"
        aria-hidden="true"
        style={{ display: "block", marginBottom: "8px" }}
      >
        <path
          d="M20 44C18 22 44 10 72 16C98 22 108 50 92 68C76 86 22 66 20 44Z"
          fill="#F2B84B"
          fillOpacity="0.25"
        />
        <rect
          x="34"
          y="24"
          width="52"
          height="40"
          rx="10"
          fill="#FFFDFB"
          stroke="#6B3FA0"
          strokeWidth="2"
        />
        <path
          d="M46 40h28M46 50h18"
          stroke="#5E4F63"
          strokeWidth="2.5"
          strokeLinecap="round"
        />
      </svg>
    );
  }
  return (
    <svg
      width="120"
      height="88"
      viewBox="0 0 120 88"
      aria-hidden="true"
      style={{ display: "block", marginBottom: "8px" }}
    >
      <path
        d="M16 48C14 24 38 12 66 16C94 20 108 42 96 62C84 82 18 72 16 48Z"
        fill="#F4A6B8"
        fillOpacity="0.24"
      />
      <circle cx="58" cy="44" r="16" fill="#FF9F6B" fillOpacity="0.75" />
      <path
        d="M51 44l5 5 10-11"
        fill="none"
        stroke="#2A1F2D"
        strokeWidth="2.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function KpiOrganicBlob({ tone }: { tone: 1 | 2 | 3 | 4 }) {
  const fill = `var(--kpi-blob-${tone})`;
  const paths: Record<1 | 2 | 3 | 4, string> = {
    1: "M24,62 C12,34 38,8 72,14 C104,20 122,52 108,84 C94,116 36,90 24,62 Z",
    2: "M18,52 C22,22 56,10 88,22 C118,34 114,76 86,96 C58,116 14,82 18,52 Z",
    3: "M28,44 C38,16 74,10 98,30 C122,50 112,92 78,104 C44,116 18,72 28,44 Z",
    4: "M20,66 C14,36 44,12 78,18 C110,24 120,60 98,88 C76,116 26,96 20,66 Z",
  };
  return (
    <svg className="kpi-blob-svg" viewBox="0 0 128 128" aria-hidden="true">
      <path d={paths[tone]} fill={fill} />
    </svg>
  );
}

export function BrandEmblem(): ReactNode {
  return (
    <svg
      width="34"
      height="34"
      viewBox="0 0 64 64"
      aria-hidden="true"
      style={{ flexShrink: 0 }}
    >
      <rect x="4" y="4" width="56" height="56" rx="18" fill="var(--accent)" />
      <circle cx="23" cy="23" r="9" fill="var(--accent-warm)" />
      <path
        d="M32 18v28M18 32h28"
        stroke="var(--accent-contrast)"
        strokeWidth="5"
        strokeLinecap="round"
      />
    </svg>
  );
}
