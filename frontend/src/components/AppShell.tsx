import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import {
  Activity,
  ArrowLeftRight,
  Boxes,
  ClockAlert,
  FileBarChart2,
  FlaskConical,
  HelpCircle,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Network,
  PackageCheck,
  Scale,
  Settings,
  ShieldCheck,
  Sun,
  WifiOff,
  X,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useTheme } from "../context/ThemeContext";
import { useOnlineStatus } from "../hooks/useOnlineStatus";
import {
  DEFAULT_DISPLAY_TIMEZONE,
  formatDisplayDateTime,
} from "../utils/datetime";
import { BrandEmblem } from "./illustrations/EmptyIllustrations";
import { Button, Chip, Dialog, IconButton } from "./primitives";

interface NavDestination {
  to: string;
  label: string;
  shortLabel: string;
  icon: typeof LayoutDashboard;
}

const NAV_ITEMS: NavDestination[] = [
  { to: "/", label: "Overview", shortLabel: "Overview", icon: LayoutDashboard },
  {
    to: "/inventory",
    label: "Inventory",
    shortLabel: "Inventory",
    icon: Boxes,
  },
  {
    to: "/predictions",
    label: "Predictions",
    shortLabel: "Forecasts",
    icon: Activity,
  },
  {
    to: "/expiry",
    label: "Expiry & Wastage",
    shortLabel: "Expiry",
    icon: ClockAlert,
  },
  {
    to: "/redistribution",
    label: "Redistribution",
    shortLabel: "Transfers",
    icon: ArrowLeftRight,
  },
  {
    to: "/procurement",
    label: "Procurement",
    shortLabel: "Orders",
    icon: PackageCheck,
  },
  {
    to: "/reasoning",
    label: "Decision Reasoning",
    shortLabel: "Reasoning",
    icon: Scale,
  },
  {
    to: "/simulation-lab",
    label: "Simulation Lab",
    shortLabel: "Twin Lab",
    icon: FlaskConical,
  },
  {
    to: "/network",
    label: "Network Health",
    shortLabel: "Network",
    icon: Network,
  },
  {
    to: "/reports",
    label: "Reports",
    shortLabel: "Reports",
    icon: FileBarChart2,
  },
  {
    to: "/approvals-audit",
    label: "Approvals & Audit",
    shortLabel: "Audit",
    icon: ShieldCheck,
  },
  {
    to: "/settings",
    label: "Settings",
    shortLabel: "Settings",
    icon: Settings,
  },
];

const MOBILE_PRIMARY = NAV_ITEMS.slice(0, 4);

