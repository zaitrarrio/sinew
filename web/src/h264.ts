/** WebCodecs codec string from the sequence parameter set in an Annex B access unit. */
export function codecOf(unit: Uint8Array): string | undefined {
  for (let i = 0; i + 6 < unit.length; i++) {
    if (unit[i] === 0 && unit[i + 1] === 0 && unit[i + 2] === 1 && (unit[i + 3]! & 0x1f) === 7) {
      const hex = [unit[i + 4]!, unit[i + 5]!, unit[i + 6]!].map((b) => b.toString(16).padStart(2, "0"));
      return `avc1.${hex.join("")}`;
    }
  }
  return undefined;
}
