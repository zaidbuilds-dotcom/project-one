"""Run: python diagnose_nvidia.py
Tries each NVIDIA model in config.json with a tiny task and 3 settings, and shows what really happens:
how long until the first byte, how much it THINKS vs ANSWERS, and any error. Send me the output."""
import os
 
from llm_factory import PROVIDER_URLS, _stream_chat, load_config
 
TASK = 'Reply with ONLY this JSON, filled in: {"dish": "name of one Italian dish", "price": 12}'
VARIANTS = [("plain", {}),
            ("thinking off (kwarg 1)", {"chat_template_kwargs": {"thinking": False}}),
            ("thinking off (kwarg 2)", {"chat_template_kwargs": {"enable_thinking": False}})]
 
 
def main():
    key, models = os.getenv("NVIDIA_API_KEY"), []
    for a in load_config().values():
        if isinstance(a, dict):
            for c in [a] + a.get("fallbacks", []):
                if c.get("provider") == "nvidia" and c["model"] not in models:
                    models.append(c["model"])
    for m in models:
        print(f"\n== {m}")
        for name, extra in VARIANTS:
            st = {}
            body = {"model": m, "messages": [{"role": "user", "content": TASK}], "max_tokens": 4000, "stream": True, **extra}
            try:
                out = _stream_chat(PROVIDER_URLS["nvidia"] + "/chat/completions", key, body, 120, 300, None, m, st)
                res = f"OK  answer={out.strip()[:50]!r}"
            except Exception as e:
                res = f"FAIL {str(e)[:90]}"
            fb = f"{st['first_byte']:.1f}s" if st.get("first_byte") else "-"
            print(f"  {name:24} first byte {fb:>6} | answer {st.get('chars', 0):>4} chars | thinking {st.get('think', 0):>5} chars | {res}")
 
 
if __name__ == "__main__":
    main()
 