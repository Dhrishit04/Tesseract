import { describe, expect, it } from "vitest";
import { toolLabel } from "../lib/capabilities";
import { formatPairs, parsePairs } from "./extensions";

describe("parsePairs", () => {
  it("reads NAME=value and Name: value lines, skipping blanks", () => {
    expect(parsePairs("A=1\n\n B = two=2 ", "=")).toEqual({ pairs: { A: "1", B: "two=2" } });
    expect(parsePairs("Authorization: Bearer x:y", ":")).toEqual({ pairs: { Authorization: "Bearer x:y" } });
  });

  it("names the first bad line", () => {
    expect(parsePairs("A=1\n=oops", "=").error).toContain("=oops");
    expect(parsePairs("no separator", ":").error).toContain("Name: value");
  });

  it("round-trips through formatPairs", () => {
    expect(parsePairs(formatPairs({ A: "1", B: "2" }, "="), "=").pairs).toEqual({ A: "1", B: "2" });
  });
});

describe("toolLabel", () => {
  it("names MCP tools by tool and server", () => {
    expect(toolLabel("mcp__github__create_issue")).toBe("Using create_issue (github)");
    expect(toolLabel("memory.remember")).toBe("Remembering");
  });
});
