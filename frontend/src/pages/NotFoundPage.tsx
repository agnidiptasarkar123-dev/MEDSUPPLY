import { Link } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import { EmptyIllustration } from "../components/illustrations/EmptyIllustrations";
import { GlassSurface, PageContainer } from "../components/primitives";

export function NotFoundPage() {
  return (
    <PageContainer>
      <GlassSurface level="base" heroShape className="empty-card">
        <EmptyIllustration variant="calm" />
        <h1
          className="h2-section"
          style={{ marginTop: "12px", marginBottom: "8px" }}
        >
          Route not found
        </h1>
        <p
          className="text-muted"
          style={{ maxWidth: "56ch", margin: "0 auto 20px" }}
        >
          This operational view does not exist in MedSupply. Return to the
          regional supply overview to continue reviewing inventory, forecasts,
          or governance queues.
        </p>
        <Link to="/" className="ms-btn ms-btn-primary">
          <ArrowLeft size={16} aria-hidden="true" />
          Return to Overview
        </Link>
      </GlassSurface>
    </PageContainer>
  );
}
