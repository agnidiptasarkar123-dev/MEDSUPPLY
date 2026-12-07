import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MedSupplyLogo, MedSupplyMark } from "../components/brand/MedSupplyBrand";
import {
  BrandEmblem,
  EmptyIllustration,
  KpiOrganicBlob,
} from "../components/illustrations/EmptyIllustrations";
import {
  Button,
  Checkbox,
  DataQualityNotice,
  Dialog,
  EmptyState,
  ErrorState,
  EvidencePanel,
  GlassSurface,
  IconButton,
  Input,
  MetricDisplay,
  PageContainer,
  SearchField,
  SectionHeader,
  Select,
  Skeleton,
  SortableHeader,
  Surface,
  Table,
  TablePagination,
  Tabs,
  Textarea,
  ToastProvider,
  Tooltip,
  useToast,
} from "../components/primitives";
import { ApiClientError } from "../api/client";

function MultiToneToastHarness() {
  const { pushToast } = useToast();
  return (
    <div>
      <Button onClick={() => pushToast("Info msg")}>Toast Info</Button>
      <Button onClick={() => pushToast("Warn msg", "warning")}>Toast Warn</Button>
      <Button onClick={() => pushToast("Err msg", "error")}>Toast Error</Button>
    </div>
  );
}

function BadToastConsumer() {
  useToast();
  return null;
}

