import { Component, type ReactNode } from "react";
import { AlertTriangle, RotateCw } from "lucide-react";
import { Button, Surface } from "./primitives";

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<
  { children: ReactNode },
  ErrorBoundaryState
> {
  public state: ErrorBoundaryState = { hasError: false, message: "" };

  public static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message:
        error.message ||
        "An unexpected client rendering error interrupted this workspace.",
    };
  }

  public componentDidCatch(): void {
    // Handled cleanly in ErrorBoundary fallback UI without polluting console telemetry
  }

  public render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div className="login-stage">
        <Surface variant="opaque" padding="lg" className="login-panel">
          <div className="flex-row" style={{ marginBottom: "12px" }}>
            <AlertTriangle size={20} aria-hidden="true" />
            <h1 className="h2-section" style={{ margin: 0 }}>
              Workspace recovery needed
            </h1>
          </div>
          <p className="text-muted" style={{ marginBottom: "20px" }}>
            {this.state.message}
          </p>
          <div className="flex-row">
            <Button
              variant="primary"
              onClick={() => {
                this.setState({ hasError: false, message: "" });
                window.location.assign("/");
              }}
            >
              <RotateCw size={16} aria-hidden="true" />
              Reload overview
            </Button>
          </div>
        </Surface>
      </div>
    );
  }
}
