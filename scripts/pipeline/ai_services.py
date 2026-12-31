import json, urllib.request, urllib.parse, uuid

def _post(url, payload, headers=None):
    req=urllib.request.Request(url,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json",**(headers or {})},method="POST")
    with urllib.request.urlopen(req,timeout=120) as r: return json.loads(r.read().decode())

def score_moments(transcript,wanted,duration,gemini_key,openrouter_key):
    prompt=("Pilih hingga "+str(wanted*3)+" kandidat. JSON murni object candidates berisi start detik, end detik, skor 0-100, alasan satu kalimat Bahasa Indonesia, judul_hook maksimal 8 kata Bahasa Indonesia gaya TikTok tanpa clickbait. Kriteria: hook kuat 3 detik pertama, konflik/emosi/insight, cerita utuh, durasi ideal 30-60 detik, hindari sponsor/intro/outro/sapaan. Transkrip:"+json.dumps(transcript,ensure_ascii=False))
    errors=[]; providers=[]
    if gemini_key.strip():
        providers.append(("Gemini","https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key="+urllib.parse.quote(gemini_key.strip()),None))
    if openrouter_key.strip():
        providers.append(("OpenRouter","https://openrouter.ai/api/v1/chat/completions",{"Authorization":"Bearer "+openrouter_key.strip(),"HTTP-Referer":"https://github.com/zianrm36-netizen/autoclip-infinity"}))
    for name,url,headers in providers:
        try:
            if name=="Gemini":
                data=_post(url,{"contents":[{"parts":[{"text":prompt}]}],"generationConfig":{"temperature":0.2,"responseMimeType":"application/json"}})
                text=data["candidates"][0]["content"]["parts"][0]["text"]
            else:
                data=_post(url,{"model":"meta-llama/llama-3.3-70b-instruct:free","messages":[{"role":"user","content":prompt}],"response_format":{"type":"json_object"}},headers)
                text=data["choices"][0]["message"]["content"]
            raw=json.loads(text)
            if isinstance(raw,dict): raw=raw.get("candidates",raw.get("moments",[]))
            valid=[]
            for x in raw:
                try:
                    a,b=float(x["start"]),float(x["end"]); score=max(0,min(100,int(x["skor"])))
                    reason=str(x["alasan"]).strip(); hook=" ".join(str(x["judul_hook"]).split()[:8])
                    if 0<=a<b<=duration and 20<=b-a<=75 and reason and hook: valid.append({"start":a,"end":b,"skor":score,"alasan":reason,"judul_hook":hook,"_provider":name})
                except (KeyError,TypeError,ValueError): pass
            valid.sort(key=lambda x:x["skor"],reverse=True); selected=[]
            for x in valid:
                if all(max(0,min(x["end"],y["end"])-max(x["start"],y["start"]))<=10 for y in selected): selected.append(x)
                if len(selected)>=wanted: break
            if len(selected)>=wanted:return selected
            raise ValueError("kandidat valid kurang dari jumlah yang diminta")
        except Exception as e: errors.append(name+" "+type(e).__name__+": "+str(e))
    raise RuntimeError("; ".join(errors or ["AI keys unavailable"]))

def groq_word_timestamps(audio_path,api_key):
    if not api_key.strip(): raise RuntimeError("GROQ_API_KEY missing")
    boundary="----Autoclip"+uuid.uuid4().hex; body=bytearray()
    def field(k,v):
        body.extend(("--"+boundary+"\r\n").encode()); body.extend(('Content-Disposition: form-data; name="'+k+'"\r\n\r\n'+v+"\r\n").encode())
    for k,v in [("model","whisper-large-v3-turbo"),("response_format","verbose_json"),("timestamp_granularities[]","word"),("language","id")]: field(k,v)
    body.extend(("--"+boundary+"\r\n").encode()); body.extend(('Content-Disposition: form-data; name="file"; filename="'+audio_path.name+'"\r\nContent-Type: audio/wav\r\n\r\n').encode()); body.extend(audio_path.read_bytes()); body.extend(("\r\n--"+boundary+"--\r\n").encode())
    req=urllib.request.Request("https://api.groq.com/openai/v1/audio/transcriptions",data=bytes(body),headers={"Authorization":"Bearer "+api_key.strip(),"Content-Type":"multipart/form-data; boundary="+boundary},method="POST")
    with urllib.request.urlopen(req,timeout=150) as r:data=json.loads(r.read().decode())
    words=[{"start":float(x["start"]),"end":float(x["end"]),"text":str(x["word"]).strip()} for x in data.get("words",[]) if x.get("word") and x.get("start") is not None and x.get("end") is not None]
    if not words:raise ValueError("Groq word timestamps empty")
    return words