export function AppShell({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const online = useOnlineStatus();
  const location = useLocation();
  const navigate = useNavigate();

  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [clockTick, setClockTick] = useState(() => Date.now());

  useEffect(() => {
    const id = window.setInterval(() => setClockTick(Date.now()), 30_000);
    return () => window.clearInterval(id);
  }, []);

  const currentNav =
    NAV_ITEMS.find((n) =>
      n.to === "/"
        ? location.pathname === "/"
        : location.pathname.startsWith(n.to),
    ) ?? NAV_ITEMS[0];

  useEffect(() => {
    setMobileMenuOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const inEditable =
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.tagName === "SELECT" ||
        target?.isContentEditable;
      if (inEditable) return;

      if (event.key === "?") {
        event.preventDefault();
        setShortcutsOpen((prev) => !prev);
      } else if (event.key.toLowerCase() === "d" && event.altKey) {
        event.preventDefault();
        toggleTheme();
      } else if (event.key.toLowerCase() === "g" && event.altKey) {
        event.preventDefault();
        navigate("/");
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [navigate, toggleTheme]);

  return (
    <>
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <div className="shell-viewport">
        {mobileMenuOpen && (
          <button
            type="button"
            className="overlay-dismiss"
            aria-label="Close navigation menu"
            onClick={() => setMobileMenuOpen(false)}
          />
        )}

        <aside
          aria-label="Primary sections"
          className={`floating-rail glass-base ${
            mobileMenuOpen ? "mobile-open glass-raised" : ""
          }`}
        >
          <div
            className="rail-brand"
            style={{ justifyContent: "space-between" }}
          >
            <div className="flex-row">
              <BrandEmblem />
              <div>
                <p className="rail-brand-title">MedSupply</p>
                <span className="text-muted" style={{ fontSize: "12px" }}>
                  Clinical Intelligence
                </span>
              </div>
            </div>
            {mobileMenuOpen && (
              <IconButton
                label="Close menu"
                onClick={() => setMobileMenuOpen(false)}
              >
                <X size={16} aria-hidden="true" />
              </IconButton>
            )}
          </div>

          <nav aria-label="Workspace routes">
            <ul className="rail-nav-list">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                return (
                  <li key={item.to}>
                    <NavLink
                      to={item.to}
                      end={item.to === "/"}
                      className="rail-link"
                    >
                      <Icon size={17} aria-hidden="true" />
                      <span>{item.label}</span>
                    </NavLink>
                  </li>
                );
              })}
            </ul>
          </nav>

          <div
            style={{
              borderTop: "1px solid var(--border-hairline)",
              paddingTop: "12px",
              display: "flex",
              flexDirection: "column",
              gap: "6px",
            }}
          >
            <span className="eyebrow">Scope &amp; Environment</span>
            <span style={{ fontSize: "13px", fontWeight: 600 }}>
              {user?.assigned_facility_id ?? "Full Regional Network"}
            </span>
            <span className="text-muted" style={{ fontSize: "12px" }}>
              App Time ({DEFAULT_DISPLAY_TIMEZONE}):{" "}
              {formatDisplayDateTime(new Date(clockTick))}
            </span>
            <Chip tone="hypothetical">
              {user?.role.startsWith("DEMO_")
                ? `SYNTHETIC DEMO SANDBOX${user.sandbox_id ? ` · ${user.sandbox_id}` : ""}`
                : "SIMULATED DATA"}
            </Chip>
          </div>
        </aside>

        <div className="shell-main-col">
          <header className="shell-header glass-base">
            <div className="flex-row" style={{ gap: "12px" }}>
              <IconButton
                label="Open navigation menu"
                className="mobile-drawer-btn"
                onClick={() => setMobileMenuOpen(true)}
              >
                <Menu size={18} aria-hidden="true" />
              </IconButton>
              <div>
                <span className="eyebrow">Calm Clinical Instrument</span>
                <p
                  style={{
                    margin: 0,
                    fontSize: "15px",
                    fontWeight: 700,
                    color: "var(--ink)",
                  }}
                >
                  {currentNav?.label ?? "Overview"}
                </p>
              </div>
            </div>

            <div className="shell-header-actions">
              <Chip tone="neutral">
                {user?.username ?? "coordinator"} · {user?.role ?? "VIEWER"}
              </Chip>

              <Button
                size="sm"
                onClick={toggleTheme}
                aria-pressed={theme === "dark"}
                title="Switch between Dawn light and Dusk dark surfaces (Alt+D)"
              >
                {theme === "light" ? (
                  <>
                    <Moon size={15} aria-hidden="true" />
                    <span>Dusk mode</span>
                  </>
                ) : (
                  <>
                    <Sun size={15} aria-hidden="true" />
                    <span>Dawn mode</span>
                  </>
                )}
              </Button>

              <IconButton
                label="Keyboard shortcuts help"
                onClick={() => setShortcutsOpen(true)}
                title="Keyboard shortcuts (?)"
              >
                <HelpCircle size={17} aria-hidden="true" />
              </IconButton>

              <Button size="sm" onClick={() => void logout()}>
                <LogOut size={15} aria-hidden="true" />
                <span>Sign out</span>
              </Button>
            </div>
          </header>

          {!online && (
            <div
              className="offline-banner flex-row"
              role="status"
              aria-live="polite"
            >
              <WifiOff size={16} aria-hidden="true" />
              <span>
                Browser connection appears offline. Live API approvals and sync
                actions pause until connectivity returns.
              </span>
            </div>
          )}

          <main id="main-content" tabIndex={-1}>
            {children}
          </main>
        </div>
      </div>

      <nav
        aria-label="Mobile quick navigation"
        className="mobile-bottom-nav glass-raised"
      >
        {MOBILE_PRIMARY.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              className="mobile-bottom-link"
            >
              <Icon size={17} aria-hidden="true" />
              <span>{item.shortLabel}</span>
            </NavLink>
          );
        })}
        <button
          type="button"
          className="mobile-bottom-link"
          style={{ border: 0, background: "transparent", cursor: "pointer" }}
          onClick={() => setMobileMenuOpen(true)}
          aria-expanded={mobileMenuOpen}
        >
          <Menu size={17} aria-hidden="true" />
          <span>More</span>
        </button>
      </nav>

      <Dialog
        open={shortcutsOpen}
        onClose={() => setShortcutsOpen(false)}
        title="Keyboard Navigation & Shortcuts"
        subtitle="Designed for full keyboard and screen-reader operation."
      >
        <div style={{ display: "grid", gap: "10px" }}>
          <div className="flex-between card-inner surface-subtle">
            <span>Open or close this shortcuts help</span>
            <code>?</code>
          </div>
          <div className="flex-between card-inner surface-subtle">
            <span>Toggle Dawn light / Dusk dark surface</span>
            <code>Alt + D</code>
          </div>
          <div className="flex-between card-inner surface-subtle">
            <span>Jump to Regional Overview</span>
            <code>Alt + G</code>
          </div>
          <div className="flex-between card-inner surface-subtle">
            <span>Close any open modal or evidence drawer</span>
            <code>Escape</code>
          </div>
          <div className="flex-between card-inner surface-subtle">
            <span>Skip navigation straight to active workspace</span>
            <code>Tab from page top</code>
          </div>
        </div>
      </Dialog>
    </>
  );
}
