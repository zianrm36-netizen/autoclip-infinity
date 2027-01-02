import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path("scripts/pipeline").resolve()))
sys.path.insert(0, str(Path("scripts/harp_v3").resolve()))
from srt_parser import parse_srt
from story_analyzer import analyze_segments
from renderer import render_clip
from karaoke_subtitles import words_from_whisper, write_ass, write_srt
from ai_services import groq_word_timestamps
import urllib.request
import urllib.error
import urllib.parse

started = time.monotonic()
def _download_source_url_if_needed(raw_source):
    raw = str(raw_source)
    if not urllib.parse.urlparse(raw).scheme.lower() in ("http","https"):
        return Path(raw).expanduser().resolve()
    local_dir=Path("work/source")
    local_dir.mkdir(parents=True,exist_ok=True)
    template=local_dir/"source-from-url.%(ext)s"
    result=subprocess.run(
        ["yt-dlp","--no-playlist","--merge-output-format","mp4",
         "-f","bv*[height<=1080]+ba/b[height<=1080]/b","-o",str(template),raw],
        capture_output=True,text=True,timeout=600,check=False
    )
    candidates=sorted(local_dir.glob("source-from-url.*"),key=lambda p:p.stat().st_mtime,reverse=True)
    if result.returncode!=0 or not candidates:
        raise RuntimeError("Gagal mengunduh source URL: "+(result.stderr or result.stdout or "yt-dlp tidak menghasilkan file")[-1200:])
    print(f"SOURCE URL downloaded locally: {candidates[0]}")
    return candidates[0]

source = _download_source_url_if_needed(os.environ["SOURCE_VIDEO"])
output = Path("work/output")
output.mkdir(parents=True, exist_ok=True)
wanted = max(1, min(20, int(os.environ.get("JUMLAH_KLIP", "10"))))

srt = output / "subtitle-selection.srt"
transcript = output / "transcript-selection.txt"
cookies_file = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "youtube-cookies-subs.txt"
cookies_file.write_text(os.environ.get("YT_COOKIES", ""), encoding="utf-8")
cookies_file.chmod(0o600)
try:
    subprocess.run([
        "yt-dlp", "--js-runtimes", "deno", "--remote-components", "ejs:github",
        "--cookies", str(cookies_file), "--skip-download",
        "--write-auto-subs", "--write-subs", "--sub-langs", "id.*",
        "--sub-format", "json3", "-o", "work/source/youtube-subs.%(ext)s",
        os.environ["VIDEO_URL"]
    ], check=False, capture_output=True, text=True)
finally:
    cookies_file.unlink(missing_ok=True)

# YouTube captions are selection-only. Karaoke is always transcribed
# from each final clip's extracted audio using Whisper word timestamps.
json3_files = sorted(
    p for p in Path("work/source").glob("youtube-subs*.json3")
    if p.is_file() and p.stat().st_size > 0
)
if json3_files:
    from karaoke_subtitles import words_from_json3
    selection_cues, _selection_words = words_from_json3(json3_files[0])
    write_srt(selection_cues, srt)
    transcript.write_text("\n".join(c["text"] for c in selection_cues), encoding="utf-8")
    print("MOMENT_SELECTION_TRANSCRIPT: YouTube captions")
else:
    srt.write_text("", encoding="utf-8")
    transcript.write_text("", encoding="utf-8")
    print("MOMENT_SELECTION_TRANSCRIPT: unavailable; fallback windows")
parsed = parse_srt(srt)
harp_candidates = analyze_segments(parsed)
duration = float(subprocess.check_output([
    "ffprobe", "-v", "error", "-show_entries", "format=duration",
    "-of", "default=noprint_wrappers=1:nokey=1", str(source)
], text=True).strip())

# Retrieve the video title for Whisper vocabulary/context.
title_cookies = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "youtube-title-cookies.txt"
title_cookies.write_text(os.environ.get("YT_COOKIES", ""), encoding="utf-8")
title_cookies.chmod(0o600)
try:
    title_result = subprocess.run(
        ["yt-dlp", "--cookies", str(title_cookies), "--get-title", "--no-warnings", os.environ["VIDEO_URL"]],
        capture_output=True, text=True, timeout=90, check=False
    )
    video_title = title_result.stdout.strip().splitlines()[0] if title_result.returncode == 0 and title_result.stdout.strip() else source.stem
except Exception as title_error:
    video_title = source.stem
    print(f"JUDUL VIDEO fallback: {type(title_error).__name__}; gunakan nama file sumber")
finally:
    title_cookies.unlink(missing_ok=True)
print(f"VIDEO_TITLE: {video_title}")

# Timestamped full-source transcript: YouTube captions first, Whisper if unavailable.
transcript_segments = [
    {"start": float(c.get("start", 0)), "end": float(c.get("end", 0)), "text": str(c.get("text", "")).strip()}
    for c in parsed if str(c.get("text", "")).strip()
]
if not transcript_segments:
    print("TRANSKRIP: ekstrak audio sumber ke WAV 16kHz mono sebelum Whisper")
    full_audio = Path("work/source/audio.wav")
    full_audio.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "ffmpeg", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000",
        str(full_audio)
    ], check=True, capture_output=True, text=True)

    print("TRANSKRIP: Whisper small full audio.wav")
    from faster_whisper import WhisperModel
    full_model = WhisperModel("small", device="cpu", compute_type="int8")
    try:
        full_segments, _ = full_model.transcribe(
            str(full_audio), language="id", vad_filter=True
        )
        # faster-whisper yields segments lazily; consume them inside the try block
        # so decode/runtime errors are caught and retried as well.
        full_segments = list(full_segments)
    except Exception:
        print("TRANSKRIPSI FULL GAGAL dengan vad_filter=True; traceback lengkap:")
        print(traceback.format_exc())
        print("TRANSKRIPSI FULL: retry sekali dengan model yang sama dan vad_filter=False")
        try:
            full_segments, _ = full_model.transcribe(
                str(full_audio), language="id", vad_filter=False
            )
            full_segments = list(full_segments)
        except Exception as retry_error:
            print("TRANSKRIPSI FULL GAGAL pada retry vad_filter=False; traceback lengkap:")
            print(traceback.format_exc())
            raise RuntimeError(
                "Transkripsi Whisper full gagal setelah 2 percobaan "
                "(vad_filter=True lalu vad_filter=False)."
            ) from retry_error

    transcript_segments = [
        {"start": float(seg.start), "end": float(seg.end), "text": seg.text.strip()}
        for seg in full_segments if seg.text.strip()
    ]

# Diagnose secret availability without ever exposing secret values.
secret_names = ["GEMINI_API_KEY", "ZAI_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY", "GROQ_API_KEY"]
for secret_name in secret_names:
    print(f"{secret_name}: {'ada' if os.environ.get(secret_name, '').strip() else 'kosong'}")


# Optional-feature helpers: all failures are isolated and never expose API keys.
import re
import shutil
try:
    import cv2
except Exception:
    cv2 = None
import statistics
import math
import tempfile

def ai_json(prompt, temperature=0.2):
    if not scoring_provider:
        raise RuntimeError("provider skoring tidak tersedia")
    kind = scoring_provider["kind"]
    model_name = scoring_provider["model"]
    if kind == "gemini":
        url = "https://generativelanguage.googleapis.com/v1beta/models/" + model_name + ":generateContent?key=" + urllib.parse.quote(gemini_key)
        payload = {"contents":[{"parts":[{"text":prompt}]}],
                   "generationConfig":{"temperature":temperature,"responseMimeType":"application/json"}}
        _, body = post_json(url, payload)
        text = json.loads(body)["candidates"][0]["content"]["parts"][0]["text"]
    else:
        if kind == "zai":
            key, url = zai_key, "https://api.z.ai/api/paas/v4/chat/completions"
        elif kind == "openrouter":
            key, url = openrouter_key, "https://openrouter.ai/api/v1/chat/completions"
        else:
            key, url = openai_key, "https://api.openai.com/v1/chat/completions"
        payload = {"model":model_name,"messages":[{"role":"user","content":prompt}],
                   "temperature":temperature,"response_format":{"type":"json_object"}}
        if kind == "zai":
            payload["thinking"] = {"type":"disabled"}
        _, body = post_json(url, payload, {"Authorization":"Bearer "+key})
        text = json.loads(body)["choices"][0]["message"]["content"]
    return json.loads(text)


def broll_ai_json(prompt):
    failures=[]
    for provider,model,kind in provider_specs:
        models=["gemini-3.5-flash-lite","gemini-3.5-flash"] if kind=="gemini" else (openrouter_free_models if kind=="openrouter" else [model])
        for attempt_model in models:
            try:
                print(f"B-ROLL PLAN PROVIDER: {provider} {attempt_model}")
                if kind=="gemini":
                    url="https://generativelanguage.googleapis.com/v1beta/models/"+attempt_model+":generateContent?key="+urllib.parse.quote(gemini_key)
                    payload={"contents":[{"parts":[{"text":prompt}]}],"generationConfig":{"temperature":0.2,"responseMimeType":"application/json"}}
                    try: _,body=post_json(url,payload)
                    except urllib.error.HTTPError as e:
                        if e.code!=503: raise
                        retry_note=f"B-roll {provider} {attempt_model}: HTTP 503; retry sekali setelah 5 detik"
                        broll_provider_reports.append(retry_note); print(retry_note)
                        time.sleep(5); _,body=post_json(url,payload)
                    answer=json.loads(body)["candidates"][0]["content"]["parts"][0]["text"]
                else:
                    if kind=="zai": key,url=zai_key,"https://api.z.ai/api/paas/v4/chat/completions"
                    elif kind=="openrouter": key,url=openrouter_key,"https://openrouter.ai/api/v1/chat/completions"
                    else: key,url=openai_key,"https://api.openai.com/v1/chat/completions"
                    payload={"model":attempt_model,"messages":[{"role":"user","content":prompt}],"temperature":0.2,"response_format":{"type":"json_object"}}
                    if kind=="zai": payload["thinking"]={"type":"disabled"}
                    try: _,body=post_json(url,payload,{"Authorization":"Bearer "+key})
                    except urllib.error.HTTPError as e:
                        if e.code!=503: raise
                        retry_note=f"B-roll {provider} {attempt_model}: HTTP 503; retry sekali setelah 5 detik"
                        broll_provider_reports.append(retry_note); print(retry_note)
                        time.sleep(5); _,body=post_json(url,payload,{"Authorization":"Bearer "+key})
                    answer=json.loads(body)["choices"][0]["message"]["content"]
                result=json.loads(answer)
                if not isinstance(result,dict) or not isinstance(result.get("moments",[]),list): raise ValueError("format JSON B-roll tidak valid")
                status_line=f"B-roll planning berhasil: {provider} {attempt_model}"
                broll_provider_reports.append(status_line)
                print("B-ROLL PLAN BERHASIL: "+status_line)
                return result
            except Exception as e:
                detail=f"{provider} {attempt_model}: {type(e).__name__}: {redact_secrets(e)}"
                failures.append(detail); broll_provider_reports.append(detail); print("B-ROLL PROVIDER GAGAL: "+detail)
    raise RuntimeError("Semua provider B-roll gagal: "+"; ".join(failures))


def safe_text_file(path, value):
    Path(path).write_text(str(value).replace("\x00", ""), encoding="utf-8")

def redact_secrets(value):
    message = str(value)
    for secret_name in ("GEMINI_API_KEY","ZAI_API_KEY","OPENROUTER_API_KEY","OPENAI_API_KEY","GROQ_API_KEY","PIXABAY_API_KEY"):
        secret_value = os.environ.get(secret_name, "").strip()
        if secret_value:
            message = message.replace(secret_value, "[REDACTED]")
    message = re.sub(r"(?i)([?&]key=)[^&\s]+", r"\1[REDACTED]", message)
    message = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._-]+", r"\1[REDACTED]", message)
    return message[:500]

def _local_video_path(video):
    """Resolve a local source path; download URL sources before media probing."""
    raw = str(video)
    if re.match(r"^https?://", raw, re.IGNORECASE):
        local_dir = Path("work/source")
        local_dir.mkdir(parents=True, exist_ok=True)
        template = local_dir / "face-source.%(ext)s"
        result = subprocess.run(
            ["yt-dlp", "--no-playlist", "--merge-output-format", "mp4",
             "-f", "bv*[height<=1080]+ba/b[height<=1080]/b", "-o", str(template), raw],
            capture_output=True, text=True, timeout=600, check=False
        )
        candidates = sorted(local_dir.glob("face-source.*"), key=lambda p:p.stat().st_mtime, reverse=True)
        if result.returncode != 0 or not candidates:
            raise OSError("Gagal mengunduh source URL ke file lokal: " +
                               redact_secrets((result.stderr or result.stdout or "yt-dlp tidak menghasilkan file").strip()))
        print(f"FACE SOURCE URL downloaded: {candidates[0]}")
        return candidates[0]
    return Path(raw).expanduser().resolve()


def _probe_face_source(video):
    try:
        probe = subprocess.run(
            ["ffprobe","-v","error","-show_entries",
             "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate",
             "-of","json",str(video)], capture_output=True, text=True, timeout=30, check=True
        )
        data=json.loads(probe.stdout or "{}")
        streams=data.get("streams",[])
        video_stream=next((x for x in streams if x.get("codec_type")=="video"),{})
        details={
            "duration":data.get("format",{}).get("duration","unknown"),
            "fps":video_stream.get("avg_frame_rate","unknown"),
            "resolution":f"{video_stream.get('width','?')}x{video_stream.get('height','?')}",
            "codec":video_stream.get("codec_name","unknown")
        }
        print("FACE SOURCE FFPROBE: "+json.dumps(details,ensure_ascii=False))
        return details
    except Exception as error:
        print(f"FACE SOURCE FFPROBE ERROR: {type(error).__name__}: {redact_secrets(error)}")
        return {"error":f"{type(error).__name__}: {redact_secrets(error)}"}


