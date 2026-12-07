import { describe, expect, it, vi } from "vitest";

describe("main entrypoint", () => {
  it("mounts App into #root via createRoot", async () => {
    const renderSpy = vi.fn();
    const createRootSpy = vi.fn(() => ({ render: renderSpy }));
    vi.doMock("react-dom/client", () => ({
      default: { createRoot: createRootSpy },
      createRoot: createRootSpy,
    }));
    document.body.innerHTML = '<div id="root"></div>';

    await import("../main");
    expect(createRootSpy).toHaveBeenCalledWith(document.getElementById("root"));
    expect(renderSpy).toHaveBeenCalledTimes(1);
    vi.doUnmock("react-dom/client");
  });
});
