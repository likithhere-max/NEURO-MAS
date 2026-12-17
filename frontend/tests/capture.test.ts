import { describe, expect, it } from "vitest";
import { encodeWav, parseMotionCsv } from "@/lib/capture";

describe("capture helpers", () => {
  it("writes a valid 16-bit mono WAV header and clips", () => {
    const v = new DataView(encodeWav(new Float32Array([0, 2, -2]), 44100));
    expect(v.byteLength).toBe(50);
    expect(v.getUint32(24, true)).toBe(44100);
    expect(v.getInt16(46, true)).toBe(32767);
    expect(v.getInt16(48, true)).toBe(-32767);
  });
  it("reads sensor CSV and skips headers and broken rows", () => {
    const r = parseMotionCsv("t,x,y,z\n0,1,2,3\n0.01,,2,3\n0.02;4;5;6");
    expect(r.t).toEqual([0, 0.02]);
    expect(r.xyz[1]).toEqual([4, 5, 6]);
  });
});
