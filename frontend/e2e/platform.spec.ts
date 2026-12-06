import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const TEST_PASS = "CorrectHorseBatteryStaple2026!";
const JWT_KEY = "M9kP2xR7tW4vZ8qN5bC3jL6hF1sD9gK4wE7yT2uI";
const CSRF_KEY = "Q3wE6rT9yU2iO5pA8sD1fG4hJ7kL0zX3cV6bN9mP";

const ROOT_DIR = path.resolve(process.cwd(), "..");
const BACKEND_DIR = path.join(ROOT_DIR, "backend");
const PYTHON_BIN = path.join(BACKEND_DIR, ".venv", "bin", "python");
const CAPTURE_DIR = process.env.MEDSUPPLY_CAPTURE_DIR || "";

let tmpDir = "";
let backendProc: ChildProcess | null = null;
let frontendProc: ChildProcess | null = null;

async function waitForUrl(url: string, timeoutMs = 20_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const resp = await fetch(url);
      if (resp.ok) return;
    } catch {
      // Retry until ready
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

async function capture(page: Page, filename: string) {
  if (!CAPTURE_DIR) return;
  fs.mkdirSync(CAPTURE_DIR, { recursive: true });
  await page.screenshot({
    path: path.join(CAPTURE_DIR, filename),
    fullPage: true,
  });
}

async function assertNoHorizontalOverflow(page: Page, contextName: string) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(
    overflow,
    `${contextName} has horizontal overflow (${overflow}px)`,
  ).toBeLessThanOrEqual(2);
}

test.beforeAll(async () => {
  tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "medsupply-e2e-"));
  const dbPath = path.join(tmpDir, "e2e.sqlite");
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    MEDSUPPLY_ENV: "test",
    MEDSUPPLY_DATABASE_URL: `sqlite:///${dbPath}`,
    MEDSUPPLY_JWT_SECRET_KEY: JWT_KEY,
    MEDSUPPLY_CSRF_SECRET_KEY: CSRF_KEY,
    MEDSUPPLY_TRUSTED_ORIGINS: "http://127.0.0.1:5174",
    MEDSUPPLY_BOOTSTRAP_ADMIN_USER: "admin_demo",
    MEDSUPPLY_BOOTSTRAP_ADMIN_PASSWORD: TEST_PASS,
    MEDSUPPLY_DEMO_MANAGER_PASSWORD: TEST_PASS,
    MEDSUPPLY_DEMO_PHARM_A_PASSWORD: TEST_PASS,
    MEDSUPPLY_DEMO_PHARM_B_PASSWORD: TEST_PASS,
    MEDSUPPLY_DEMO_VIEWER_PASSWORD: TEST_PASS,
  };

  execFileSync(PYTHON_BIN, ["-m", "app.cli.seed_demo"], {
    cwd: BACKEND_DIR,
    env,
    stdio: "pipe",
  });

  backendProc = spawn(
    PYTHON_BIN,
    [
      "-m",
      "uvicorn",
      "app.main:create_app",
      "--factory",
      "--host",
      "127.0.0.1",
      "--port",
      "8011",
    ],
    { cwd: BACKEND_DIR, env, stdio: "pipe" },
  );
  await waitForUrl("http://127.0.0.1:8011/api/v1/health");

  frontendProc = spawn(
    "npx",
    ["vite", "--host", "127.0.0.1", "--port", "5174", "--strictPort"],
    {
      cwd: process.cwd(),
      env: { ...process.env, VITE_API_PROXY_TARGET: "http://127.0.0.1:8011" },
      stdio: "pipe",
    },
  );
  await waitForUrl("http://127.0.0.1:5174/");
});

