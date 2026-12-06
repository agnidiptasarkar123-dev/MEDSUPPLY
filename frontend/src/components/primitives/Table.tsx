import { ArrowDownUp } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./Button";

export function Table({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <div
      className="ms-table-wrap"
      role="region"
      aria-label={label}
      tabIndex={0}
    >
      <table className="ms-table">{children}</table>
    </div>
  );
}

export function SortableHeader({
  label,
  active,
  direction,
  onToggle,
  onSort,
}: {
  label: string;
  active: boolean;
  direction: "asc" | "desc";
  onToggle?: () => void;
  onSort?: () => void;
}) {
  const handleSort = onSort ?? onToggle;
  return (
    <th
      scope="col"
      aria-sort={
        active ? (direction === "asc" ? "ascending" : "descending") : "none"
      }
    >
      <button
        type="button"
        onClick={handleSort}
        style={{
          background: "transparent",
          border: 0,
          padding: 0,
          font: "inherit",
          color: "inherit",
          fontWeight: 700,
          letterSpacing: "inherit",
          textTransform: "inherit",
          display: "inline-flex",
          alignItems: "center",
          gap: "4px",
          cursor: "pointer",
        }}
      >
        <span>{label}</span>
        <ArrowDownUp size={12} strokeWidth={1.8} aria-hidden="true" />
      </button>
    </th>
  );
}

export function TablePagination({
  page,
  totalPages,
  totalItems,
  onPageChange,
}: {
  page: number;
  totalPages: number;
  totalItems: number;
  onPageChange: (nextPage: number) => void;
}) {
  return (
    <div
      style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        flexWrap: "wrap",
        gap: "var(--space-3)",
        marginTop: "var(--space-4)",
      }}
    >
      <span className="type-body-sm num-tabular">
        Page {page} of {Math.max(1, totalPages)} ({totalItems} records)
      </span>
      <div style={{ display: "flex", gap: "var(--space-2)" }}>
        <Button
          size="sm"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
        >
          Previous page
        </Button>
        <Button
          size="sm"
          disabled={page >= totalPages}
          onClick={() => onPageChange(page + 1)}
        >
          Next page
        </Button>
      </div>
    </div>
  );
}
