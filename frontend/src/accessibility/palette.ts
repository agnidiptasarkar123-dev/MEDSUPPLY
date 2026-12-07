/**
 * Authoritative Dawn & Dusk accessibility contrast audit matrix.
 * Mirrors styles/themes.css verbatim so contrast math is continuously verifiable.
 */

export interface RgbColor {
  r: number;
  g: number;
  b: number;
}

export interface ContrastAuditPair {
  id: string;
  theme: "light" | "dark";
  foreground: string;
  background: string;
  alphaComposite?: {
    fgOverBgHex: string;
    alpha: number;
    underlayHex: string;
  };
  minRatio: number;
  category: "body" | "muted" | "status" | "button" | "control-border" | "chart";
}

export function parseHex(hex: string): RgbColor {
  const clean = hex.trim().replace(/^#/, "");
  if (clean.length === 3) {
    const c0 = clean.charAt(0);
    const c1 = clean.charAt(1);
    const c2 = clean.charAt(2);
    return {
      r: parseInt(c0 + c0, 16),
      g: parseInt(c1 + c1, 16),
      b: parseInt(c2 + c2, 16),
    };
  }
  if (clean.length !== 6) {
    throw new Error(`Invalid hex color: ${hex}`);
  }
  return {
    r: parseInt(clean.slice(0, 2), 16),
    g: parseInt(clean.slice(2, 4), 16),
    b: parseInt(clean.slice(4, 6), 16),
  };
}

export function alphaCompositeHex(
  overlayHex: string,
  alpha: number,
  underlayHex: string,
): string {
  const fg = parseHex(overlayHex);
  const bg = parseHex(underlayHex);
  const r = Math.round(fg.r * alpha + bg.r * (1 - alpha));
  const g = Math.round(fg.g * alpha + bg.g * (1 - alpha));
  const b = Math.round(fg.b * alpha + bg.b * (1 - alpha));
  return `#${r.toString(16).padStart(2, "0")}${g.toString(16).padStart(2, "0")}${b.toString(16).padStart(2, "0")}`;
}

function channelLuminance(c: number): number {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
}

export function relativeLuminance(hex: string): number {
  const { r, g, b } = parseHex(hex);
  return (
    0.2126 * channelLuminance(r) +
    0.7152 * channelLuminance(g) +
    0.0722 * channelLuminance(b)
  );
}

export function contrastRatio(hexA: string, hexB: string): number {
  const l1 = relativeLuminance(hexA);
  const l2 = relativeLuminance(hexB);
  const hi = Math.max(l1, l2);
  const lo = Math.min(l1, l2);
  return (hi + 0.05) / (lo + 0.05);
}

// Compute effective background under translucent Dawn & Dusk mesh + glass
const DAWN_MESH_BLOBS = ["#ff9f6b", "#6b3fa0", "#f4a6b8", "#f7e3a1"] as const;
const DUSK_MESH_BLOBS = ["#5a2b52", "#4b2b74", "#632b45", "#4f3d28"] as const;

export const DAWN_WORST_GLASS_UNDERLAYS = DAWN_MESH_BLOBS.map((blob) => {
  const meshOnCanvas = alphaCompositeHex(blob, 0.34, "#f6efe9");
  return alphaCompositeHex("#ffffff", 0.46, meshOnCanvas);
});

export const DUSK_WORST_GLASS_UNDERLAYS = DUSK_MESH_BLOBS.map((blob) => {
  const meshOnCanvas = alphaCompositeHex(blob, 0.42, "#21122b");
  return alphaCompositeHex("#271534", 0.72, meshOnCanvas);
});

export const CONTRAST_AUDIT_PAIRS: ContrastAuditPair[] = [
  // Dawn opaque & canvas pairs
  {
    id: "dawn-ink-on-canvas",
    theme: "light",
    foreground: "#2a1f2d",
    background: "#f6efe9",
    minRatio: 4.5,
    category: "body",
  },
  {
    id: "dawn-muted-on-canvas",
    theme: "light",
    foreground: "#5e4f63",
    background: "#f6efe9",
    minRatio: 4.5,
    category: "muted",
  },
  {
    id: "dawn-ink-on-opaque",
    theme: "light",
    foreground: "#2a1f2d",
    background: "#fffdfb",
    minRatio: 4.5,
    category: "body",
  },
  {
    id: "dawn-muted-on-opaque",
    theme: "light",
    foreground: "#5e4f63",
    background: "#fffdfb",
    minRatio: 4.5,
    category: "muted",
  },
  // Dawn glass worst-case blobs (lowest opacity stop 0.46)
  ...DAWN_WORST_GLASS_UNDERLAYS.flatMap((glassBg, idx) => [
    {
      id: `dawn-ink-on-glass-blob-${idx + 1}`,
      theme: "light" as const,
      foreground: "#2a1f2d",
      background: glassBg,
      minRatio: 4.5,
      category: "body" as const,
    },
    {
      id: `dawn-muted-on-glass-blob-${idx + 1}`,
      theme: "light" as const,
      foreground: "#5e4f63",
      background: glassBg,
      minRatio: 4.5,
      category: "muted" as const,
    },
    {
      id: `dawn-accent-on-glass-blob-${idx + 1}`,
      theme: "light" as const,
      foreground: "#6b3fa0",
      background: glassBg,
      minRatio: 4.5,
      category: "body" as const,
    },
  ]),
  // Dawn buttons & statuses
  {
    id: "dawn-primary-btn",
    theme: "light",
    foreground: "#fffdfb",
    background: "#6b3fa0",
    minRatio: 4.5,
    category: "button",
  },
  {
    id: "dawn-danger-btn",
    theme: "light",
    foreground: "#fffdfb",
    background: "#a82d13",
    minRatio: 4.5,
    category: "button",
  },
  {
    id: "dawn-status-critical",
    theme: "light",
    foreground: "#a82d13",
    background: "#fdf1ed",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dawn-status-high",
    theme: "light",
    foreground: "#6f4504",
    background: "#fcf2dc",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dawn-status-medium",
    theme: "light",
    foreground: "#542e83",
    background: "#f1eaf9",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dawn-status-healthy",
    theme: "light",
    foreground: "#0e7a6b",
    background: "#ebf7f5",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dawn-status-proposed",
    theme: "light",
    foreground: "#8c340b",
    background: "#fff1e9",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dawn-status-rejected",
    theme: "light",
    foreground: "#932040",
    background: "#fdf0f3",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dawn-status-hypothetical",
    theme: "light",
    foreground: "#5e4406",
    background: "#fdf5e4",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dawn-control-border",
    theme: "light",
    foreground: alphaCompositeHex("#2a1f2d", 0.5, "#fffdfb"),
    background: "#fffdfb",
    minRatio: 3.0,
    category: "control-border",
  },
  // Dusk opaque & canvas pairs
  {
    id: "dusk-ink-on-canvas",
    theme: "dark",
    foreground: "#f5ecf2",
    background: "#21122b",
    minRatio: 4.5,
    category: "body",
  },
  {
    id: "dusk-muted-on-canvas",
    theme: "dark",
    foreground: "#cdb9d0",
    background: "#21122b",
    minRatio: 4.5,
    category: "muted",
  },
  {
    id: "dusk-ink-on-opaque",
    theme: "dark",
    foreground: "#f5ecf2",
    background: "#2c1939",
    minRatio: 4.5,
    category: "body",
  },
  {
    id: "dusk-muted-on-opaque",
    theme: "dark",
    foreground: "#cdb9d0",
    background: "#2c1939",
    minRatio: 4.5,
    category: "muted",
  },
  ...DUSK_WORST_GLASS_UNDERLAYS.flatMap((glassBg, idx) => [
    {
      id: `dusk-ink-on-glass-blob-${idx + 1}`,
      theme: "dark" as const,
      foreground: "#f5ecf2",
      background: glassBg,
      minRatio: 4.5,
      category: "body" as const,
    },
    {
      id: `dusk-muted-on-glass-blob-${idx + 1}`,
      theme: "dark" as const,
      foreground: "#cdb9d0",
      background: glassBg,
      minRatio: 4.5,
      category: "muted" as const,
    },
    {
      id: `dusk-accent-on-glass-blob-${idx + 1}`,
      theme: "dark" as const,
      foreground: "#c9a7eb",
      background: glassBg,
      minRatio: 4.5,
      category: "body" as const,
    },
  ]),
  {
    id: "dusk-primary-btn",
    theme: "dark",
    foreground: "#21122b",
    background: "#c9a7eb",
    minRatio: 4.5,
    category: "button",
  },
  {
    id: "dusk-danger-btn",
    theme: "dark",
    foreground: "#fffdfb",
    background: "#a82d13",
    minRatio: 4.5,
    category: "button",
  },
  {
    id: "dusk-status-critical",
    theme: "dark",
    foreground: "#ffaa94",
    background: "#451d26",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dusk-status-high",
    theme: "dark",
    foreground: "#fbd074",
    background: "#3f2d18",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dusk-status-medium",
    theme: "dark",
    foreground: "#d9bef4",
    background: "#38234d",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dusk-status-healthy",
    theme: "dark",
    foreground: "#75ead6",
    background: "#153338",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dusk-status-proposed",
    theme: "dark",
    foreground: "#ffc09e",
    background: "#45261e",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dusk-status-rejected",
    theme: "dark",
    foreground: "#f9b9c8",
    background: "#451e31",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dusk-status-hypothetical",
    theme: "dark",
    foreground: "#fce9b4",
    background: "#3e2e19",
    minRatio: 4.5,
    category: "status",
  },
  {
    id: "dusk-control-border",
    theme: "dark",
    foreground: alphaCompositeHex("#cdb9d0", 0.52, "#2c1939"),
    background: "#2c1939",
    minRatio: 3.0,
    category: "control-border",
  },
  // Split Glass Login Aubergine Tokens
  {
    id: "login-ink-on-glass",
    theme: "dark",
    foreground: "#f5ecf2",
    background: alphaCompositeHex("#1c0f27", 0.74, "#21122b"),
    minRatio: 4.5,
    category: "body",
  },
  {
    id: "login-muted-on-glass",
    theme: "dark",
    foreground: "#cdb9d0",
    background: alphaCompositeHex("#1c0f27", 0.74, "#21122b"),
    minRatio: 4.5,
    category: "muted",
  },
  {
    id: "login-accent-on-glass",
    theme: "dark",
    foreground: "#c9a7eb",
    background: alphaCompositeHex("#1c0f27", 0.74, "#21122b"),
    minRatio: 4.5,
    category: "button",
  },
  {
    id: "login-control-border",
    theme: "dark",
    foreground: alphaCompositeHex("#cdb9d0", 0.48, "#1a0e25"),
    background: "#1a0e25",
    minRatio: 3.0,
    category: "control-border",
  },
  {
    id: "login-ink-on-control",
    theme: "dark",
    foreground: "#f5ecf2",
    background: alphaCompositeHex("#1a0e25", 0.78, "#21122b"),
    minRatio: 4.5,
    category: "body",
  },
];
