// Decorative artwork only: it takes no data, so it can never look like a finding about a patient.
const NODES: [number, number, number][] = [
  [70, 70, 5], [104, 44, 4], [142, 34, 6], [182, 46, 4], [214, 70, 5], [228, 106, 4], [210, 138, 6], [176, 152, 4],
  [140, 144, 5], [106, 152, 4], [72, 136, 5], [52, 104, 4], [98, 92, 7], [140, 78, 5], [184, 96, 7], [138, 112, 4],
];
const LINKS: [number, number][] = [
  [0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 7], [7, 8], [8, 9], [9, 10], [10, 11], [11, 0], [0, 12], [1, 12],
  [12, 13], [2, 13], [13, 14], [3, 14], [4, 14], [6, 14], [12, 15], [13, 15], [14, 15], [8, 15], [10, 12], [9, 15],
];

export default function BrainIllustration() {
  return (
    <figure className="card flex flex-col justify-between bg-gradient-to-br from-neuro-panel to-neuro-lav">
      <div className="flex items-start justify-between gap-2">
        <p className="font-semibold">Neurological care workspace</p>
        <span className="badge badge-info">Illustrative</span>
      </div>
      <svg viewBox="30 20 220 150" className="mx-auto my-2 h-36 w-full max-w-xs" aria-hidden="true">
        {LINKS.map(([a, b]) => (
          <line key={`${a}-${b}`} x1={NODES[a][0]} y1={NODES[a][1]} x2={NODES[b][0]} y2={NODES[b][1]} stroke="#8875D8" strokeOpacity="0.35" strokeWidth="1.5" />
        ))}
        {NODES.map(([x, y, r], i) => (
          <circle key={i} cx={x} cy={y} r={r} fill={i % 5 === 2 ? "#4B9B7B" : "#8875D8"} />
        ))}
      </svg>
      <figcaption className="text-xs text-neuro-muted">Illustrative artwork, not a patient diagnosis or a scan.</figcaption>
    </figure>
  );
}