describe("UI Primitives & Brand Components", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("renders Button, IconButton, Surface, GlassSurface, PageContainer, Brand, and Illustrations", () => {
    render(
      <PageContainer className="extra-page">
        <GlassSurface level="base" heroShape={false}>
          <Surface variant="hero" padding="lg">
            <Surface variant="subtle" padding="sm">
              <MedSupplyLogo tone="on-dark" markSize={48} />
              <MedSupplyMark size={32} />
              <BrandEmblem />
              <EmptyIllustration variant="calm" />
              <EmptyIllustration variant="network" />
              <EmptyIllustration variant="audit" />
              <KpiOrganicBlob tone={1} />
              <KpiOrganicBlob tone={4} />
              <Button variant="danger" size="sm" loading>
                Danger Busy
              </Button>
              <IconButton label="Primary icon" variant="primary">
                <span>+</span>
              </IconButton>
            </Surface>
          </Surface>
        </GlassSurface>
      </PageContainer>,
    );

    expect(screen.getByRole("button", { name: "Danger Busy" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Danger Busy" })).toHaveAttribute(
      "aria-busy",
      "true",
    );
    expect(screen.getByRole("button", { name: "Primary icon" })).toBeInTheDocument();
  });

  it("renders Feedback components: ErrorState (403 & generic), DataQualityNotice, SectionHeader, EvidencePanel", () => {
    const onRetry = vi.fn();
    render(
      <div>
        <SectionHeader
          asPageHeading
          title="Page Hero"
          description="Desc text"
          actions={<Button>Action</Button>}
        />
        <ErrorState
          error={new ApiClientError(403, "FORBIDDEN", "Access denied", "REQ-403")}
          onRetry={onRetry}
        />
        <ErrorState error={new Error("Unexpected plain error")} onRetry={onRetry} />
        <DataQualityNotice warnings={[]} />
        <DataQualityNotice warnings={["Missing day 4 observation"]} />
        <EvidencePanel facts={[]} />
        <EvidencePanel
          facts={[
            {
              fact_id: "F1",
              fact_key: "doc",
              display_label: "Days of Cover",
              typed_value: 3.456,
              unit: "days",
              source_module: "M01",
              source_record_id: "SR-1",
              epistemic_category: "FORECASTED",
            },
            {
              fact_id: "F2",
              fact_key: "cnt",
              display_label: "Usable Units",
              typed_value: 100,
              unit: "none",
              source_module: "M01",
              source_record_id: "SR-2",
              epistemic_category: "OBSERVED",
            },
            {
              fact_id: "F3",
              fact_key: "nil",
              display_label: "Missing Metric",
              typed_value: null,
              unit: null,
              source_module: "M02",
              source_record_id: "SR-3",
              epistemic_category: "ASSUMED",
            },
          ]}
        />
        <Skeleton height={24} />
        <EmptyState
          variant="network"
          title="Empty Net"
          description="Nothing found"
          action={<Button>Reload</Button>}
        />
        <MetricDisplay label="KPI" value={42} sublabel="Items" blobTone={3} />
      </div>,
    );

    expect(screen.getByText(/Restricted Access \(403\)/i)).toBeInTheDocument();
    expect(screen.getByText("Unexpected plain error")).toBeInTheDocument();
    expect(screen.getByText("Missing day 4 observation")).toBeInTheDocument();
    expect(screen.getByText("No registered evidence facts available.")).toBeInTheDocument();
    expect(screen.getByText("3.46 days")).toBeInTheDocument();
    expect(screen.getByText("N/A")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry request" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("renders FormControls with validation errors, disabled checkbox, and clearable SearchField", () => {
    const onCheck = vi.fn();
    const onSearch = vi.fn();
    const onClear = vi.fn();
    render(
      <div>
        <Input label="Email" errorText="Invalid email" value="bad" onChange={() => {}} />
        <Select label="Scope">
          <option value="A">Scope A</option>
        </Select>
        <Textarea label="Notes" errorText="Too short" value="no" onChange={() => {}} />
        <Checkbox id="chk1" label="Active" checked onChange={onCheck} />
        <Checkbox id="chk2" label="Disabled" checked={false} disabled onChange={() => {}} />
        <SearchField
          label="Search lots"
          value="BAT"
          onChange={onSearch}
          onClear={onClear}
        />
      </div>,
    );

    expect(screen.getByText("Invalid email")).toHaveAttribute("role", "alert");
    expect(screen.getByText("Too short")).toHaveAttribute("role", "alert");
    fireEvent.click(screen.getByLabelText("Active"));
    expect(onCheck).toHaveBeenCalledWith(false);
    fireEvent.change(screen.getByLabelText("Search lots"), { target: { value: "INS" } });
    expect(onSearch).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(onClear).toHaveBeenCalled();
  });

  it("handles Tabs keyboard arrows, Dialog focus wrap/drawer/backdrop, Tooltip, and Table sort/pagination", () => {
    const onTab = vi.fn();
    const onClose = vi.fn();
    const onSort = vi.fn();
    const onToggle = vi.fn();
    const onPage = vi.fn();

    render(
      <div>
        <Tabs
          label="Choices"
          activeKey="A"
          onChange={onTab}
          items={[
            { key: "A", label: "Tab A" },
            { key: "B", label: "Tab B" },
          ]}
        />
        <Tooltip text="Hint details">
          <span>Hover target</span>
        </Tooltip>
        <Dialog open={false} title="Hidden Modal" onClose={onClose}>
          <p>Hidden</p>
        </Dialog>
        <Dialog open variant="drawer" title="Open Drawer" subtitle="Sub" onClose={onClose}>
          <Button>First Inner</Button>
          <Button>Last Inner</Button>
        </Dialog>
        <Table label="Sortable grid">
          <thead>
            <tr>
              <SortableHeader label="Name" active direction="asc" onSort={onSort} />
              <SortableHeader label="Qty" active direction="desc" onToggle={onToggle} />
              <SortableHeader label="Other" active={false} direction="asc" />
            </tr>
          </thead>
        </Table>
        <TablePagination page={2} totalPages={3} totalItems={25} onPageChange={onPage} />
      </div>,
    );

    const tabA = screen.getByRole("tab", { name: "Tab A" });
    fireEvent.keyDown(tabA, { key: "ArrowRight" });
    expect(onTab).toHaveBeenCalledWith("B");
    fireEvent.keyDown(tabA, { key: "ArrowLeft" });
    expect(onTab).toHaveBeenCalledWith("B");

    // Focus wrap forward and backward inside open dialog
    const dialog = screen.getByRole("dialog");
    const lastBtn = screen.getByRole("button", { name: "Last Inner" });
    const closeBtn = dialog.querySelectorAll("button")[0];
    lastBtn.focus();
    fireEvent.keyDown(window, { key: "Tab" });
    expect(document.activeElement).toBe(closeBtn);
    closeBtn.focus();
    fireEvent.keyDown(window, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(lastBtn);

    fireEvent.click(screen.getAllByRole("button", { name: "Close Open Drawer" })[0]);
    expect(onClose).toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Name" }));
    expect(onSort).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Qty" }));
    expect(onToggle).toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Previous page" }));
    expect(onPage).toHaveBeenCalledWith(1);
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(onPage).toHaveBeenCalledWith(3);
  });

  it("handles Dialog with zero focusable nodes", () => {
    const { rerender } = render(
      <Dialog open title="No Buttons" onClose={() => {}}>
        <span>Static</span>
      </Dialog>,
    );
    fireEvent.keyDown(window, { key: "Tab" });
    rerender(
      <Dialog open={false} title="No Buttons" onClose={() => {}}>
        <span>Static</span>
      </Dialog>,
    );
  });

  it("manages ToastProvider tones, auto-expiry timer, manual dismiss, and outside-provider error", () => {
    vi.useFakeTimers();
    render(
      <ToastProvider>
        <MultiToneToastHarness />
      </ToastProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Toast Info" }));
    fireEvent.click(screen.getByRole("button", { name: "Toast Warn" }));
    fireEvent.click(screen.getByRole("button", { name: "Toast Error" }));

    expect(screen.getByText("Info msg")).toBeInTheDocument();
    expect(screen.getByText("Warn msg")).toBeInTheDocument();
    expect(screen.getByText("Err msg")).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: "Dismiss notification" })[0]);
    expect(screen.queryByText("Info msg")).not.toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(6000);
    });
    expect(screen.queryByText("Warn msg")).not.toBeInTheDocument();

    expect(() => render(<BadToastConsumer />)).toThrow(
      "useToast must be used inside ToastProvider",
    );
  });
});
