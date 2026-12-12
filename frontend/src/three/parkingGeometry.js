// Camera coordinates define a relative floor plan, not surveyed ground dimensions.
const distance = (a,b) => Math.hypot(b[0]-a[0], b[1]-a[1]);
const midpoint = (a,b) => [(a[0]+b[0])/2,(a[1]+b[1])/2];

export function insidePolygon(point, points) {
  const turns=points.map((a,i) => {
    const b=points[(i+1)%points.length];
    return (b[0]-a[0])*(point[1]-a[1])-(b[1]-a[1])*(point[0]-a[0]);
  });
  return turns.every(n=>n>=-1e-7) || turns.every(n=>n<=1e-7);
}

export function slotKind(slot) {
  if (["free","parked","stop","monthly","blocked","unknown"].includes(slot.visual_kind)) return slot.visual_kind;
  if (slot.occupied == null) return "unknown";
  if (!slot.occupied) return slot.blocker ? "blocked" : "free";
  if (!slot.plate) return "unknown";
  return slot.subscribed ? "monthly" : slot.is_parked ? "parked" : "stop";
}

export function buildParkingGeometry(layout, slots) {
  const aspect=(layout.image_width || 800)/(layout.image_height || 600);
  const regions=layout.slots.filter(r=>r.points?.length===4);
  const all=regions.flatMap(r=>r.points.map(([x,y])=>[x*aspect,y]));
  if (!all.length) return { bays:[], width:10, depth:10 };
  const minX=Math.min(...all.map(p=>p[0])), maxX=Math.max(...all.map(p=>p[0]));
  const minZ=Math.min(...all.map(p=>p[1])), maxZ=Math.max(...all.map(p=>p[1]));
  const scale=22/Math.max(maxX-minX,maxZ-minZ,.001);
  const ox=(minX+maxX)/2, oz=(minZ+maxZ)/2;
  const bays=regions.map(region=>{
    const points=region.points.map(([x,y])=>[(x*aspect-ox)*scale,(y-oz)*scale]);
    const center=points.reduce((n,p)=>[n[0]+p[0]/4,n[1]+p[1]/4],[0,0]);
    const edges=points.map((p,i)=>distance(p,points[(i+1)%4]));
    const first=(edges[0]+edges[2])/2, second=(edges[1]+edges[3])/2;
    // Connect the midpoints of opposite short edges: invariant to corner order.
    const offset=first < second ? 0 : 1;
    const a=midpoint(points[offset],points[(offset+1)%4]);
    const b=midpoint(points[(offset+2)%4],points[(offset+3)%4]);
    const length=Math.max(first,second)*.75, width=Math.min(first,second)*.63;
    const angle=Math.atan2(b[0]-a[0],b[1]-a[1]);
    let fit=1;
    const footprint=()=>[-1,1].flatMap(sx=>[-1,1].map(sz=>[
      center[0]+Math.cos(angle)*sx*width*fit/2+Math.sin(angle)*sz*length*fit/2,
      center[1]-Math.sin(angle)*sx*width*fit/2+Math.cos(angle)*sz*length*fit/2,
    ]));
    for(let i=0;i<40 && !footprint().every(p=>insidePolygon(p,points));i++) fit*=.9;
    const state=slots.find(s=>s.slot===region.slot) || {slot:region.slot,occupied:null};
    return { ...region, state, kind:slotKind(state), points, center, angle,
      vehicleWidth:width*fit, vehicleLength:length*fit, footprint:footprint() };
  });
  return { bays, width:(maxX-minX)*scale+2.4, depth:(maxZ-minZ)*scale+2.4 };
}
