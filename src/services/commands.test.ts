import { describe, expect, it } from "vitest";
import { matchCommands } from "./commands";

const commands = [
  { name: "notes:tidy", description: "", argument_hint: "", source: "notes@team" },
  { name: "mcp__echo__summarize", description: "", argument_hint: "<topic>", source: "mcp:echo" },
];

describe("matchCommands", () => {
  it("lists everything for a bare slash and filters as you type", () => {
    expect(matchCommands(commands, "/")).toHaveLength(2);
    expect(matchCommands(commands, "/TID").map((c) => c.name)).toEqual(["notes:tidy"]);
  });

  it("stays quiet for ordinary messages and once arguments start", () => {
    expect(matchCommands(commands, "hello /notes")).toEqual([]);
    expect(matchCommands(commands, "/notes:tidy my note")).toEqual([]);
  });
});
