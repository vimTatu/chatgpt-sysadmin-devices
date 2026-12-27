import assert from "node:assert/strict";
import { readFileSync,readdirSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { devicesApi } from "../lib/devices-server.ts";
const sqlite = new DatabaseSync(":memory:");
const migrations=readdirSync("drizzle").filter(f=>f.endsWith(".sql")).sort();
sqlite.exec(readFileSync("drizzle/"+migrations[0],"utf8"));
sqlite.prepare("INSERT INTO devices (id,owner,label,token_hash,created_at,enrollment_expires) VALUES (?,?,?,?,?,?)").run("old-device","old-owner","Legacy","old-hash",1,2);
sqlite.prepare("INSERT INTO jobs (id,device_id,owner,command,status,created_at) VALUES (?,?,?,?,?,?)").run("old-job","old-device","old-owner","hostname","succeeded",1);
for(const f of migrations.slice(1))sqlite.exec(readFileSync("drizzle/"+f,"utf8"));
assert.equal(sqlite.prepare("SELECT agent_mode FROM devices WHERE id='old-device'").get().agent_mode,"diagnostics");
assert.equal(sqlite.prepare("SELECT kind FROM jobs WHERE id='old-job'").get().kind,"hostname");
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
assert.equal((await req("/mcp",{jsonrpc:"2.0",id:1,method:"tools/list"}))[1].result.tools.length,5);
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

const cmd=(privilege="elevated")=>({device_id:pair.device_id,command:"printf 'hello'",reason:"Test harmless script",privilege,timeout_seconds:20});
const result=rpc=>JSON.parse(rpc.result.content[0].text);
const poll=(mode,sessionId,platform="Linux")=>req("/api/agent/poll",{hostname:"pi-test",platform,arch:"aarch64",agent_mode:mode,session_id:sessionId,session_remaining_seconds:60},undefined,pair.device_token);
const jobResult=async jid=>result((await call("get_job_result",{job_id:jid},"owner1"))[1]);
const start=(jid,sid,token=pair.device_token)=>req("/api/agent/start",{job_id:jid,session_id:sid},undefined,token);
assert.equal((await call("run_command",cmd(),"owner1"))[1].result.isError,true);
const userSession=crypto.randomUUID(),rootSession=crypto.randomUUID();
assert.equal((await poll("user",userSession))[0],200);
assert.equal((await call("run_command",cmd(),"owner1"))[1].result.isError,true);
assert.equal((await call("run_command",cmd("user"),"owner2"))[1].result.isError,true);
assert.equal((await call("run_command",{...cmd("user"),command:"bad\x00script"},"owner1"))[1].result.isError,true);
const userJob=result((await call("run_command",cmd("user"),"owner1"))[1]).job_id;
assert.equal((await start(userJob,userSession))[0],409);
assert.equal((await poll("user",userSession))[1].job.id,userJob);
assert.equal((await jobResult(userJob)).status,"claimed");
assert.equal((await start(userJob,rootSession))[0],409);
assert.equal((await start(userJob,userSession,"0".repeat(64)))[0],401);
assert.equal((await start(userJob,userSession))[0],200);
assert.equal((await start(userJob,userSession))[0],409); // never replay
assert.equal((await req("/api/agent/result",{job_id:userJob,exit_code:0,output:"hello"},undefined,pair.device_token))[0],200);
assert.equal((await jobResult(userJob)).status,"succeeded");
assert.equal((await poll("root",rootSession))[0],200);
assert.equal((await call("run_command",cmd("user"),"owner1"))[1].result.isError,true);
const rootJob=result((await call("run_command",cmd(),"owner1"))[1]).job_id;
const claim=(await poll("root",rootSession))[1].job;
assert.equal(claim.id,rootJob);
assert.equal(claim.privilege,"elevated");
assert.equal(claim.command,cmd().command);
assert.equal((await start(rootJob,rootSession))[0],200);
assert.equal((await req("/api/agent/result",{job_id:rootJob,exit_code:1,output:"failed"},undefined,pair.device_token))[0],200);
assert.equal((await jobResult(rootJob)).status,"failed");
const staleJob=result((await call("run_command",cmd(),"owner1"))[1]).job_id;
const newSession=crypto.randomUUID();
assert.equal((await poll("root",newSession))[1].job,null); // old jobs cancelled
assert.equal((await jobResult(staleJob)).status,"cancelled");
const cancelJob=result((await call("run_command",cmd(),"owner1"))[1]).job_id;
assert.equal((await poll("root",newSession))[1].job.id,cancelJob);
assert.equal((await call("cancel_job",{job_id:cancelJob},"owner2"))[1].result.isError,true);
assert.equal(result((await call("cancel_job",{job_id:cancelJob},"owner1"))[1]).status,"cancelled");
assert.equal((await start(cancelJob,newSession))[0],409);
sqlite.prepare("UPDATE devices SET session_expires_at=? WHERE id=?").run(Date.now()-1,pair.device_id);
assert.equal((await call("run_command",cmd(),"owner1"))[1].result.isError,true);
const adminSession=crypto.randomUUID();
assert.equal((await poll("admin",adminSession,"Windows"))[0],200);
const adminJob=result((await call("run_command",{...cmd(),command:"Write-Output 'hello'"},"owner1"))[1]).job_id;
assert.equal((await poll("admin",adminSession,"Windows"))[1].job.id,adminJob);
assert.equal((await req("/api/agent/end_session",{session_id:adminSession},undefined,pair.device_token))[0],200);
assert.equal((await start(adminJob,adminSession))[0],409);
assert.equal((await jobResult(adminJob)).status,"cancelled");
assert.equal((await req("/api/devices/revoke",{device_id:pair.device_id},"owner2"))[0],404);
assert.equal((await req("/api/devices/revoke",{device_id:pair.device_id},"owner1"))[0],200);
assert.equal((await req("/api/agent/poll",{},undefined,pair.device_token))[0],401);
console.log("PASS: migration, authenticated registry, enrollment, token hashing, owner isolation, legacy hostname, user/root/admin session gates, job claims, cancellation, result, revocation, MCP discovery");
