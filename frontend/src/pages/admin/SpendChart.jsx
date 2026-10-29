/**
 * Daily spend, as an area with a line on top.
 *
 * ONE SERIES, so there is no legend — the heading names it. Colour is the admin
 * panel's own accent (`--adm-accent`, #2563eb), not a new hue: it already passes
 * the lightness, chroma and contrast checks against this surface, and a chart
 * that introduces its own blue makes the page look like two products.
 *
 * NO GAPS. The series arrives with every day in the window, quiet ones included
 * as zero. That matters more than it sounds: a line drawn only through days that
 * had spending joins 3 October to 11 October with a straight diagonal, which
 * reads as a week of steady cost. The flat run along the baseline is the honest
 * shape.
 *
 * A HOVER LAYER, because an SVG chart on a page is interactive whether or not
 * you build one — a reader will point at a peak and expect a number. The
 * crosshair snaps to the nearest day rather than requiring a hit on the 2px
 * line.
 *
 * NOT A SPARKLINE. It carries its own axis labels and a hero figure, because
 * this is the page's answer to "is spend going up", and a line with no numbers
 * on it cannot answer that.
 */

import { useId, useMemo, useState } from 'react';

const W = 760;        // viewBox units; the SVG scales to its container
const H = 190;
const PAD = { top: 12, right: 14, bottom: 26, left: 52 };

