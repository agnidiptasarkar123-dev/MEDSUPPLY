import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(process.cwd(), "src");
const RAW_HEX_RE = /#[0-9a-fA-F]{3,8}\b/g;
const EMOJI_RE = /\p{Extended_Pictographic}/u;

const HEX_ALLOWLIST = new Set(["styles/tokens.css", "styles/themes.css", "components/illustrations/EmptyIllustrations.tsx", "accessibility/palette.ts"]);
const FORBIDDEN_MARKETING_RE = /\b(Supercharge|Experience the magic|AI-powered magic|Revolutionary)\b/i;

const errors = [];

function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walk(full);
    } else if (/\.(ts|tsx|css)$/.test(entry.name)) {
      const rel = path.relative(ROOT, full).replace(/\\/g, "/");
      const content = fs.readFileSync(full, "utf8");

      if (EMOJI_RE.test(content)) {
        errors.push(`${rel}: contains forbidden emoji character`);
      }
      if (!rel.startsWith("test/") && FORBIDDEN_MARKETING_RE.test(content)) {
        errors.push(`${rel}: contains forbidden marketing hype copy`);
      }
      if (!rel.startsWith("test/") && !HEX_ALLOWLIST.has(rel)) {
        const matches = content.match(RAW_HEX_RE);
        if (matches) {
          errors.push(`${rel}: raw hex colour(s) found outside tokens: ${matches.join(", ")}`);
        }
      }
    }
  }
}

walk(ROOT);

if (errors.length > 0) {
  console.error("Design token & content compliance failures:\n" + errors.join("\n"));
  process.exit(1);
}
console.log("Design token & content check passed cleanly.");
