import assert from "node:assert/strict";
import {handleAgentRelay} from "../relay/worker.mjs";
const env = {PRIVATE_DEVICES_ORIGIN:"https://private.example", SITES_SERVICE_BEARER:"test-only-upstream-secret"};
const token="a".repeat(64);
let calls=0;
let received;
let response=()=>Response.json({device_id:"test-device", job:null});
const upstream=async (url, options)=>{calls++;received={url, options};return response();};
const req=(path="/api/agent/poll", method="POST", headers={}, data="{}")=>new Request("https://relay.example"+path, {
  method, headers:{"Content-Type":"application/json","X-Device-Token":token,...headers},
  ...(method==="POST"?{body:data}:{})
});
const invoke=(r, e=env)=>handleAgentRelay(r,e,upstream);
for(const path of ["/", "/mcp", "/api/devices", "/api/devices/enroll", "/api/devices/command", "/api/agent/poll?x=1","/api/agent/unknown"])
  assert.equal((await invoke(req(path))).status,404,path);
assert.equal((await invoke(req("/api/agent/poll","GET"))).status,405);
assert.equal((await invoke(req(undefined,"POST",{"X-Device-Token":""}))).status,401);
assert.equal((await invoke(req(undefined,"POST",{"Content-Type":"text/plain"}))).status,415);
assert.equal((await invoke(req(undefined,"POST",{},"[]"))).status,400);
assert.equal((await invoke(req(undefined,"POST",{},'{"x":"'+"a".repeat(65536)+'"}'))).status,413);
assert.equal(calls,0);
assert.equal((await invoke(req(),{...env,SITES_SERVICE_BEARER:""})).status,503);
assert.equal((await invoke(req(),{...env,PRIVATE_DEVICES_ORIGIN:"https://relay.example"})).status,503);
assert.equal(calls,0);
const ok=await invoke(req(undefined,"POST",{"OAI-Sites-Authorization":"attacker supplied","Cookie":"never forward","oai-authenticated-user-id":"forged"}));
assert.equal(ok.status,200);
assert.deepEqual(await ok.json(),{device_id:"test-device",job:null});
assert.equal(received.url,"https://private.example/api/agent/poll");
assert.deepEqual(received.options.headers,{"Content-Type":"application/json","X-Device-Token":token,"OAI-Sites-Authorization":"Bearer "+env.SITES_SERVICE_BEARER});
assert.equal(received.options.redirect,"manual");
assert.match(ok.headers.get("Cache-Control"),/no-store/);
response=()=>Response.json({error:"Invalid, revoked or expired enrollment"},{status:401});
assert.equal((await invoke(req())).status,401);
response=()=>Response.json({error:"upstream platform denied"},{status:401});
assert.equal((await invoke(req())).status,503);
response=()=>Response.redirect("https://untrusted.example/",302);
assert.equal((await invoke(req())).status,503);
response=()=>new Response("<html>gateway</html>",{status:403,headers:{"Content-Type":"text/html"}});
assert.equal((await invoke(req())).status,503);
response=()=>Response.json({device_id:"test-device",job:null,accidental:env.SITES_SERVICE_BEARER});
assert.equal((await invoke(req())).status,503);
response=()=>Response.json({ok:true},{headers:{"Set-Cookie":"not-forwarded"}});
for(const step of ["start","result","decline","end_session"]){
  const r=await invoke(req("/api/agent/"+step));
  assert.equal(r.status,200); assert.deepEqual(await r.json(),{ok:true}); assert.equal(r.headers.get("Set-Cookie"),null);
}
response=()=>Response.json({error:"old claim"},{status:409});
assert.equal((await invoke(req("/api/agent/start"))).status,409);
console.log("PASS: relay path/method gates, bounded JSON, per-device token, header isolation, no redirects/cookies/caching, credential redaction, retryable service failures, and all five agent endpoints");
