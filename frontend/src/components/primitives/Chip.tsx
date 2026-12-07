import {
  AlertOctagon,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  FlaskConical,
  HelpCircle,
  Send,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import type { CSSProperties, ReactNode } from "react";

export function Chip({
  children,
  tone = "neutral",
  className = "",
}: {
  children: ReactNode;
  tone?: "neutral" | "accent" | "hypothetical";
  className?: string;
}) {
  const styles: Record<string, CSSProperties> = {
    neutral: {
      background: "var(--surface-subtle)",
      color: "var(--ink)",
      borderColor: "var(--border-hairline)",
    },
    accent: {
      background: "var(--accent-soft)",
      color: "var(--ink)",
      borderColor: "var(--accent)",
    },
    hypothetical: {
      background: "var(--status-hypothetical-bg)",
      color: "var(--status-hypothetical-fg)",
      borderColor: "var(--status-hypothetical-border)",
      borderStyle: "dashed",
    },
  };
  return (
    <span className={`ms-chip ${className}`.trim()} style={styles[tone]}>
      {children}
    </span>
  );
}

interface StatusTokenSpec {
  bg: string;
  fg: string;
  border: string;
  dashed?: boolean;
  icon: ReactNode;
  label: string;
}

const STATUS_MAP: Record<string, StatusTokenSpec> = {
  CRITICAL: {
    bg: "var(--status-critical-bg)",
    fg: "var(--status-critical-fg)",
    border: "var(--status-critical-border)",
    icon: <AlertOctagon size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Critical",
  },
  HIGH: {
    bg: "var(--status-high-bg)",
    fg: "var(--status-high-fg)",
    border: "var(--status-high-border)",
    icon: <AlertTriangle size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "High Risk",
  },
  MEDIUM: {
    bg: "var(--status-medium-bg)",
    fg: "var(--status-medium-fg)",
    border: "var(--status-medium-border)",
    icon: <Clock size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Medium",
  },
  LOW: {
    bg: "var(--status-low-bg)",
    fg: "var(--status-low-fg)",
    border: "var(--status-low-border)",
    icon: <CheckCircle2 size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Low Risk",
  },
  HEALTHY: {
    bg: "var(--status-healthy-bg)",
    fg: "var(--status-healthy-fg)",
    border: "var(--status-healthy-border)",
    icon: <CheckCircle2 size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Healthy",
  },
  VERIFIED: {
    bg: "var(--status-approved-bg)",
    fg: "var(--status-approved-fg)",
    border: "var(--status-approved-border)",
    icon: <ShieldCheck size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Verified",
  },
  APPROVED: {
    bg: "var(--status-approved-bg)",
    fg: "var(--status-approved-fg)",
    border: "var(--status-approved-border)",
    icon: <ShieldCheck size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Approved",
  },
  COMPLETED: {
    bg: "var(--status-approved-bg)",
    fg: "var(--status-approved-fg)",
    border: "var(--status-approved-border)",
    icon: <CheckCircle2 size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Completed",
  },
  SIMULATED_RECEIVED: {
    bg: "var(--status-approved-bg)",
    fg: "var(--status-approved-fg)",
    border: "var(--status-approved-border)",
    icon: <CheckCircle2 size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Received",
  },
  PROPOSED: {
    bg: "var(--status-proposed-bg)",
    fg: "var(--status-proposed-fg)",
    border: "var(--status-proposed-border)",
    icon: <ArrowRight size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Proposed",
  },
  PENDING: {
    bg: "var(--status-proposed-bg)",
    fg: "var(--status-proposed-fg)",
    border: "var(--status-proposed-border)",
    icon: <Clock size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Pending",
  },
  REQUIRES_REVIEW: {
    bg: "var(--status-high-bg)",
    fg: "var(--status-high-fg)",
    border: "var(--status-high-border)",
    icon: <AlertTriangle size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Needs Review",
  },
  REJECTED: {
    bg: "var(--status-rejected-bg)",
    fg: "var(--status-rejected-fg)",
    border: "var(--status-rejected-border)",
    icon: <XCircle size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Rejected",
  },
  FAILED: {
    bg: "var(--status-rejected-bg)",
    fg: "var(--status-rejected-fg)",
    border: "var(--status-rejected-border)",
    icon: <XCircle size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Failed",
  },
  IN_TRANSIT: {
    bg: "var(--status-transit-bg)",
    fg: "var(--status-transit-fg)",
    border: "var(--status-transit-border)",
    icon: <Send size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "In Transit",
  },
  SIMULATED_ORDERED: {
    bg: "var(--status-transit-bg)",
    fg: "var(--status-transit-fg)",
    border: "var(--status-transit-border)",
    icon: <Send size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Ordered",
  },
  HYPOTHETICAL: {
    bg: "var(--status-hypothetical-bg)",
    fg: "var(--status-hypothetical-fg)",
    border: "var(--status-hypothetical-border)",
    dashed: true,
    icon: <FlaskConical size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Hypothetical",
  },
  INSUFFICIENT_EVIDENCE: {
    bg: "var(--status-unknown-bg)",
    fg: "var(--status-unknown-fg)",
    border: "var(--status-unknown-border)",
    icon: <HelpCircle size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Insufficient Evidence",
  },
  INSUFFICIENT_DATA: {
    bg: "var(--status-unknown-bg)",
    fg: "var(--status-unknown-fg)",
    border: "var(--status-unknown-border)",
    icon: <HelpCircle size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Insufficient Data",
  },
  UNKNOWN: {
    bg: "var(--status-unknown-bg)",
    fg: "var(--status-unknown-fg)",
    border: "var(--status-unknown-border)",
    icon: <HelpCircle size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Unknown",
  },
  IMPROVED: {
    bg: "var(--status-healthy-bg)",
    fg: "var(--status-healthy-fg)",
    border: "var(--status-healthy-border)",
    icon: <CheckCircle2 size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Improved",
  },
  WORSENED: {
    bg: "var(--status-critical-bg)",
    fg: "var(--status-critical-fg)",
    border: "var(--status-critical-border)",
    icon: <AlertOctagon size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Worsened",
  },
  UNCHANGED: {
    bg: "var(--status-unknown-bg)",
    fg: "var(--status-unknown-fg)",
    border: "var(--status-unknown-border)",
    icon: <Clock size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Unchanged",
  },
  CONTEXTUAL_CHANGE: {
    bg: "var(--status-medium-bg)",
    fg: "var(--status-medium-fg)",
    border: "var(--status-medium-border)",
    icon: <FlaskConical size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Contextual Change",
  },
  DRAFT: {
    bg: "var(--status-unknown-bg)",
    fg: "var(--status-unknown-fg)",
    border: "var(--status-unknown-border)",
    icon: <Clock size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Draft",
  },
  EMAIL_VERIFICATION_PENDING: {
    bg: "var(--status-proposed-bg)",
    fg: "var(--status-proposed-fg)",
    border: "var(--status-proposed-border)",
    icon: <Clock size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Verify Email",
  },
  PENDING_ADMIN_APPROVAL: {
    bg: "var(--status-proposed-bg)",
    fg: "var(--status-proposed-fg)",
    border: "var(--status-proposed-border)",
    icon: <Clock size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Pending Admin Approval",
  },
  CANCELLED: {
    bg: "var(--status-unknown-bg)",
    fg: "var(--status-unknown-fg)",
    border: "var(--status-unknown-border)",
    icon: <XCircle size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: "Cancelled",
  },
};

export function StatusBadge({
  status,
  displayText,
}: {
  status: string;
  displayText?: string;
}) {
  const norm = status.trim().toUpperCase();
  const spec: StatusTokenSpec = STATUS_MAP[norm] ?? {
    bg: "var(--status-unknown-bg)",
    fg: "var(--status-unknown-fg)",
    border: "var(--status-unknown-border)",
    dashed: false,
    icon: <HelpCircle size={13} strokeWidth={1.85} aria-hidden="true" />,
    label: norm.replaceAll("_", " "),
  };

  return (
    <span
      className="ms-chip"
      style={{
        background: spec.bg,
        color: spec.fg,
        borderColor: spec.border,
        borderStyle: spec.dashed ? "dashed" : "solid",
      }}
    >
      {spec.icon}
      <span>{displayText ?? spec.label}</span>
    </span>
  );
}