def detect_faces(video, clip_start, clip_duration, words=None):
    """Track every MediaPipe face and select the active speaker using mouth motion × audio energy."""
    source_path = _local_video_path(video)
    exists = source_path.is_file()
    size = source_path.stat().st_size if exists else 0
    print(f"FACE SOURCE DIAGNOSTIC: path={source_path}; exists={exists}; size_bytes={size}")
    _probe_face_source(source_path)
    if not exists:
        raise FileNotFoundError(f"Source video lokal tidak ditemukan: {source_path}")
    if cv2 is None:
        raise ImportError("OpenCV cv2 tidak tersedia untuk ekstraksi frame")
    try:
        import mediapipe as mp
        face_mesh_cls = mp.solutions.face_mesh.FaceMesh
    except Exception as landmark_import_error:
        face_mesh_cls = None
        print(f"FACE LANDMARK UNAVAILABLE: {type(landmark_import_error).__name__}: {redact_secrets(landmark_import_error)}; fallback Haar")
    working_cascade = Path.cwd() / "haarcascade_frontalface_default.xml"
    haar_root = getattr(getattr(cv2, "data", None), "haarcascades", None)
    cascade_path = str(working_cascade if working_cascade.is_file() else Path(haar_root or Path.cwd()) / "haarcascade_frontalface_default.xml")
    detector = None
    if face_mesh_cls is None:
        if not hasattr(cv2, "CascadeClassifier") or not Path(cascade_path).is_file():
            raise RuntimeError("MediaPipe FaceMesh dan OpenCV Haar fallback tidak tersedia")
        detector = cv2.CascadeClassifier(str(Path(cascade_path).resolve()))
        if detector.empty():
            raise RuntimeError("OpenCV Haar cascade gagal dimuat")
    # Audio is decoded once to mono float PCM; RMS is measured on the same 0.5s windows.
    audio_samples = []
    try:
        raw_audio = subprocess.run(
            ["ffmpeg","-v","error","-ss",f"{float(clip_start):.3f}","-t",f"{float(clip_duration):.3f}",
             "-i",str(source_path),"-vn","-ac","1","-ar","8000","-f","f32le","pipe:1"],
            capture_output=True,timeout=90,check=True
        ).stdout
        import array
        audio_samples = array.array("f")
        audio_samples.frombytes(raw_audio[:len(raw_audio)-(len(raw_audio)%4)])
        if sys.byteorder != "little":
            audio_samples.byteswap()
    except Exception as audio_error:
        print(f"SPEAKER AUDIO fallback: {type(audio_error).__name__}: {redact_secrets(audio_error)}; speaker switching disabled")
    def audio_rms(relative_t):
        if not audio_samples:
            return 0.0
        left=max(0,int((relative_t-0.5)*8000))
        right=min(len(audio_samples),int(relative_t*8000))
        if right<=left:
            return 0.0
        return math.sqrt(sum(float(v)*float(v) for v in audio_samples[left:right])/(right-left))
    samples=[]
    shot_starts=[0.0]
    frames_read=0
    frames_with_faces=0
    last_ffmpeg_stderr=""
    tracks={}
    next_track_id=1
    previous_gray=None
    frame_count=max(1,int(math.ceil(float(clip_duration)*8.0)))
    with tempfile.TemporaryDirectory(prefix="autoclip-speaker-") as temp_dir:
        frame_pattern=str(Path(temp_dir)/"frame-%06d.jpg")
        extract=subprocess.run(
            ["ffmpeg","-y","-hide_banner","-loglevel","error","-ss",f"{float(clip_start):.3f}",
             "-i",str(source_path),"-t",f"{float(clip_duration):.3f}",
             "-vf","fps=8","-frames:v",str(frame_count),"-q:v","3",frame_pattern],
            capture_output=True,text=True,timeout=max(90,int(clip_duration)*4+30),check=False
        )
        last_ffmpeg_stderr=(extract.stderr or "").strip()
        frame_paths=sorted(Path(temp_dir).glob("frame-*.jpg"))
        if extract.returncode != 0 and not frame_paths:
            raise RuntimeError("FFmpeg gagal mengekstrak frame 8 fps: "+redact_secrets(last_ffmpeg_stderr))
        mesh_context = None
        pose_context = None
        if face_mesh_cls:
            try:
                mesh_context = face_mesh_cls(static_image_mode=True,max_num_faces=8,refine_landmarks=True,
                                             min_detection_confidence=0.5)
                # Pose shoulders define the body-centered crop; FaceMesh remains
                # responsible for identifying the active speaker from mouth motion.
                pose_context = mp.solutions.pose.Pose(
                    static_image_mode=True, model_complexity=0,
                    enable_segmentation=False, min_detection_confidence=0.5
                )
            except Exception as mesh_init_error:
                print(f"FACE/POSE LANDMARK INIT fallback: {type(mesh_init_error).__name__}: {redact_secrets(mesh_init_error)}")
                if mesh_context:
                    mesh_context.close()
                mesh_context = None
                pose_context = None
                face_mesh_cls=None
                if detector is None:
                    if not Path(cascade_path).is_file():
                        raise RuntimeError("MediaPipe FaceMesh/Pose dan Haar fallback tidak tersedia") from mesh_init_error
                    detector=cv2.CascadeClassifier(str(Path(cascade_path).resolve()))
                    if detector.empty():
                        raise RuntimeError("MediaPipe gagal dan Haar cascade tidak dapat dimuat") from mesh_init_error
        try:
            for frame_index,jpg_path in enumerate(frame_paths):
                relative_t=min(float(clip_duration),frame_index/8.0)
                frame=cv2.imread(str(jpg_path))
                if frame is None:
                    continue
                frames_read+=1
                height,width=frame.shape[:2]
                gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
                if previous_gray is not None and previous_gray.shape==gray.shape:
                    delta=float(cv2.absdiff(previous_gray,gray).mean())
                    if delta>=30.0 and relative_t-shot_starts[-1]>=0.35:
                        shot_starts.append(relative_t)
                        print(f"FACE SHOT CUT: t={relative_t:.2f}s frame_delta={delta:.1f}; crop reset immediate")
                previous_gray=gray
                detected=[]
                if mesh_context:
                    rgb=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)
                    result=mesh_context.process(rgb)
                    for landmarks in (result.multi_face_landmarks or []):
                        pts=landmarks.landmark
                        xs=[p.x*width for p in pts]; ys=[p.y*height for p in pts]
                        x1=max(0.0,min(xs)); x2=min(float(width),max(xs))
                        y1=max(0.0,min(ys)); y2=min(float(height),max(ys))
                        # MediaPipe FaceMesh inner/outer lip landmarks: 13/14 and 61/291.
                        mouth_gap=math.hypot((pts[13].x-pts[14].x)*width,(pts[13].y-pts[14].y)*height)
                        mouth_width=max(1.0,math.hypot((pts[61].x-pts[291].x)*width,(pts[61].y-pts[291].y)*height))
                        mouth_ratio=mouth_gap/mouth_width
                        if x2>x1 and y2>y1:
                            detected.append({"box":(x1,y1,x2-x1,y2-y1),"mouth":float(mouth_ratio),
                                             "shoulders":None})
                    # Match pose shoulders to each detected face by the pose nose/head
                    # location. Do not invent shoulder coordinates when pose is absent.
                    if pose_context and detected:
                        pose_result = pose_context.process(rgb)
                        pose_landmarks = pose_result.pose_landmarks
                        if pose_landmarks:
                            pp = pose_landmarks.landmark
                            left_shoulder, right_shoulder = pp[11], pp[12]
                            nose = pp[0]
                            if (left_shoulder.visibility >= 0.45 and right_shoulder.visibility >= 0.45
                                    and nose.visibility >= 0.35):
                                sx1, sy1 = left_shoulder.x*width, left_shoulder.y*height
                                sx2, sy2 = right_shoulder.x*width, right_shoulder.y*height
                                shoulder_mid = ((sx1+sx2)/2.0,(sy1+sy2)/2.0)
                                nose_xy = (nose.x*width,nose.y*height)
                                nearest = min(detected,key=lambda f: math.hypot(
                                    (f["box"][0]+f["box"][2]/2)-nose_xy[0],
                                    (f["box"][1]+f["box"][3]/2)-nose_xy[1]))
                                face_cx=nearest["box"][0]+nearest["box"][2]/2
                                face_cy=nearest["box"][1]+nearest["box"][3]/2
                                if math.hypot(face_cx-nose_xy[0],face_cy-nose_xy[1]) <= max(80.0,nearest["box"][3]*1.8):
                                    nearest["shoulders"] = {
                                        "cx": shoulder_mid[0], "cy": shoulder_mid[1],
                                        "width": abs(sx2-sx1),
                                        "head_top": max(0.0,min(nearest["box"][1],nose_xy[1]-nearest["box"][3]*0.65))
                                    }
                elif detector is not None:
                    gray_small=gray
                    for x,y,w,h in detector.detectMultiScale(gray_small,scaleFactor=1.1,minNeighbors=5,minSize=(40,40)):
                        detected.append({"box":(float(x),float(y),float(w),float(h)),"mouth":None})
                # Greedy identity association by IoU and normalized center displacement.
                unmatched=set(tracks)
                assignments=[]
                for face in detected:
                    x,y,w,h=face["box"]; cx=x+w/2; cy=y+h/2
                    best_id=None; best_cost=1e9
                    for tid in list(unmatched):
                        old=tracks[tid]["last_box"]
                        ox,oy,ow,oh=old; ocx=ox+ow/2; ocy=oy+oh/2
                        ix=max(0.0,min(x+w,ox+ow)-max(x,ox)); iy=max(0.0,min(y+h,oy+oh)-max(y,oy))
                        union=w*h+ow*oh-ix*iy
                        iou=ix*iy/union if union>0 else 0.0
                        scale=max(1.0,(h+oh)/2)
                        distance=math.hypot(cx-ocx,cy-ocy)/scale
                        cost=(1.0-iou)+0.35*distance+0.15*abs(math.log(max(1.0,w)/max(1.0,ow)))
                        if distance<1.8 and cost<best_cost:
                            best_cost=cost; best_id=tid
                    if best_id is None:
                        best_id=f"T{next_track_id}"; next_track_id+=1
                        tracks[best_id]={"mouth":[],"xs":[],"last_box":face["box"],"last_t":relative_t}
                    else:
                        unmatched.discard(best_id)
                    tr=tracks[best_id]
                    tr["last_box"]=face["box"]; tr["last_t"]=relative_t
                    tr["xs"].append(cx)
                    if face["mouth"] is not None:
                        tr["mouth"].append((relative_t,face["mouth"]))
                    assignments.append({"id":best_id,"box":face["box"],"mouth":face["mouth"],
                                        "shoulders":face.get("shoulders")})
                # Expire tracks after a brief occlusion; identity is still preserved through short gaps.
                for tid in list(unmatched):
                    if relative_t-tracks[tid]["last_t"]>0.75:
                        del tracks[tid]
                if assignments:
                    frames_with_faces+=1
                samples.append({"t":relative_t,"shot":len(shot_starts)-1,"faces":assignments,
                                "width":width,"height":height})
        finally:
            if mesh_context:
                mesh_context.close()
            if pose_context:
                pose_context.close()
    if frames_read==0:
        raise RuntimeError("Tidak ada frame yang berhasil dibaca pada sampling 8 fps. "+(last_ffmpeg_stderr or "(stderr kosong)"))
    # Score every overlapping 0.5s window: mouth-ratio variance multiplied by audio RMS.
    def score_track(tid,window_end):
        tr=tracks.get(tid,{})
        values=[v for t,v in tr.get("mouth",[]) if window_end-0.5<=t<=window_end]
        if len(values)<3:
            return 0.0
        variance=statistics.pvariance(values)
        energy=audio_rms(window_end)
        return variance*energy if energy>=0.008 else 0.0
    selected_id=None
    pending_id=None
    pending_since=None
    last_center=None
    last_face_box=None
    last_shot=0
    switch_count=0
    selected_frames=[]
    switch_events=[]
    segments=[]
    segment_start=0.0
    segment_track=None
    segment_x=[]
    pan_from=None
    pan_to=None
    pan_start=None
    # Frame-by-frame decision. A challenger must remain top-scoring for >=0.8s.
    for sample in samples:
        t=sample["t"]; shot=sample["shot"]; faces=sample["faces"]
        face_by_id={}
        for face in faces:
            x,y,w,h=face["box"]
            sh=face.get("shoulders")
            face_by_id[face["id"]]=(x+w/2,y+h/2,w,h,sh)
        shot_changed=shot!=last_shot
        if shot_changed:
            last_shot=shot
            pending_id=None; pending_since=None
            if faces:
                # A hard shot cut resets immediately; choose a visible face as the new shot anchor.
                chosen=sorted(faces,key=lambda f:f["box"][2]*f["box"][3],reverse=True)[0]
                selected_id=chosen["id"]
                x,y,w,h=chosen["box"]; last_center=(x+w/2,y+h/2,w,h)
                last_face_box=chosen["box"]
                pan_from=pan_to=last_center; pan_start=t
                switch_events.append({"t":t,"track":selected_id,"shot_cut":True})
                switch_count+=1
        elif len(faces)==1:
            chosen=faces[0]
            previous_id=selected_id
            selected_id=chosen["id"]
            x,y,w,h=chosen["box"]
            new_center=(x+w/2,y+h/2,w,h)
            if previous_id is not None and previous_id!=selected_id and last_center is not None:
                pan_from=last_center; pan_to=new_center; pan_start=t
                switch_count+=1
                switch_events.append({"t":t,"from":previous_id,"track":selected_id,"shot_cut":False,"single_face":True})
            elif pan_start is None:
                last_center=new_center
            last_face_box=chosen["box"]
            pending_id=None; pending_since=None
        elif len(faces)>=2 and mesh_context is not None:
            scored=[(score_track(tid,t),tid) for tid in face_by_id]
            scored.sort(key=lambda item:(item[0],face_by_id[item[1]][2]*face_by_id[item[1]][3]),reverse=True)
            best_score,best_id=scored[0]
            if best_score>=1e-6:
                if best_id==selected_id:
                    pending_id=None; pending_since=None
                elif best_id==pending_id:
                    if pending_since is not None and t-pending_since>=0.8:
                        old_id=selected_id
                        selected_id=best_id
                        old_box=last_center
                        new_box=face_by_id[best_id]
                        pan_from=old_box or new_box; pan_to=new_box; pan_start=t
                        switch_count+=1
                        switch_events.append({"t":t,"from":old_id,"track":best_id,"shot_cut":False})
                        pending_id=None; pending_since=None
                else:
                    pending_id=best_id; pending_since=t
            else:
                pending_id=None; pending_since=None
        elif len(faces)>=2 and face_mesh_cls is None:
            # No mouth landmarks: never guess a speaker from face size or audio alone.
            pending_id=None; pending_since=None
        if selected_id in face_by_id:
            current=face_by_id[selected_id]
            if pan_start is not None and pan_from is not None and pan_to is not None and t-pan_start<0.3:
                alpha=max(0.0,min(1.0,(t-pan_start)/0.3))
                current=tuple(pan_from[i]+(pan_to[i]-pan_from[i])*alpha for i in range(4))
            else:
                pan_from=pan_to=current
                pan_start=None
            last_center=current
            last_face_box=(current[0]-current[2]/2,current[1]-current[3]/2,current[2],current[3])
        elif last_center is not None:
            current=last_center
        else:
            current=None
        if current:
            cx,cy,fw,fh=current[:4]
            shoulder_data=current[4] if len(current)>4 else None
            selected_frames.append({"t":t,"cx":float(cx),"cy":float(cy),"fw":float(fw),"fh":float(fh),
                                    "shoulder_cx":float(shoulder_data["cx"]) if shoulder_data else None,
                                    "shoulder_cy":float(shoulder_data["cy"]) if shoulder_data else None,
                                    "shoulder_width":float(shoulder_data["width"]) if shoulder_data else None,
                                    "head_top":float(shoulder_data["head_top"]) if shoulder_data else None,
                                    "shot":shot,"track":selected_id})
            segment_x.append(float(shoulder_data["cx"] if shoulder_data else cx))
        else:
            selected_frames.append({"t":t,"cx":None,"cy":None,"fw":None,"fh":None,
                                    "shoulder_cx":None,"shoulder_cy":None,"shoulder_width":None,
                                    "head_top":None,"shot":shot,"track":selected_id})
        if selected_id!=segment_track:
            if segment_track is not None:
                segments.append({"start":segment_start,"end":t,"track":segment_track,
                                 "x":sum(segment_x)/len(segment_x) if segment_x else None})
            segment_track=selected_id; segment_start=t; segment_x=[]
    if segment_track is not None:
        segments.append({"start":segment_start,"end":float(clip_duration),"track":segment_track,
                         "x":sum(segment_x)/len(segment_x) if segment_x else None})
    # Carry the last known crop through face-free frames; fill only the first anchor with center.
    for idx,item in enumerate(selected_frames):
        if item["cx"] is None:
            prior=next((p for p in reversed(selected_frames[:idx]) if p["cx"] is not None),None)
            if prior:
                for key in ("cx","cy","fw","fh","shoulder_cx","shoulder_cy","shoulder_width","head_top"):
                    item[key]=prior.get(key)
            else:
                item.update({"cx":samples[idx]["width"]/2,"cy":samples[idx]["height"]/2,
                             "fw":0.0,"fh":0.0,"shoulder_cx":None,"shoulder_cy":None,
                             "shoulder_width":None,"head_top":None})
    found=[face["box"] for sample in samples for face in sample["faces"]]
    positions=[(x+w/2,y+h/2) for x,y,w,h in found]
    average_position=({"x":round(sum(p[0] for p in positions)/len(positions),1),
                       "y":round(sum(p[1] for p in positions)/len(positions),1)} if positions else None)
    stats={"frames_read":frames_read,"frames_with_faces":frames_with_faces,
           "average_face_position":average_position,"sampling_fps":8,
           "face_landmarks":"MediaPipe FaceMesh" if face_mesh_cls else "OpenCV Haar (mouth unavailable)"}
    if not found:
        return {"samples":[],"faces":[],"shots":shot_starts,"speaker_segments":[],"crop_switches":0,
                "stats":stats,"error":"wajah tidak terdeteksi"}, "wajah tidak terdeteksi"
    max_faces_in_frame=max((len(s["faces"]) for s in samples),default=0)
    if face_mesh_cls is None and max_faces_in_frame>1:
        warning="landmark mulut tidak tersedia; multi-face speaker switching disabled, crop dipertahankan"
    elif max_faces_in_frame>1 and switch_count==0:
        warning="PERINGATAN: dua orang terdeteksi tetapi crop tidak pernah berpindah; verifikasi speaker tracking"
    else:
        warning=""
    speaker_segments=[{"start":round(x["start"],2),"end":round(x["end"],2),
                       "track":x["track"],"x":round(x["x"],1) if x["x"] is not None else None}
                      for x in segments]
    print("SPEAKER SEGMENTS: "+json.dumps(speaker_segments,ensure_ascii=False))
    print(f"SPEAKER CROP SWITCHES: {switch_count}; landmark={stats['face_landmarks']}; warning={warning or 'none'}")
    return {"samples":selected_frames,"faces":found,"shots":shot_starts,"speaker_segments":speaker_segments,
            "crop_switches":switch_count,"speaker_warning":warning,"stats":stats,"error":""}, warning

