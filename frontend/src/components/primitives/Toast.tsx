import {
  createContext,
  useCallback,
  useContext,
  useState,
  type ReactNode,
} from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Info,
  X,
} from "lucide-react";
import { IconButton } from "./Button";

export interface ToastItem {
  id: string;
  tone: "success" | "error" | "info" | "warning";
  message: string;
}

interface ToastContextValue {
  pushToast: (message: string, tone?: ToastItem["tone"]) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const pushToast = useCallback(
    (message: string, tone: ToastItem["tone"] = "info") => {
      const id = `${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
      setToasts((prev) => [...prev.slice(-3), { id, tone, message }]);
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 5500);
    },
    [],
  );

  const dismiss = (id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  };

  return (
    <ToastContext.Provider value={{ pushToast }}>
      {children}
      <div className="toast-stack" aria-live="polite" aria-atomic="false">
        {toasts.map((t) => {
          const colors =
            t.tone === "success"
              ? {
                  bg: "var(--status-approved-bg)",
                  fg: "var(--status-approved-fg)",
                  border: "var(--status-approved-border)",
                }
              : t.tone === "error"
                ? {
                    bg: "var(--status-critical-bg)",
                    fg: "var(--status-critical-fg)",
                    border: "var(--status-critical-border)",
                  }
                : t.tone === "warning"
                  ? {
                      bg: "var(--status-high-bg)",
                      fg: "var(--status-high-fg)",
                      border: "var(--status-high-border)",
                    }
                  : {
                      bg: "var(--surface-opaque)",
                      fg: "var(--ink)",
                      border: "var(--border-control)",
                    };
          const Icon =
            t.tone === "success"
              ? CheckCircle2
              : t.tone === "error"
                ? AlertCircle
                : t.tone === "warning"
                  ? AlertTriangle
                  : Info;
          return (
            <div
              key={t.id}
              role={t.tone === "error" ? "alert" : "status"}
              className="toast-item"
              style={{
                background: colors.bg,
                color: colors.fg,
                border: `1px solid ${colors.border}`,
                boxShadow: "var(--shadow-soft)",
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: "8px",
                  fontSize: "var(--text-sm)",
                  fontWeight: 600,
                }}
              >
                <Icon
                  size={17}
                  strokeWidth={1.8}
                  aria-hidden="true"
                  style={{ flexShrink: 0, marginTop: "2px" }}
                />
                <span>{t.message}</span>
              </div>
              <IconButton
                label="Dismiss notification"
                onClick={() => dismiss(t.id)}
              >
                <X size={14} aria-hidden="true" />
              </IconButton>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast must be used inside ToastProvider");
  return ctx;
}
