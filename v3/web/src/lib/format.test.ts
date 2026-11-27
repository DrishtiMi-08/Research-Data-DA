import { describe, expect, it } from "vitest";
import { safeHref } from "./api";
import { authorList, humanBytes, percent } from "./format";

describe("humanBytes", () => {
  it("formats sizes", () => {
    expect(humanBytes(null)).toBe("unknown size");
    expect(humanBytes(512)).toBe("512 B");
    expect(humanBytes(1536)).toBe("1.5 KB");
    expect(humanBytes(586022784)).toBe("559 MB");
  });
});

describe("authorList", () => {
  it("truncates long author lists", () => {
    expect(authorList([])).toBe("");
    expect(authorList(["A", "B"])).toBe("A, B");
    expect(authorList(["A", "B", "C", "D"])).toBe("A, B, C et al.");
  });
});

describe("percent", () => {
  it("rounds relevance scores", () => {
    expect(percent(0.734)).toBe("73%");
    expect(percent(null)).toBe("");
  });
});

describe("safeHref", () => {
  it("keeps web links and drops dangerous schemes", () => {
    expect(safeHref("https://doi.org/10.1/x")).toBe("https://doi.org/10.1/x");
    expect(safeHref("javascript:alert(1)")).toBeUndefined();
    expect(safeHref("data:text/html,<b>x</b>")).toBeUndefined();
    expect(safeHref("not a url")).toBeUndefined();
    expect(safeHref(null)).toBeUndefined();
  });
});
