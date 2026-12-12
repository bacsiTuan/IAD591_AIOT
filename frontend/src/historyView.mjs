export const HISTORY_TIME_ZONE = "Asia/Ho_Chi_Minh";
export function historyDate(value) {
  if (!value) return null;
  // Legacy date strings from this deployed backend have no suffix but are stored in UTC.
  const text = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? null : date;
}
export function historyTimestamp(value) {
  const date = historyDate(value);
  if (!date) return {clock:"—",day:"",iso:""};
  return {
    clock: new Intl.DateTimeFormat("en-GB",{timeZone:HISTORY_TIME_ZONE,hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"}).format(date),
    day: new Intl.DateTimeFormat("en-GB",{timeZone:HISTORY_TIME_ZONE,day:"2-digit",month:"short",year:"numeric"}).format(date),
    iso:date.toISOString(),
  };
}
export function historyDuration(minutes) {
  if (minutes == null || !Number.isFinite(Number(minutes)) || Number(minutes)<0) return "—";
  const n=Math.floor(Number(minutes)), d=Math.floor(n/1440), h=Math.floor((n%1440)/60), m=n%60;
  if(!n)return "<1 min";
  return [d?`${d}d`:null,h?`${h}h`:null,m?`${m}m`:null].filter(Boolean).join(" ");
}
export function historyVisitType(visit) {
  return visit.subscribed ? "Monthly pass" : visit.is_parked ? "Visitor parking" : "Short stop";
}
export function historyTimingIssue(visit) {
  const entered=historyDate(visit.entered_at),exited=historyDate(visit.exited_at);
  return Boolean(entered && exited && exited<entered);
}
export function historyMoney(value) {
  return value == null ? "—" : new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"}).format(value);
}
