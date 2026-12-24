import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { DatabaseSync } from "node:sqlite";
import { pbkdf2Sync } from "node:crypto";

const root = new URL("../", import.meta.url);
const source = await readFile(new URL("worker.js", root), "utf8");
const worker = (await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"))).default;

class Statement {
  constructor(db, sql, values = []) { this.db=db; this.sql=sql; this.values=values; }
  bind(...values) { return new Statement(this.db,this.sql,values); }
  first() { return this.db.prepare(this.sql).get(...this.values) ?? null; }
  all() { return {results:this.db.prepare(this.sql).all(...this.values)}; }
  run() { return this.db.prepare(this.sql).run(...this.values); }
}
class D1 {
  constructor(db){this.db=db;}
  prepare(sql){return new Statement(this.db,sql);}
  async batch(items){this.db.exec("BEGIN IMMEDIATE");try{const out=items.map(x=>x.run());this.db.exec("COMMIT");return out;}catch(e){this.db.exec("ROLLBACK");throw e;}}
}
async function setup(){
 const sqlite=new DatabaseSync(":memory:"),db=new D1(sqlite);
 const migration=await readFile(new URL("migrations/0001_terminal_accounts.sql",root),"utf8");
 sqlite.exec(migration);
 return {sqlite,env:{DB:db,BOOTSTRAP_SECRET:"bootstrap-test",PASSWORD_PEPPER:"test-pepper-secret-32-characters-minimum"}};
}
function req(path,method="GET",body,headers={}){
 return new Request("https://terminal.test"+path,{method,headers:{"content-type":"application/json",...headers},...(body===undefined?{}:{body:JSON.stringify(body)})});
}
async function bootstrap(env,username="owner",password="a-long-test-password"){
 const headers={"x-bootstrap-secret":"bootstrap-test"};
 const challengeResponse=await worker.fetch(req("/v1/auth/bootstrap/challenge","POST",{username},headers),env);
 if(!challengeResponse.ok)return challengeResponse;
 const challenge=await challengeResponse.json();
 const derived_key=pbkdf2Sync(password,Buffer.from(challenge.salt,"hex"),challenge.iterations,32,"sha256").toString("hex");
 return worker.fetch(req("/v1/auth/bootstrap","POST",{username,salt:challenge.salt,derived_key},headers),env);
}
async function login(env,username="owner",password="a-long-test-password"){
 const challengeResponse=await worker.fetch(req("/v1/auth/challenge?username="+encodeURIComponent(username)),env);
 if(!challengeResponse.ok)return {res:challengeResponse,body:await challengeResponse.json()};
 const challenge=await challengeResponse.json();
 const derived_key=pbkdf2Sync(password,Buffer.from(challenge.salt,"hex"),challenge.iterations,32,"sha256").toString("hex");
 const res=await worker.fetch(req("/v1/auth/login","POST",{username,derived_key},{"cf-connecting-ip":"198.51.100.10"}),env);
 return {res,body:await res.json()};
}

test("health is public and does not need D1",async()=>{
 const res=await worker.fetch(req("/health"),{});
 assert.equal(res.status,200);
 assert.equal((await res.json()).service,"autoclip-terminal");
});

test("bootstrap creates one account and cannot be replayed",async(t)=>{
 const {sqlite,env}=await setup();t.after(()=>sqlite.close());
 const first=await bootstrap(env);assert.equal(first.status,201);
 const second=await bootstrap(env,"another","another-long-password");
 assert.equal(second.status,409);
 const count=env.DB.prepare("SELECT COUNT(*) AS n FROM terminal_users").first().n;
 assert.equal(count,1);
 const stored=env.DB.prepare("SELECT password_verifier FROM terminal_users").first().password_verifier;
 assert.notEqual(stored,"a-long-test-password");
});

test("bootstrap rejects bad secret and malformed verifier",async(t)=>{
 const {sqlite,env}=await setup();t.after(()=>sqlite.close());
 const denied=await worker.fetch(req("/v1/auth/bootstrap/challenge","POST",{username:"owner"},{"x-bootstrap-secret":"wrong"}),env);
 assert.equal(denied.status,403);
 const malformed=await worker.fetch(req("/v1/auth/bootstrap","POST",{username:"owner",salt:"bad",derived_key:"bad"},{"x-bootstrap-secret":"bootstrap-test"}),env);
 assert.equal(malformed.status,400);
});

test("login issues a session, status is authenticated, and logout revokes it",async(t)=>{
 const {sqlite,env}=await setup();t.after(()=>sqlite.close());
 assert.equal((await bootstrap(env)).status,201);
 const {res,body}=await login(env);assert.equal(res.status,200);assert.match(body.token,/^[0-9a-f]{64}$/);
 const auth={authorization:"Bearer "+body.token};
 const status=await worker.fetch(req("/v1/system/status","GET",undefined,auth),env);
 assert.equal(status.status,200);assert.equal((await status.json()).account,"owner");
 const logout=await worker.fetch(req("/v1/auth/logout","POST",undefined,auth),env);
 assert.equal(logout.status,200);
 const denied=await worker.fetch(req("/v1/system/status","GET",undefined,auth),env);
 assert.equal(denied.status,401);
});

test("bad logins are throttled",async(t)=>{
 const {sqlite,env}=await setup();t.after(()=>sqlite.close());
 await bootstrap(env);
 for(let i=0;i<8;i++){const r=await login(env,"owner","wrong-password");assert.equal(r.res.status,401);}
 const ninth=await login(env,"owner","wrong-password");
 assert.equal(ninth.res.status,429);
});

test("chat uses the AI binding and persists per-account history",async(t)=>{
 const {sqlite,env}=await setup();t.after(()=>sqlite.close());
 await bootstrap(env);
 const {body}=await login(env);
 env.AI={async run(model,input){assert.equal(model,"@cf/zai-org/glm-4.7-flash");assert.ok(input.messages.length>=2);return {response:"Halo dari AI."};}};
 const res=await worker.fetch(req("/v1/chat","POST",{message:"Halo AUTOCLIP"},{"authorization":"Bearer "+body.token}),env);
 assert.equal(res.status,200);assert.equal((await res.json()).reply,"Halo dari AI.");
 assert.equal(env.DB.prepare("SELECT COUNT(*) AS n FROM terminal_chat_messages").first().n,2);
});

test("read-only task endpoint fails closed when Bridge is not configured",async(t)=>{
 const {sqlite,env}=await setup();t.after(()=>sqlite.close());
 await bootstrap(env);const {body}=await login(env);
 const res=await worker.fetch(req("/v1/system/tasks","GET",undefined,{"authorization":"Bearer "+body.token}),env);
 assert.equal(res.status,503);
});
