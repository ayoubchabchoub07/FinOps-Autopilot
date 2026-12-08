import { useState } from "react";
import { short, usd } from "../format";

export type Series = {
  name: string;
  color: string;
  dashed?: boolean;
  points: { x: string; y: number | null }[];
};
type Band = { x: string; low: number; high: number }[];

const W = 760;
const H = 260;
const PAD = { top: 16, right: 16, bottom: 28, left: 52 };

/** Daily lines on one shared axis. Unknown values break the line; they are never drawn as 0. */
export default function LineChart({
  series,
  band,
  label,
}: {
  series: Series[];
  band?: Band;
  label: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const xs = [
    ...new Set(series.flatMap((s) => s.points.map((p) => p.x))),
  ].sort();
  const values = [
    ...series.flatMap((s) => s.points.map((p) => p.y)),
    ...(band ?? []).flatMap((b) => [b.low, b.high]),
  ].filter((v): v is number => v !== null);
  if (xs.length === 0 || values.length === 0) return null;
  const max = Math.max(...values, 0) * 1.08 || 1;
  const min = Math.min(...values, 0);
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;
  const px = (x: string) =>
    PAD.left + (xs.indexOf(x) / Math.max(xs.length - 1, 1)) * innerW;
  const py = (y: number) => PAD.top + (1 - (y - min) / (max - min)) * innerH;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => min + t * (max - min));
  const path = (points: Series["points"]) => {
    let pen = "M";
    return points
      .map((p) => {
        if (p.y === null) {
          pen = "M";
          return "";
        }
        const segment = `${pen}${px(p.x).toFixed(1)},${py(p.y).toFixed(1)}`;
        pen = "L";
        return segment;
      })
      .join(" ");
  };
  const bandPath =
    band && band.length > 1
      ? `M${band.map((b) => `${px(b.x).toFixed(1)},${py(b.high).toFixed(1)}`).join(" L")} L${[
          ...band,
        ]
          .reverse()
          .map((b) => `${px(b.x).toFixed(1)},${py(b.low).toFixed(1)}`)
          .join(" L")} Z`
      : null;
  const hovered = hover === null ? null : xs[hover];
  return (
    <figure className="chart">
      {series.length > 1 && (
        <ul className="legend">
          {series.map((s) => (
            <li key={s.name}>
              <span
                className={s.dashed ? "swatch dashed" : "swatch"}
                style={{ borderColor: s.color }}
              />
              {s.name}
            </li>
          ))}
        </ul>
      )}
      <div className="chart-area">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          role="img"
          aria-label={label}
          onMouseLeave={() => setHover(null)}
          onMouseMove={(event) => {
            const box = event.currentTarget.getBoundingClientRect();
            const ratio =
              ((event.clientX - box.left) / box.width) * W - PAD.left;
            const index = Math.round((ratio / innerW) * (xs.length - 1));
            setHover(Math.min(Math.max(index, 0), xs.length - 1));
          }}
        >
          {ticks.map((tick) => (
            <g key={tick}>
              <line
                className="grid"
                x1={PAD.left}
                x2={W - PAD.right}
                y1={py(tick)}
                y2={py(tick)}
              />
              <text
                className="tick"
                x={PAD.left - 8}
                y={py(tick) + 4}
                textAnchor="end"
              >
                {short(tick)}
              </text>
            </g>
          ))}
          <text className="tick" x={PAD.left} y={H - 8}>
            {xs[0]}
          </text>
          <text className="tick" x={W - PAD.right} y={H - 8} textAnchor="end">
            {xs[xs.length - 1]}
          </text>
          {bandPath && <path className="band" d={bandPath} />}
          {series.map((s) => (
            <path
              key={s.name}
              d={path(s.points)}
              fill="none"
              stroke={s.color}
              strokeWidth={2}
              strokeDasharray={s.dashed ? "6 4" : undefined}
              strokeLinejoin="round"
            />
          ))}
          {hovered && (
            <line
              className="crosshair"
              x1={px(hovered)}
              x2={px(hovered)}
              y1={PAD.top}
              y2={H - PAD.bottom}
            />
          )}
        </svg>
        {hovered && (
          <div
            className="tooltip"
            style={{ left: `${(px(hovered) / W) * 100}%` }}
            role="status"
          >
            <strong>{hovered}</strong>
            {series.map((s) => {
              const point = s.points.find((p) => p.x === hovered);
              if (!point) return null;
              return (
                <span key={s.name}>
                  <i style={{ background: s.color }} /> {s.name} :{" "}
                  {point.y === null ? "non observé" : usd(point.y)}
                </span>
              );
            })}
          </div>
        )}
      </div>
    </figure>
  );
}
