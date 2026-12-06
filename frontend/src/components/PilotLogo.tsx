type PilotLogoProps = { size?: number; idSuffix?: string };

/** Pilot app-icon mark (white tile, blue plane, dotted gold trail). */
export function PilotLogo({ size = 40, idSuffix = "main" }: PilotLogoProps) {
  const gradientId = `brandSky-${idSuffix}`;
  return (
          <svg viewBox="0 0 40 40" width={size} height={size}>
            <defs>
              <linearGradient id={gradientId} x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stopColor="#ffffff" />
                <stop offset="1" stopColor="#dbeeff" />
              </linearGradient>
            </defs>
            <rect x="1" y="1" width="38" height="38" rx="12" fill={`url(#${gradientId})`} />
            <path d="M8 29c6-1 12-5 17-11" fill="none" stroke="#f5b942" strokeWidth="1.6" strokeLinecap="round" strokeDasharray="0.5 3.2" />
            <path
              d="M30.6 9.4c.9-.9 2.3-.9 3 0 .7.8.6 2.1-.2 2.9l-3.6 3.6 2.4 9.3-1.8 1.8-4.6-7.3-3.9 3.9.5 3.1-1.4 1.4-1.8-3.6-3.6-1.8 1.4-1.4 3.1.5 3.9-3.9-7.3-4.6 1.8-1.8 9.3 2.4 3.6-3.6Z"
              fill="#1557b0"
            />
          </svg>
  );
}
