"""Run: python check_models.py   -> tests every model in config.json and lists NVIDIA's catalog."""
import os
import time
 
from llm_factory import PROVIDER_URLS, _call_once, load_config
 
 
def main():
    seen = set()
    for agent, a in load_config().items():
        if agent.startswith("_"):
            continue
        for c in [a] + a.get("fallbacks", []):
            key = (c["provider"], c["model"])
            if key in seen:
                continue
            seen.add(key)
            label = f"{c['provider']}/{c['model']}"
            if not os.getenv(c["api_key_env"]):
                print(f"SKIP  {label}  (no {c['api_key_env']} in .env)")
                continue
            t = time.time()
            try:
                out = _call_once(c, None, [{"role": "user", "content": "Reply with one word: ready"}], 300, False)
                print(f"OK    {label}  {time.time() - t:.1f}s  -> {(out or '').strip()[:30]!r}")
            except Exception as e:
                print(f"FAIL  {label}  {str(e)[:150]}")
 
    key = os.getenv("NVIDIA_API_KEY")
    if key:
        import json
        import urllib.request
        try:
            req = urllib.request.Request(PROVIDER_URLS["nvidia"] + "/models", headers={"Authorization": f"Bearer {key}"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                ids = sorted(m["id"] for m in json.loads(resp.read())["data"])
            want = ("kimi", "glm", "qwen", "deepseek", "nemotron", "minimax", "mistral")
            print("\nNVIDIA models you can put in config.json:")
            for i in ids:
                if any(w in i.lower() for w in want):
                    print("  ", i)
        except Exception as e:
            print(f"\n(could not list the NVIDIA catalog: {e})")
 
 
if __name__ == "__main__":
    main()
 