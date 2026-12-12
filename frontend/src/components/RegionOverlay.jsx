export default function RegionOverlay({ regions, selected, onSelect, draft = [], cornerLabels }) {
  return <svg className="region-overlay" viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">
    {regions.map((region) => {
      const cx = region.points.reduce((n, p) => n+p[0], 0)/4*1000;
      const cy = region.points.reduce((n, p) => n+p[1], 0)/4*1000;
      return <g key={region.slot} className={region.slot === selected ? "selected" : ""} onClick={onSelect ? (event) => { event.stopPropagation(); onSelect(region.slot); } : undefined}>
        <polygon points={region.points.map(([x,y]) => `${x*1000},${y*1000}`).join(" ")} />
        <text x={cx} y={cy} dominantBaseline="central" textAnchor="middle">{region.name}</text>
        {cornerLabels && region.points.map(([x,y],i)=><text key={i} className="curbside-corner-label" x={Math.min(925,Math.max(75,x*1000))} y={Math.min(970,Math.max(30,y*1000+28))} textAnchor="middle">{cornerLabels[i]}</text>)}
      </g>;
    })}
    {draft.length > 0 && <g className="draft"><polyline points={draft.map(([x,y]) => `${x*1000},${y*1000}`).join(" ")} />
      {draft.map(([x,y], i) => <circle key={i} cx={x*1000} cy={y*1000} r="7" />)}</g>}
  </svg>;
}