def finalize_clip_encoding(path):
    """Apply the requested compact, broadly compatible final MP4 encoding."""
    path=Path(path)
    temp=path.with_name(path.stem+".final-encoding.mp4")
    command=[
        "ffmpeg","-y","-hide_banner","-i",str(path),
        "-map","0:v:0","-map","0:a:0?",
        "-af","loudnorm=I=-14:TP=-1:LRA=11,afade=t=out:st="+f"{max(0.0,float(subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',str(path)],capture_output=True,text=True).stdout.strip() or 0)-0.2):.3f}"+":d=0.2",
        "-c:v","libx264","-preset","slow","-crf","28",
        "-maxrate","1200k","-bufsize","2400k","-profile:v","high",
        "-pix_fmt","yuv420p","-c:a","aac","-b:a","64k",
        "-ar","44100","-ac","2","-movflags","+faststart",str(temp)
    ]
    try:
        subprocess.run(command,check=True,capture_output=True,text=True,timeout=600)
        if not temp.is_file() or temp.stat().st_size==0:
            raise RuntimeError("FFmpeg tidak menghasilkan file final")
        temp.replace(path)
        print(f"FINAL ENCODE: {path.name}; size_bytes={path.stat().st_size}")
        return path.stat().st_size
    except Exception:
        temp.unlink(missing_ok=True)
        print("FINAL ENCODE TRACEBACK:\n"+traceback.format_exc())
        raise


def trim_silence_video(video_path, clip_start, clip_end, words, clip_index):
    """Remove >0.7s silent intervals and remap word timestamps to the compacted timeline."""
    duration = clip_end - clip_start
    detect = subprocess.run([
        "ffmpeg","-hide_banner","-i",str(video_path),"-ss",f"{clip_start:.3f}",
        "-t",f"{duration:.3f}","-af","silencedetect=noise=-35dB:d=0.7","-f","null","-"
    ],capture_output=True,text=True,timeout=90)
    log = (detect.stderr or "") + "\n" + (detect.stdout or "")
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)",log)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)",log)]
    intervals = []
    cursor = 0.0
    for si, st in enumerate(starts):
        en = ends[si] if si < len(ends) else duration
        st = max(cursor,min(duration,st)); en = max(st,min(duration,en))
        if st-cursor > 0.02:
            intervals.append((cursor,st))
        cursor = max(cursor,en)
    if duration-cursor > 0.02:
        intervals.append((cursor,duration))
    intervals = [(a,b) for a,b in intervals if b-a > 0.04]
    if not starts or len(intervals) < 2:
        return None, words, duration
    trimmed = output / f"clip-{clip_index}-silence-trimmed.mp4"
    graph = []
    labels = []
    for n,(a,b) in enumerate(intervals):
        graph.append(f"[0:v]trim=start={a:.4f}:end={b:.4f},setpts=PTS-STARTPTS[v{n}]")
        graph.append(f"[0:a]atrim=start={a:.4f}:end={b:.4f},asetpts=PTS-STARTPTS[a{n}]")
        labels.extend([f"[v{n}]",f"[a{n}]"])
    graph.append("".join(labels)+f"concat=n={len(intervals)}:v=1:a=1[vout][aout]")
    try:
        subprocess.run(["ffmpeg","-y","-ss",f"{clip_start:.3f}","-i",str(video_path),
                        "-t",f"{duration:.3f}","-filter_complex",";".join(graph),
                        "-map","[vout]","-map","[aout]","-c:v","libx264","-preset","veryfast",
                        "-c:a","aac","-b:a","128k",str(trimmed)],
                       check=True,capture_output=True,text=True,timeout=180)
    except Exception as error:
        print(f"POTONG DIAM fallback klip {clip_index}: {type(error).__name__}; timeline asli dipakai")
        return None, words, duration
    mapped = []
    for word in words:
        ws,we=float(word["start"]),float(word["end"])
        offset=0.0
        for a,b in intervals:
            left,right=max(ws,a),min(we,b)
            if right>left:
                mapped.append({"start":offset+(left-a),"end":offset+(right-a),"text":word["text"]})
            offset += b-a
    new_duration=sum(b-a for a,b in intervals)
    print(f"POTONG DIAM klip {clip_index}: {duration-new_duration:.2f}s dihapus; karaoke/B-roll dipetakan ulang")
    return trimmed,mapped,new_duration

