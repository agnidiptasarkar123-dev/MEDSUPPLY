import { useId } from "react";
import { Search } from "lucide-react";
import type {
  InputHTMLAttributes,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from "react";

export function Input({
  id,
  label,
  errorText,
  ...rest
}: InputHTMLAttributes<HTMLInputElement> & {
  id?: string;
  label: string;
  errorText?: string;
}) {
  const autoId = useId();
  const controlId = id ?? autoId;
  return (
    <div className="ms-field">
      <label htmlFor={controlId}>{label}</label>
      <input
        id={controlId}
        className="ms-control"
        aria-invalid={Boolean(errorText)}
        {...rest}
      />
      {errorText && (
        <span
          role="alert"
          style={{
            fontSize: "var(--text-xs)",
            color: "var(--status-critical-fg)",
          }}
        >
          {errorText}
        </span>
      )}
    </div>
  );
}

export function Select({
  id,
  label,
  children,
  ...rest
}: SelectHTMLAttributes<HTMLSelectElement> & { id?: string; label: string }) {
  const autoId = useId();
  const controlId = id ?? autoId;
  return (
    <div className="ms-field">
      <label htmlFor={controlId}>{label}</label>
      <select id={controlId} className="ms-control" {...rest}>
        {children}
      </select>
    </div>
  );
}

export function Textarea({
  id,
  label,
  errorText,
  ...rest
}: TextareaHTMLAttributes<HTMLTextAreaElement> & {
  id?: string;
  label: string;
  errorText?: string;
}) {
  const autoId = useId();
  const controlId = id ?? autoId;
  return (
    <div className="ms-field">
      <label htmlFor={controlId}>{label}</label>
      <textarea
        id={controlId}
        className="ms-control"
        style={{ minHeight: "88px", resize: "vertical" }}
        aria-invalid={Boolean(errorText)}
        {...rest}
      />
      {errorText && (
        <span
          role="alert"
          style={{
            fontSize: "var(--text-xs)",
            color: "var(--status-critical-fg)",
          }}
        >
          {errorText}
        </span>
      )}
    </div>
  );
}

export function Checkbox({
  id,
  label,
  checked,
  onChange,
  disabled,
}: {
  id: string;
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <label
      htmlFor={id}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: "var(--space-2)",
        minHeight: "36px",
        cursor: disabled ? "not-allowed" : "pointer",
        fontSize: "var(--text-sm)",
        fontWeight: 600,
      }}
    >
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        style={{ width: "18px", height: "18px", accentColor: "var(--accent)" }}
      />
      <span>{label}</span>
    </label>
  );
}

export function SearchField({
  id,
  label,
  value,
  onChange,
  onClear,
  placeholder = "Search...",
}: {
  id?: string;
  label: string;
  value: string;
  onChange: (ev: { target: { value: string } }) => void;
  onClear?: () => void;
  placeholder?: string;
}) {
  const autoId = useId();
  const controlId = id ?? autoId;
  return (
    <div className="ms-field">
      <label htmlFor={controlId}>{label}</label>
      <div style={{ position: "relative" }}>
        <Search
          size={16}
          strokeWidth={1.75}
          aria-hidden="true"
          style={{
            position: "absolute",
            left: "12px",
            top: "50%",
            transform: "translateY(-50%)",
            color: "var(--ink-muted)",
            pointerEvents: "none",
          }}
        />
        <input
          id={controlId}
          type="search"
          className="ms-control"
          style={{
            paddingLeft: "36px",
            paddingRight: value && onClear ? "64px" : undefined,
          }}
          placeholder={placeholder}
          value={value}
          onChange={(e) => onChange(e)}
        />
        {value && onClear && (
          <button
            type="button"
            className="ms-btn ms-btn-sm"
            onClick={onClear}
            style={{
              position: "absolute",
              right: "6px",
              top: "50%",
              transform: "translateY(-50%)",
              minHeight: "28px",
            }}
          >
            Clear
          </button>
        )}
      </div>
    </div>
  );
}
