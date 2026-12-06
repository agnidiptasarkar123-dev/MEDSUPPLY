import type { ButtonHTMLAttributes, ReactNode } from "react";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "default" | "secondary" | "primary" | "danger";
  size?: "sm" | "md";
  loading?: boolean;
  children: ReactNode;
}

export function Button({
  variant = "default",
  size = "md",
  loading = false,
  disabled,
  className = "",
  type = "button",
  children,
  ...rest
}: ButtonProps) {
  const varClass =
    variant === "primary"
      ? "ms-btn-primary"
      : variant === "danger"
        ? "ms-btn-danger"
        : "";
  const sizeClass = size === "sm" ? "ms-btn-sm" : "";
  return (
    <button
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={`ms-btn interactive-motion ${varClass} ${sizeClass} ${className}`.trim()}
      {...rest}
    >
      {children}
    </button>
  );
}

interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  children: ReactNode;
  variant?: "default" | "primary";
}

export function IconButton({
  label,
  children,
  variant = "default",
  className = "",
  type = "button",
  ...rest
}: IconButtonProps) {
  return (
    <button
      type={type}
      aria-label={label}
      title={label}
      className={`ms-btn ms-btn-sm interactive-motion ${variant === "primary" ? "ms-btn-primary" : ""} ${className}`.trim()}
      style={{ padding: "0 var(--space-2)", minWidth: "36px" }}
      {...rest}
    >
      {children}
    </button>
  );
}
