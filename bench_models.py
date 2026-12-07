"""Run: python bench_models.py
Gives every candidate model the SAME website-design task at the same time. Each result is printed the moment that
model finishes, with a live status line every 30 seconds. Pages are saved to ../ProjectONE-Bench/<model>.html so you
can open them and judge the real quality with your own eyes. It gives up after 15 minutes."""
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
 
from llm_factory import BASE_DIR, PROVIDER_URLS, _call_once, extract_code, load_config
 
TASK = """Design ONE self-contained HTML file (inline CSS and JS) for a premium Italian restaurant called "Real Italia".
Sections: sticky nav, animated hero, menu with category tabs, photo-style gallery built from CSS/SVG (no external images),
table booking form, testimonials, footer. Modern, elegant, rustic-wood palette with red accents, smooth scroll-reveal
animations, hover effects, fully responsive. Keep it under 600 lines and finish with </html>. Output only the code."""
 
OUT = BASE_DIR.parent / "ProjectONE-Bench"
WANT = ("minimax", "mistral-large", "step-", "laguna")  # the models that answered in ping_nvidia.py
SKIP = ("embed", "safety", "guard", "content", "rerank", "-vl", "voice", "parse")
IDLE, TOTAL, DEADLINE = 90, 600, 900
RESULTS, PROGRESS, STARTED = {}, {}, {}
 
 
def nvidia_catalog():
    key = os.getenv("NVIDIA_API_KEY")
    if not key:
        return []
    try:
        req = urllib.request.Request(PROVIDER_URLS["nvidia"] + "/models", headers={"Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            ids = [m["id"] for m in json.loads(r.read())["data"]]
    except Exception as e:
        print(f"(could not list NVIDIA models: {e})")
        return []
    return [{"provider": "nvidia", "model": i, "api_key_env": "NVIDIA_API_KEY"} for i in sorted(ids)
            if any(w in i.lower() for w in WANT) and not any(s in i.lower() for s in SKIP)]
 
 
def candidates():
    seen, out = set(), []
    cfg = load_config()
    extra = [c for a in cfg.values() if isinstance(a, dict) for c in [a] + a.get("fallbacks", [])
             if c.get("provider") in ("groq", "gemini")]
    for c in nvidia_catalog() + extra:
        k = (c["provider"], c["model"])
        if k not in seen:
            seen.add(k)
            out.append(c)
    return out
 
 
def run_one(c):
    label = f"{c['provider']}/{c['model']}"
    STARTED[label] = t0 = time.time()
    if not os.getenv(c["api_key_env"]):
        return label, "no key", None, 0, ""
    try:
        if c["provider"] in ("groq", "gemini"):
            text = _call_once(c, None, [{"role": "user", "content": TASK}], 16000, False)
            return label, None, time.time() - t0, time.time() - t0, text or ""
        base = c.get("base_url") or PROVIDER_URLS[c["provider"]]
        body = {"model": c["model"], "stream": True, "max_tokens": 16000, "messages": [{"role": "user", "content": TASK}]}
        req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {os.getenv(c['api_key_env'])}",
                                              "Content-Type": "application/json"})
        first, parts, n = None, [], 0
        with urllib.request.urlopen(req, timeout=IDLE) as resp:
            for raw in resp:
                if time.time() - t0 > TOTAL:
                    raise RuntimeError("over the time limit")
                line = raw.decode("utf-8", "ignore").strip()
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                try:
                    delta = json.loads(line[5:])["choices"][0].get("delta") or {}
                except (ValueError, KeyError, IndexError):
                    continue
                piece = delta.get("content") or ""
                if piece and first is None:
                    first = time.time() - t0
                parts.append(piece)
                n += len(piece)
                PROGRESS[label] = n
        return label, None, first, time.time() - t0, "".join(parts)
    except urllib.error.HTTPError as e:
        return label, f"HTTP {e.code}", None, time.time() - t0, ""
    except Exception as e:
        return label, str(e)[:40], None, time.time() - t0, ""
 
 
def report(r):
    label, err, first, total, text = r
    code = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    code = extract_code(code) if code.strip() else ""
    done = code.lower().rstrip().endswith("</html>")
    if code:
        (OUT / (re.sub(r"[^A-Za-z0-9._-]", "_", label) + ".html")).write_text(code, encoding="utf-8")
    status = err or ("complete" if done else "CUT OFF")
    f = f"{first:.0f}s" if first else "-"
    print(f"{label[:52]:52} {f:>7} {total:>6.0f}s {len(code) // 1000:>5}KB  {status}", flush=True)
 
 
def main():
    OUT.mkdir(exist_ok=True)
    cands = candidates()
    print(f"Testing {len(cands)} models at the same time. Each result appears as soon as that model finishes.\n")
    print(f"{'MODEL':52} {'FIRST':>7} {'TOTAL':>7} {'SIZE':>7}  RESULT", flush=True)
    for c in cands:
        label = f"{c['provider']}/{c['model']}"
        threading.Thread(target=lambda c=c, l=label: RESULTS.__setitem__(l, run_one(c)), daemon=True).start()
    t0, shown, last = time.time(), set(), time.time()
    while time.time() - t0 < DEADLINE and len(shown) < len(cands):
        for label, r in list(RESULTS.items()):
            if label not in shown:
                shown.add(label)
                report(r)
        if time.time() - last > 30:
            last = time.time()
            run = [f"{l.split('/', 1)[1][:28]} ({time.time() - STARTED.get(l, t0):.0f}s, {PROGRESS.get(l, 0)} chars)"
                   for l in (f"{c['provider']}/{c['model']}" for c in cands) if l not in shown]
            print("  still working: " + "; ".join(run), flush=True)
        time.sleep(2)
    for c in cands:
        label = f"{c['provider']}/{c['model']}"
        if label not in shown:
            print(f"{label[:52]:52} {'-':>7} {time.time() - t0:>6.0f}s {'-':>7}  NO RESULT (gave up after {DEADLINE // 60} min)")
    print(f"\nOpen the .html files in {OUT} in your browser and compare how they look.", flush=True)
    os._exit(0)  # do not wait for any model that is still stuck
 
 
if __name__ == "__main__":
    main()
 