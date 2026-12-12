import { Fragment, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api.js";
import { historyDuration, historyMoney, historyTimestamp, historyTimingIssue, historyVisitType } from "../historyView.mjs";
import "./History.css";

const EMPTY_FILTERS={status:"all",pass_type:"all",date_from:"",date_to:""};
const PAGE_SIZE=25;

function Timestamp({value,empty="—"}) {
  if(!value)return <span className="history-muted">{empty}</span>;
  const t=historyTimestamp(value);
  return <time className="history-time" dateTime={t.iso}><strong>{t.clock}</strong><span>{t.day}</span></time>;
}

function VisitDetails({visit}) {
  const active=visit.status==="active";
  const timingIssue=historyTimingIssue(visit);
  return <section className="history-visit-detail" aria-label={`Details for visit ${visit.id}`}>
    <div className="history-detail-heading"><div><span className="history-kicker">VISIT #{visit.id}</span><h3>{visit.plate}</h3></div><span className={`history-status ${active?"is-active":"is-closed"}`}>{active?"Active visit":"Closed visit"}</span></div>
    <dl className="history-detail-grid">
      <div><dt>First detected</dt><dd><Timestamp value={visit.entered_at}/></dd></div>
      <div><dt>Last detected</dt><dd><Timestamp value={visit.last_seen_at}/></dd></div>
      <div><dt>Exit recorded</dt><dd><Timestamp value={visit.exited_at} empty={active?"Not closed yet":"Not available"}/></dd></div>
      <div><dt>Parking space</dt><dd>{visit.space_name || `Space ${visit.slot}`}<small>Space ID {visit.slot} · current layout name</small></dd></div>
      <div><dt>Duration</dt><dd>{timingIssue?"Not available":historyDuration(visit.duration_minutes)}<small>{timingIssue?"Recorded exit is earlier than first detection":active?"Elapsed at the latest refresh":"Recorded visit duration"}</small></dd></div>
      <div><dt>Pass / stay type</dt><dd>{historyVisitType(visit)}<small>{visit.subscribed?"Monthly pass applies to this visit":visit.is_parked?"Visitor tariff applies":"Short stay; no fee under the demo tariff"}</small></dd></div>
      <div><dt>{active?"Current fee estimate":"Calculated final fee"}</dt><dd>{historyMoney(visit.amount)}<small>{active?"May change before the visit closes":"Payment collection is not recorded"}</small></dd></div>
      <div><dt>How the visit closed</dt><dd>{active?"Still active":visit.released_manually?"Closed by an operator":"Automatic tracking policy"}</dd></div>
      {active && visit.missing_scans>0 && <div><dt>Awaiting confirmation</dt><dd>{visit.missing_scans} consecutive missing read{visit.missing_scans===1?"":"s"}<small>The previous identity is provisional; last detection time has not advanced.</small></dd></div>}
      <div><dt>First analysis ID</dt><dd>{visit.first_snapshot_id!=null?`#${visit.first_snapshot_id}`:"Not available"}</dd></div>
      <div><dt>Last analysis ID</dt><dd>{visit.last_snapshot_id!=null?`#${visit.last_snapshot_id}`:"Not available"}</dd></div>
      {visit.released_manually && <div className="history-release-reason"><dt>Operator's reason</dt><dd>{visit.release_reason || "No reason provided"}</dd></div>}
    </dl>
    {timingIssue && <p className="history-time-warning">Check timestamps: this stored record has an exit before first detection. Original timestamps and recorded fee are preserved; duration cannot be verified.</p>}
    <p className="history-detail-note">Times come from camera analyses. Arrival and departure may occur between scans. An active visit reflects the last recognized plate reading.</p>
  </section>;
}

export default function History() {
  const {plate}=useParams(); const navigate=useNavigate();
  const [query,setQuery]=useState(""); const [debouncedQuery,setDebouncedQuery]=useState("");
  const [filters,setFilters]=useState(EMPTY_FILTERS); const [offset,setOffset]=useState(0);
  const [result,setResult]=useState(null); const [error,setError]=useState("");
  const [refreshing,setRefreshing]=useState(false); const [reload,setReload]=useState(0);
  const [updatedAt,setUpdatedAt]=useState(null); const [expanded,setExpanded]=useState(null);
  useEffect(()=>{const id=setTimeout(()=>setDebouncedQuery(query.trim()),250);return()=>clearTimeout(id);},[query]);
  const invalidDates=Boolean(filters.date_from && filters.date_to && filters.date_from>filters.date_to);
  const key=useMemo(()=>JSON.stringify(Object.fromEntries(Object.entries({
    ...filters,q:plate?"":debouncedQuery,plate:plate || "",limit:PAGE_SIZE,offset,
  }).filter(([,value])=>value!==""))),[filters,debouncedQuery,plate,offset]);
  const data=result?.key===key?result.data:null;
  useEffect(()=>{
    let cancelled=false,timer,controller;
    setError("");setExpanded(null);
    if(invalidDates){setRefreshing(false);return;}
    const load=async()=>{
      controller=new AbortController();const timeout=setTimeout(()=>controller.abort(),12000);
      setRefreshing(true);
      try {
        const page=await api.parkingHistory(JSON.parse(key),controller.signal);
        if(cancelled)return;
        if(page.total>0 && page.offset>=page.total){setOffset(Math.floor((page.total-1)/PAGE_SIZE)*PAGE_SIZE);return;}
        setResult({key,data:page});setUpdatedAt(new Date().toISOString());setError("");
      } catch(e) {
        if(!cancelled)setError(e.status===404?"The visit history API is not available yet. Deploy the updated backend, then retry.":"Could not refresh history. Previously loaded records are kept; they may be out of date.");
      } finally {
        clearTimeout(timeout);
        if(!cancelled){setRefreshing(false);timer=setTimeout(load,15000);}
      }
    };
    load();return()=>{cancelled=true;controller?.abort();clearTimeout(timer);};
  },[key,reload,invalidDates]);
  const change=(field,value)=>{setFilters(f=>({...f,[field]:value}));setOffset(0);setExpanded(null);};
  const clear=()=>{setFilters(EMPTY_FILTERS);setQuery("");setOffset(0);setExpanded(null);navigate("/history");};
  const filtered=Boolean(plate || query || filters.status!=="all" || filters.pass_type!=="all" || filters.date_from || filters.date_to);
  const stats=data?.stats;
  const count=(name)=>stats?stats[name].toLocaleString():"—";
  return <section className="history-page" aria-labelledby="history-heading">
    <header className="history-page-heading">
      <div><span className="history-kicker">PARKING RECORDS</span><h2 id="history-heading">Visit history</h2><p>Follow each visit from first detection to closure.</p></div>
      <div className="history-refresh"><span className={error?"has-error":""}><i aria-hidden="true"/>{refreshing?"Updating…":"Auto refresh · 15 s"}</span><button onClick={()=>setReload(n=>n+1)} disabled={refreshing}>Refresh history</button><small>{updatedAt?`Updated ${historyTimestamp(updatedAt).clock} · Vietnam time`:"Waiting for records"}</small></div>
    </header>

    <div className="history-stats" aria-label="History totals for current filters">
      <div><span>Visits recorded</span><strong>{count("visits")}</strong><small>{stats?`${stats.vehicles} recognized vehicle${stats.vehicles===1?"":"s"}`:"All matching records"}</small></div>
      <div className="history-stat-active"><span>Active visits</span><strong>{count("active")}</strong><small>{stats?`${historyMoney(stats.active_estimate)} current estimate`:"Based on the last analysis"}</small></div>
      <div><span>Closed visits</span><strong>{count("completed")}</strong><small>Includes operator closures</small></div>
      <div><span>Closed visit fees</span><strong>{stats?historyMoney(stats.closed_fees):"—"}</strong><small>USD · excludes active estimates</small></div>
    </div>

    <section className="history-ledger" aria-label="Parking visit ledger">
      <div className="history-ledger-heading"><div><h3>{plate?<><span className="history-plate-text">{plate}</span> <span className="history-vehicle-caption">Vehicle history</span></>:"All vehicle visits"}</h3><p>{plate?<Link to="/history" onClick={()=>{setQuery("");setOffset(0);}}>← Back to all vehicles</Link>:"Newest visits first. Select a plate to see that vehicle's visits."}</p></div><span className="history-zone">Vietnam · UTC+7</span></div>
      <div className="history-filters">
        {!plate && <label className="history-search">License plate<input type="search" placeholder="Search a plate, e.g. 30A" value={query} onChange={e=>{setQuery(e.target.value);setOffset(0);}}/></label>}
        <label>Pass type<select aria-label="Pass type" value={filters.pass_type} onChange={e=>change("pass_type",e.target.value)}><option value="all">All passes</option><option value="visitor">Visitor</option><option value="monthly">Monthly pass</option></select></label>
        <label>Entry date from<input type="date" value={filters.date_from} max={filters.date_to || undefined} onChange={e=>change("date_from",e.target.value)}/></label>
        <label>Entry date to<input type="date" value={filters.date_to} min={filters.date_from || undefined} onChange={e=>change("date_to",e.target.value)}/></label>
        <button className="history-clear" disabled={!filtered} onClick={clear}>Clear filters</button>
      </div>
      <div className="history-list-toolbar"><div className="history-status-filters" aria-label="Visit status">{[["all","All visits"],["active","Active"],["completed","Closed"]].map(([value,label])=><button key={value} aria-pressed={filters.status===value} onClick={()=>change("status",value)}>{label}</button>)}</div><span>{data?`${data.total} matching visit${data.total===1?"":"s"}`:"Loading records…"}</span></div>
      {invalidDates && <p className="history-error" role="alert">Entry date from must be on or before entry date to.</p>}
      {error && <p className="history-error" role="alert">{error} <button disabled={refreshing} onClick={()=>setReload(n=>n+1)}>Retry</button></p>}
      {data?.current_mode==="curbside" && <p className="history-info">The current area uses curbside surveys. This log shows fixed-space visits; curbside gap surveys do not create vehicle visits.</p>}
      {!data && !invalidDates && !error && <div className="history-empty" role="status">Loading visit history…</div>}
      {data && data.items.length===0 && <div className="history-empty"><span aria-hidden="true">P</span><h3>{filtered?"No visits match these filters":"No visits recorded yet"}</h3><p>{filtered?"Try another plate, date range or visit status.":"A visit starts when AI reads a vehicle's license plate."}</p>{filtered && <button onClick={clear}>Show all visits</button>}</div>}
      {data && data.items.length>0 && <div className="history-table-scroll table-scroll"><table className="history-table">
        <thead><tr><th scope="col">Vehicle / visit</th><th scope="col">Space</th><th scope="col">First detected</th><th scope="col">Exit recorded</th><th scope="col">Duration</th><th scope="col">Status / type</th><th scope="col">Fee · USD</th><th scope="col"><span className="history-sr-only">Details</span></th></tr></thead>
        <tbody>{data.items.map(visit=>{
          const active=visit.status==="active",open=expanded===visit.id,timingIssue=historyTimingIssue(visit);
          return <Fragment key={visit.id}><tr className={`history-visit-row ${open?"is-expanded":""}`}>
            <td data-label="Vehicle / visit"><Link className="history-plate-text" to={`/history/${encodeURIComponent(visit.plate)}`} onClick={()=>{setQuery("");setOffset(0);setExpanded(null);}}>{visit.plate}</Link><small>Visit #{visit.id}</small></td>
            <td data-label="Space"><strong>{visit.space_name || `Space ${visit.slot}`}</strong><small>Space ID {visit.slot}</small></td>
            <td data-label="First detected"><Timestamp value={visit.entered_at}/></td>
            <td data-label="Exit recorded">{active?<><strong className="history-muted">Not closed yet</strong><small>Last seen {historyTimestamp(visit.last_seen_at).clock}</small></>:<><Timestamp value={visit.exited_at}/>{visit.released_manually && <span className="history-manual">Operator closed</span>}</>}</td>
            <td data-label="Duration"><strong className="history-duration">{timingIssue?"—":historyDuration(visit.duration_minutes)}</strong>{timingIssue?<small className="history-time-warning">Check timestamps</small>:active && <small>Elapsed</small>}</td>
            <td data-label="Status / type"><span className={`history-status ${active?"is-active":"is-closed"}`}>{active?"Active":"Closed"}</span><small className={visit.subscribed?"history-monthly":""}>{historyVisitType(visit)}</small></td>
            <td data-label="Fee · USD"><strong className="history-fee">{historyMoney(visit.amount)}</strong><small>{active?"Estimate":"Final fee"}</small></td>
            <td data-label="Details"><button className="history-detail-button" aria-expanded={open} aria-controls={`history-detail-${visit.id}`} aria-label={`${open?"Hide":"View"} details for visit ${visit.id}`} onClick={()=>setExpanded(open?null:visit.id)}>{open?"Close":"Details"}<span aria-hidden="true">{open?" −":" +"}</span></button></td>
          </tr>{open && <tr className="history-detail-row" id={`history-detail-${visit.id}`}><td colSpan={8}><VisitDetails visit={visit}/></td></tr>}</Fragment>;
        })}</tbody></table></div>}
      <footer className="history-pagination"><span>{data?.total?`Showing ${offset+1}–${Math.min(offset+PAGE_SIZE,data.total)} of ${data.total} visits`:`${data?.total??0} visits`}</span><div><button disabled={!data || offset===0 || refreshing} onClick={()=>{setOffset(n=>Math.max(0,n-PAGE_SIZE));setExpanded(null);}}>Previous</button><span>Page {Math.floor(offset/PAGE_SIZE)+1}{data?` of ${Math.max(1,Math.ceil(data.total/PAGE_SIZE))}`:""}</span><button disabled={!data || offset+PAGE_SIZE>=data.total || refreshing} onClick={()=>{setOffset(n=>n+PAGE_SIZE);setExpanded(null);}}>Next</button></div></footer>
    </section>
    <div className="history-footnotes"><p>Last camera analysis: {data?.last_analyzed_at?`${historyTimestamp(data.last_analyzed_at).clock} · ${historyTimestamp(data.last_analyzed_at).day}`:"Not available"}. All dates and times use Vietnam time (UTC+7).</p><details><summary>About these records</summary><p>Only readable license plates create visits. Objects and cars with unreadable plates appear in Overview. Different plate readings can create separate vehicle records. Space names use the current parking layout. Fees are calculated by the demo tariff; payment collection is not tracked.</p></details></div>
  </section>;
}
