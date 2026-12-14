import React from "react";

interface SparklineProps {
  values: number[];
  max?: number;
  min?: number;
  color: string;
  height?: number;
  showArea?: boolean;
  showGrid?: boolean;
}

export const Sparkline: React.FC<SparklineProps> = ({
  values,
  max,
  min = 0,
  color,
  height = 36,
  showArea = true,
  showGrid = false,
}) => {
  const width = 240;
  const pad = 2;
  const data = values.length > 0 ? values : [0, 0];
  const computedMax = max ?? Math.max(...data, 1);
  const span = Math.max(computedMax - min, 1e-6);

  const points = data.map((v, idx) => {
    const x =
      data.length === 1
        ? width - pad
        : pad + (idx / (data.length - 1)) * (width - pad * 2);
    const clamped = Math.min(Math.max(v, min), computedMax);
    const y = height - pad - ((clamped - min) / span) * (height - pad * 2);
    return { x, y };
  });

  const linePath = points
    .map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`)
    .join(" ");

  const areaPath =
    points.length > 1
      ? `${linePath} L${points[points.length - 1].x.toFixed(1)},${height - pad} L${points[0].x.toFixed(1)},${height - pad} Z`
      : "";

  const last = points[points.length - 1];

  return (
    <svg
      className="sparkline"
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      style={{ height }}
      aria-hidden="true"
    >
      {showGrid && (
        <>
          <line x1="0" y1={height * 0.25} x2={width} y2={height * 0.25} stroke="var(--selection)" strokeWidth="0.8" strokeDasharray="3 3" />
          <line x1="0" y1={height * 0.5} x2={width} y2={height * 0.5} stroke="var(--selection)" strokeWidth="0.8" strokeDasharray="3 3" />
          <line x1="0" y1={height * 0.75} x2={width} y2={height * 0.75} stroke="var(--selection)" strokeWidth="0.8" strokeDasharray="3 3" />
        </>
      )}
      {showArea && areaPath && (
        <path d={areaPath} fill={color} fillOpacity="0.14" />
      )}
      <path d={linePath} fill="none" stroke={color} strokeWidth="1.8" vectorEffect="non-scaling-stroke" />
      {last && <circle cx={last.x} cy={last.y} r="2.6" fill={color} />}
    </svg>
  );
};