def pixabay_search(query):
    banned_terms={"balloon","model","building","abstract","concept"}
    query_terms={x.casefold() for x in re.findall(r"[A-Za-z0-9]+",query)}
    if query_terms & banned_terms:
        print(f"PIXABAY keyword ditolak: istilah terlarang {sorted(query_terms & banned_terms)}")
        return None,None,0.0,[]
    key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not key:
        raise RuntimeError("PIXABAY_API_KEY kosong")
    params = urllib.parse.urlencode({"key":key,"q":query,"video_type":"film",
                                     "safesearch":"true","per_page":10})
    req = urllib.request.Request("https://pixabay.com/api/videos/?" + params,
                                 headers={"User-Agent":"AUTOCLIP-INFINITY/1.0"})
    with urllib.request.urlopen(req, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8"))
    banned = {"moving", "running", "speeding", "walking", "alone"}
    nouns = [w.casefold() for w in re.findall(r"[A-Za-z0-9]+", query) if w.casefold() not in banned and len(w)>2]
    if not nouns:
        print(f"PIXABAY keyword ditolak: tidak konkret: {query!r}")
        return None, None, 0.0, []
    for hit in payload.get("hits", []):
        videos = hit.get("videos", {})
        chosen = videos.get("large") or videos.get("medium")
        if not chosen or float(chosen.get("duration", hit.get("duration", 0)) or 0) < 3:
            continue
        if int(chosen.get("width", 0) or 0) < 720:
            continue
        tags = [x.strip().casefold() for x in re.split(r"[,;]", str(hit.get("tags", ""))) if x.strip()]
        print(f"PIXABAY TAGS CHECK: {tags}")
        matched = [noun for noun in nouns if any(noun in tag.split() for tag in tags)]
        if not matched:
            print(f"PIXABAY SKIP: tidak ada kata benda cocok {nouns}")
            continue
        print(f"PIXABAY ACCEPT: noun_match={matched}")
        return chosen.get("url"), hit.get("pageURL", ""), float(hit.get("duration", chosen.get("duration", 3)) or 3), tags
    return None, None, 0.0, []

def ff_time(seconds):
    seconds = max(0.0, float(seconds))
    h = int(seconds // 3600); m = int((seconds % 3600) // 60)
    sec = seconds % 60
    return f"{h}:{m:02d}:{sec:05.2f}"


def _face_crop_filter(profile, words, duration_local, sw, sh):
    # Implementation choice: one time-dependent FFmpeg crop expression per frame,
    # interpolated within each detected shot. This avoids per-sentence encode/concat
    # boundaries that can desynchronize audio and karaoke subtitles.
    samples=profile.get("samples",[]) if isinstance(profile,dict) else []
    if not samples:
        events=[]
        ordered=sorted(words or [],key=lambda x:float(x.get("start",0)))
        for a,b in zip(ordered,ordered[1:]):
            if str(a.get("text","")).strip().endswith((".", "!", "?")) or float(b.get("start",0))-float(a.get("end",0))>.6:
                t=float(b.get("start",0))
                if 3.0<t<duration_local-.1: events.append(t)
        punch="1.12"
        for i,t in enumerate(events): punch=f"if(gte(t\\,{t:.3f})\\,{1.18 if i%2==0 else 1.0:.2f}\\,{punch})"
        slow="1+0.12*(1-pow(1-min(1,max(0,t)/3),2))"
        zoom=f"min(1.25\\,if(lt(t\\,3)\\,{slow}\\,{punch}))"
        cw=f"max(2,2*trunc(({min(sw,int(sh*9/16))})/({zoom})/2))"
        ch=f"max(2,2*trunc(({sh})/({zoom})/2))"
        vf=f"crop=w='{cw}':h='{ch}':x='(iw-ow)/2':y='(ih-oh)/2',scale=720:1280"
        return vf,{"active":True,"punches":len(events),"max_scale":1.18 if events else 1.12}
    starts=profile.get("shots",[0.0]) or [0.0]
    groups=[]
    for si,st in enumerate(starts):
        group=[p for p in samples if p["shot"]==si]
        if not group: group=[min(samples,key=lambda p:abs(p["t"]-st))]
        def expr_for(key, fallback):
            xe=f"{group[-1].get(key) if group[-1].get(key) is not None else fallback:.2f}"
            for a,b in reversed(list(zip(group,group[1:]))):
                av=a.get(key); bv=b.get(key)
                if av is None or bv is None:
                    continue
                span=max(.001,b["t"]-a["t"])
                xe=f"if(lte(t\\,{b['t']:.3f})\\,{av:.2f}+({bv-av:.2f})*(t-{a['t']:.3f})/{span:.3f}\\,{xe})"
            return xe
        groups.append((st,
            expr_for("shoulder_cx",sw/2),
            expr_for("shoulder_width",0.0),
            expr_for("shoulder_cy",sh*0.58),
            expr_for("head_top",sh*0.12)))
    body_x,body_w,shoulder_y,head_top=groups[0][1],groups[0][2],groups[0][3],groups[0][4]
    for st,bx,bw,sy,ht in groups[1:]:
        body_x=f"if(gte(t\\,{st:.3f})\\,{bx}\\,{body_x})"
        body_w=f"if(gte(t\\,{st:.3f})\\,{bw}\\,{body_w})"
        shoulder_y=f"if(gte(t\\,{st:.3f})\\,{sy}\\,{shoulder_y})"
        head_top=f"if(gte(t\\,{st:.3f})\\,{ht}\\,{head_top})"
    # Target shoulder/body width is 55% of the output frame (allowed 45-65%).
    # Zoom out as needed so the full head and both shoulders remain inside.
    fallback_cw=min(sw,int(sh*9/16))
    body_cw=f"min({sw},max(2,2*trunc(max(({body_w})/0.55,(({shoulder_y})-({head_top}))*9/(16*0.95))/2)))"
    cw=f"if(gt(({body_w})\\,0)\\,{body_cw}\\,{fallback_cw})"
    ch=f"min({sh},max(2,2*trunc(({cw})*16/9/2)))"
    # Place crop top slightly above the detected head; shoulder midpoint is the
    # horizontal anchor, never the face center.
    x=f"max(0,min(iw-({cw}),({body_x})-({cw})/2))"
    y=f"max(0,min(ih-({ch}),({head_top})-({ch})*0.05))"
    events=[]
    ordered=sorted(words or [],key=lambda x:float(x.get("start",0)))
    for a,b in zip(ordered,ordered[1:]):
        if str(a.get("text","")).strip().endswith((".", "!", "?")) or float(b.get("start",0))-float(a.get("end",0))>.6:
            t=float(b.get("start",0))
            if 3.0<t<duration_local-.1: events.append(t)
    punch="1.12"
    for i,t in enumerate(events): punch=f"if(gte(t\\,{t:.3f})\\,{1.18 if i%2==0 else 1.0:.2f}\\,{punch})"
    # Do not punch in beyond the body-safe crop; 1.18x remains the hard ceiling.
    zoom=f"min(1.18\\,{punch})"
    return f"crop=w='{cw}':h='{ch}':x='{x}':y='{y}',scale=720:1280",{"active":True,"punches":len(events),"max_scale":1.18 if events else 1.12,"anchor":"shoulder_midpoint","target_body_width_ratio":0.55}


def adjust_clip_bounds(start,end,segments,source_duration):
    start,end=float(start),float(end)
    first=next((x for x in segments if float(x.get("end",0))>start),None)
    if first and float(first.get("start",start))<=start+2:
        tokens=re.findall(r"\w+",str(first.get("text","")).casefold())
        if len(tokens)>=2 and tokens[0]==tokens[1]:
            nxt=next((x for x in segments if start+1<=float(x.get("start",0))<=start+2.5 and re.search(r"\w",str(x.get("text","")))),None)
            if nxt:
                print(f"CLIP START CLEAN: repeated opening token {tokens[0]!r}; {start:.2f}s -> {float(nxt['start']):.2f}s")
                start=float(nxt["start"])
    current=next((x for x in reversed(segments)
                  if float(x.get("start",0))<end and float(x.get("end",0))<=end),None)
    already_complete=bool(current and re.search(r"[.!?]\s*$",str(current.get("text","")).strip()))
    sentence=None if already_complete else next((x for x in segments
                  if end<float(x.get("end",0))<=end+5
                  and re.search(r"[.!?]\s*$",str(x.get("text","")).strip())),None)
    if sentence:
        old=end; end=min(float(source_duration),float(sentence["end"]))
        if end>old: print(f"CLIP END COMPLETE SENTENCE: {old:.2f}s -> {end:.2f}s")
    elif not already_complete:
        print(f"CLIP END WARNING: tidak ditemukan batas kalimat lengkap dalam 5 detik setelah {end:.2f}s")
    return max(0,start),min(float(source_duration),end)

def render_with_extras(source_video, clip_start, clip_end, output_file, ass_file,
                       hook, layout_name, face_data, broll_items, graphic_items, clip_index, clip_words=None):
    duration_local = clip_end - clip_start
    temp_base = output_file.with_name(output_file.stem + "-base.mp4")
    video_filter = "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280"
    render_source = source_video
    render_start, render_end = clip_start, clip_end
    split_temp = None
    if layout_name == "fit_penuh":
        fit_temp = output_file.with_name(output_file.stem+"-fit.mp4")
        fit_graph = ("[0:v]split[bg][fg];[bg]scale=720:1280:force_original_aspect_ratio=increase,"
                     "crop=720:1280,boxblur=24:12[blur];"
                     "[fg]scale=720:1280:force_original_aspect_ratio=decrease[front];"
                     "[blur][front]overlay=(W-w)/2:(H-h)/2[vout]")
        try:
            subprocess.run(["ffmpeg","-y","-ss",f"{clip_start:.3f}","-i",str(source_video),
                            "-t",f"{duration_local:.3f}","-filter_complex",fit_graph,
                            "-map","[vout]","-map","0:a?","-c:v","libx264","-preset","veryfast",
                            "-c:a","aac","-b:a","128k",str(fit_temp)],
                           check=True,capture_output=True,text=True,timeout=180)
            render_source,render_start,render_end=fit_temp,0.0,duration_local
            video_filter="scale=720:1280"
        except Exception as fit_error:
            print(f"LAYOUT fit_penuh fallback klip {clip_index}: {type(fit_error).__name__}; letterbox")
            video_filter="scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2:color=black"
    elif layout_name == "fokus_wajah":
        try:
            probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=width,height","-of","json",str(source_video)],text=True))
            sw,sh=int(probe["streams"][0]["width"]),int(probe["streams"][0]["height"])
            video_filter,zoom_report=_face_crop_filter(face_data,clip_words or [],duration_local,sw,sh)
            if isinstance(face_data,dict): face_data["_zoom_report"]=zoom_report
            print(f"ZOOM TRACK klip {clip_index}: aktif={zoom_report['active']}; punch-in={zoom_report['punches']}; skala maksimal={zoom_report['max_scale']:.2f}x")
        except Exception as face_crop_error:
            zoom_report={"active":False,"punches":0,"max_scale":1.0}
            if isinstance(face_data,dict): face_data["_zoom_report"]=zoom_report
            print(f"FACE TRACKING fallback klip {clip_index}: {type(face_crop_error).__name__}: {redact_secrets(face_crop_error)}")
            print("FACE TRACKING TRACEBACK LENGKAP:\\n"+traceback.format_exc())
    elif layout_name == "split" and len(face_data.get("faces",[]) if isinstance(face_data,dict) else face_data) >= 2:
        try:
            probe = json.loads(subprocess.check_output([
                "ffprobe","-v","error","-select_streams","v:0","-show_entries",
                "stream=width,height","-of","json",str(source_video)],text=True))
            sw, sh = int(probe["streams"][0]["width"]), int(probe["streams"][0]["height"])
            cw, ch = min(sw,int(sh*9/8)), min(sh,int(sw*8/9))
            split_faces=face_data.get("faces",[]) if isinstance(face_data,dict) else face_data
            ranked=sorted(split_faces,key=lambda f:f[2]*f[3],reverse=True)[:2]
            origins = [(max(0,min(sw-cw,int(f[0]+f[2]/2-cw/2))),
                        max(0,min(sh-ch,int(f[1]+f[3]/2-ch/2)))) for f in ranked]
            split_temp = output_file.with_name(output_file.stem+"-split.mp4")
            graph = (f"[0:v]split=2[a][b];[a]crop={cw}:{ch}:{origins[0][0]}:{origins[0][1]},scale=720:640[top];"
                     f"[b]crop={cw}:{ch}:{origins[1][0]}:{origins[1][1]},scale=720:640[bottom];[top][bottom]vstack=inputs=2[out]")
            subprocess.run(["ffmpeg","-y","-ss",f"{clip_start:.3f}","-i",str(source_video),
                            "-t",f"{duration_local:.3f}","-filter_complex",graph,"-map","[out]",
                            "-map","0:a?","-c:v","libx264","-preset","veryfast","-c:a","aac",
                            "-b:a","128k",str(split_temp)],check=True,capture_output=True,text=True,timeout=180)
            render_source, render_start, render_end = split_temp, 0.0, duration_local
            video_filter = "scale=720:1280"
        except Exception as split_error:
            print(f"LAYOUT split fallback klip {clip_index}: {type(split_error).__name__}; gunakan crop satu wajah")
    ok, err = render_clip(render_source, render_start, render_end, temp_base,
                          video_filter=video_filter, subtitle_path=None)
    if not ok and layout_name == "fokus_wajah":
        print(f"ZOOM fallback klip {clip_index}: {type(err).__name__ if err else 'filter gagal'}; render ulang tanpa zoom")
        fallback_filter = "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280"
        ok, err = render_clip(render_source, render_start, render_end, temp_base,
                              video_filter=fallback_filter, subtitle_path=None)
    if not ok:
        return False, err, []
    # Drop karaoke events during the 3-second hook card.
    ass_final = output_file.with_name(output_file.stem + "-final.ass")
    ass_lines = ass_file.read_text(encoding="utf-8-sig").splitlines()
    kept = []
    for line in ass_lines:
        if line.startswith("Dialogue:"):
            fields = line.split(",", 3)
            if len(fields) > 2:
                try:
                    hh, mm, ss = fields[1].split(":")
                    start_t = int(hh)*3600 + int(mm)*60 + float(ss)
                    if os.environ.get("JUDUL_PEMBUKA","ya") == "ya" and start_t < 3.0:
                        try:
                            eh, em, es = fields[2].split(":")
                            end_t = int(eh)*3600 + int(em)*60 + float(es)
                            if end_t <= 3.0:
                                continue
                            fields[1] = "0:00:03.00"
                            line = ",".join(fields)
                        except Exception:
                            continue
                except Exception:
                    pass
        kept.append(line)
    ass_text = "\n".join(kept) + "\n"
    ass_text = re.sub(r"\\fad\(\d+\s*,\s*\d+\)", "", ass_text)
    ass_text = re.sub(r"\\fade\([^)]*\)", "", ass_text)
    # Enforce an exact one-frame gap between ASS groups using the source frame rate.
    try:
        fps_meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=avg_frame_rate,r_frame_rate","-of","json",str(source_video)],text=True))
        fps_text=fps_meta["streams"][0].get("avg_frame_rate") or fps_meta["streams"][0].get("r_frame_rate") or "25/1"
        fps_num,fps_den=(float(x) for x in fps_text.split("/",1))
        subtitle_frame_gap=1.0/(fps_num/fps_den) if fps_num>0 and fps_den>0 else 0.04
    except Exception as fps_error:
        subtitle_frame_gap=0.04
        print(f"SUBTITLE FPS fallback klip {clip_index}: {type(fps_error).__name__}; gap=1/25s")
    normalized_lines = []
    previous_dialogue_end = 0.0
    def _ass_seconds(stamp):
        hh, mm, ss = stamp.split(":")
        return int(hh) * 3600 + int(mm) * 60 + float(ss)
    def _ass_stamp(value):
        hh = int(value // 3600); mm = int((value % 3600) // 60); ss = value % 60
        return f"{hh}:{mm:02d}:{ss:05.2f}"
    for ass_line in ass_text.splitlines():
        if ass_line.startswith("Dialogue:"):
            fields = ass_line.split(",", 3)
            try:
                begin, finish = _ass_seconds(fields[1]), _ass_seconds(fields[2])
                begin = max(begin, previous_dialogue_end + subtitle_frame_gap)
                if finish <= begin:
                    continue
                fields[1], fields[2] = _ass_stamp(begin), _ass_stamp(finish)
                ass_line = ",".join(fields)
                previous_dialogue_end = finish
            except Exception:
                print(f"SUBTITLE TIMING fallback: event tidak terbaca {ass_line[:100]}")
        normalized_lines.append(ass_line)
    ass_text = "\n".join(normalized_lines) + "\n"
    if layout_name == "split":
        ass_text = ass_text.replace(r"\pos(360,820)",r"\pos(360,640)")
    ass_final.write_text(ass_text, encoding="utf-8")
    downloaded = []
    for item in broll_items:
        try:
            url = item.get("url")
            if not url:
                raise RuntimeError("URL footage kosong")
            bpath = output / f"broll-{clip_index}-{len(downloaded)+1}.mp4"
            request = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=35) as response, bpath.open("wb") as stream:
                shutil.copyfileobj(response, stream)
            probe = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration:stream=width",
                                    "-of","json",str(bpath)],capture_output=True,text=True,timeout=20)
            meta = json.loads(probe.stdout)
            vstream = next((v for v in meta.get("streams",[]) if "width" in v),{})
            if float(meta.get("format",{}).get("duration",0)) < 3 or int(vstream.get("width",0)) < 720:
                raise RuntimeError("footage tidak memenuhi durasi/resolusi minimum")
            downloaded.append((item,bpath,float(meta.get("format",{}).get("duration",3) or 3)))
        except Exception as error:
            print(f"B-ROLL fallback klip {clip_index}: {type(error).__name__}")
    # Compose B-roll over the clean base, then burn karaoke above it.
    composed = temp_base
    if downloaded:
        composed = output_file.with_name(output_file.stem + "-broll.mp4")
        # Match the main clip frame rate and take a centered 3-second excerpt from each stock video.
        fps_probe = subprocess.run(["ffprobe","-v","error","-select_streams","v:0",
                                    "-show_entries","stream=avg_frame_rate,r_frame_rate",
                                    "-of","json",str(temp_base)],capture_output=True,text=True,timeout=20)
        fps_data = json.loads(fps_probe.stdout).get("streams",[{}])[0]
        fps_text = fps_data.get("avg_frame_rate") or fps_data.get("r_frame_rate") or "30/1"
        try:
            numerator,denominator = (int(part) for part in fps_text.split("/",1))
            fps_value = numerator / denominator if denominator else 30.0
            if fps_value <= 0 or fps_value > 120:
                fps_value = 30.0
        except Exception:
            fps_value = 30.0
        fps_value = round(float(fps_value),3)
        fps_filter = f"{fps_value:.3f}"
        cmd = ["ffmpeg","-y","-i",str(temp_base)]
        for item,bp,footage_duration in downloaded:
            seek = max(0.0,(footage_duration-3.0)/2.0)
            cmd += ["-ss",f"{seek:.3f}","-t","3","-i",str(bp)]
        graph = ["[0:v]setpts=PTS-STARTPTS[v0]"]
        last = "v0"
        for j,(item,bp,footage_duration) in enumerate(downloaded,1):
            label = f"b{j}"
            st = max(3.0,float(item["detik_mulai"]))
            en = min(duration_local,st+3.0)
            graph.append(
                f"[{j}:v]trim=duration=3,setpts=PTS-STARTPTS,fps={fps_filter},"
                "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,"
                "format=rgba,fade=t=in:st=0:d=0.25:alpha=1,"
                "fade=t=out:st=2.75:d=0.25:alpha=1,"
                f"setpts=PTS-STARTPTS+{st:.3f}/TB[{label}]"
            )
            nxt = f"v{j}"
            graph.append(f"[{last}][{label}]overlay=0:0:eof_action=pass:shortest=0[{nxt}]")
            last = nxt
        graph.append(f"[{last}]null[vout]")
        cmd += ["-filter_complex",";".join(graph),"-map","[vout]","-map","0:a?","-t",f"{duration_local:.3f}",
                "-c:v","libx264","-preset","veryfast","-crf","23","-c:a","aac","-b:a","128k",str(composed)]
        try:
            subprocess.run(cmd,check=True,capture_output=True,text=True,timeout=240)
        except Exception as error:
            print(f"B-ROLL COMPOSITE fallback klip {clip_index}: {type(error).__name__}")
            composed = temp_base
            downloaded = []
    # Burn karaoke and typography after B-roll so captions remain on top.
    vf = "ass=filename='" + str(ass_final.resolve()).replace("\\","\\\\").replace(":","\\:").replace("'","\\'") + "'"
    draw = []
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    if os.environ.get("JUDUL_PEMBUKA","ya") == "ya" and hook:
        try:
            from PIL import ImageFont
            hook_words = hook.split()
            font_size = 42
            hook_lines = []
            while font_size >= 18:
                font_obj = ImageFont.truetype(font, size=font_size)
                hook_lines = []
                current_line = ""
                for token in hook_words:
                    candidate_line = (current_line + " " + token).strip()
                    if current_line and font_obj.getlength(candidate_line) > 640:
                        hook_lines.append(current_line)
                        current_line = token
                    else:
                        current_line = candidate_line
                if current_line:
                    hook_lines.append(current_line)
                if len(hook_lines) <= 2 and all(font_obj.getlength(line) <= 640 for line in hook_lines):
                    break
                font_size -= 2
            if len(hook_lines) > 2:
                raise ValueError("judul hook tidak muat maksimal dua baris")
            if not hook_lines:
                hook_lines = [hook]
            for line_index,line in enumerate(hook_lines):
                line_path = output / f"hook-line-{clip_index}-{line_index}.txt"
                safe_text_file(line_path,line)
                line_file = str(line_path.resolve()).replace("\\","\\\\").replace(":","\\:")
                line_y = "h*0.16" if line_index == 0 else "h*0.21"
                line_color = "yellow" if line_index == 0 else "white"
                draw.append(
                    f"drawtext=fontfile={font}:textfile='{line_file}':fontcolor={line_color}:"
                    f"fontsize={font_size}:box=1:boxcolor=black@0.58:boxborderw=18:"
                    f"x=(w-text_w)/2:y={line_y}:enable='between(t,0,3)'"
                )
            print(f"HOOK TITLE klip {clip_index}: {len(hook_lines)} baris; font={font_size}; max_width=640px")
        except Exception as hook_error:
            print(f"HOOK TITLE fallback klip {clip_index}: {type(hook_error).__name__}: {hook_error}")
            try:
                safe_text_file(output / f"hook-fallback-{clip_index}.txt",hook)
                fallback_file = str((output / f"hook-fallback-{clip_index}.txt").resolve()).replace("\\","\\\\").replace(":","\\:")
                draw.append(f"drawtext=fontfile={font}:textfile='{fallback_file}':fontcolor=white:fontsize=20:box=1:boxcolor=black@0.58:boxborderw=12:x=(w-text_w)/2:y=h*0.16:enable='between(t,0,3)'")
            except Exception as fallback_error:
                print(f"HOOK TITLE dilewati klip {clip_index}: {type(fallback_error).__name__}")
    watermark = os.environ.get("WATERMARK","").strip()
    if watermark:
        safe_text_file(output / f"watermark-{clip_index}.txt", watermark)
        wf = str((output / f"watermark-{clip_index}.txt").resolve()).replace("\\","\\\\").replace(":","\\:")
        draw.append(f"drawtext=fontfile={font}:textfile='{wf}':fontcolor=white@0.8:fontsize=20:box=1:boxcolor=black@0.35:boxborderw=5:x=w-text_w-24:y=h-text_h-70:enable='between(t,0,3)'")
        draw.append(f"drawtext=fontfile={font}:textfile='{wf}':fontcolor=white@0.8:fontsize=20:box=1:boxcolor=black@0.35:boxborderw=5:x=w-text_w-24:y=h*0.08:enable='gte(t,3)'")
    cta = os.environ.get("CTA","").strip()
    if cta:
        safe_text_file(output / f"cta-{clip_index}.txt", cta)
        cf = str((output / f"cta-{clip_index}.txt").resolve()).replace("\\","\\\\").replace(":","\\:")
        subtitle_end = 0.0
        for subtitle_line in ass_text.splitlines():
            if subtitle_line.startswith("Dialogue:"):
                try:
                    fields = subtitle_line.split(",", 3)
                    hh, mm, ss = fields[2].split(":")
                    subtitle_end = max(subtitle_end, int(hh)*3600 + int(mm)*60 + float(ss))
                except Exception:
                    pass
        cta_start = max(0.0,duration_local-2.0)
        draw.append(f"drawtext=fontfile={font}:textfile='{cf}':fontcolor=white:fontsize=30:box=1:boxcolor=black@0.78:boxborderw=16:x=(w-text_w)/2:y=h*0.91-text_h/2:enable='between(t,{cta_start:.3f},{duration_local:.3f})'")
    for gi,g in enumerate(graphic_items[:2],1):
        if any(abs(float(g["detik_mulai"])-float(b["detik_mulai"])) < 3 for b,_ in downloaded):
            continue
        safe_text_file(output / f"graphic-{clip_index}-{gi}.txt",g["teks"])
        gf = str((output / f"graphic-{clip_index}-{gi}.txt").resolve()).replace("\\","\\\\").replace(":","\\:")
        gs = max(3.0,float(g["detik_mulai"])); ge = min(duration_local,gs+2.0)
        draw.append(f"drawtext=fontfile={font}:textfile='{gf}':fontcolor=yellow:fontsize=38:borderw=3:bordercolor=black:x=(w-text_w)/2:y=h*0.25:enable='between(t,{gs:.3f},{ge:.3f})'")
    if draw:
        vf += "," + ",".join(draw)
    final_cmd = ["ffmpeg","-y","-i",str(composed),"-vf",vf,"-af","loudnorm=I=-14:TP=-1.5:LRA=11",
                 "-c:v","libx264","-preset","veryfast","-crf","23","-c:a","aac","-b:a","128k",
                 "-movflags","+faststart",str(output_file)]
    try:
        subprocess.run(final_cmd,check=True,capture_output=True,text=True,timeout=300)
    except Exception as error:
        # Last-resort render without optional graphics/B-roll; subtitles and audio normalization remain best effort.
        print(f"FITUR VISUAL fallback klip {clip_index}: {type(error).__name__}")
        fallback = ["ffmpeg","-y","-i",str(temp_base),"-vf","ass=filename='"+str(ass_final.resolve())+"'",
                    "-af","loudnorm=I=-14:TP=-1.5:LRA=11","-c:v","libx264","-preset","veryfast",
                    "-c:a","aac","-b:a","128k",str(output_file)]
        try:
            subprocess.run(fallback,check=True,capture_output=True,text=True,timeout=300)
        except Exception as final_error:
            print(f"LOUDNORM/SUBTITLE fallback klip {clip_index}: {type(final_error).__name__}; coba tanpa normalisasi")
            try:
                no_loudnorm = ["ffmpeg","-y","-i",str(temp_base),
                               "-vf","ass=filename='"+str(ass_final.resolve())+"'",
                               "-c:v","libx264","-preset","veryfast","-c:a","aac","-b:a","128k",
                               str(output_file)]
                subprocess.run(no_loudnorm,check=True,capture_output=True,text=True,timeout=300)
            except Exception as subtitle_error:
                print(f"RENDER DARURAT klip {clip_index}: subtitle/normalisasi gagal ({type(subtitle_error).__name__}); serahkan video dasar")
                try:
                    shutil.copy2(temp_base,output_file)
                except Exception as copy_error:
                    return False, f"fallback dasar gagal: {type(copy_error).__name__}", []
            downloaded = []
    temp_base.unlink(missing_ok=True)
    if split_temp:
        split_temp.unlink(missing_ok=True)
    if layout_name == "fit_penuh":
        fit_temp.unlink(missing_ok=True)
    if composed != temp_base:
        composed.unlink(missing_ok=True)
    return True, "", downloaded