test.afterAll(() => {
  frontendProc?.kill("SIGTERM");
  backendProc?.kill("SIGTERM");
  if (tmpDir) {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

async function assertNoAxeViolations(page: Page, contextName: string) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    results.violations,
    `${contextName} had axe violations: ${JSON.stringify(results.violations)}`,
  ).toEqual([]);
}

async function loginThroughUi(page: Page, username: string) {
  await page.goto("/");
  await page.getByLabel(/Coordinator or Staff Username/i).fill(username);
  await page.getByLabel(/^Password$/i).fill(TEST_PASS);
  await page.getByRole("button", { name: /Sign in to Workspace/i }).click();
  await expect(
    page.getByRole("heading", { name: /Regional Supply Overview/i }),
  ).toBeVisible();
}

test("critical coordinator journey + 12 routes WCAG 2.2 AA & Dawn/Dusk visual checks", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const consoleErrors: string[] = [];
  const serverErrors: string[] = [];
  let postLogin = false;
  page.on("console", (msg) => {
    if (postLogin && msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => consoleErrors.push(err.message));
  page.on("response", (res) => {
    if (
      res.url().includes("/api/") &&
      (res.status() >= 500 || (postLogin && res.status() >= 400))
    ) {
      serverErrors.push(`${res.status()} ${res.url()}`);
    }
  });

  // 1. Login Page Dawn accessibility & visual check
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /MedSupply/i })).toBeVisible();
  await assertNoAxeViolations(page, "LoginPage");
  await capture(page, "1440-login.png");

  // 2. Sign in as Supply Manager
  await loginThroughUi(page, "manager_demo");
  postLogin = true;
  expect(
    await page.evaluate(() => window.localStorage.getItem("token")),
  ).toBeNull();

  // Check urgent FAC-A MED-X scenario on Overview bento + Evidence Drawer
  await expect(page.getByText(/FAC-A/i).first()).toBeVisible();
  await capture(page, "1440-dawn-overview.png");

  await page.getByRole("button", { name: /Inspect reasoning/i }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByText(/1\. Decision & Alert Summary/i)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();

  // 3. Scan all 12 operational routes + NotFound route with axe WCAG 2.2 AA
  const routes: Array<[string, RegExp]> = [
    ["/", /Regional Supply Overview/i],
    ["/inventory", /Inventory & Batch Ledger/i],
    ["/predictions", /Demand Predictions & Stockout Risk/i],
    ["/expiry", /Expiry & Wastage Exposure/i],
    ["/redistribution", /Redistribution Planner & Transfer Governance/i],
    ["/procurement", /Procurement Planning & Replenishment/i],
    ["/reasoning", /Decision Reasoning & Provenance/i],
    ["/simulation-lab", /Digital Twin & What-If Simulation Lab/i],
    ["/network", /Network Bottleneck Intelligence & Vulnerability/i],
    ["/reports", /Reports, Exports & Operational Intelligence/i],
    [
      "/approvals-audit",
      /Governance Approvals & Tamper-Evident Audit Trail/i,
    ],
    ["/settings", /Settings, Governance Parameters & Access/i],
    ["/non-existent-route", /Route not found/i],
  ];

  for (const [route, headingRegex] of routes) {
    await page.goto(route);
    await expect(
      page.getByRole("heading", { name: headingRegex }),
    ).toBeVisible();
    await assertNoAxeViolations(page, `Route ${route}`);
    await assertNoHorizontalOverflow(page, `Desktop 1440 ${route}`);
  }

  // 4. Redistribution Queue + Module 06 Confirmation Approval Flow (with mandatory reason)
  await page.goto("/redistribution");
  await expect(page.getByText(/FAC-B → FAC-A/i).first()).toBeVisible();
  await capture(page, "1440-redistribution.png");
  const approveBtn = page.getByRole("button", { name: /^Approve$/i }).first();
  await expect(approveBtn).toBeVisible();
  await approveBtn.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page
    .getByLabel(/Auditable Decision Reason/i)
    .fill("Urgent Amoxicillin shortage at Facility A validated.");
  await page.getByRole("button", { name: /^Confirm approve$/i }).click();
  await expect(
    page.getByText(/recorded in hash-chained audit log/i),
  ).toBeVisible();

  // 5. Reasoning standalone check & screenshot
  await page.goto("/reasoning");
  await expect(
    page.getByText(/1\. Decision & Alert Summary/i),
  ).toBeVisible();
  await capture(page, "1440-reasoning.png");

  // 6. Digital Twin compare + run check
  await page.goto("/simulation-lab");
  await page.getByRole("button", { name: /Compare Shock vs Mitigated/i }).click();
  await expect(
    page.getByText(/Side-by-Side Scenario Comparison Rankings/i),
  ).toBeVisible();
  await capture(page, "1440-simulation.png");

  // 7. Report generate + CSV / honest PDF check
  await page.goto("/reports");
  await page.getByRole("button", { name: /Generate Report/i }).click();
  await expect(
    page.getByText(/PDF Capability \(UNAVAILABLE_NO_DEPENDENCY\)/i),
  ).toBeVisible();
  const csvHref = await page
    .getByRole("link", { name: /Export CSV/i })
    .getAttribute("href");
  expect(csvHref).toMatch(/^\/api\/v1\/reports\/.+\/export\/csv$/);

  // 8. Dusk Dark Theme toggle + reduced-motion + axe scan
  await page.goto("/");
  await page.getByRole("button", { name: /Dusk mode/i }).click();
  await assertNoAxeViolations(page, "Dusk Dark Dashboard");
  await capture(page, "1440-dusk-overview.png");

  await page.emulateMedia({ reducedMotion: "reduce" });
  await assertNoAxeViolations(page, "Reduced Motion Dashboard");

  // 9. Tablet (768px) & Small Phone (320px) responsive checks + no horizontal overflow
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto("/");
  await assertNoHorizontalOverflow(page, "Tablet 768 Overview");
  await assertNoAxeViolations(page, "Tablet 768 Overview");
  await capture(page, "768-overview.png");

  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/");
  await assertNoHorizontalOverflow(page, "Mobile 320 Overview");
  await assertNoAxeViolations(page, "Mobile 320 Overview");
  await capture(page, "320-overview.png");

  expect(serverErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test("RBAC & facility boundaries enforced cleanly in UI across roles", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });

  // 1. Viewer cannot trigger simulation
  await loginThroughUi(page, "viewer_demo");
  await page.goto("/simulation-lab");
  await expect(
    page.getByText(/Restricted action — Execute Digital Twin Scenarios/i),
  ).toBeVisible();
  await page.getByRole("button", { name: /Sign out/i }).click();
  await expect(page.getByLabel(/Coordinator or Staff Username/i)).toBeVisible();

  // 2. Scoped Pharmacist sees only FAC-B forecasts
  await loginThroughUi(page, "pharm_fac_b");
  await page.goto("/predictions");
  await expect(page.getByText(/FAC-B/).first()).toBeVisible();
  await expect(page.getByText(/FAC-A/)).toHaveCount(0);
  await page.getByRole("button", { name: /Sign out/i }).click();
  await expect(page.getByLabel(/Coordinator or Staff Username/i)).toBeVisible();

  // 3. Admin verifies audit hash chain and performs deliberate Settings confirmation reset
  await loginThroughUi(page, "admin_demo");
  await page.goto("/approvals-audit");
  await expect(page.getByText(/VERIFIED/).first()).toBeVisible();

  await page.goto("/settings");
  await page
    .getByRole("button", { name: /Reset Simulated Regional Baseline/i })
    .click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page
    .getByRole("button", { name: /Confirm Baseline Reset/i })
    .click();
  await expect(
    page.getByText(/restored to authoritative baseline seed|reset to authoritative baseline seed/i),
  ).toBeVisible();
});
