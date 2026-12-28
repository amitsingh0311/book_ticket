import http from 'k6/http';
import exec from 'k6/execution';
import { SharedArray } from 'k6/data';
import { Counter } from 'k6/metrics';
import { sleep } from 'k6';

const fixture = new SharedArray('fixture', () => {
  const {show, tokens, seats, payments} = JSON.parse(open('/tmp/phase7.json'));
  return tokens.map((token, i) => ({show, token, payment: payments?.[i],
    single: seats[0], race: seats[1+i%100], pay: seats[101+i]}));
});
const mode = __ENV.MODE;
const contention = /^busy(100|250|500|750|1000)$/.test(mode);
const users = contention ? Number(mode.slice(4)) : { browse: 1000, map: 500, single: 100, race: 1000, pay: 100, confirm: 100, soak: 20 }[mode];
const counts = {};
for (const code of [0,200,201,202,409,429,500,502,503,504,'other'])
  counts[code] = new Counter('status_' + code);
const unexpected = new Counter('unexpected');
const wins = new Counter('winners');
export const options = {
  scenarios: { test: mode === 'soak' ?
    {executor:'constant-vus', vus:users, duration:'15m'} :
    {executor:'per-vu-iterations', vus:users, iterations:1, maxDuration:'2m'} },
  summaryTrendStats: ['avg','p(50)','p(95)','p(99)','max'],
  thresholds: {unexpected:['count==0'], ...(mode==='single'||mode==='race'||mode==='pay'||mode==='confirm' ?
    {winners:['count=='+(mode==='single'?1:100)]}:{})},
};
const api = 'http://api:5000/api/v1';
export default function () {
  const i = exec.vu.idInTest - 1;
  const user = fixture[i];
  const headers = {Authorization:'Bearer '+user.token, 'Content-Type':'application/json'};
  function send(path, body, expected) {
    const params = {headers, tags:{name:path.split('/')[1]}, timeout:'20s',
      responseCallback:http.expectedStatuses(...expected)};
    const r = body ? http.post(api+path, JSON.stringify(body), params) : http.get(api+path,params);
    (counts[r.status] || counts.other).add(1);
    const validConflict = r.status !== 409 || r.json('error.code') === 'SEATS_UNAVAILABLE';
    unexpected.add(expected.includes(r.status) && validConflict ? 0 : 1);
    return r;
  }
  const show = '/shows/'+user.show;
  if (['browse','map','soak'].includes(mode)) {
    const map = mode==='map' || (mode==='soak' && (__ITER+i)%4===0);
    send(map ? show+'/seats' : '/events?page=1&page_size=20', null, [200]);
    if (mode==='soak') sleep(1);
    return;
  }
  if (mode==='confirm') {
    const r=send('/payments/'+user.payment+'/simulate',{outcome:'SUCCESS'},[202]);
    wins.add(r.status===202?1:0);
    return;
  }
  if (contention) {
    headers['Idempotency-Key']=__ENV.RUN_ID+'-'+mode+'-'+i;
    send(show+'/holds',{show_seat_ids:[user.race]},[409]);
    return;
  }
  const seat = user[mode];
  headers['Idempotency-Key']=__ENV.RUN_ID+'-'+mode+'-'+i;
  const h=send(show+'/holds',{show_seat_ids:[seat]},mode==='pay'?[201]:[201,409]);
  if(mode!=='pay') { wins.add(h.status===201?1:0); return; }
  if(h.status!==201) return;
  const b=send('/bookings',{hold_id:h.json('hold_id')},[201]);
  if(b.status!==201) return;
  const p=send('/payments',{booking_id:b.json('booking_id')},[201]);
  if(p.status!==201 || p.json('provider')!=='SIMULATED') return;
  const r=send('/payments/'+p.json('payment_id')+'/simulate',{outcome:'SUCCESS'},[202]);
  wins.add(r.status===202?1:0);
}
export function handleSummary(data) {
  const result = {mode};
  for(const [name,metric] of Object.entries(data.metrics))
    if (/^(status_|unexpected|winners|http_req_duration$|http_reqs$|iterations$|http_req_failed$)/.test(name))
      result[name] = metric.values;
  return {stdout:JSON.stringify(result)+'\n'};
}