def legacy_selection():
    legacy = []
    # Legacy HARP windows are fixed at 35 seconds and never start
    # within the first minute of the source video.
    window = 35.0
    if duration >= 30.0:
        for item in sorted(harp_candidates, key=lambda x: x.get("rule_score", 0), reverse=True):
            if int(item.get("rule_score", 0)) < 75:
                continue
            st = max(range_start, float(item["start_seconds"]) - 4.0)
            en = min(range_end, st + window)
            if en - st >= 30.0:
                legacy.append((st, en, int(item.get("rule_score", 0)), "HARP: " + str(item.get("evidence", "")), "Pilihan momen otomatis"))
    chosen = []
    seen = set()
    for candidate in legacy:
        key = (candidate[0], candidate[1])
        if key in seen:
            continue
        seen.add(key)
        if all(max(0.0, min(candidate[1], x[1]) - max(candidate[0], x[0])) <= 10 for x in chosen):
            chosen.append(candidate)
        if len(chosen) >= wanted:
            break
    return chosen

def classify_video_type(segments, title):
    """Transcript/title classification; visual classification is not claimed."""
    corpus = (str(title) + " " + " ".join(str(x.get("text", "")) for x in segments)).casefold()
    rules = {
        "gaming": ["gameplay", "rank", "match", "minecraft", "mobile legends", "valorant", "roblox", "pubg", "headshot", "quest"],
        "tutorial_review": ["tutorial", "cara", "langkah", "review", "unboxing", "spesifikasi", "harga", "install", "pasang", "perbaiki", "demonstrasi"],
        "podcast_interview": ["podcast", "narasumber", "wawancara", "menurut kamu", "menurut anda", "interview"],
        "news_sermon": ["berita", "breaking news", "ceramah", "ustaz", "ustadz", "khutbah", "jamaah"],
        "comedy": ["komedi", "bercanda", "ngakak", "punchline", "lawak", "stand up"],
        "vlog": ["vlog", "hari ini aku", "hari ini saya", "perjalanan", "jalan-jalan", "daily"],
    }
    scores = {kind: sum(1 for term in terms if term in corpus) for kind, terms in rules.items()}
    best = max(scores, key=scores.get)
    if scores[best] == 0: best = "general_talk"
    policies = {
        "gaming": ("gaming", "gameplay utama; HUD harus tetap terlihat"),
        "tutorial_review": ("tutorial/review", "objek/peragaan utama; wajah bukan prioritas"),
        "podcast_interview": ("podcast/wawancara", "ikuti pembicara aktif"),
        "news_sermon": ("berita/ceramah", "utamakan satu pembicara dan kejelasan ucapan"),
        "comedy": ("komedi", "pertahankan jeda sebelum punchline"),
        "vlog": ("vlog", "ikuti subjek utama dan arah gerak"),
        "general_talk": ("umum/belum pasti", "jangan menebak subjek; pertahankan visual asli"),
    }
    label, policy = policies[best]
    return {"type": label, "policy": policy, "scores": scores, "warning": "Klasifikasi berdasarkan judul/transkrip; verifikasi visual otomatis belum tersedia."}

video_profile = classify_video_type(transcript_segments, video_title)
print("VIDEO TYPE: " + json.dumps(video_profile, ensure_ascii=False))
scoring_source = "fallback (semua AI gagal)"
range_start = max(0.0, float(os.environ.get("MENIT_AWAL", "0") or 0) * 60.0)
range_end_input = max(0.0, float(os.environ.get("MENIT_AKHIR", "0") or 0) * 60.0)
range_end = min(duration, range_end_input) if range_end_input > 0 else duration
if range_start >= range_end:
    print("RENTANG WAKTU tidak valid; fallback ke seluruh video")
    range_start, range_end = 0.0, duration
user_instruction = os.environ.get("INSTRUKSI_AI", "").strip()
scoring_prompt = (
    "Pilih kandidat momen terbaik dari transkrip video. Balas JSON murni tanpa markdown "
    "dengan bentuk {\"candidates\":[{\"start\":angka_detik,\"end\":angka_detik,"
    "\"skor\":0-100,\"alasan\":\"satu kalimat Bahasa Indonesia\","
    "\"judul_hook\":\"maksimal 8 kata\"}]}. Berikan hingga " + str(wanted * 3) +
    " kandidat. Setiap kandidat wajib berdurasi 30-55 detik, berada hanya dalam rentang detik "
    + str(round(range_start, 2)) + "-" + str(round(range_end, 2))
    + " dari video. Skor objektif 0-100; skor di bawah 75 tidak boleh dipilih. Jenis video: " + video_profile["type"] + ". Kebijakan: " + video_profile["policy"] + ". Setelah kandidat diurutkan: peringkat 1 boleh 90-95, "
    "peringkat 2 maksimal 85, peringkat 3 ke bawah maksimal 80. Jangan beri skor di bawah 40. "
    "Perkenalan narasumber, sapaan/pembukaan, basa-basi, dan kartu nama/jabatan pada awal video "
    "wajib mendapat skor maksimal 30; jangan pilih bagian tersebut sebagai kandidat unggulan. "
    "Hanya satu kandidat dari seluruh daftar yang boleh di atas 90; kandidat lain wajib 90 atau kurang. "
    "Skor harus benar-benar menggunakan rentang 40-95 secara proporsional, bukan semua skor tinggi. "
    "Judul_hook maksimal 8 kata wajib mengandung pertanyaan, angka, atau pemantik penasaran seperti "
    "kenapa, ternyata, rahasia, benarkah, apa sih. Contoh buruk: "
    "'Inilah definisi medis sesungguhnya dari penyakit stroke'; contoh bagus: 'Stroke Itu Sebenarnya Apa Sih?'. "
    "Dilarang clickbait bohong; judul harus "
    "akurat sesuai isi klip. Hindari intro, outro, sponsor, dan sapaan. Alasan satu kalimat Bahasa Indonesia. "
    + (" INSTRUKSI UTAMA PEMILIHAN MOMEN DARI PENGGUNA: " + user_instruction + ". Instruksi ini menjadi prioritas utama selama tetap berada dalam rentang waktu dan format wajib. " if user_instruction else "")
    + "Transkrip bertimestamp: "
    + json.dumps(transcript_segments, ensure_ascii=False)
)

def post_json(url, payload, headers=None):
    request = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError:
        raise

def record_provider_failure(provider, model, status, body="", reason=""):
    preview = redact_secrets(body)[:300] if body else ""
    detail = f"{provider} {model}: HTTP {status if status is not None else 'tidak tersedia'}"
    if preview:
        detail += f"; body(300)={preview}"
    if reason:
        detail += f"; alasan={redact_secrets(reason)[:300]}"
    provider_failures.append(detail)
    print("SKORING GAGAL: " + detail)

