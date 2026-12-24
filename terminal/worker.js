const json = (d,s=200)=>new Response(JSON.stringify(d),{status:s,headers:{"content-type":"application/json","cache-control":"no-store"}});
const enc=new TextEncoder(),PASSWORD_ITERATIONS=600000;
const hex=a=>Array.from(new Uint8Array(a),b=>b.toString(16).padStart(2,"0")).join("");
const unhex=s=>new Uint8Array((s.match(/.{2}/g)||[]).map(x=>parseInt(x,16)));
const sha=async s=>hex(await crypto.subtle.digest("SHA-256",enc.encode(s)));
const rand=(n=32)=>hex(crypto.getRandomValues(new Uint8Array(n)));
const eq=(a,b)=>{if(typeof a!=="string"||typeof b!=="string"||a.length!==b.length)return false;let x=0;for(let i=0;i<a.length;i++)x|=a.charCodeAt(i)^b.charCodeAt(i);return x===0;};
const validId=x=>typeof x==="string"&&/^[A-Za-z0-9._-]{3,32}$/.test(x);
const validHex=x=>typeof x==="string"&&/^[0-9a-f]{64}$/i.test(x);
async function read(req){
 try{
  const declared=Number(req.headers.get("content-length"));
  if(Number.isFinite(declared)&&declared>8192){await req.body?.cancel();return null;}
  if(!req.body)return null;
  const reader=req.body.getReader(),chunks=[];let size=0;
  while(true){const part=await reader.read();if(part.done)break;size+=part.value.byteLength;if(size>8192){await reader.cancel();return null;}chunks.push(part.value);}
  const bytes=new Uint8Array(size);let offset=0;for(const chunk of chunks){bytes.set(chunk,offset);offset+=chunk.byteLength;}
  return JSON.parse(new TextDecoder().decode(bytes));
 }catch{return null;}
}
async function verifier(derivedKey,pepper){const key=await crypto.subtle.importKey("raw",enc.encode(pepper),{name:"HMAC",hash:"SHA-256"},false,["sign"]);return hex(await crypto.subtle.sign("HMAC",key,enc.encode(derivedKey)));}
const bearer=r=>{const h=r.headers.get("authorization")||"";return h.startsWith("Bearer ")?h.slice(7):"";};
async function userFor(r,e){const t=bearer(r);if(!/^[0-9a-f]{64}$/i.test(t))return null;return e.DB.prepare("SELECT u.id,u.username FROM terminal_sessions s JOIN terminal_users u ON u.id=s.user_id WHERE s.token_hash=? AND s.revoked_at IS NULL AND s.expires_at>? AND u.disabled=0").bind(await sha(t),new Date().toISOString()).first();}
async function bridge(e,p){if(!e.BRIDGE_URL||!e.BRIDGE_SHARED_SECRET)return {ok:false};try{const r=await fetch(String(e.BRIDGE_URL).replace(/\/+$/,"")+p,{headers:{Authorization:"Bearer "+e.BRIDGE_SHARED_SECRET}});const d=await r.json();return r.ok&&d.ok?d:{ok:false};}catch{return {ok:false};}}
async function handle(r,e){
 const u=new URL(r.url),p=u.pathname,m=r.method;
 if(m==="GET"&&p==="/health")return json({ok:true,service:"autoclip-terminal"});
 if(!e.DB)return json({ok:false,error:"database_not_configured"},503);
 if(m==="POST"&&p==="/v1/auth/bootstrap/challenge"){
  if(!e.BOOTSTRAP_SECRET||!eq(r.headers.get("x-bootstrap-secret")||"",e.BOOTSTRAP_SECRET))return json({ok:false,error:"bootstrap_forbidden"},403);
  if(typeof e.PASSWORD_PEPPER!=="string"||e.PASSWORD_PEPPER.length<32)return json({ok:false,error:"password_pepper_not_configured"},503);
  const b=await read(r);if(!validId(b?.username))return json({ok:false,error:"invalid_username"},400);
  const count=await e.DB.prepare("SELECT COUNT(*) AS n FROM terminal_users").first();if((count?.n||0)!==0)return json({ok:false,error:"bootstrap_used"},409);
  return json({ok:true,salt:rand(16),iterations:PASSWORD_ITERATIONS});
 }
 if(m==="POST"&&p==="/v1/auth/bootstrap"){
  if(!e.BOOTSTRAP_SECRET||!eq(r.headers.get("x-bootstrap-secret")||"",e.BOOTSTRAP_SECRET))return json({ok:false,error:"bootstrap_forbidden"},403);
  if(typeof e.PASSWORD_PEPPER!=="string"||e.PASSWORD_PEPPER.length<32)return json({ok:false,error:"password_pepper_not_configured"},503);
  const b=await read(r);if(!validId(b?.username)||! /^[0-9a-f]{32}$/i.test(b?.salt||"")||!validHex(b?.derived_key))return json({ok:false,error:"invalid_account_fields"},400);
  const now=new Date().toISOString(),v=await verifier(b.derived_key,e.PASSWORD_PEPPER);
  try{await e.DB.batch([
   e.DB.prepare("INSERT INTO terminal_bootstrap_lock(id,created_at) VALUES('owner',?)").bind(now),
   e.DB.prepare("INSERT INTO terminal_users(id,username,password_salt,password_verifier,password_iterations,created_at) VALUES(?,?,?,?,?,?)").bind(crypto.randomUUID(),b.username,b.salt,v,PASSWORD_ITERATIONS,now)
  ]);}catch{return json({ok:false,error:"bootstrap_used_or_account_conflict"},409);}
  return json({ok:true,username:b.username},201);
 }
 if(m==="GET"&&p==="/v1/auth/challenge"){
  if(typeof e.PASSWORD_PEPPER!=="string"||e.PASSWORD_PEPPER.length<32)return json({ok:false,error:"password_pepper_not_configured"},503);
  const name=u.searchParams.get("username")||"";if(!validId(name))return json({ok:false,error:"invalid_credentials"},401);
  const account=await e.DB.prepare("SELECT password_salt,password_iterations FROM terminal_users WHERE username=? COLLATE NOCASE AND disabled=0").bind(name).first();
  if(!account)return json({ok:false,error:"invalid_credentials"},401);
  return json({ok:true,salt:account.password_salt,iterations:account.password_iterations});
 }
 if(m==="POST"&&p==="/v1/auth/login"){
  if(typeof e.PASSWORD_PEPPER!=="string"||e.PASSWORD_PEPPER.length<32)return json({ok:false,error:"password_pepper_not_configured"},503);
  const b=await read(r),name=b?.username||"";if(!validId(name)||!validHex(b?.derived_key))return json({ok:false,error:"invalid_credentials"},401);
  const now=new Date(),ip=await sha(r.headers.get("cf-connecting-ip")||"unknown"),uh=await sha(name.toLowerCase()),cut=new Date(now.getTime()-900000).toISOString();
  await e.DB.prepare("DELETE FROM terminal_login_attempts WHERE attempted_at<?").bind(cut).run();
  const a=await e.DB.prepare("SELECT COUNT(*) AS n FROM terminal_login_attempts WHERE ip_hash=? OR username_hash=?").bind(ip,uh).first();if((a?.n||0)>=8)return json({ok:false,error:"too_many_attempts"},429);
  await e.DB.prepare("INSERT INTO terminal_login_attempts(id,ip_hash,username_hash,attempted_at) VALUES(?,?,?,?)").bind(crypto.randomUUID(),ip,uh,now.toISOString()).run();
  const account=await e.DB.prepare("SELECT * FROM terminal_users WHERE username=? COLLATE NOCASE AND disabled=0").bind(name).first();
  if(!account||!eq(await verifier(b.derived_key,e.PASSWORD_PEPPER),account.password_verifier))return json({ok:false,error:"invalid_credentials"},401);
  const t=rand(),expires=new Date(now.getTime()+30*86400000).toISOString();await e.DB.prepare("INSERT INTO terminal_sessions(id,user_id,token_hash,created_at,expires_at) VALUES(?,?,?,?,?)").bind(crypto.randomUUID(),account.id,await sha(t),now.toISOString(),expires).run();
  return json({ok:true,token:t,expires_at:expires,user:{id:account.id,username:account.username}});
 }
 const user=await userFor(r,e);if(!user)return json({ok:false,error:"unauthorized"},401);
 if(m==="POST"&&p==="/v1/auth/logout"){await e.DB.prepare("UPDATE terminal_sessions SET revoked_at=? WHERE token_hash=? AND revoked_at IS NULL").bind(new Date().toISOString(),await sha(bearer(r))).run();return json({ok:true});}
 if(m==="GET"&&p==="/v1/system/status"){const b=await bridge(e,"/health");return json({ok:true,account:user.username,bridge:b.ok?"online":"not_connected",ai:e.AI?"configured":"not_configured",mode:"read_only"});}
 if(m==="GET"&&p==="/v1/system/tasks"){const n=Math.min(Math.max(Number(u.searchParams.get("limit"))||20,1),50),d=await bridge(e,"/v1/tasks?limit="+n);return d.ok?json({ok:true,tasks:d.tasks||[]}):json({ok:false,error:"bridge_unavailable"},503);}
 if(m==="GET"&&p.startsWith("/v1/system/tasks/")){const id=p.slice("/v1/system/tasks/".length);if(!/^[A-Za-z0-9._-]{1,100}$/.test(id))return json({ok:false,error:"invalid_task_id"},400);const d=await bridge(e,"/v1/tasks/"+encodeURIComponent(id));return d.ok?json({ok:true,task:d.task}):json({ok:false,error:"task_unavailable"},404);}
 if(m==="POST"&&p==="/v1/chat"){
  const b=await read(r),msg=typeof b?.message==="string"?b.message.trim():"";if(!msg||msg.length>4000)return json({ok:false,error:"invalid_message"},400);
  const now=new Date().toISOString();
  if(/\b(status|progres|progress|cek sistem|kondisi sistem)\b/i.test(msg)){const br=await bridge(e,"/health"),d=br.ok?await bridge(e,"/v1/tasks?limit=10"):null,rows=d?.tasks||[],list=rows.length?rows.map(x=>x.id+": "+x.status).join("\n"):"Belum ada job.";const reply="Bridge: "+(br.ok?"online":"belum terhubung")+". AI: "+(e.AI?"tersedia":"belum dikonfigurasi")+".\n"+list+"\nMode read-only.";return json({ok:true,reply});}
  const hourAgo=new Date(Date.now()-3600000).toISOString();
  const usage=await e.DB.prepare("SELECT COUNT(*) AS n FROM terminal_chat_messages WHERE user_id=? AND role='user' AND created_at>?").bind(user.id,hourAgo).first();
  if((usage?.n||0)>=30)return json({ok:false,error:"chat_rate_limited"},429);
  if(!e.AI)return json({ok:false,error:"ai_not_configured"},503);
  const hist=await e.DB.prepare("SELECT role,content FROM terminal_chat_messages WHERE user_id=? ORDER BY created_at DESC LIMIT 10").bind(user.id).all();
  const messages=[{role:"system",content:"Kamu AUTOCLIP INFINITY AI Terminal. Jawab Bahasa Indonesia santai dan jujur. Saat ini hanya chat dan baca status. Jangan mengaku mengubah kode, menjalankan job, memproses video, atau mengakses Drive. Perintah tulis dan pemrosesan belum aktif. Jangan meminta password, token, atau API key."},...((hist.results||[]).reverse()),{role:"user",content:msg}];
  const out=await e.AI.run(e.AI_MODEL||"@cf/zai-org/glm-4.7-flash",{messages,max_completion_tokens:700}),reply=out?.response||"AI tidak mengembalikan jawaban.";
  await e.DB.prepare("INSERT INTO terminal_chat_messages(id,user_id,role,content,created_at) VALUES(?,?, 'user',?,?)").bind(crypto.randomUUID(),user.id,msg,now).run();
  await e.DB.prepare("INSERT INTO terminal_chat_messages(id,user_id,role,content,created_at) VALUES(?,?, 'assistant',?,?)").bind(crypto.randomUUID(),user.id,reply,now).run();return json({ok:true,reply});
 }
 return json({ok:false,error:"not_found"},404);
}
export default {async fetch(r,e){try{return await handle(r,e);}catch(err){return json({ok:false,error:"internal_error",detail:e.DEBUG==="true"?String(err?.message||err):undefined},500);}}};
