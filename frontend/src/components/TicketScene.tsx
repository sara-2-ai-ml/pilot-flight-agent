type CloudProps = { x: number; y: number; s?: number };

const PUFFS: [number, number, number][] = [
  [0, 0, 16], [18, -6, 19], [38, -2, 15], [54, 6, 12], [-16, 6, 12], [10, 10, 16], [32, 12, 14],
];

function Cloud({ x, y, s = 1 }: CloudProps) {
  return (
    <g transform={`translate(${x} ${y}) scale(${s})`}>
      {PUFFS.map(([cx, cy, r], i) => (
        <circle key={`s${i}`} cx={cx + 5} cy={cy + 7} r={r} className="scene-cloud__shadow" />
      ))}
      {PUFFS.map(([cx, cy, r], i) => (
        <circle key={`m${i}`} cx={cx} cy={cy} r={r} className="scene-cloud__body" />
      ))}
      {PUFFS.map(([cx, cy, r], i) => (
        <circle key={`h${i}`} cx={cx - r * 0.28} cy={cy - r * 0.3} r={r * 0.62} className="scene-cloud__light" />
      ))}
    </g>
  );
}

const PLANE = (
  <>
    <path d="M-30 0 Q-30 -3.6 -23 -3.8 L20 -3.8 Q30 -3.4 33 0 Q30 3.4 20 3.8 L-23 3.8 Q-30 3.6 -30 0 Z" />
    <path d="M4 -3.5 L-11 -31 L-17 -31 L-8 -3.5 Z" />
    <path d="M4 3.5 L-11 31 L-17 31 L-8 3.5 Z" />
    <path d="M-20 -3.5 L-27 -13 L-31 -13 L-26 -3.5 Z" />
    <path d="M-20 3.5 L-27 13 L-31 13 L-26 3.5 Z" />
    <rect x="-7" y="-17" width="8" height="3.4" rx="1.7" />
    <rect x="-7" y="13.6" width="8" height="3.4" rx="1.7" />
  </>
);

const FAR_CLOUDS: [number, number, number][] = [
  [150, 104, 0.32], [292, 40, 0.3], [40, 30, 0.28], [360, 96, 0.3],
];
const NEAR_CLOUDS: [number, number, number][] = [
  [-14, 152, 1], [108, 160, 0.85], [206, 150, 1.05], [300, 160, 0.85], [386, 150, 1],
];

export function TicketScene() {
  return (
    <svg className="ticket-scene" viewBox="0 0 400 160" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <defs>
        <linearGradient id="sceneSea" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#123b5a" />
          <stop offset="1" stopColor="#1c5a80" />
        </linearGradient>
        <linearGradient id="sceneTrail" x1="1" y1="0" x2="0" y2="0">
          <stop offset="0" stopColor="#ffffff" stopOpacity="0.75" />
          <stop offset="1" stopColor="#ffffff" stopOpacity="0" />
        </linearGradient>
        <filter id="sceneSoft" x="-20%" y="-20%" width="140%" height="140%">
          <feGaussianBlur stdDeviation="2.2" />
        </filter>
      </defs>

      <rect width="400" height="160" fill="url(#sceneSea)" />

      <g className="scene-layer scene-layer--far">
        {[0, 400].map((offset) => (
          <g key={offset} transform={`translate(${offset} 0)`}>
            {FAR_CLOUDS.map(([x, y, s]) => <Cloud key={`${x}-${y}`} x={x} y={y} s={s} />)}
          </g>
        ))}
      </g>

      <g className="scene-plane">
        <g className="scene-plane__bob">
          <g className="scene-plane__bank">
            <rect x="96" y="68.4" width="86" height="1.2" fill="url(#sceneTrail)" className="scene-plane__trail" />
            <rect x="96" y="71.4" width="86" height="1.2" fill="url(#sceneTrail)" className="scene-plane__trail" />
            <g transform="translate(222 82) scale(0.72)" className="scene-plane__shadow" filter="url(#sceneSoft)">{PLANE}</g>
            <g transform="translate(210 70) scale(0.72)" className="scene-plane__body">{PLANE}</g>
          </g>
        </g>
      </g>

      <g className="scene-layer scene-layer--near">
        {[0, 400].map((offset) => (
          <g key={offset} transform={`translate(${offset} 0)`}>
            {NEAR_CLOUDS.map(([x, y, s]) => <Cloud key={`${x}-${y}`} x={x} y={y} s={s} />)}
          </g>
        ))}
      </g>
    </svg>
  );
}
