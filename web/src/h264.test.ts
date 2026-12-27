import { expect, test } from "vitest";
import { codecOf } from "./h264";

test("reads profile, constraints and level from the SPS", () => {
  const unit = Uint8Array.of(0, 0, 0, 1, 9, 0x10, 0, 0, 0, 1, 0x67, 0x42, 0xc0, 0x1f, 0xda);
  expect(codecOf(unit)).toBe("avc1.42c01f");
});

test("returns nothing for a unit without an SPS", () => {
  expect(codecOf(Uint8Array.of(0, 0, 0, 1, 9, 0x10, 0, 0, 1, 0x41, 1, 2, 3, 4))).toBeUndefined();
});
