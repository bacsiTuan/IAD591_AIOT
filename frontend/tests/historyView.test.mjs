import test from "node:test";
import assert from "node:assert/strict";
import {historyDate,historyTimestamp,historyDuration,historyMoney,historyTimingIssue,historyVisitType} from "../src/historyView.mjs";

test("UTC and legacy server timestamps show the correct Vietnam date across midnight",()=>{
  assert.deepEqual(historyTimestamp("2026-12-12T21:34:02Z"),historyTimestamp("2026-12-12T21:34:02"));
  const value=historyTimestamp("2026-12-12T21:34:02Z");
  assert.equal(value.clock,"04:34:02");assert.equal(value.day,"13 Dec 2026");
  assert.equal(historyTimestamp("2026-12-13T04:34:02+07:00").clock,"04:34:02");
});
test("missing and invalid dates remain unknown",()=>{
  assert.equal(historyDate(null),null);assert.equal(historyDate("invalid"),null);
  assert.equal(historyTimestamp(null).clock,"—");
});
test("an exit before entry is flagged without treating an active visit as corrupt",()=>{
  assert.equal(historyTimingIssue({entered_at:"2026-12-12T17:22:38Z",exited_at:"2026-12-12T10:23:15Z"}),true);
  assert.equal(historyTimingIssue({entered_at:"2026-12-12T17:22:38Z",exited_at:null}),false);
  assert.equal(historyTimingIssue({entered_at:"2026-12-12T17:22:38Z",exited_at:"2026-12-12T17:23:15Z"}),false);
});
test("sub-minute and long visit durations do not lose days or invent a value",()=>{
  assert.equal(historyDuration(0),"<1 min");assert.equal(historyDuration(61),"1h 1m");
  assert.equal(historyDuration(1502),"1d 1h 2m");assert.equal(historyDuration(null),"—");
  assert.equal(historyDuration(-1),"—");assert.equal(historyDuration("bad"),"—");
});
test("pass type and unrecorded fees are distinct from a free visit",()=>{
  assert.equal(historyVisitType({subscribed:true,is_parked:true}),"Monthly pass");
  assert.equal(historyVisitType({is_parked:false}),"Short stop");
  assert.equal(historyMoney(null),"—");assert.equal(historyMoney(0),"$0.00");
});