def provider_response(provider, model, url, payload, headers=None, gemini=False):
    try:
        try:
            status, body = post_json(url, payload, headers)
        except urllib.error.HTTPError as first_error:
            if gemini and first_error.code == 503:
                print(f"GEMINI HTTP 503: tunggu 5 detik; retry model sama {model}")
                time.sleep(5)
                status, body = post_json(url, payload, headers)
            else:
                raise
    except urllib.error.HTTPError as error:
        error_body = error.read().decode("utf-8", errors="replace")
        record_provider_failure(provider, model, error.code, error_body)
        raise
    except Exception as error:
        record_provider_failure(provider, model, None, "", f"{type(error).__name__}: {error}")
        raise
    try:
        envelope = json.loads(body)
        if gemini:
            raw_text = envelope["candidates"][0]["content"]["parts"][0]["text"]
        else:
            raw_text = envelope["choices"][0]["message"]["content"]
        parsed = json.loads(raw_text)
        candidates = parsed.get("candidates") if isinstance(parsed, dict) else parsed
        if not isinstance(candidates, list):
            raise ValueError("JSON tidak berisi daftar candidates")
    except Exception as error:
        record_provider_failure(provider, model, status, body, f"JSON response invalid: {type(error).__name__}: {error}")
        raise ValueError(f"{provider} {model}: JSON response invalid ({type(error).__name__})")
    valid = []
    for candidate in candidates:
        try:
            start = float(candidate["start"])
            end = float(candidate["end"])
            score = int(candidate["skor"])
            reason = str(candidate["alasan"]).strip()
            hook = " ".join(str(candidate.get("judul_hook","")).split())
            # Keep valid moments even when their title is missing or poor; repair
            # the title once per clip with the same provider, then use evidence fallback.
            if (range_start <= start < end <= range_end and 30 <= end-start <= 55
                    and 75 <= score <= 100 and reason):
                valid.append({"start":start,"end":end,"skor":score,
                              "alasan":reason,"judul_hook":hook})
        except (KeyError, TypeError, ValueError):
            continue
    valid.sort(key=lambda item: item["skor"], reverse=True)
    for rank, candidate in enumerate(valid, 1):
        cap = 95 if rank == 1 else (85 if rank == 2 else 80)
        candidate["skor"] = max(40, min(candidate["skor"], cap))
    selected_candidates = []
    for candidate in valid:
        if all(max(0.0, min(candidate["end"], old["end"]) -
                   max(candidate["start"], old["start"])) <= 10
               for old in selected_candidates):
            selected_candidates.append(candidate)
        if len(selected_candidates) >= wanted:
            break
    if len(selected_candidates) < wanted:
        print(f"QUALITY GATE: hanya {len(selected_candidates)}/{wanted} kandidat lolos; jumlah klip tidak dipaksakan")
    print(f"SKORING BERHASIL: {provider} model={model}; HTTP status={status}")
    return selected_candidates

def retry_hook_title(reason, spoken_excerpt):
    """Retry title generation exactly once using the selected scoring provider/model."""
    if not scoring_provider:
        raise RuntimeError("provider skoring asal tidak tersedia untuk retry judul")
    provider=scoring_provider["provider"]
    model=scoring_provider["model"]
    kind=scoring_provider.get("kind")
    prompt=(
        "WAJIB mengisi judul_hook. Judul tidak boleh kosong. "
        "Buat judul Bahasa Indonesia maksimal 8 kata, berbentuk pertanyaan atau pernyataan mengejutkan, "
        "dan harus bisa diverifikasi dari ucapan. Jangan membuat klaim baru. "
        "Balas JSON murni: {\"judul_hook\":\"...\"}. "
        "Alasan klip: "+str(reason)+". Transkrip klip: "+str(spoken_excerpt)
    )
    if kind=="gemini":
        url="https://generativelanguage.googleapis.com/v1beta/models/"+model+":generateContent?key="+urllib.parse.quote(gemini_key)
        payload={"contents":[{"parts":[{"text":prompt}]}],
                 "generationConfig":{"temperature":0.2,"responseMimeType":"application/json"}}
        _,body=post_json(url,payload)
        answer=json.loads(body)["candidates"][0]["content"]["parts"][0]["text"]
    else:
        if kind=="zai":
            key,url=zai_key,"https://api.z.ai/api/paas/v4/chat/completions"
        elif kind=="openrouter":
            key,url=openrouter_key,"https://openrouter.ai/api/v1/chat/completions"
        else:
            key,url=openai_key,"https://api.openai.com/v1/chat/completions"
        payload={"model":model,"messages":[{"role":"user","content":prompt}],
                 "temperature":0.2,"response_format":{"type":"json_object"}}
        if kind=="zai": payload["thinking"]={"type":"disabled"}
        _,body=post_json(url,payload,{"Authorization":"Bearer "+key})
        answer=json.loads(body)["choices"][0]["message"]["content"]
    data=json.loads(answer)
    if not isinstance(data,dict):
        raise ValueError("response retry judul bukan object JSON")
    return " ".join(str(data.get("judul_hook","")).split())


scoring_provider = None
provider_specs = []
provider_failures = []
broll_provider_reports = []
correction_reports = []
gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
if gemini_key:
    provider_specs.append(("Gemini", "gemini-3.5-flash-lite", "gemini"))
zai_key = os.environ.get("ZAI_API_KEY", "").strip()
if zai_key:
    provider_specs.append(("Z.ai", "glm-4.7-flash", "zai"))
openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
openrouter_free_models = ["deepseek/deepseek-chat-v3-0324:free",
                          "meta-llama/llama-3.1-8b-instruct:free",
                          "google/gemma-3-27b-it:free"]
if openrouter_key:
    provider_specs.append(("OpenRouter", openrouter_free_models[0], "openrouter"))
openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
if openai_key:
    provider_specs.append(("OpenAI", "gpt-4o-mini", "openai"))

selected = []
for provider, model, kind in provider_specs:
    try:
        if kind == "gemini":
            gemini_models = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]
            gemini_error = None
            for gemini_model in gemini_models:
                print(f"MODEL AI COBA: Gemini {gemini_model}")
                try:
                    url = "https://generativelanguage.googleapis.com/v1beta/models/" + gemini_model + ":generateContent?key=" + urllib.parse.quote(gemini_key)
                    payload = {"contents":[{"parts":[{"text":scoring_prompt}]}],
                               "generationConfig":{"temperature":0.2,"responseMimeType":"application/json"}}
                    selected = provider_response(provider, gemini_model, url, payload, gemini=True)
                    model = gemini_model
                    print(f"MODEL AI HASIL: Gemini {gemini_model} BERHASIL")
                    break
                except Exception as error:
                    gemini_error = error
                    print(f"MODEL AI HASIL: Gemini {gemini_model} GAGAL: {type(error).__name__}: {redact_secrets(error)}")
            if not selected:
                raise gemini_error or RuntimeError("semua model Gemini gagal")
        elif kind == "zai":
            payload = {"model":model,"messages":[{"role":"user","content":scoring_prompt}],
                       "thinking":{"type":"disabled"},"temperature":0.2,
                       "response_format":{"type":"json_object"}}
            try:
                selected = provider_response(provider, model, "https://api.z.ai/api/paas/v4/chat/completions",
                    payload, {"Authorization":"Bearer "+zai_key})
            except Exception:
                model = "glm-4.5-flash"
                payload["model"] = model
                selected = provider_response(provider, model, "https://api.z.ai/api/paas/v4/chat/completions",
                    payload, {"Authorization":"Bearer "+zai_key})
        elif kind == "openrouter":
            last_error = None
            for candidate_model in openrouter_free_models:
                print(f"OPENROUTER MODEL COBA: {candidate_model}")
                payload = {"model":candidate_model,"messages":[{"role":"user","content":scoring_prompt}],
                           "temperature":0.2,"response_format":{"type":"json_object"}}
                try:
                    selected = provider_response(provider, candidate_model, "https://openrouter.ai/api/v1/chat/completions",
                        payload, {"Authorization":"Bearer "+openrouter_key,
                                  "HTTP-Referer":"https://github.com/zianrm36-netizen/autoclip-infinity"})
                    model = candidate_model
                    print(f"OPENROUTER MODEL BERHASIL: {candidate_model}")
                    break
                except urllib.error.HTTPError as error:
                    last_error = error
                    print(f"OPENROUTER MODEL GAGAL: {candidate_model}; HTTP {error.code}")
                    if error.code != 404:
                        raise
            if not selected:
                raise last_error or RuntimeError("semua model OpenRouter gagal")
        else:
            payload = {"model":model,"messages":[{"role":"user","content":scoring_prompt}],
                       "temperature":0.2,"response_format":{"type":"json_object"}}
            selected = provider_response(provider, model, "https://api.openai.com/v1/chat/completions",
                payload, {"Authorization":"Bearer "+openai_key})
        scoring_source = f"{provider} {model}"
        scoring_provider = {"provider": provider, "model": model, "kind": kind}
        break
    except Exception as error:
        failure = f"{provider} {model}: {type(error).__name__}: {redact_secrets(error)[:300]}"
        provider_failures.append(failure)
        print(f"SKORING GAGAL: {failure}")
if not gemini_key:
    provider_failures.append("Gemini: API key kosong (tidak dicoba)")
if not zai_key:
    provider_failures.append("Z.ai: API key kosong (tidak dicoba)")
if not openrouter_key:
    provider_failures.append("OpenRouter: API key kosong (tidak dicoba)")
if not openai_key:
    provider_failures.append("OpenAI: API key kosong (tidak dicoba)")
if selected:
    print(f"SUMBER SKORING: {scoring_source}")
    selected = [(x["start"], x["end"], x["skor"], x["alasan"], x["judul_hook"]) for x in selected]
else:
    print("SUMBER SKORING: fallback (semua AI gagal)")
    # Avoid the first 180 seconds whenever the source is long enough; also anchor fallback at 25%.
    fallback_anchor = max(duration * 0.25, min(180.0, duration))
    range_start = min(range_end, max(range_start, fallback_anchor))
    if range_start >= range_end:
        range_start = max(0.0, min(duration - 35.0, fallback_anchor))
    print(f"FALLBACK MOMENT: mulai dari {range_start:.2f}s (anchor 25% durasi, minimal 180s bila memungkinkan)")
    selected = legacy_selection()
