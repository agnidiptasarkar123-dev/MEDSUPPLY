import { useEffect, useRef, type ReactNode } from "react";
import { X } from "lucide-react";
import { IconButton } from "./Button";

export function Tabs({
  items,
  activeKey,
  onChange,
  label,
}: {
  items: Array<{ key: string; label: string }>;
  activeKey: string;
  onChange: (key: string) => void;
  label: string;
}) {
  return (
    <div
      role="tablist"
      aria-label={label}
      style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}
    >
      {items.map((item, idx) => {
        const active = item.key === activeKey;
        return (
          <button
            key={item.key}
            role="tab"
            type="button"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            className={`ms-btn ms-btn-sm ${active ? "ms-btn-primary" : ""}`}
            onClick={() => onChange(item.key)}
            onKeyDown={(ev) => {
              if (ev.key === "ArrowRight") {
                const next = items[(idx + 1) % items.length];
                if (next) onChange(next.key);
              } else if (ev.key === "ArrowLeft") {
                const prev = items[(idx - 1 + items.length) % items.length];
                if (prev) onChange(prev.key);
              }
            }}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}

export function Dialog({
  open,
  title,
  onClose,
  children,
  variant = "modal",
  subtitle,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  variant?: "modal" | "drawer";
  subtitle?: string;
}) {
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    panelRef.current?.focus();

    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        onClose();
        return;
      }
      if (ev.key === "Tab" && panelRef.current) {
        const focusables = panelRef.current.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (ev.shiftKey && document.activeElement === first) {
          ev.preventDefault();
          last?.focus();
        } else if (!ev.shiftKey && document.activeElement === last) {
          ev.preventDefault();
          first?.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      previouslyFocused?.focus();
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className={`overlay-backdrop ${variant === "drawer" ? "overlay-backdrop-end" : ""}`}
    >
      <button
        type="button"
        className="overlay-dismiss"
        aria-label={`Close ${title}`}
        onClick={onClose}
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="ms-dialog-title"
        tabIndex={-1}
        className={`glass-raised ${variant === "drawer" ? "overlay-drawer" : "overlay-panel"}`}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "flex-start",
            gap: "var(--space-4)",
            marginBottom: "var(--space-4)",
          }}
        >
          <div>
            {subtitle && <span className="type-caption">{subtitle}</span>}
            <h2
              id="ms-dialog-title"
              className="type-section-title"
              style={{ marginTop: "2px" }}
            >
              {title}
            </h2>
          </div>
          <IconButton label={`Close ${title}`} onClick={onClose}>
            <X size={16} strokeWidth={1.75} aria-hidden="true" />
          </IconButton>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Tooltip({
  text,
  children,
}: {
  text: string;
  children: ReactNode;
}) {
  return (
    <span
      title={text}
      style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}
    >
      {children}
    </span>
  );
}
