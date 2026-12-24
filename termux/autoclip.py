#!/usr/bin/env python3
"""AUTOCLIP INFINITY terminal client. Python standard library only."""
import getpass,hashlib,json,os,sys,urllib.error,urllib.parse,urllib.request
from pathlib import Path
CONFIG_DIR=Path.home()/".config"/"autoclip"
CONFIG_FILE=CONFIG_DIR/"config.json"
DEFAULT_SERVER=os.environ.get("AUTOCLIP_SERVER","").strip()
def load_config():
 try:
  x=json.loads(CONFIG_FILE.read_text(encoding="utf-8"));return x if isinstance(x,dict) else {}
 except (OSError,ValueError):return {}
def save_config(c):
 CONFIG_DIR.mkdir(parents=True,exist_ok=True);os.chmod(CONFIG_DIR,0o700);t=CONFIG_FILE.with_suffix(".tmp");t.write_text(json.dumps(c,indent=2),encoding="utf-8");os.chmod(t,0o600);t.replace(CONFIG_FILE);os.chmod(CONFIG_FILE,0o600)
def request(c,m,p,data=None,auth=True,extra_headers=None):
 base=c.get("server") or DEFAULT_SERVER
 if not base:raise RuntimeError("URL server AUTOCLIP belum dikonfigurasi.")
 h={"Accept":"application/json","Content-Type":"application/json"}
 if auth and c.get("token"):h["Authorization"]="Bearer "+c["token"]
 if extra_headers:h.update(extra_headers)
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
 challenge=request(c,"GET","/v1/auth/challenge?username="+urllib.parse.quote(name,safe=""),None,False)
 derived=hashlib.pbkdf2_hmac("sha256",pw.encode("utf-8"),bytes.fromhex(challenge["salt"]),int(challenge["iterations"]),dklen=32).hex()
 r=request(c,"POST","/v1/auth/login",{"username":name,"derived_key":derived},False)
 c["token"]=r["token"];c["username"]=r.get("user",{}).get("username",name);save_config(c);print(f"\nLogin berhasil. Halo, {c['username']}!\n")
def bootstrap(c):
 configure(c);secret=getpass.getpass("Bootstrap secret (tidak disimpan): ");name=input("ID AUTOCLIP baru: ").strip();pw=getpass.getpass("Password baru (min. 12 karakter): ")
 if len(pw)<12:raise RuntimeError("Password minimal 12 karakter.")
 headers={"X-Bootstrap-Secret":secret}
 challenge=request(c,"POST","/v1/auth/bootstrap/challenge",{"username":name},False,headers)
 derived=hashlib.pbkdf2_hmac("sha256",pw.encode("utf-8"),bytes.fromhex(challenge["salt"]),int(challenge["iterations"]),dklen=32).hex()
 result=request(c,"POST","/v1/auth/bootstrap",{"username":name,"salt":challenge["salt"],"derived_key":derived},False,headers)
 print("Akun berhasil dibuat. Hapus secret bootstrap dari server, lalu jalankan autoclip untuk login.")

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
 if len(sys.argv)>1 and sys.argv[1]=="bootstrap":
  try:bootstrap(c);return 0
  except (RuntimeError,KeyError) as e:print("Bootstrap gagal:",e,file=sys.stderr);return 1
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
   elif z in ("status","cek status"):print(json.dumps(request(c,"GET","/v1/system/status"),indent=2,ensure_ascii=False))
   elif z in ("cek progres","progres","progress"):print("\\n"+request(c,"POST","/v1/chat",{"message":s}).get("reply","(kosong)"))
   elif z=="jobs":print(json.dumps(request(c,"GET","/v1/system/tasks?limit=20"),indent=2,ensure_ascii=False))
   elif z.startswith("job "):print(json.dumps(request(c,"GET","/v1/system/tasks/"+urllib.parse.quote(s[4:].strip(),safe="")),indent=2,ensure_ascii=False))
   else:print("\n"+request(c,"POST","/v1/chat",{"message":s}).get("reply","(kosong)"))
  except RuntimeError as e:print("AUTOCLIP:",e)
 return 0
if __name__=="__main__":raise SystemExit(main())
