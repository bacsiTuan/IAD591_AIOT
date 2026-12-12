import { useEffect, useState } from "react";
import { api, fmtTime } from "../api.js";
import ConfiguredParkingModel from "./ConfiguredParkingModel.jsx";
import "./Curbside.css";

const measurement=item=>item.length_m==null?`${(item.fraction*100).toFixed(1)}% of curb`:`≈ ${item.length_m.toFixed(1)} m`;
const suitability=item=>item.suitable==null?"Needs length calibration":item.suitable?"Potential fit":"Too short for target vehicle";
const svgPoints=points=>points.map(([x,y])=>`${x*1000},${y*1000}`).join(" ");

function footprint(item) {
  if(item.ground_footprint?.length===4)return item.ground_footprint;
  if(item.ground_footprint?.length){
    const xs=item.ground_footprint.map(p=>p[0]),ys=item.ground_footprint.map(p=>p[1]);
    return [[Math.min(...xs),Math.min(...ys)],[Math.max(...xs),Math.min(...ys)],[Math.max(...xs),Math.max(...ys)],[Math.min(...xs),Math.max(...ys)]];
  }
  return item.ground_points;
}

export function curbsideModel(result,layout) {
  const slots=[],regions=[];
  const add=(id,name,points,state,item)=>{regions.push({slot:id,name,points});slots.push({slot:id,name,...state,render_layer:id<500?2:id<700?1:0,observation:item});};
  result.vehicles.forEach((item,i)=>add(101+i,`Vehicle ${i+1}`,footprint(item),{occupied:true,plate:item.plate,visual_kind:item.visibility==="partial"?"unknown":"parked",status_label:item.plate || "Plate unreadable"},item));
  result.obstacles.forEach((item,i)=>add(301+i,`Obstacle ${i+1}`,footprint(item),{occupied:false,plate:null,blocker:item.description,visual_kind:"blocked",status_label:item.description},item));
  result.gaps.forEach((item,i)=>add(501+i,`G${i+1} · ${measurement(item)}`,item.ground_points,{occupied:false,plate:null,visual_kind:item.suitable==null?"unknown":item.suitable?"free":"stop",status_label:suitability(item)},item));
  // Unknown strips sit underneath visible cars; merge repeated reasons for the same span.
  const unique=new Map(result.unknown_regions.map(item=>[`${item.start.toFixed(5)}:${item.end.toFixed(5)}`,item]));
  [...unique.values()].forEach((item,i)=>add(701+i,`Uncertain ${i+1}`,item.ground_points,{occupied:false,plate:null,visual_kind:"unknown",status_label:item.reason},item));
  return {slots,layout:{...layout,version:result.analysis_id,image_width:2.5,image_height:result.length_m || 20,slots:regions}};
}

export default function CurbsideResults({result,layout}) {
  const [photo,setPhoto]=useState(null),[error,setError]=useState(""),[retry,setRetry]=useState(0);
  useEffect(()=>{
    if(!result?.analysis_id)return;
    const controller=new AbortController();let url;
    setError("");
    (async()=>{
      try{
        const blob=await api.curbsideImage(result.analysis_id,controller.signal);
        if(controller.signal.aborted)return;
        url=URL.createObjectURL(blob);const image=new Image();image.src=url;await image.decode();
        if(controller.signal.aborted){URL.revokeObjectURL(url);return;}
        setPhoto({id:result.analysis_id,url});
      }catch(e){if(url)URL.revokeObjectURL(url);if(!controller.signal.aborted)setError(e.message);}
    })();
    return()=>{controller.abort();if(url)URL.revokeObjectURL(url);};
  },[result?.analysis_id,retry]);

  if(!result)return <div className="curbside-empty"><h3>Ready for a curbside survey</h3><p>Press Test camera, then Analyze AI. The system finds visible gaps between vehicle footprints in the monitored strip.</p><p>Gap mode does not open parking sessions or charge vehicles.</p></div>;
  const model=curbsideModel(result,layout);
  return <div className="curbside-results">
    <div className="curbside-result-meta"><span>Latest survey · {fmtTime(result.captured_at)}</span><strong>{result.calibrated?"Length calibrated":"Relative gaps · not calibrated"}</strong></div>
    <div className="curbside-analysis-image">
      {photo?.id===result.analysis_id?<div className="curbside-overlay-stage"><img src={photo.url} alt="Exact image used for curbside gap analysis"/>
        <svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-label="Detected vehicles and candidate gaps">
          <polygon className="curbside-lane" points={svgPoints(result.lane_points)}/>
          {result.unknown_regions.map((r,i)=><polygon key={`u${i}`} className="curbside-unknown" points={svgPoints(r.image_points)}/>)}
          {result.gaps.map((g,i)=>{
            const x=g.image_points.reduce((n,p)=>n+p[0],0)/4*1000,y=g.image_points.reduce((n,p)=>n+p[1],0)/4*1000;
            return <g key={g.id} className={`curbside-gap ${g.suitable==null?"uncalibrated":g.suitable?"fits":"short"}`}><polygon points={svgPoints(g.image_points)}/><text x={x} y={y} textAnchor="middle">G{i+1} {measurement(g)}</text></g>;
          })}
          {result.vehicles.map(v=><polygon key={v.id} className="curbside-vehicle" points={svgPoints(v.footprint)}/>)}
          {result.obstacles.map(v=><polygon key={v.id} className="curbside-obstacle" points={svgPoints(v.footprint)}/>)}
        </svg></div>:<p className="curbside-image-placeholder">{error || "Loading analyzed image…"}{error && <button onClick={()=>setRetry(retry+1)}>Retry image</button>}</p>}
    </div>
    <div className="curbside-legend"><span>Blue: vehicle</span><span>Green: potential fit</span><span>Amber: too short</span><span>Grey: hidden / uncertain</span></div>
    <p className="curbside-result-note">Observed gaps are estimates from this image. Hidden road is excluded. {result.calibrated?`Target length including clearance: ${result.required_length_m.toFixed(1)} m.`:"Enter measured curb length in Parking area to estimate metres and fit."} A potential fit compares length only.</p>
    {result.gaps.length?<div className="curbside-gap-table"><table><thead><tr><th>Gap</th><th>Visible length</th><th>Target vehicle</th></tr></thead><tbody>{result.gaps.map((g,i)=><tr key={g.id}><td>G{i+1}{g.at_boundary?" · end of strip":""}</td><td>{measurement(g)}</td><td>{suitability(g)}</td></tr>)}</tbody></table></div>:<p className="curbside-no-gaps">No visible free interval could be established in this survey.</p>}
    {model.slots.length>0 && <ConfiguredParkingModel slots={model.slots} layout={model.layout} summaryLabel={`${result.vehicles.length} vehicles · ${result.gaps.length} observed gaps`}
      geometryNote="Rectified A–B curb view. Strip width and vehicle height are illustrative; length requires a measured calibration."
      renderDetails={slot=><div className="curbside-selection-details"><strong>{slot.status_label}</strong><p>{measurement(slot.observation)}</p>{slot.observation.description && <p>{slot.observation.description}</p>}{slot.observation.reason && <p>{slot.observation.reason}</p>}</div>}/>}
  </div>;
}
