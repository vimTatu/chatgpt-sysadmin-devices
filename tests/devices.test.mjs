import assert from "node:assert/strict";
import { readFileSync,readdirSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { devicesApi } from "../lib/devices-server.ts";
const sqlite = new DatabaseSync(":memory:");
for(const f of readdirSync("drizzle").filter(f=>f.endsWith(".sql"))) sqlite.exec(readFileSync("drizzle/"+f,"utf8"));
const db={prepare(sql){const stmt=sqlite.prepare(sql);const wrap=(args)=>({
  async all(){return {results:stmt.all(...args)}},
  async first(){return stmt.get(...args)??null},
  async run(){return {meta:{changes:Number(stmt.run(...args).changes)}}}
});return {...wrap([]),bind(...args){return wrap(args)}}}};
const base="https://device-test.example";
async function req(path,body,owner,token){
  const h={};if(owner)h["oai-authenticated-user-id"]=owner;if(token)h["x-device-token"]=token;if(body!==undefined)h["content-type"]="application/json";
  const r=await devicesApi(new Request(base+path,{method:body===undefined?"GET":"POST",headers:h,body:body===undefined?undefined:JSON.stringify(body)}),db);
  return [r.status,await r.json()];
}
const call=(name,args,owner)=>req("/mcp",{jsonrpc:"2.0",id:1,method:"tools/call",params:{name,arguments:args}},owner);
assert.equal((await req("/api/devices",undefined))[0],401);
assert.equal((await req("/mcp",{jsonrpc:"2.0",id:1,method:"tools/list"}))[1].result.tools.length,3);
assert.equal((await call("list_devices",{},undefined))[1].error.code,-32001);
const [,pair]=await req("/api/devices/enroll",{label:"Test Pi"},"owner1");
assert.match(pair.device_token,/^[a-f0-9]{64}$/);
assert.notEqual(sqlite.prepare("SELECT token_hash FROM devices").get().token_hash,pair.device_token);
assert.equal((await req("/api/devices",undefined,"owner2"))[1].devices.length,0);
assert.equal((await req("/api/agent/poll",{},undefined,"0".repeat(64)))[0],401);
assert.equal((await call("run_hostname",{device_id:pair.device_id},"owner1"))[1].result.isError,true);
assert.equal((await req("/api/agent/poll",{hostname:"pi-test",platform:"Linux",arch:"aarch64"},undefined,pair.device_token))[0],200);
assert.equal((await req("/api/devices",undefined,"owner1"))[1].devices[0].status,"online");
assert.equal((await call("run_hostname",{device_id:pair.device_id},"owner2"))[1].result.isError,true);
const [,queued]=await call("run_hostname",{device_id:pair.device_id},"owner1");
const jobId=JSON.parse(queued.result.content[0].text).job_id;
assert.equal((await call("run_hostname",{device_id:pair.device_id},"owner1"))[1].result.isError,true);
const [,polled]=await req("/api/agent/poll",{hostname:"pi-test"},undefined,pair.device_token);
assert.equal(polled.job.command,"hostname");assert.equal(polled.job.id,jobId);
assert.equal((await req("/api/agent/result",{job_id:jobId,exit_code:0,output:"pi-test"},undefined,pair.device_token))[0],200);
assert.equal((await call("get_job_result",{job_id:jobId},"owner2"))[1].result.isError,true);
assert.equal(JSON.parse((await call("get_job_result",{job_id:jobId},"owner1"))[1].result.content[0].text).output,"pi-test");
assert.equal((await req("/api/devices/revoke",{device_id:pair.device_id},"owner2"))[0],404);
assert.equal((await req("/api/devices/revoke",{device_id:pair.device_id},"owner1"))[0],200);
assert.equal((await req("/api/agent/poll",{},undefined,pair.device_token))[0],401);
console.log("PASS: migration, authenticated registry, enrollment, token hashing, owner isolation, fixed-command queue, result, revocation, MCP discovery");
