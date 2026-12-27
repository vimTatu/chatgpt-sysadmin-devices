type Device = {id:string; owner:string; label:string; last_seen:number|null; enrollment_expires:number; revoked_at:number|null; hostname:string|null; platform:string|null; arch:string|null};
type Job = {id:string; device_id:string; command:string; status:string; created_at:number; started_at:number|null; finished_at:number|null; output:string|null; exit_code:number|null};
const ONLINE_MS = 45_000;
const ENROLL_MS = 15*60_000;
const MAX_JOB_MS = 120_000;
const tools = [
  {name:"list_devices", description:"List your enrolled devices and whether their agents are online. Does not execute commands.", inputSchema:{type:"object",properties:{},additionalProperties:false}, annotations:{readOnlyHint:true}},
  {name:"run_hostname", description:"Queue the fixed read-only hostname command on an online enrolled device. No arbitrary command arguments or shell allowed. Returns a job ID; call get_job_result to inspect its output.", inputSchema:{type:"object",properties:{device_id:{type:"string",description:"ID returned by list_devices"}},required:["device_id"],additionalProperties:false},annotations:{readOnlyHint:false,destructiveHint:false,idempotentHint:false}},
  {name:"get_job_result", description:"Retrieve the status and output of a hostname diagnostic previously queued for one of your devices.", inputSchema:{type:"object",properties:{job_id:{type:"string"}},required:["job_id"],additionalProperties:false},annotations:{readOnlyHint:true}},
];
function response(body:unknown,status=200){return Response.json(body,{status,headers:{"Cache-Control":"no-store"}})}
function error(message:string,status=400){return response({error:message},status)}
function caller(req:Request){return req.headers.get("oai-authenticated-user-id")}
function safeText(value:unknown,max:number){return typeof value==="string"?value.trim().slice(0,max):""}
async function readJson(req:Request){if(!req.headers.get("content-type")?.toLowerCase().includes("application/json"))throw new Error("Expected application/json");const text=await req.text();if(text.length>8192)throw new Error("Request too large");return JSON.parse(text)}
async function digest(secret:string){return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(secret)))).map(x=>x.toString(16).padStart(2,"0")).join("")}
function token(){return Array.from(crypto.getRandomValues(new Uint8Array(32))).map(x=>x.toString(16).padStart(2,"0")).join("")}
function state(d:Device){return d.revoked_at?"revoked":d.last_seen?Date.now()-d.last_seen<ONLINE_MS?"online":"offline":Date.now()>d.enrollment_expires?"expired":"pending"}
async function list(db:D1Database,owner:string){
  const r=await db.prepare("SELECT id,label,last_seen,hostname,platform,arch,enrollment_expires,revoked_at FROM devices WHERE owner=? ORDER BY created_at DESC").bind(owner).all<Device>();
  return r.results.map(d=>({...d,status:state(d)}))
}
async function expireJobs(db:D1Database, owner:string) {
  const t=Date.now(); await db.prepare("UPDATE jobs SET status='expired',finished_at=? WHERE owner=? AND ((status='queued' AND created_at<?) OR (status='running' AND started_at<?))").bind(t,owner,t-MAX_JOB_MS,t-MAX_JOB_MS).run()
}
async function queue(db:D1Database,owner:string,id:string){
  const d=await db.prepare("SELECT * FROM devices WHERE owner=? AND id=?").bind(owner,id).first<Device>();
  if(!d)throw new Error("Device not found"); if(state(d)!=="online")throw new Error("Device is not online");
  await expireJobs(db,owner);
  const jid=crypto.randomUUID();
  const result=await db.prepare("INSERT INTO jobs (id,device_id,owner,command,status,created_at) SELECT ?,?,?, 'hostname','queued',? WHERE NOT EXISTS (SELECT 1 FROM jobs WHERE device_id=? AND status IN ('queued','running'))").bind(jid,id,owner,Date.now(),id).run();
  if(!result.meta.changes)throw new Error("A diagnostic is already in progress");
  return {job_id:jid,device_id:id,command:"hostname",status:"queued"};
}
async function getJob(db:D1Database,owner:string,id:string){
  await expireJobs(db,owner);
  const job=await db.prepare("SELECT id,device_id,command,status,created_at,started_at,finished_at,output,exit_code FROM jobs WHERE id=? AND owner=?").bind(id,owner).first<Job>();
  if(!job)throw new Error("Job not found");
  return job;
}
async function handleMcp(req:Request,db:D1Database){
  if(req.method!=="POST")return error("POST required",405);
  const owner=caller(req);
  const body=await readJson(req);const id=body.id??null;
  const rpc=(result:unknown)=>response({jsonrpc:"2.0",id,result});
  const rpcError=(code:number,message:string)=>response({jsonrpc:"2.0",id,error:{code,message}});
  if(body.method==="server/discover")return rpc({supportedVersions:["2026-07-28"],capabilities:{tools:{}}});
  if(body.method==="initialize")return rpc({protocolVersion:body.params?.protocolVersion??"2025-03-26",capabilities:{tools:{}},serverInfo:{name:"Devices",version:"0.1.0"}});
  if(body.method==="notifications/initialized")return new Response(null,{status:202});
  if(body.method==="tools/list")return rpc({tools});
  if(body.method==="tools/call"){
    if(!owner)return rpcError(-32001,"Sign in required");
    const args=body.params?.arguments??{};
    try{
      let result:unknown;
      switch(body.params?.name){
        case "list_devices":result=await list(db,owner);break;
        case "run_hostname":result=await queue(db,owner,safeText(args.device_id,80));break;
        case "get_job_result":result=await getJob(db,owner,safeText(args.job_id,80));break;
        default:throw new Error("Unknown tool");
      }
      return rpc({content:[{type:"text",text:JSON.stringify(result)}]});
    }catch(e){return rpc({isError:true,content:[{type:"text",text:e instanceof Error?e.message:"Diagnostic failed"}]})}
  }
  return rpcError(-32601,"Method not found");
}
async function agent(req:Request,db:D1Database,path:string){
  if(req.method!=="POST")return error("POST required",405);
  const secret=req.headers.get("x-device-token")??"";
  if(!/^[0-9a-f]{64}$/.test(secret))return error("Missing or invalid device credential",401);
  const d=await db.prepare("SELECT * FROM devices WHERE token_hash=? AND revoked_at IS NULL").bind(await digest(secret)).first<Device>();
  if(!d||(!d.last_seen&&d.enrollment_expires<Date.now()))return error("Invalid, revoked or expired enrollment",401);
  const body=await readJson(req);
  const t=Date.now();
  if(path==="/api/agent/poll"){
    await db.prepare("UPDATE devices SET last_seen=?,hostname=?,platform=?,arch=? WHERE id=? AND revoked_at IS NULL").bind(t,safeText(body.hostname,128),safeText(body.platform,80),safeText(body.arch,40),d.id).run();
    await expireJobs(db,d.owner);
    const job=await db.prepare("UPDATE jobs SET status='running',started_at=? WHERE id=(SELECT j.id FROM jobs j JOIN devices d ON d.id=j.device_id WHERE j.device_id=? AND j.status='queued' AND d.revoked_at IS NULL ORDER BY j.created_at ASC LIMIT 1) AND status='queued' RETURNING id,command").bind(t,d.id).first();
    return response({device_id:d.id,job:job??null,poll_after_seconds:3});
  }
  if(path==="/api/agent/result"){
    const jobId=safeText(body.job_id,80);
    const exit=Number.isInteger(body.exit_code)&&body.exit_code>=0&&body.exit_code<=255?body.exit_code:1;
    const output=safeText(body.output,512);
    const r=await db.prepare("UPDATE jobs SET status=?,finished_at=?,output=?,exit_code=? WHERE id=? AND device_id=? AND status='running' AND EXISTS (SELECT 1 FROM devices WHERE id=? AND revoked_at IS NULL)").bind(exit===0?"succeeded":"failed",t,output,exit,jobId,d.id,d.id).run();
    return r.meta.changes?response({ok:true}):error("Job not running",409);
  }
  return error("Not found",404)
}
export async function devicesApi(req:Request, db:D1Database|undefined):Promise<Response|null>{
  const url=new URL(req.url),path=url.pathname;
  if(path!=="/mcp"&&!path.startsWith("/api/devices")&&!path.startsWith("/api/agent/"))return null;
  if(!db)return error("Storage not available",503);
  try{
    if(path==="/mcp")return await handleMcp(req,db);
    if(path.startsWith("/api/agent/"))return await agent(req,db,path);
    const owner=caller(req);if(!owner)return error("Sign in required",401);
    if(path==="/api/devices"&&req.method==="GET"){
      await expireJobs(db,owner);
      const jobs=await db.prepare("SELECT id,device_id,command,status,created_at,finished_at,output,exit_code FROM jobs WHERE owner=? ORDER BY created_at DESC LIMIT 30").bind(owner).all<Job>();
      return response({devices:await list(db,owner),jobs:jobs.results});
    }
    if(req.method!=="POST")return error("POST required",405);
    const origin=req.headers.get("origin");
    if(origin&&origin!==url.origin)return error("Invalid request origin",403);
    const body=await readJson(req);
    if(path==="/api/devices/enroll"){
      const label=safeText(body.label,64);if(!label)return error("Device name is required");
      const secret=token(),id=crypto.randomUUID(),t=Date.now();
      await db.prepare("INSERT INTO devices (id,owner,label,token_hash,created_at,enrollment_expires) VALUES (?,?,?,?,?,?)").bind(id,owner,label,await digest(secret),t,t+ENROLL_MS).run();
      return response({device_id:id,device_token:secret,enrollment_expires:t+ENROLL_MS});
    }
    if(path==="/api/devices/run")return response(await queue(db,owner,safeText(body.device_id,80)));
    if(path==="/api/devices/revoke"){
      const id=safeText(body.device_id,80),t=Date.now();
      const r=await db.prepare("UPDATE devices SET revoked_at=? WHERE id=? AND owner=? AND revoked_at IS NULL").bind(t,id,owner).run();
      if(r.meta.changes)await db.prepare("UPDATE jobs SET status='cancelled',finished_at=? WHERE device_id=? AND owner=? AND status IN ('queued','running')").bind(t,id,owner).run();
      return r.meta.changes?response({ok:true}):error("Device not found",404);
    }
    return error("Not found",404);
  }catch(e){return error(e instanceof Error?e.message:"Request could not be completed")}
}
