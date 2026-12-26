import { describe, expect, it } from "vitest";
import { defaultPathForRole, navigationForRole } from "../utils/navigation";

describe("role-based navigation", () => {
  it("does not expose operational evidence or simulation controls to administrators", () => {
    const paths = navigationForRole("ADMINISTRATOR").map((item) => item.path);
    expect(paths).toEqual(["/reports", "/settings"]);
    expect(paths).not.toContain("/evidence");
    expect(paths).not.toContain("/simulations");
  });

  it("keeps research experiments separate from operational simulation controls", () => {
    const paths = navigationForRole("RESEARCHER").map((item) => item.path);
    expect(paths).toContain("/experiments");
    expect(paths).not.toContain("/simulations");
  });

  it("uses a page the administrator can access for home and denied-route redirects", () => {
    expect(defaultPathForRole("ADMINISTRATOR")).toBe("/reports");
  });
});
