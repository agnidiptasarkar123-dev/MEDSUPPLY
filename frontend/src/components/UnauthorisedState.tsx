import { ShieldAlert } from "lucide-react";
import { Chip, Surface } from "./primitives";

export function UnauthorisedState({
  feature,
  requiredRoles,
  currentRole,
}: {
  feature: string;
  requiredRoles: string[];
  currentRole: string;
}) {
  return (
    <Surface variant="opaque" padding="md">
      <div className="flex-between" style={{ marginBottom: "10px" }}>
        <div className="flex-row">
          <ShieldAlert size={18} aria-hidden="true" />
          <h2 className="h3-subhead" style={{ margin: 0 }}>
            Restricted action — {feature}
          </h2>
        </div>
        <Chip tone="neutral">Role: {currentRole}</Chip>
      </div>
      <p className="text-muted" style={{ margin: 0, maxWidth: "66ch" }}>
        Your active session role ({currentRole}) has read visibility here, while
        modifying or approving requires one of:{" "}
        <strong>{requiredRoles.join(", ")}</strong>. All authorization checks
        are enforced on the server before persisting decisions.
      </p>
    </Surface>
  );
}
