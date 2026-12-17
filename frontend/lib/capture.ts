// Helpers for recording signals in the browser (unit-tested in tests/capture.test.ts).

/** 16-bit mono PCM WAV from float samples in [-1, 1]. */
export function encodeWav(samples: Float32Array, sampleRate: number): ArrayBuffer {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const str = (at: number, s: string) => [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, sampleRate, true); v.setUint32(28, sampleRate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, samples.length * 2, true);
  samples.forEach((s, i) => v.setInt16(44 + i * 2, Math.round(Math.max(-1, Math.min(1, s)) * 32767), true));
  return buf;
}

/** Sensor file with columns time(seconds), x, y, z. A header row is skipped. */
export function parseMotionCsv(text: string): { t: number[]; xyz: number[][] } {
  const t: number[] = [];
  const xyz: number[][] = [];
  for (const line of text.split(/\r?\n/)) {
    const c = line.split(/[,;\t]/).map((s) => s.trim());
    const n = c.slice(0, 4).map(Number);
    if (c.length < 4 || c.slice(0, 4).some((s) => s === "") || n.some((x) => !Number.isFinite(x))) continue;
    t.push(n[0]);
    xyz.push(n.slice(1));
  }
  return { t, xyz };
}
