#!/usr/bin/env python3
"""AUTOCLIP INFINITY terminal client. Python standard library only."""
import getpass,json,os,sys,urllib.error,urllib.parse,urllib.request
from pathlib import Path
CONFIG_DIR=Path.home()/".config"/"autoclip"
CONFIG_FILE=CONFIG_DIR/"config.json"
DEFAULT_SERVER=os.environ.get("AUTOCLIP_SERVER","").strip()
def load_config():
 try:
  x=json.loads(CONFIG_FILE.read_text(encoding="utf-8"));return x if isinstance(x,dict) else {}
 except (OSError,ValueError):return {}
def save_config(c):
 CONFIG_DIR.mkdir(parents=True,exist_ok=True);t=CONFIG_FILE.with_suffix(".tmp");t.write_text(json.dumps(c,indent=2),encoding="utf-8");os.chmod(t,0o600);t.replace(CONFIG_FILE);os.chmod(CONFIG_FILE,0o600)
def request(c,m,p,data=None,auth=True):
 base=c.get("server") or DEFAULT_SERVER
 if not base:raise RuntimeError("URL server AUTOCLIP belum dikonfigurasi.")
 h={"Accept":"application/json","Content-Type":"application/json"}
 if auth and c.get("token"):h["Authorization"]="Bearer "+c["token"]
 body=None if data is None else json.dumps(data).encode()
 q=urllib.request.Request(base.rstrip("/")+p,data=body,headers=h,method=m)
 try:
  with urllib.request.urlopen(q,timeout=30) as r:return json.loads(r.read().decode())
 except urllib.error.HTTPError as e:
  try:x=json.loads(e.read().decode())
  except Exception:x={}
  if e.code==401:c.pop("token",None);save_config(c)
  raise RuntimeError(x.get("message") or x.get("error") or f"HTTP {e.code}") from None
 except (urllib.error.URLError,TimeoutError):raise RuntimeError("Server tidak terjangkau. Periksa koneksi dan URL server.") from None
def configure(c):
 s=c.get("server") or DEFAULT_SERVER
 if not s:s=input("URL HTTPS server AUTOCLIP: ").strip()
 u=urllib.parse.urlparse(s)
 if u.scheme!="https" or not u.netloc:raise RuntimeError("URL server wajib HTTPS.")
 c["server"]=s.rstrip("/");save_config(c)
def login(c):
 configure(c);name=input("ID AUTOCLIP: ").strip();pw=getpass.getpass("Password: ")
 r=request(c,"POST","/v1/auth/login",{"username":name,"password":pw},False)
 c["token"]=r["token"];c["username"]=r.get("user",{}).get("username",name);save_config(c);print(f"\nLogin berhasil. Halo, {c['username']}!\n")
def ensure(c):
 if c.get("token"):
  try:request(c,"GET","/v1/system/status");return
  except RuntimeError:c.pop("token",None);save_config(c)
 login(c)
def helptext():
 print("""
Perintah:
  status       Cek status terminal, AI, dan Bridge
  jobs         Lihat job terbaru (read-only)
  job ID       Lihat status satu job (read-only)
  /help        Bantuan
  /logout      Cabut sesi login
  /exit        Keluar
Pesan biasa akan dikirim ke AUTOCLIP AI.
Mode awal hanya chat dan baca status; submit job/pemrosesan video belum aktif.
""")
def main():
 c=load_config()
 try:ensure(c)
 except (RuntimeError,KeyError) as e:print("Gagal masuk:",e,file=sys.stderr);return 1
 print("AUTOCLIP INFINITY — AI TERMINAL\nKetik /help untuk bantuan.")
 while True:
  try:s=input(f"\n{c.get('username','user')}@autoclip > ").strip()
  except (EOFError,KeyboardInterrupt):print("\nSampai jumpa.");break
  if not s:continue
  z=s.lower()
  try:
   if z in ("/exit","exit","quit"):break
   elif z in ("/help","help"):helptext()
   elif z in ("/logout","logout"):request(c,"POST","/v1/auth/logout");c.pop("token",None);save_config(c);print("Sesi dicabut.");break
   elif z in ("status","cek status","cek progres"):print(json.dumps(request(c,"GET","/v1/system/status"),indent=2,ensure_ascii=False))
   elif z=="jobs":print(json.dumps(request(c,"GET","/v1/system/tasks?limit=20"),indent=2,ensure_ascii=False))
   elif z.startswith("job "):print(json.dumps(request(c,"GET","/v1/system/tasks/"+urllib.parse.quote(s[4:].strip(),safe="")),indent=2,ensure_ascii=False))
   else:print("\n"+request(c,"POST","/v1/chat",{"message":s}).get("reply","(kosong)"))
  except RuntimeError as e:print("AUTOCLIP:",e)
 return 0
if __name__=="__main__":raise SystemExit(main())