const money = (v) => {
  if (typeof v !== 'number') return '—';
  if (v === 0) return '$0.00';
  return Math.abs(v) < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`;
};

const count = (v) => (typeof v === 'number' ? Math.round(v).toLocaleString('en-IN') : '—');

const shortDate = (iso) => {
  if (!iso) return '';
  const d = new Date(`${iso}T00:00:00Z`);
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: 'UTC' });
};

export default function SpendChart({ points, label = 'Spend', valueKey = 'estimated_usd',
                                    format = 'money' }) {
  const gradientId = useId();
  // The Usage page plots token counts through the same component. Formatting
  // counts as money printed "$1,29,625.00" on an axis, which is not a number
  // anybody reads twice.
  const fmt = format === 'count' ? count : money;
  const [hover, setHover] = useState(null);

  const data = useMemo(
    () => (points ?? []).filter((p) => p && p.date),
    [points],
  );

  const geometry = useMemo(() => {
    if (data.length === 0) return null;
    const values = data.map((p) => Number(p[valueKey]) || 0);
    // Floor the top at a small non-zero number so a window of genuine zeroes
    // renders as a flat line on the baseline rather than dividing by zero.
    const realMax = Math.max(...values);
    // Floor the top so an all-zero window divides safely. The floor is for the
    // GEOMETRY only -- labelling an axis from it printed "$0.0001" twice above a
    // flat line, inventing a scale that does not exist.
    const max = Math.max(realMax, 0.0001);
    const allZero = realMax <= 0;
    const innerW = W - PAD.left - PAD.right;
    const innerH = H - PAD.top - PAD.bottom;
    // A single point has no width to spread over; placing it at the left edge
    // keeps the hover maths below from dividing by zero.
    const step = data.length > 1 ? innerW / (data.length - 1) : 0;

    const xy = values.map((v, i) => [
      PAD.left + i * step,
      PAD.top + innerH - (v / max) * innerH,
    ]);
    return { values, max, allZero, innerH, step, xy };
  }, [data, valueKey]);

  if (!geometry) {
    return (
      <p className="adm-muted" style={{ margin: 0 }}>
        Nothing to chart for this period.
      </p>
    );
  }

  const { values, max, allZero, step, xy } = geometry;
  const line = xy.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x},${y}`).join(' ');
  const base = H - PAD.bottom;
  const area = `${line} L${xy[xy.length - 1][0]},${base} L${xy[0][0]},${base} Z`;
  const total = values.reduce((a, b) => a + b, 0);
  const peak = values.indexOf(Math.max(...values));

  const onMove = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    // Convert the pointer to viewBox units, then snap to the nearest day. The
    // line is 2px wide; requiring a hit on it would make the tooltip unusable.
    const x = ((event.clientX - box.left) / box.width) * W;
    const i = step > 0
      ? Math.max(0, Math.min(data.length - 1, Math.round((x - PAD.left) / step)))
      : 0;
    setHover(i);
  };

  return (
    <div>
      <div className="adm-stat" style={{ marginBottom: 2 }}>{fmt(total)}</div>
      <p className="adm-muted" style={{ margin: '0 0 10px' }}>
        {allZero
          ? `No spend recorded across these ${data.length} days`
          : `${label} across ${data.length} days`}
        {!allZero && values[peak] > 0 && <> · highest on {shortDate(data[peak].date)}</>}
      </p>

      <svg
        viewBox={`0 0 ${W} ${H}`}
        width="100%"
        height={H}
        role="img"
        aria-label={`${label} per day, ${fmt(total)} in total across ${data.length} days`}
        onMouseMove={onMove}
        onMouseLeave={() => setHover(null)}
        style={{ display: 'block', touchAction: 'none' }}
      >
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--adm-accent, #2563eb)" stopOpacity="0.22" />
            <stop offset="100%" stopColor="var(--adm-accent, #2563eb)" stopOpacity="0.02" />
          </linearGradient>
        </defs>

        {/* Recessive grid: three lines, labelled, so a reader can place a
            value without counting pixels. */}
        {(allZero ? [0] : [0, 0.5, 1]).map((f) => {
          const y = PAD.top + (H - PAD.top - PAD.bottom) * (1 - f);
          return (
            <g key={f}>
              <line
                x1={PAD.left} x2={W - PAD.right} y1={y} y2={y}
                stroke="var(--adm-line, #e3e6ea)" strokeWidth="1"
                strokeDasharray={f === 0 ? undefined : '3 4'}
              />
              <text
                x={PAD.left - 8} y={y + 4} textAnchor="end"
                fontSize="11" fill="var(--adm-muted, #667180)"
              >
                {fmt(max * f)}
              </text>
            </g>
          );
        })}

        <path d={area} fill={`url(#${gradientId})`} />
        <path
          d={line} fill="none" stroke="var(--adm-accent, #2563eb)" strokeWidth="2"
          strokeLinejoin="round" strokeLinecap="round"
        />

        {/* First and last day only. A label on every point is the thing that
            makes a chart unreadable. */}
        <text x={PAD.left} y={H - 8} fontSize="11" fill="var(--adm-muted, #667180)">
          {shortDate(data[0].date)}
        </text>
        {data.length > 1 && (
          <text
            x={W - PAD.right} y={H - 8} textAnchor="end"
            fontSize="11" fill="var(--adm-muted, #667180)"
          >
            {shortDate(data[data.length - 1].date)}
          </text>
        )}

        {hover != null && (
          <g pointerEvents="none">
            <line
              x1={xy[hover][0]} x2={xy[hover][0]} y1={PAD.top} y2={base}
              stroke="var(--adm-muted, #667180)" strokeWidth="1" strokeDasharray="3 3"
            />
            {/* A 2px surface ring, so the marker reads against the line it
                sits on rather than merging into it. */}
            <circle
              cx={xy[hover][0]} cy={xy[hover][1]} r="5"
              fill="var(--adm-accent, #2563eb)" stroke="var(--adm-panel, #ffffff)" strokeWidth="2"
            />
            {/* Both lines ABOVE the marker, with a surface-coloured halo.
                Rendered first they straddled the point and crossed the line,
                so the value sat on its own marker and the date ran through the
                series — legible in a screenshot only if you already knew what
                it said. The halo (paint-order: stroke) avoids measuring text
                to size a background rect, which SVG cannot do reliably. */}
            {/* Flipped below the point when it sits in the top third. Clamping
                a label upward against the ceiling only crushes it into its own
                marker, which is what the first two attempts did. */}
            {(() => {
              const high = xy[hover][1] < PAD.top + (H - PAD.top - PAD.bottom) * 0.34;
              const rows = [
              { text: fmt(values[hover]), dy: high ? 20 : -26, weight: 700,
                fill: 'var(--adm-ink, #1c2126)', size: 12 },
              { text: `${shortDate(data[hover].date)}`
                  + (data[hover].calls != null
                    ? ` · ${data[hover].calls} call${data[hover].calls === 1 ? '' : 's'}`
                    : ''),
                dy: high ? 34 : -12, weight: 400,
                fill: 'var(--adm-muted, #667180)', size: 11 },
              ];
              return rows.map((row) => (
              <text
                key={row.dy}
                x={Math.min(Math.max(xy[hover][0], PAD.left + 52), W - PAD.right - 52)}
                y={xy[hover][1] + row.dy}
                textAnchor="middle"
                fontSize={row.size}
                fontWeight={row.weight}
                fill={row.fill}
                stroke="var(--adm-panel, #ffffff)"
                strokeWidth="3"
                paintOrder="stroke"
                strokeLinejoin="round"
              >
                {row.text}
              </text>
              ));
            })()}
          </g>
        )}
      </svg>
    </div>
  );
}