selected = sorted(selected, key=lambda x: x[2], reverse=True)[:wanted]
results = []
used_hook_titles = set()
for index, (start, end, score, evidence, hook) in enumerate(selected, 1):
    try:
        start,end=adjust_clip_bounds(start,end,transcript_segments,duration)
    except Exception as bounds_error:
        print(f"CLIP BOUNDARY fallback klip {index}: {type(bounds_error).__name__}: {redact_secrets(bounds_error)}")
        print("CLIP BOUNDARY TRACEBACK:\\n"+traceback.format_exc())
    zoom_report={"active":False,"punches":0,"max_scale":1.0}
    spoken_excerpt=" ".join(str(seg.get("text","")) for seg in transcript_segments
                             if float(seg.get("end",0))>=start and float(seg.get("start",0))<=end)
    hook=" ".join(str(hook or "").split())
    title_origin="asli"
    title_reasons=[]
    if not hook:
        title_reasons.append("judul kosong")
    if len(hook.split())>8:
        title_reasons.append(f"judul lebih dari 12 kata ({len(hook.split())})")
    if hook and hook.casefold() in used_hook_titles:
        title_reasons.append("judul sama persis dengan judul klip lain")
    if title_reasons:
        print(f"HOOK VALIDATION klip {index}: ditolak karena {', '.join(title_reasons)}")
        try:
            retry_hook=retry_hook_title(evidence,spoken_excerpt)
            retry_reasons=[]
            if not retry_hook:
                retry_reasons.append("judul retry kosong")
            if len(retry_hook.split())>8:
                retry_reasons.append(f"judul retry lebih dari 12 kata ({len(retry_hook.split())})")
            if retry_hook and retry_hook.casefold() in used_hook_titles:
                retry_reasons.append("judul retry sama persis dengan judul klip lain")
            if retry_reasons:
                print(f"HOOK RETRY klip {index}: ditolak karena {', '.join(retry_reasons)}")
                raise ValueError(", ".join(retry_reasons))
            hook=retry_hook
            print(f"HOOK RETRY klip {index}: berhasil dari {scoring_provider['provider']} {scoring_provider['model']}: {hook!r}")
        except Exception as hook_retry_error:
            fallback_words=re.findall(r"\S+",str(evidence or ""))
            fallback_core=" ".join(fallback_words[:8]).strip(" ,.;:!?")
            hook=(fallback_core+"?") if fallback_core else "Apa inti pembahasan klip ini?"
            if hook.casefold() in used_hook_titles:
                hook=(" ".join(fallback_words[:7]).strip(" ,.;:!?")+" di klip "+str(index)+"?").strip()
            title_origin="fallback"
            print(f"HOOK FALLBACK klip {index}: {type(hook_retry_error).__name__}: {redact_secrets(hook_retry_error)}; judul={hook!r}")
    used_hook_titles.add(hook.casefold())
    filename = f"klip-{index}-skor{score}.mp4"
    target = output / filename
    # Transcribe only this clip's audio; Whisper timestamps start at zero.
    clip_audio = output / f"clip_{index:02d}_audio.wav"
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", str(source),
        "-t", f"{max(0.1, end - start):.3f}", "-vn", "-ac", "1",
        "-ar", "16000", str(clip_audio)
    ], check=True, capture_output=True)
    try:
        groq_key = os.environ.get("GROQ_API_KEY", "").strip()
        if not groq_key:
            raise RuntimeError("GROQ_API_KEY missing")
        # Pass the video title as transcription context so Whisper recognizes names/technical terms.
        groq_prompt = (
            "Judul video: " + video_title + ". "
            "Gunakan ejaan yang tepat untuk nama diri dan istilah penting yang muncul pada judul. "
            "Pertahankan bahasa Indonesia dan jangan menambahkan kata."
        )[:900]
        import uuid
        boundary = "----Autoclip" + uuid.uuid4().hex
        body = bytearray()
        def add_groq_field(name, value):
            body.extend(("--" + boundary + "\r\n").encode())
            body.extend(('Content-Disposition: form-data; name="' + name + '"\r\n\r\n' + value + "\r\n").encode())
        for field_name, field_value in [
            ("model", "whisper-large-v3-turbo"),
            ("response_format", "verbose_json"),
            ("timestamp_granularities[]", "word"),
            ("language", "id"),
            ("prompt", groq_prompt)
        ]:
            add_groq_field(field_name, field_value)
        body.extend(("--" + boundary + "\r\n").encode())
        body.extend(('Content-Disposition: form-data; name="file"; filename="' + clip_audio.name + '"\r\nContent-Type: audio/wav\r\n\r\n').encode())
        body.extend(clip_audio.read_bytes())
        body.extend(("\r\n--" + boundary + "--\r\n").encode())
        groq_request = urllib.request.Request(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            data=bytes(body),
            headers={"Authorization": "Bearer " + groq_key,
                     "Content-Type": "multipart/form-data; boundary=" + boundary,
                     "User-Agent": "autoclip-infinity/1.0",
                     "Accept": "application/json"},
            method="POST"
        )
        try:
            with urllib.request.urlopen(groq_request, timeout=150) as groq_response:
                groq_data = json.loads(groq_response.read().decode("utf-8"))
        except urllib.error.HTTPError as groq_http_error:
            groq_error_body = groq_http_error.read().decode("utf-8", errors="replace")
            print(f"Groq HTTP {groq_http_error.code} body: {redact_secrets(groq_error_body)[:500]}")
            raise
        clip_words = [
            {"start": float(word["start"]), "end": float(word["end"]), "text": str(word["word"]).strip()}
            for word in groq_data.get("words", [])
            if word.get("word") and word.get("start") is not None and word.get("end") is not None
        ]
        if not clip_words:
            raise ValueError("Groq word timestamps empty")
        print("KARAOKE: Groq whisper-large-v3-turbo")
    except Exception as groq_error:
        print(f"Groq gagal, fallback Whisper small: {type(groq_error).__name__}: {redact_secrets(groq_error)}")
        try:
            from faster_whisper import WhisperModel
            model = WhisperModel("small", device="cpu", compute_type="int8")
            clip_segments, _info = model.transcribe(
                str(clip_audio), language="id", word_timestamps=True, vad_filter=True
            )
            clip_segments = list(clip_segments)
            _clip_cues, clip_words = words_from_whisper(clip_segments)
            print("KARAOKE: Whisper small fallback word_timestamps")
        except Exception as whisper_error:
            clip_words = []
            print(f"Whisper small fallback gagal klip {index}: {type(whisper_error).__name__}; lanjut tanpa koreksi kata")
    # Spelling correction rotates through every configured provider independently of scoring.
    correction_ok = False
    correction_provider_used = ""
    correction_failures = []
    if clip_words:
        original_words = [str(word["text"]) for word in clip_words]
        correction_context = " ".join(str(segment.get("text", "")) for segment in transcript_segments)
        correction_prompt = (
            "Koreksi transkrip Whisper Bahasa Indonesia berdasarkan konteks judul dan isi. "
            'Kembalikan JSON murni {"words":["kata1", ...]} sesuai urutan kata sumber; jumlah boleh berbeda. '
            "Kata yang kurang/lebih diselaraskan otomatis per indeks. Jangan mengubah timestamp. "
            "Betulkan salah dengar dan ejaan baku; contoh wajib: dipon menjadi di PON, "
            "syaraf menjadi saraf, haraf menjadi saraf. Jika ragu pertahankan kata asli. "
            "Judul: " + video_title + ". Konteks sumber: " + correction_context[:5000] +
            ". Token: " + json.dumps(original_words, ensure_ascii=False)
        )
        for correction_provider, correction_model, correction_kind in provider_specs:
            models = (["gemini-3.5-flash-lite", "gemini-3.5-flash"] if correction_kind == "gemini"
                      else (openrouter_free_models if correction_kind == "openrouter" else [correction_model]))
            for attempt_model in models:
                try:
                    print(f"KOREKSI EJAAN COBA: {correction_provider} {attempt_model}")
                    if correction_kind == "gemini":
                        url = "https://generativelanguage.googleapis.com/v1beta/models/" + attempt_model + ":generateContent?key=" + urllib.parse.quote(gemini_key)
                        payload = {"contents":[{"parts":[{"text":correction_prompt}]}],
                                   "generationConfig":{"temperature":0,"responseMimeType":"application/json"}}
                        try:
                            _, body = post_json(url, payload)
                        except urllib.error.HTTPError as gemini_error:
                            if gemini_error.code == 503:
                                print(f"KOREKSI GEMINI HTTP 503: tunggu 5 detik; retry {attempt_model}")
                                time.sleep(5)
                                _, body = post_json(url, payload)
                            else:
                                raise
                        correction_text = json.loads(body)["candidates"][0]["content"]["parts"][0]["text"]
                    else:
                        if correction_kind == "zai":
                            key, url = zai_key, "https://api.z.ai/api/paas/v4/chat/completions"
                            headers = {"Authorization":"Bearer "+key}
                        elif correction_kind == "openrouter":
                            key, url = openrouter_key, "https://openrouter.ai/api/v1/chat/completions"
                            headers = {"Authorization":"Bearer "+key,"HTTP-Referer":"https://github.com/zianrm36-netizen/autoclip-infinity"}
                        else:
                            key, url = openai_key, "https://api.openai.com/v1/chat/completions"
                            headers = {"Authorization":"Bearer "+key}
                        payload = {"model":attempt_model,"messages":[{"role":"user","content":correction_prompt}],
                                   "temperature":0,"response_format":{"type":"json_object"}}
                        if correction_kind == "zai":
                            payload["thinking"] = {"type":"disabled"}
                        _, body = post_json(url, payload, headers)
                        correction_text = json.loads(body)["choices"][0]["message"]["content"]
                    corrected = json.loads(correction_text)
                    corrected_words = corrected.get("words") if isinstance(corrected, dict) else None
                    if not isinstance(corrected_words, list) or not all(isinstance(w, str) for w in corrected_words):
                        raise ValueError("format kata hasil koreksi tidak valid")
                    original_count, corrected_count = len(clip_words), len(corrected_words)
                    print(f"KOREKSI JUMLAH KATA: asli={original_count}; hasil={corrected_count}; selisih={corrected_count-original_count:+d}")
                    aligned_words = [corrected_words[i].strip() if i < corrected_count and corrected_words[i].strip()
                                     else original_words[i] for i in range(original_count)]
                    for word, value in zip(clip_words, aligned_words):
                        word["text"] = value
                    correction_ok = True
                    correction_provider_used = f"{correction_provider} {attempt_model}"
                    print(f"KOREKSI EJAAN BERHASIL: {correction_provider_used}")
                    break
                except urllib.error.HTTPError as error:
                    reason = f"HTTP {error.code}; body(300)={redact_secrets(error.read().decode('utf-8',errors='replace')[:300])}"
                    correction_failures.append(f"{correction_provider} {attempt_model}: {reason}")
                    print(f"KOREKSI EJAAN GAGAL: {correction_provider} {attempt_model}: {reason}")
                except Exception as error:
                    reason = f"{type(error).__name__}: {redact_secrets(error)[:300]}"
                    correction_failures.append(f"{correction_provider} {attempt_model}: {reason}")
                    print(f"KOREKSI EJAAN GAGAL: {correction_provider} {attempt_model}: {reason}")
            if correction_ok:
                break
    else:
        correction_failures.append("audio/transkrip kata kosong; koreksi dilewati")
    if correction_ok:
        correction_reports.append(f"Klip {index}: BERHASIL dari {correction_provider_used}")
    else:
        reason = "; ".join(correction_failures) if correction_failures else "tidak ada provider AI yang tersedia"
        correction_reports.append(f"Klip {index}: GAGAL — {reason}; kata asli dipakai")
        print(f"KOREKSI EJAAN: gagal semua provider: {reason}; memakai kata asli")
    render_source_for_clip = source
    render_start_for_clip, render_end_for_clip = start, end
    clip_duration = end - start
    if os.environ.get("POTONG_DIAM","tidak") == "ya":
        try:
            trimmed_path, remapped_words, trimmed_duration = trim_silence_video(
                source,start,end,clip_words,index
            )
            if trimmed_path:
                render_source_for_clip = trimmed_path
                render_start_for_clip, render_end_for_clip = 0.0, trimmed_duration
                clip_words = remapped_words
                clip_duration = trimmed_duration
        except Exception as silence_error:
            print(f"POTONG DIAM fallback klip {index}: {type(silence_error).__name__}; timeline asli dipakai")
    for word in clip_words[:10]:
        print(f"WHISPER_WORD: {word['text']!r} {float(word['start']):.3f}-{float(word['end']):.3f}s")
    clip_ass = output / f"subtitle-karaoke-{index:02d}.ass"
    # write_ass renders fixed groups of at most 3 words. Enforce a
    # strict gap at every group boundary to prevent simultaneous groups.
    clip_words = sorted(clip_words,key=lambda w:(float(w.get("start",0)),float(w.get("end",0))))
    subtitle_words = []
    previous_end = 0.0
    group_size = 3
    for wi,word in enumerate(clip_words):
        original_start = max(0.0,float(word.get("start",0)))
        original_end = max(original_start+0.06,float(word.get("end",original_start+0.06)))
        next_start = (max(0.0,float(clip_words[wi+1].get("start",original_end)))
                      if wi+1 < len(clip_words) else original_end)
        word_start = max(original_start,previous_end+0.01)
        if next_start <= word_start+0.05:
            print(f"SUBTITLE overlap dibuang klip {index}: {word.get('text','')!r}")
            continue
        word_end = min(original_end,next_start-0.01)
        # Reserve one frame between group N and N+1; final ASS timing uses source FPS.
        if (len(subtitle_words) % group_size == group_size-1 and wi+1 < len(clip_words)):
            next_group_start = max(0.0,float(clip_words[wi+1].get("start",word_end)))
            word_end = min(word_end,next_group_start-0.04)
        if word_end <= word_start+0.05:
            print(f"SUBTITLE durasi terlalu pendek klip {index}: {word.get('text','')!r}")
            continue
        subtitle_words.append({**word,"start":word_start,"end":word_end})
        previous_end = word_end
    clip_words = subtitle_words
    write_ass(clip_words, clip_ass)
    print(f"KARAOKE_WORD_EVENTS clip_{index:02d}: {len(clip_words)}")
    # Select a layout from face evidence; every detection failure falls back to center crop.
    face_data, face_reason = [], "deteksi belum dijalankan"
    requested_layout = os.environ.get("LAYOUT", "auto")
    chosen_layout = requested_layout
    try:
        face_data,face_reason=detect_faces(source,start,end-start,clip_words)
        face_list=face_data.get("faces",[]) if isinstance(face_data,dict) else face_data
        if requested_layout=="auto":
            chosen_layout="fokus_wajah"
            layout_reason="speaker-aware crop; track mulut + energi audio; pan 0,3s" if face_list else "wajah tidak terdeteksi; center-crop zoom fallback"
        elif requested_layout=="fokus_wajah" and not face_list:
            chosen_layout="fokus_wajah"; layout_reason="wajah tidak ditemukan; center-crop zoom fallback tetap aktif"
        elif requested_layout=="split":
            if len(face_list)<2:
                chosen_layout="fokus_wajah"; layout_reason="dua wajah tidak terdeteksi; fallback crop tengah/satu wajah"
            else:
                chosen_layout="split"; layout_reason="dua wajah terdeteksi; dua panel"
        else: layout_reason=face_reason
    except Exception as layout_error:
        chosen_layout = "fit_penuh" if requested_layout=="fit_penuh" else "fokus_wajah"
        full_trace=traceback.format_exc()
        face_data={"samples":[],"faces":[],"shots":[0.0],"error":str(layout_error),
                   "stats":{"frames_read":0,"frames_with_faces":0,"average_face_position":None}}
        print(f"FACE DETECTION ERROR klip {index}: {type(layout_error).__name__}: {layout_error}")
        print("FACE DETECTION TRACEBACK LENGKAP:\n"+full_trace)
        error_summary=re.sub(r"\s+"," ",redact_secrets(layout_error)).strip()
        layout_reason=f"deteksi wajah gagal: {type(layout_error).__name__}: {error_summary}"
    print(f"LAYOUT klip {index}: {chosen_layout} — {layout_reason}")
    # AI-generated B-roll plan: concrete, searchable moments only; zero is valid.
    broll_plan, broll_assets, graphics = [], [], []
    broll_reason = "AI tidak memilih momen"
    broll_keywords_tried = []
    if os.environ.get("BROLL", "ya") == "ya":
        try:
            bprompt = (
                "Pilih maksimal 3 momen konkret yang bisa divisualkan dengan stock footage. Beri skor_relevansi 0-100; hanya pilih momen dengan skor minimal 80. "
                "Keyword wajib harfiah sesuai isi ucapan, bukan metafora/analogi visual. "
                "Dilarang balloon, model, building, abstract, concept. "
                "Jangan gunakan moving, running, speeding, walking sebagai keyword tunggal. "
                "Jangan pilih 3 detik pertama, momen abstrak, metafora, atau keyword samar. "
                "Target 2-3 sisipan pada klip 30 detik, maksimal 3. Jarak antar momen minimal 8 detik. "
                "Durasi sisipan tepat 3 detik. Jangan mengarang timestamp; sebutkan kata pemicu persis dari transkrip. "
                "Balas JSON {\"moments\":[{\"kata_pemicu\":\"kata persis dari transkrip\","
                "\"kata_kunci\":\"2-3 English words\",\"alasan\":\"Bahasa Indonesia\"}]}. "
                "Kata pemicu wajib muncul persis di transkrip dan kode akan menentukan timestamp-nya. "
                "Hook: " + hook + ". Bukti transkrip: " +
                json.dumps([w["text"] for w in clip_words],ensure_ascii=False)
            )
            raw_plan = broll_ai_json(bprompt)
            proposed = raw_plan.get("moments",[]) if isinstance(raw_plan,dict) else []
            aligned = []
            for moment in proposed:
                try:
                    trigger = str(moment["kata_pemicu"]).strip()
                    q = str(moment["kata_kunci"]).strip()
                    trigger_norm = re.sub(r"[^\w]+","",trigger.casefold())
                    matches = [w for w in clip_words
                               if re.sub(r"[^\w]+","",str(w.get("text","")).casefold()) == trigger_norm]
                    if not trigger_norm or not matches:
                        print(f"B-ROLL ditolak klip {index} {q}: kata pemicu '{trigger}' tidak ditemukan di transkrip")
                        continue
                    relevance = int(moment.get("skor_relevansi", 0))
                    if relevance < 80:
                        print(f"B-ROLL ditolak klip {index} {q}: relevansi {relevance}/100 di bawah 80")
                        continue
                    if not (2 <= len(q.split()) <= 3):
                        continue
                    q_terms={x.casefold() for x in re.findall(r"[A-Za-z0-9]+",q)}
                    banned_terms={"balloon","model","building","abstract","concept"}
                    if q_terms & banned_terms:
                        print(f"B-ROLL keyword ditolak klip {index}: {sorted(q_terms & banned_terms)}")
                        continue
                    aligned.append((float(matches[0]["start"]),moment,trigger,q))
                except Exception:
                    continue
            last_broll = -100.0
            used_footage = set()
            for t,moment,trigger,q in sorted(aligned,key=lambda item:item[0]):
                if len(broll_plan) >= 3:
                    break
                try:
                    if not (3.0 <= t <= clip_duration-3.0) or t-last_broll < 8.0 or (len(broll_plan)+1)*3.0 > clip_duration*0.20:
                        continue
                    if any(x["kata_kunci"].lower()==q.lower() for x in broll_plan):
                        continue
                    broll_keywords_tried.append(q)
                    print(f"B-ROLL PIXABAY SEARCH klip {index}: keyword='{q}'")
                    url, page, footage_duration, pixabay_tags = pixabay_search(q)
                    if not url:
                        broll_reason = f"Pixabay tidak menemukan footage untuk: {q}"
                        print(f"B-ROLL fallback klip {index}: {broll_reason}")
                        continue
                    if url in used_footage:
                        print(f"B-ROLL fallback klip {index} {q}: footage duplikat dilewati")
                        continue
                    used_footage.add(url)
                    entry = {"detik_mulai":round(t,2),"kata_kunci":q,"skor_relevansi":int(moment.get("skor_relevansi",0)),
                             "kata_pemicu":trigger,"alasan":str(moment.get("alasan","")),
                             "url":url,"pageURL":page,"footage_duration":footage_duration,"pixabay_tags":pixabay_tags}
                    broll_plan.append(entry); last_broll=t
                    broll_reason = "berhasil"
                except Exception as berror:
                    broll_reason = f"gagal mencari footage untuk '{q}': {type(berror).__name__}: {redact_secrets(berror)}"
                    print(f"B-ROLL fallback klip {index}: {broll_reason}")
            if not broll_plan and not broll_keywords_tried:
                broll_reason = "AI tidak memilih momen yang lolos validasi transkrip/timestamp"
        except Exception as berror:
            broll_reason = f"perencanaan AI gagal: {type(berror).__name__}: {redact_secrets(berror)}"
            print(f"B-ROLL fallback klip {index}: {broll_reason}")
            broll_plan = []
    else:
        broll_reason = "fitur B-roll dinonaktifkan oleh input workflow"
    # AI identifies up to two important numeric/key-term moments.
    try:
        gprompt = (
            "Tandai maksimal 2 momen angka penting atau istilah kunci dari transkrip klip. "
            "Jangan mengarang. Balas JSON {\"items\":[{\"detik_mulai\":angka_detik_relatif,"
            "\"teks\":\"singkat\",\"alasan\":\"\"}]}. Rentang 3 sampai "
            + str(round(clip_duration,2)) + " detik. Hindari 3 detik pertama."
        )
        graw = ai_json(gprompt)
        spoken_text = " ".join(str(w.get("text","")) for w in clip_words).casefold()
        generic_graphics = {"momen kunci","kata kunci","poin penting","hal penting",
                            "informasi penting","highlight","key moment","key point",
                            "momen penting","inti pembahasan"}
        graphics = []
        for item in graw.get("items",[]):
            if not isinstance(item,dict):
                continue
            graphic_text = re.sub(r"\s+"," ",str(item.get("teks",""))).strip()
            normalized_graphic = graphic_text.casefold()
            if (not graphic_text or normalized_graphic in generic_graphics
                    or not re.search(r"\d",graphic_text)
                       and normalized_graphic not in spoken_text):
                print(f"GRAFIK INFO dilewati klip {index}: teks tidak spesifik/ tidak muncul dalam ucapan")
                continue
            if 3 <= float(item.get("detik_mulai",-1)) <= clip_duration-2:
                graphics.append(item)
            if len(graphics) >= 2:
                break
    except Exception as gerror:
        print(f"GRAFIK INFO fallback klip {index}: {type(gerror).__name__}")
        graphics = []
    # Caption generation is optional; keep a deterministic fallback if the AI is unavailable.
    try:
        cprompt = (
            "Buat caption media sosial 2-3 kalimat Bahasa Indonesia dan tepat 5 hashtag. "
            "Balas JSON {\"caption\":\"...\",\"hashtags\":[\"#...\",...]}. "
            "Judul: " + hook + ". Isi klip: " +
            json.dumps([w["text"] for w in clip_words],ensure_ascii=False)
        )
        cap = ai_json(cprompt)
        caption = str(cap.get("caption","")).strip()
        hashtags = cap.get("hashtags",[])
        if not caption or not isinstance(hashtags,list) or len(hashtags)!=5:
            raise ValueError("format caption tidak valid")
    except Exception as cap_error:
        caption = "Simak pembahasan lengkap dalam klip ini."
        hashtags = ["#edukasi","#informasi","#fakta","#shortvideo","#indonesia"]
        print(f"CAPTION fallback klip {index}: {type(cap_error).__name__}")
    try:
        caption_text = (
            "Judul hook: " + hook + "\n\nCaption:\n" + caption +
            "\n\nHashtag:\n" + " ".join(str(x) for x in hashtags) +
            "\n\nSumber: " + video_title + " " + os.environ.get("VIDEO_URL","")
        )
        (output / f"caption-klip-{index}.txt").write_text(caption_text,encoding="utf-8")
    except Exception as caption_file_error:
        print(f"CAPTION file fallback klip {index}: {type(caption_file_error).__name__}; proses klip tetap dilanjutkan")
    try:
        ok, error, installed_broll = render_with_extras(
            render_source_for_clip,render_start_for_clip,render_end_for_clip,target,clip_ass,hook,chosen_layout,face_data,broll_plan,graphics,index,clip_words
        )
    except Exception as extras_error:
        print(f"FITUR TAMBAHAN fallback klip {index}: {type(extras_error).__name__}; render dasar tanpa B-roll/grafik/layout tambahan")
        try:
            ok, error = render_clip(
                render_source_for_clip,render_start_for_clip,render_end_for_clip,target,
                video_filter="scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280",
                subtitle_path=clip_ass
            )
        except Exception as render_error:
            ok, error = False, f"{type(render_error).__name__}: {redact_secrets(render_error)}"
        installed_broll = []
    if ok:
        try:
            finalize_clip_encoding(target)
        except Exception as encode_error:
            ok=False
            error=f"final encoding gagal: {type(encode_error).__name__}: {redact_secrets(encode_error)}"
            print(f"FINAL ENCODE ERROR klip {index}: {error}; klip ditandai gagal")
    broll_report = [
        {"detik":x["detik_mulai"],"kata_kunci":x["kata_kunci"],"pageURL":x["pageURL"]}
        for x,_,_ in installed_broll
    ]
    print(f"B-ROLL klip {index}: {len(installed_broll)} sisipan")
    results.append({
        "file": filename, "start_seconds": round(start, 2),
        "end_seconds": round(end, 2), "score": score, "evidence": evidence,
        "hook": hook, "title_origin": title_origin, "rendered": bool(ok), "render_error": error,
        "layout": chosen_layout, "layout_reason": layout_reason,
        "face_detection": (face_data.get("stats",{"frames_read":0,"frames_with_faces":0,"average_face_position":None}) if isinstance(face_data,dict) else {"frames_read":0,"frames_with_faces":0,"average_face_position":None}),
        "zoom": (face_data.get("_zoom_report",{"active":False,"punches":0,"max_scale":1.0}) if isinstance(face_data,dict) else {"active":False,"punches":0,"max_scale":1.0}),
        "speaker_segments": (face_data.get("speaker_segments",[]) if isinstance(face_data,dict) else []),
        "crop_switches": (face_data.get("crop_switches",0) if isinstance(face_data,dict) else 0),
        "speaker_warning": (face_data.get("speaker_warning","") if isinstance(face_data,dict) else ""),
        "broll": broll_report, "broll_reason": broll_reason, "video_type": video_profile["type"], "video_type_policy": video_profile["policy"],
        "caption_file": f"caption-klip-{index}.txt"
    })

