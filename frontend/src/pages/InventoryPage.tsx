import { useEffect, useMemo, useState } from "react";
import { api } from "../api/endpoints";
import {
  Button,
  Chip,
  Dialog,
  EmptyState,
  ErrorState,
  GlassSurface,
  MetricDisplay,
  PageContainer,
  SearchField,
  SectionHeader,
  Select,
  Skeleton,
  SortableHeader,
  StatusBadge,
  Surface,
  Table,
  TablePagination,
} from "../components/primitives";
import type {
  InventoryBatchView,
  PaginatedInventoryBatches,
} from "../types/api";
import { DEFAULT_DISPLAY_TIMEZONE, formatDisplayDate } from "../utils/datetime";

type SortField =
  | "facility_id"
  | "medicine_id"
  | "quantity"
  | "available_quantity"
  | "days_until_expiry";

export default function InventoryPage() {
  const [data, setData] = useState<PaginatedInventoryBatches | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const [facilityFilter, setFacilityFilter] = useState("");
  const [medicineFilter, setMedicineFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [page, setPage] = useState(1);
  const [sortBy, setSortBy] = useState<SortField>("days_until_expiry");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [inspectedBatch, setInspectedBatch] =
    useState<InventoryBatchView | null>(null);

  const loadBatches = () => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .inventory(
        {
          facility_id: facilityFilter || undefined,
          medicine_id: medicineFilter || undefined,
          status: statusFilter || undefined,
          page,
          page_size: 20,
        },
        ctrl.signal,
      )
      .then((res) => setData(res.data))
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err);
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  };

  useEffect(() => {
    return loadBatches();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [facilityFilter, medicineFilter, statusFilter, page]);

  const toggleSort = (field: SortField) => {
    if (sortBy === field) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(field);
      setSortDir("asc");
    }
  };

  const visibleItems = useMemo(() => {
    if (!data) return [];
    const q = searchQuery.trim().toLowerCase();
    const filtered = q
      ? data.items.filter(
          (b) =>
            b.batch_id.toLowerCase().includes(q) ||
            b.medicine_name.toLowerCase().includes(q) ||
            b.facility_name.toLowerCase().includes(q) ||
            b.medicine_id.toLowerCase().includes(q),
        )
      : data.items;

    return [...filtered].sort((a, b) => {
      const av = a[sortBy];
      const bv = b[sortBy];
      const cmp =
        typeof av === "number" && typeof bv === "number"
          ? av - bv
          : String(av).localeCompare(String(bv));
      return sortDir === "asc" ? cmp : -cmp;
    });
  }, [data, searchQuery, sortBy, sortDir]);

  const totalPages = data
    ? Math.max(1, Math.ceil(data.total / data.page_size))
    : 1;

  return (
    <PageContainer>
      <GlassSurface level="base" heroShape>
        <SectionHeader
          asPageHeading
          title="Inventory & Batch Ledger"
          description="Batch-level stock positions across facilities, distinguishing usable available units, workflow reservations, near-expiry windows, and excluded expired lots."
          actions={
            data && (
              <div className="flex-row" style={{ flexWrap: "wrap" }}>
                <Chip tone="neutral">
                  Snapshot Date:{" "}
                  {formatDisplayDate(data.as_of_date, DEFAULT_DISPLAY_TIMEZONE)}{" "}
                  · Authoritative ledger
                </Chip>
                <Chip tone="hypothetical">Simulated Data</Chip>
              </div>
            )
          }
        />
      </GlassSurface>

      {data && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
            gap: "var(--space-4)",
          }}
        >
          <MetricDisplay
            blobTone={1}
            label="Usable Inventory"
            value={data.total_usable_units.toLocaleString()}
            sublabel="Unexpired units in filtered scope"
          />
          <MetricDisplay
            blobTone={2}
            label="Reserved Outbound"
            value={data.total_reserved_units.toLocaleString()}
            sublabel="Allocated to approved/active transfers"
          />
          <MetricDisplay
            blobTone={3}
            label="Excluded Expired"
            value={data.total_expired_units.toLocaleString()}
            sublabel="Never included in usable cover math"
          />
          <MetricDisplay
            blobTone={4}
            label="Matching Batches"
            value={data.total}
            sublabel="Total records across pagination"
          />
        </div>
      )}

      <Surface variant="opaque" padding="md">
        <div className="form-grid" style={{ marginBottom: "var(--space-4)" }}>
          <SearchField
            label="Search batch or medicine"
            placeholder="Filter B-BX-NEAR, MED-X..."
            value={searchQuery}
            onChange={(ev) => setSearchQuery(ev.target.value)}
            onClear={() => setSearchQuery("")}
          />
          <Select
            label="Facility"
            value={facilityFilter}
            onChange={(ev) => {
              setFacilityFilter(ev.target.value);
              setPage(1);
            }}
          >
            <option value="">All facilities</option>
            {data?.facilities.map((f) => (
              <option key={f.facility_id} value={f.facility_id}>
                {f.facility_id} — {f.facility_name}
              </option>
            ))}
          </Select>
          <Select
            label="Medicine"
            value={medicineFilter}
            onChange={(ev) => {
              setMedicineFilter(ev.target.value);
              setPage(1);
            }}
          >
            <option value="">All medicines</option>
            {data?.medicines.map((m) => (
              <option key={m.medicine_id} value={m.medicine_id}>
                {m.medicine_id} — {m.medicine_name}
              </option>
            ))}
          </Select>
          <Select
            label="Batch Status"
            value={statusFilter}
            onChange={(ev) => {
              setStatusFilter(ev.target.value);
              setPage(1);
            }}
          >
            <option value="">All statuses</option>
            <option value="USABLE">Usable</option>
            <option value="EXPIRING_SOON">Near Expiry</option>
            <option value="EXPIRED">Expired</option>
          </Select>
        </div>

        {loading && <Skeleton height={240} label="Loading inventory batches" />}
        {Boolean(error) && <ErrorState error={error} onRetry={loadBatches} />}
        {!loading && !error && visibleItems.length === 0 && (
          <EmptyState
            title="No batches match current filters"
            description="Adjust the facility, medicine, status, or search filters to view recorded batches."
            action={
              <Button
                size="sm"
                onClick={() => {
                  setFacilityFilter("");
                  setMedicineFilter("");
                  setStatusFilter("");
                  setSearchQuery("");
                  setPage(1);
                }}
              >
                Reset filters
              </Button>
            }
          />
        )}

        {!loading && !error && visibleItems.length > 0 && data && (
          <div className="stack-sm">
            <Table label="Inventory batches ledger">
              <thead>
                <tr>
                  <th scope="col">Batch</th>
                  <SortableHeader
                    label="Facility"
                    active={sortBy === "facility_id"}
                    direction={sortDir}
                    onSort={() => toggleSort("facility_id")}
                  />
                  <SortableHeader
                    label="Medicine"
                    active={sortBy === "medicine_id"}
                    direction={sortDir}
                    onSort={() => toggleSort("medicine_id")}
                  />
                  <SortableHeader
                    label="Total"
                    active={sortBy === "quantity"}
                    direction={sortDir}
                    onSort={() => toggleSort("quantity")}
                  />
                  <SortableHeader
                    label="Available"
                    active={sortBy === "available_quantity"}
                    direction={sortDir}
                    onSort={() => toggleSort("available_quantity")}
                  />
                  <SortableHeader
                    label="Shelf Life"
                    active={sortBy === "days_until_expiry"}
                    direction={sortDir}
                    onSort={() => toggleSort("days_until_expiry")}
                  />
                  <th scope="col">Status</th>
                  <th scope="col">Inspect</th>
                </tr>
              </thead>
              <tbody>
                {visibleItems.map((batch) => (
                  <tr key={batch.batch_id}>
                    <td className="mono" style={{ fontWeight: 700 }}>
                      {batch.batch_id}
                    </td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{batch.facility_id}</div>
                      <div
                        className="type-body-sm"
                        style={{ fontSize: "12px" }}
                      >
                        {batch.facility_name}
                      </div>
                    </td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{batch.medicine_id}</div>
                      <div
                        className="type-body-sm"
                        style={{ fontSize: "12px" }}
                      >
                        {batch.medicine_name}
                      </div>
                    </td>
                    <td className="num-tabular">
                      {batch.quantity} {batch.unit}
                    </td>
                    <td className="num-tabular">
                      {batch.available_quantity} {batch.unit}
                      {batch.reserved_quantity > 0 && (
                        <div
                          className="type-body-sm"
                          style={{ fontSize: "11px" }}
                        >
                          ({batch.reserved_quantity} reserved)
                        </div>
                      )}
                    </td>
                    <td className="num-tabular">
                      <div>{batch.expiry_date}</div>
                      <div
                        className="type-body-sm"
                        style={{ fontSize: "12px" }}
                      >
                        {batch.days_until_expiry}d remaining
                      </div>
                    </td>
                    <td>
                      {batch.is_expired ? (
                        <StatusBadge status="CRITICAL" />
                      ) : batch.within_expiry_window ? (
                        <StatusBadge status="HIGH" />
                      ) : (
                        <StatusBadge status="HEALTHY" />
                      )}
                    </td>
                    <td>
                      <Button
                        size="sm"
                        onClick={() => setInspectedBatch(batch)}
                      >
                        Details
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>

            <TablePagination
              page={data.page}
              totalPages={totalPages}
              totalItems={data.total}
              onPageChange={setPage}
            />
          </div>
        )}
      </Surface>

      <Dialog
        open={Boolean(inspectedBatch)}
        onClose={() => setInspectedBatch(null)}
        subtitle="Batch Inspection Ledger"
        title={
          inspectedBatch ? `Batch ${inspectedBatch.batch_id}` : "Batch Details"
        }
      >
        {inspectedBatch && (
          <div className="stack-md">
            <Surface variant="subtle" padding="sm">
              <div className="stack-sm">
                <div className="flex-between">
                  <span className="type-body-sm">Facility</span>
                  <strong>
                    {inspectedBatch.facility_id} —{" "}
                    {inspectedBatch.facility_name}
                  </strong>
                </div>
                <div className="flex-between">
                  <span className="type-body-sm">Medicine</span>
                  <strong>
                    {inspectedBatch.medicine_id} —{" "}
                    {inspectedBatch.medicine_name}
                  </strong>
                </div>
                <div className="flex-between">
                  <span className="type-body-sm">Available vs Total</span>
                  <strong className="num-tabular">
                    {inspectedBatch.available_quantity} /{" "}
                    {inspectedBatch.quantity} {inspectedBatch.unit}
                  </strong>
                </div>
                <div className="flex-between">
                  <span className="type-body-sm">Reserved Outbound</span>
                  <strong className="num-tabular">
                    {inspectedBatch.reserved_quantity} {inspectedBatch.unit}
                  </strong>
                </div>
                <div className="flex-between">
                  <span className="type-body-sm">Expiry Date</span>
                  <strong className="num-tabular">
                    {inspectedBatch.expiry_date} (
                    {inspectedBatch.days_until_expiry}d)
                  </strong>
                </div>
                <div className="flex-between">
                  <span className="type-body-sm">Projected Wastage</span>
                  <strong className="num-tabular">
                    {inspectedBatch.projected_wastage_units !== null
                      ? `${inspectedBatch.projected_wastage_units.toFixed(1)} ${inspectedBatch.unit}`
                      : "N/A"}
                  </strong>
                </div>
              </div>
            </Surface>
            <p className="type-body-sm" style={{ margin: 0 }}>
              Note: Batch quantities are governed by Module 06 approval events
              and cannot be arbitrarily overwritten directly in this ledger
              view.
            </p>
          </div>
        )}
      </Dialog>
    </PageContainer>
  );
}
