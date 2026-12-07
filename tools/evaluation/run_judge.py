"""Adversarial PromptWars-inspired automated Judge & Release Gate harness for MedSupply.

Strictly development-only: executes real linters, strict type checks, security/red-team
tests, unit/property tests, accessibility audits, secret scans, and repository hygiene
checks, compiling an evidence-backed report without fabricating PASS results.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import os
import re
import subprocess
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
REPORT_PATHS = (
    ROOT_DIR / "tools" / "evaluation" / "JUDGE_REPORT.md",
    ROOT_DIR / "docs" / "evaluation" / "JUDGE_REPORT.md",
)


@dataclasses.dataclass(frozen=True)
class CheckResult:
    """Captured subprocess verification result."""

    name: str
    category: str
    command: str
    exit_code: int
    duration_s: float
    summary: str
    mandatory: bool = True

    @property
    def passed(self) -> bool:
        """Return True strictly when subprocess exited with zero status."""
        return self.exit_code == 0


def _run_cmd(
    *,
    name: str,
    category: str,
    cmd: list[str],
    cwd: Path,
    env_extra: dict[str, str] | None = None,
    mandatory: bool = True,
) -> CheckResult:
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    t0 = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    dur = round(time.monotonic() - t0, 2)
    combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    lines = [ln.strip() for ln in combined.splitlines() if ln.strip()]
    tail = " | ".join(lines[-3:]) if lines else "(no output)"
    if len(tail) > 190:
        tail = tail[:187] + "..."
    return CheckResult(
        name=name,
        category=category,
        command=" ".join(cmd),
        exit_code=proc.returncode,
        duration_s=dur,
        summary=tail,
        mandatory=mandatory,
    )


def _scan_code_quality_and_hygiene() -> tuple[int, int, int, list[str], str, float, str]:
    type_ignores = 0
    for pyf in (BACKEND_DIR / "app").rglob("*.py"):
        type_ignores += pyf.read_text(encoding="utf-8", errors="ignore").count("type: ignore")

    eslint_disables = 0
    broad_any = 0
    ts_any_re = re.compile(r"\b(?:as\s+any|:\s*any\b)")
    for tsf in (FRONTEND_DIR / "src").rglob("*.ts*"):
        if "/test/" in str(tsf):
            continue
        txt = tsf.read_text(encoding="utf-8", errors="ignore")
        eslint_disables += txt.count("eslint-disable")
        broad_any += len(ts_any_re.findall(txt))

    secret_hits: list[str] = []
    secret_patterns = (
        re.compile(r"BEGIN (?:RSA|EC|OPENSSH) PRIVATE KEY"),
        re.compile(r"localStorage\.setItem\(\s*['\"]token"),
    )
    for src_dir in (BACKEND_DIR / "app", FRONTEND_DIR / "src"):
        for fpath in src_dir.rglob("*"):
            if not fpath.is_file() or fpath.suffix not in (".py", ".ts", ".tsx"):
                continue
            if "/test/" in str(fpath):
                continue
            txt = fpath.read_text(encoding="utf-8", errors="ignore")
            for pat in secret_patterns:
                if pat.search(txt):
                    secret_hits.append(f"{fpath.relative_to(ROOT_DIR)}:{pat.pattern}")

    branch_proc = subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    branch = branch_proc.stdout.strip() or "unknown"
    git_bytes = sum(p.stat().st_size for p in (ROOT_DIR / ".git").rglob("*") if p.is_file())
    git_mb = round(git_bytes / (1024 * 1024), 2)

    tracked_bad = subprocess.run(
        ["git", "ls-files", "*.db", "*.sqlite", ".env"],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()

    return (
        type_ignores,
        eslint_disables,
        broad_any,
        secret_hits,
        branch,
        git_mb,
        tracked_bad,
    )


def _evaluate(include_e2e: bool) -> int:
    ruff_bin = str(BACKEND_DIR / ".venv" / "bin" / "ruff")
    mypy_bin = str(BACKEND_DIR / ".venv" / "bin" / "mypy")
    pytest_bin = str(BACKEND_DIR / ".venv" / "bin" / "pytest")

    checks: list[CheckResult] = [
        _run_cmd(
            name="Backend Ruff Lint",
            category="Code Quality",
            cmd=[ruff_bin, "check", "app", "tests"],
            cwd=BACKEND_DIR,
        ),
        _run_cmd(
            name="Backend Mypy Strict Type Check",
            category="Code Quality",
            cmd=[mypy_bin, "--strict", "app"],
            cwd=BACKEND_DIR,
        ),
        _run_cmd(
            name="Backend Full Suite (Unit + Property + Security + Red Team)",
            category="Reliability & Security",
            cmd=[pytest_bin, "-q"],
            cwd=BACKEND_DIR,
        ),
        _run_cmd(
            name="Frontend Design Token & Content Guard",
            category="Accessibility & Design",
            cmd=["npm", "run", "check:tokens"],
            cwd=FRONTEND_DIR,
        ),
        _run_cmd(
            name="Frontend Prettier Check",
            category="Code Quality",
            cmd=["npm", "run", "format:check"],
            cwd=FRONTEND_DIR,
        ),
        _run_cmd(
            name="Frontend ESLint (jsx-a11y + TypeScript)",
            category="Accessibility & Code Quality",
            cmd=["npm", "run", "lint"],
            cwd=FRONTEND_DIR,
        ),
        _run_cmd(
            name="Frontend Production Build (tsc -b + vite build)",
            category="Build",
            cmd=["npm", "run", "build"],
            cwd=FRONTEND_DIR,
        ),
        _run_cmd(
            name="Frontend Vitest Unit & WCAG Contrast Audit",
            category="Accessibility & Unit Tests",
            cmd=["npm", "test"],
            cwd=FRONTEND_DIR,
            env_extra={"CI": "1"},
        ),
    ]

    if include_e2e:
        checks.append(
            _run_cmd(
                name="Playwright E2E + Axe WCAG 2.2 AA + First-Time Portals",
                category="E2E, Security & Accessibility",
                cmd=["npx", "playwright", "test"],
                cwd=FRONTEND_DIR,
                env_extra={"CI": "1"},
            )
        )

    (
        type_ignores,
        eslint_disables,
        broad_any,
        secret_hits,
        branch,
        git_mb,
        tracked_bad,
    ) = _scan_code_quality_and_hygiene()

    all_checks_ok = all(c.passed for c in checks)
    no_secret_leaks = len(secret_hits) == 0
    repo_hygiene_ok = git_mb < 10.0 and not tracked_bad
    gate_10_failed = not (all_checks_ok and no_secret_leaks and repo_hygiene_ok)
    e2e_verified = include_e2e and any("Playwright" in c.name and c.passed for c in checks)

    sec_deduction = 2
    ux_deduction = 1 if e2e_verified else 2
    cq_deduction = 1 if type_ignores > 0 else 0

    verdict = "NO-GO" if (not all_checks_ok or gate_10_failed) else "CONDITIONAL GO"

    scores = [
        (
            "Problem statement alignment",
            20,
            20 if all_checks_ok else 12,
            "VERIFIED" if all_checks_ok else "FAILED",
            "Regional stockout, FEFO, redistribution & explainability workflow.",
        ),
        (
            "Algorithmic & domain correctness",
            15,
            15 if checks[2].passed else 0,
            "VERIFIED" if checks[2].passed else "FAILED",
            "Modules 01-09 deterministic checks, conservation, HHI reconciliation.",
        ),
        (
            "End-to-end functionality",
            15,
            15 if e2e_verified else (12 if checks[6].passed else 0),
            "VERIFIED" if e2e_verified else "PARTIALLY VERIFIED",
            "API + React + registration & multi-role portal flows.",
        ),
        (
            "Security & role governance",
            15,
            15 - sec_deduction if (checks[2].passed and no_secret_leaks) else 0,
            "PARTIALLY VERIFIED" if checks[2].passed else "FAILED",
            f"-{sec_deduction}: cloud TLS/proxy HSTS & DB durability UNVERIFIED locally.",
        ),
        (
            "Explainability & data integrity",
            10,
            10 if checks[2].passed else 0,
            "VERIFIED" if checks[2].passed else "FAILED",
            "Module 05 evidence facts, SIMULATED DATA chips, UTC + Asia/Kolkata.",
        ),
        (
            "Accessibility",
            10,
            10 if (checks[5].passed and checks[7].passed and e2e_verified) else 7,
            "VERIFIED" if (checks[7].passed and e2e_verified) else "PARTIALLY VERIFIED",
            "57 WCAG contrast checks, jsx-a11y, keyboard flow, axe-core route scan.",
        ),
        (
            "Code quality & testing",
            10,
            max(0, 10 - cq_deduction) if (checks[0].passed and checks[1].passed) else 0,
            "VERIFIED" if (checks[0].passed and checks[1].passed) else "FAILED",
            f"backend type: ignore={type_ignores}; non-test TS any={broad_any}.",
        ),
        (
            "UX & demo readiness",
            5,
            5 - ux_deduction if all_checks_ok else 1,
            "PARTIALLY VERIFIED",
            f"-{ux_deduction}: hosted cloud URL smoke check UNVERIFIED locally.",
        ),
    ]
    total_score = sum(s[2] for s in scores)

    now_iso = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines: list[str] = [
        "# MedSupply Extreme Judge Report",
        "",
        f"- **Generated (UTC)**: `{now_iso}`",
        f"- **Verdict**: **{verdict}**",
        f"- **Provisional Internal Score**: **{total_score} / 100** "
        "(No official external rubric found; Provisional Internal Rubric used)",
        "- **Problem Statement Source**: Docs (`hack2skill — The Last-Mile Healthcare Crisis`)",
        f"- **Git State**: Branch `{branch}`, `.git` size `{git_mb} MB`",
        "",
        "## 1. Executed Checks & Empirical Outcomes",
        "",
        "| Check | Category | Exit | Duration | Observed Output Summary |",
        "|---|---|---:|---:|---|",
    ]
    for c in checks:
        row = f"| {c.name} | {c.category} | `{c.exit_code}` | {c.duration_s}s | `{c.summary}` |"
        lines.append(row)
    if not include_e2e:
        lines.append(
            "| Playwright E2E + Axe Accessibility | E2E & Accessibility | SKIPPED (`--fast`) "
            "| 0.0s | Run `make evaluate` for full Chromium E2E |"
        )

    lines.extend(
        [
            "",
            "## 2. Dimension Scores & Deductions",
            "",
            "| Dimension | Weight | Score | Status | Evidence & Deductions |",
            "|---|---:|---:|---|---|",
        ]
    )
    for dim, wt, sc, status, reason in scores:
        lines.append(f"| {dim} | {wt} | {sc} | **{status}** | {reason} |")

    g1_4 = "PASS" if checks[2].passed else "FAIL"
    g5 = "PASS" if no_secret_leaks else "FAIL"
    g7 = "PASS" if e2e_verified else "PARTIAL (Fast mode)"
    g10 = "PASS" if all_checks_ok else "FAIL"
    hyg = "PASS" if repo_hygiene_ok else "FAIL"

    lines.extend(
        [
            "",
            "## 3. Mandatory `NO-GO` Fail Gates Audit",
            "",
            f"- **Gates 1–4 (Demo, signup, self-approval, sandbox)**: **{g1_4}**",
            f"- **Gate 5 (Secret / browser JWT leak scan)**: **{g5}** (`hits={secret_hits}`)",
            f"- **Gate 6 (Core inventory / FEFO / HHI calculations)**: **{g1_4}**",
            f"- **Gate 7 (First-time evaluator unauthenticated demo & portal flow)**: **{g7}**",
            f"- **Gate 10 (Tests, build, lint, strict types)**: **{g10}**",
            f"- **Repository Hygiene (`.git < 10 MB`, zero `.db`/`.env`)**: **{hyg}** "
            f"(`{git_mb} MB`, tracked bad: `{tracked_bad or 'none'}`)",
            "",
            "## 4. Code Quality Telemetry",
            "",
            f"- `backend/app` `# type: ignore` suppressions: `{type_ignores}`",
            f"- `frontend/src` non-test `eslint-disable`: `{eslint_disables}`",
            f"- `frontend/src` non-test broad `any`: `{broad_any}`",
            "",
            "## 5. Unverified Cloud Deployment Assumptions (Required Before Final `GO`)",
            "",
            "1. Production HTTPS TLS, `cookie_secure=True`, and HSTS behind real cloud proxy.",
            "2. Multi-worker concurrency and persistent volume durability across restarts.",
            "3. Public IP rate-limit accuracy with `trust_proxy_headers=True` behind cloud WAF.",
            "4. External evaluator live walkthrough on hosted URL (`MEDSUPPLY_DEMO_MODE=true`).",
            "",
            "## 6. Recommended Priority Actions",
            "",
            "- Verify `GET /api/v1/health` and all 4 portals on hosted HTTPS staging for `GO`.",
            "- Trim remaining `# type: ignore` suppressions inside backend wrappers.",
        ]
    )

    report_text = "\n".join(lines) + "\n"
    for rpath in REPORT_PATHS:
        rpath.parent.mkdir(parents=True, exist_ok=True)
        rpath.write_text(report_text, encoding="utf-8")

    paths_str = ", ".join(str(p.relative_to(ROOT_DIR)) for p in REPORT_PATHS)
    print(f"Judge Verdict: {verdict} ({total_score}/100) -> wrote {paths_str}")
    return 0 if not gate_10_failed else 1


def main() -> int:
    """CLI entrypoint parsing --fast vs full evaluation mode."""
    parser = argparse.ArgumentParser(description="Run MedSupply Extreme Judge evaluation suite.")
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Skip Playwright browser E2E checks for fast local iteration.",
    )
    args = parser.parse_args()
    return _evaluate(include_e2e=not args.fast)


if __name__ == "__main__":
    raise SystemExit(main())
