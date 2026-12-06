import type { CSSProperties, HTMLAttributes, ReactNode } from "react";

interface SurfaceProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  variant?: "opaque" | "subtle" | "hero";
  padding?: "sm" | "md" | "lg";
}

export function Surface({
  children,
  variant = "opaque",
  padding = "md",
  className = "",
  style,
  ...rest
}: SurfaceProps) {
  const baseClass =
    variant === "subtle"
      ? "surface-subtle card-inner"
      : variant === "hero"
        ? "glass-raised hero-signature"
        : "surface-opaque card-page";

  const padStyle: CSSProperties =
    padding === "sm"
      ? { padding: "var(--space-4)" }
      : padding === "lg"
        ? { padding: "var(--space-8)" }
        : {};

  return (
    <div
      className={`${baseClass} ${className}`.trim()}
      style={{ ...padStyle, ...style }}
      {...rest}
    >
      {children}
    </div>
  );
}

interface GlassSurfaceProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  level?: "base" | "raised";
  heroShape?: boolean;
}

export function GlassSurface({
  children,
  level = "base",
  heroShape = false,
  className = "",
  ...rest
}: GlassSurfaceProps) {
  const lvlClass = level === "raised" ? "glass-raised" : "glass-base";
  const shapeClass = heroShape ? "hero-signature" : "card-page";
  return (
    <div className={`${lvlClass} ${shapeClass} ${className}`.trim()} {...rest}>
      {children}
    </div>
  );
}

export function PageContainer({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return <div className={`page-container ${className}`.trim()}>{children}</div>;
}
