"""Run: python ping_nvidia.py
Sends a tiny request to every chat model your NVIDIA key lists, all at once, and shows which ones answer RIGHT NOW."""
import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
 
from llm_factory import PROVIDER_URLS, _stream_chat
 
SKIP = ("embed", "safety", "guard", "content", "rerank", "parse", "voice", "tts", "asr", "retriev", "clip", "vila", "-vl")
 
 
def models():
    req = urllib.request.Request(PROVIDER_URLS["nvidia"] + "/models", headers={"Authorization": f"Bearer {os.getenv('NVIDIA_API_KEY')}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return sorted(m["id"] for m in json.loads(r.read())["data"] if not any(s in m["id"].lower() for s in SKIP))
 
 
def ping(m):
    st, t = {}, time.time()
    body = {"model": m, "messages": [{"role": "user", "content": "Say: ok"}], "max_tokens": 30, "stream": True}
    try:
        _stream_chat(PROVIDER_URLS["nvidia"] + "/chat/completions", os.getenv("NVIDIA_API_KEY"), body, 45, 60, None, m, st)
        return m, time.time() - t, "ALIVE"
    except Exception as e:
        msg = str(e)
        if "only produced thinking" in msg:
            return m, time.time() - t, "ALIVE (thinks first)"
        return m, time.time() - t, ("NO ANSWER in 45s" if "timed out" in msg else msg[:70])
 
 
if __name__ == "__main__":
    ids = models()
    print(f"Pinging {len(ids)} NVIDIA models (about 1 minute)...\n")
    with ThreadPoolExecutor(max_workers=10) as ex:
        res = list(ex.map(ping, ids))
    for m, secs, status in sorted(res, key=lambda r: (not r[2].startswith("ALIVE"), r[1])):
        print(f"{status:22} {secs:5.1f}s  {m}")
 