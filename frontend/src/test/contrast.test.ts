import { describe, expect, it } from "vitest";
import { CONTRAST_AUDIT_PAIRS, contrastRatio } from "../accessibility/palette";

describe("Dawn & Dusk WCAG 2.2 AA Contrast Audit", () => {
  for (const pair of CONTRAST_AUDIT_PAIRS) {
    it(`${pair.id} (${pair.category}) meets >= ${pair.minRatio}:1`, () => {
      const ratio = contrastRatio(pair.foreground, pair.background);
      expect(ratio).toBeGreaterThanOrEqual(pair.minRatio);
    });
  }
});