# QC is informational only: inspect each rendered file and record findings.
qc = []
for item in results:
    path = output / item["file"]
    if not path.is_file():
        qc.append({"file": item["file"], "finding": "File was not rendered", "severity": "error"})
        continue
    probe = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_type,width,height",
        "-of", "json", str(path)
    ], capture_output=True, text=True)
    if probe.returncode:
        qc.append({"file": item["file"], "finding": "ffprobe could not inspect output", "severity": "warning"})
        continue
    metadata = json.loads(probe.stdout)
    streams = metadata.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    findings = []
    if video.get("width") != 720 or video.get("height") != 1280:
        findings.append("Output resolution is not 720x1280")
    if float(metadata.get("format", {}).get("duration", 0)) < 8:
        findings.append("Clip is shorter than 8 seconds")
    qc.append({
        "file": item["file"], "duration_seconds": metadata.get("format", {}).get("duration"),
        "width": video.get("width"), "height": video.get("height"),
        "findings": findings, "status": "REPORT_ONLY"
    })

title_fallback_count=sum(1 for item in results if item.get("title_origin")=="fallback")
title_original_count=max(0,len(results)-title_fallback_count)
score_lines = [
    "SUMBER SKORING: " + scoring_source,
    f"RINGKASAN JUDUL: asli={title_original_count}; fallback={title_fallback_count}",
    "LAPORAN SKOR MOMEN", "==================", ""
]
if provider_failures:
    failure_heading = "RIWAYAT KEGAGALAN PROVIDER SEBELUM BERHASIL:" if selected else "SKORING GAGAL SEMUA PROVIDER:"
    score_lines.extend([failure_heading, *["- " + item for item in provider_failures], ""])
if correction_reports:
    score_lines.extend(["LAPORAN KOREKSI EJAAN:", *["- " + item for item in correction_reports], ""])
if broll_provider_reports:
    score_lines.extend(["RIWAYAT PROVIDER PERENCANAAN B-ROLL:", *["- " + item for item in broll_provider_reports], ""])
for rank, item in enumerate(sorted(results, key=lambda x: x.get("score", 0), reverse=True), 1):
    score_lines.extend([
        f"Peringkat: {rank}", f"File: {item['file']}", f"Skor: {item.get('score', 0)}",
        f"Alasan: {item.get('evidence', '')}", f"Judul hook: {item.get('hook', '')}",
        f"Jenis video: {item.get('video_type', video_profile['type'])} — {item.get('video_type_policy', video_profile['policy'])}",
        f"Waktu: {item['start_seconds']:.2f}s - {item['end_seconds']:.2f}s",
        f"Layout: {item.get('layout','tidak diketahui')} — {item.get('layout_reason','')}",
        f"Deteksi wajah: frame terbaca={item.get('face_detection',{}).get('frames_read',0)}; frame ada wajah={item.get('face_detection',{}).get('frames_with_faces',0)}; posisi rata-rata={item.get('face_detection',{}).get('average_face_position')}",
        f"Status judul: {item.get('title_origin','asli')}",
        f"Zoom aktif: {item.get('zoom',{}).get('active',False)} | punch-in: {item.get('zoom',{}).get('punches',0)} | skala maksimal: {item.get('zoom',{}).get('max_scale',1.0):.2f}x",
        f"Perpindahan crop: {item.get('crop_switches',0)} kali",
        "Segmen pembicara: " + ("; ".join(f"{s['start']:.1f}-{s['end']:.1f}s track {s['track']} x={s['x']}" for s in item.get("speaker_segments",[])) if item.get("speaker_segments") else "tidak tersedia"),
        ("PERINGATAN PEMBICARA: " + item.get("speaker_warning","")) if item.get("speaker_warning") else "",
        "B-roll: " + ("; ".join(f"{b['detik']}s | {b['kata_kunci']} | {b['pageURL']}" for b in item.get('broll',[])) if item.get('broll') else "tidak ada (" + str(item.get("broll_reason","alasan tidak tersedia")) + ")"), ""
    ])
score_report_path=output/"laporan-skor.txt"
score_report_path.write_text("\n".join(score_lines)+"\n",encoding="utf-8")

# Keep the artifact allowlist intentionally narrow: only final klip-*.mp4 and score report.
upload_dir=Path("upload")
if upload_dir.exists():
    shutil.rmtree(upload_dir)
upload_dir.mkdir(parents=True,exist_ok=True)
upload_clips=[]
for item in results:
    clip_path=output/item["file"]
    if item.get("rendered") and clip_path.is_file() and clip_path.name.startswith("klip-") and clip_path.suffix==".mp4":
        upload_clips.append(clip_path)
clip_size_lines=[]
for clip_path in upload_clips:
    clip_size=clip_path.stat().st_size
    print(f"UPLOAD SIZE: {clip_path.name} = {clip_size} bytes ({clip_size/1024/1024:.2f} MiB)")
    clip_size_lines.append(f"Ukuran {clip_path.name}: {clip_size} bytes ({clip_size/1024/1024:.2f} MiB)")
base_report=score_report_path.read_text(encoding="utf-8").rstrip()+"\n"
size_section="\nUKURAN FILE FINAL:\n"+"\n".join(clip_size_lines)+"\n"
total_bytes=sum(p.stat().st_size for p in upload_clips)
# Iterate because the total-size line itself contributes to the report's final size.
total_line=""
for _ in range(4):
    candidate_text=base_report+size_section+f"Total folder upload/: {total_bytes} bytes ({total_bytes/1024/1024:.2f} MiB)\n"
    next_total=sum(p.stat().st_size for p in upload_clips)+len(candidate_text.encode("utf-8"))
    if next_total==total_bytes:
        break
    total_bytes=next_total
total_line=f"Total folder upload/: {total_bytes} bytes ({total_bytes/1024/1024:.2f} MiB)"
score_report_path.write_text(base_report+size_section+total_line+"\n",encoding="utf-8")
for clip_path in upload_clips:
    shutil.copy2(clip_path,upload_dir/clip_path.name)
shutil.copy2(score_report_path,upload_dir/score_report_path.name)
actual_upload_bytes=sum(p.stat().st_size for p in upload_dir.iterdir() if p.is_file())
print(f"UPLOAD FOLDER SIZE: {actual_upload_bytes} bytes ({actual_upload_bytes/1024/1024:.2f} MiB); files={len(list(upload_dir.iterdir()))}")
if actual_upload_bytes!=total_bytes:
    print(f"UPLOAD SIZE NOTE: measured total differs from report estimate ({actual_upload_bytes} vs {total_bytes} bytes)")

report = {
    "source": str(source), "requested_clips": wanted,
    "rendered_files": sum(1 for x in results if x["rendered"]),
    "source_duration_seconds": round(duration, 2),
    "transcript_segments": len(parsed),
    "harp_candidate_count": len(harp_candidates),
    "elapsed_seconds": round(time.monotonic() - started, 2),
    "clips": results, "qc_report_only": qc
}
(output / "LAPORAN-QC.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
print(json.dumps(report, indent=2, ensure_ascii=False))
if not any(x["rendered"] for x in results):
    raise SystemExit("Tidak ada klip yang berhasil dirender.")
