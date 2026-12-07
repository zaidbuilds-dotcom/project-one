"""Shared LLM access + live event log for Project ONE.
 
Every agent calls llm_call(); the groq/gemini branching lives here only.
Every status change is appended to events.jsonl, which the dashboard streams.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
 
from dotenv import load_dotenv
 
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
 
CONFIG_PATH = BASE_DIR / "config.json"
EVENTS_PATH = BASE_DIR / "events.jsonl"
 
_lock = threading.Lock()
_clients = {}
 
 
def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)
 
 
def get_models():
    return {_canon(k): v["model"] for k, v in load_config().items() if not k.startswith("_")}
 
 
def _canon(name):
    return name[:-6] if name.endswith("_agent") else name
 
 
# ---------------- live events (dashboard + terminal share this) ----------------
def _write_event(ev):
    ev["t"] = datetime.now().strftime("%H:%M:%S")
    with _lock:
        with open(EVENTS_PATH, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(ev) + "\n")
 
 
def update_status(agent_name, status, task, progress=None):
    """status: working | active | idle | error. Agent names may end in _agent."""
    ev = {"kind": "agent", "agent": _canon(agent_name), "status": status, "task": task}
    if progress is not None:
        ev["progress"] = progress
    _write_event(ev)
 
 
def emit_data(kind, **payload):
    """Sends a structured event (for example the design concepts) to the dashboard."""
    _write_event({"kind": kind, "agent": "all", "status": "data", "task": "", **payload})
 
 
def mark_start():
    _write_event({"kind": "start", "agent": "all", "status": "start", "task": "New project started"})
 
 
# ---------------- LLM calls ----------------
def _client(provider, key_env):
    key = os.getenv(key_env)
    if not key:
        raise RuntimeError(f"Missing {key_env} in .env")
    ck = (provider, key_env)
    if ck not in _clients:
        if provider == "groq":
            from groq import Groq
            _clients[ck] = Groq(api_key=key, timeout=300)
        elif provider == "gemini":
            from google import genai
            try:
                from google.genai import types
                _clients[ck] = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=300_000))
            except Exception:
                _clients[ck] = genai.Client(api_key=key)
        else:
            raise ValueError(f"Unknown provider: {provider}")
    return _clients[ck]
 
 
PROVIDER_URLS = {  # any OpenAI-compatible provider: add one line here (or "base_url" in config.json)
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "mistral": "https://api.mistral.ai/v1",
    "cerebras": "https://api.cerebras.ai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
 
 
HEARTBEAT = 20     # seconds between "still working" messages
RETRY_DELAY = 5    # pause before retrying a transient network error
DEFAULT_THINK_SECONDS = 120  # a model that has thought this long without writing is dropped
COOLDOWN = 300     # a dead/overloaded model is skipped for 5 minutes
_DEAD = {}
_NV_SEM = threading.Semaphore(2)     # NVIDIA's free tier dislikes many parallel requests
_OTHER_SEM = threading.Semaphore(8)  # shared concurrency limit for other OpenAI-compat providers
 
 
def _strip_think(text):
    """Remove <think>...</think> blocks (or unclosed leading thinking) from any provider output."""
    if not text:
        return ""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    if "</think>" in text and "<think>" not in text:
        text = text.split("</think>", 1)[1]
    return text.strip()
 
 
OFFLINE = ("getaddrinfo", "Connection error", "name resolution", "Network is unreachable", "No route to host")
OFFLINE_POLL, OFFLINE_MAX = 10, 900
 
 
def _online():
    import socket
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=4).close()
        return True
    except OSError:
        return False
 
 
def _wait_online(agent):
    start = time.time()
    while not _online():
        waited = int(time.time() - start)
        if waited > OFFLINE_MAX:
            raise RuntimeError("no internet connection for 15 minutes")
        print(f"[llm] {agent}: no internet - waiting for the connection ({waited}s)...")
        update_status(_agent_of(agent), "working", f"{agent}: waiting for the internet connection ({waited}s)")
        time.sleep(OFFLINE_POLL)
    print(f"[llm] {agent}: internet is back, continuing")
 
 
def _agent_of(tag):
    return (tag or "").split("_")[0]
 
 
def _stream_chat(url, key, body, idle_timeout, total_timeout, tag=None, model="", stats=None, think_limit=None):
    """Streams the answer. Shows progress while waiting. A silent (dead) model fails after idle_timeout."""
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "Accept": "text/event-stream"})
    start = time.time()
    st = stats if stats is not None else {}
    st.update(chars=0, think=0, finish=None, first_byte=None)
    parts, stop = [], threading.Event()
 
    def beat():
        while not stop.wait(HEARTBEAT):
            secs = int(time.time() - start)
            msg = f"{model.split('/')[-1]} is working ({secs}s): {st['chars']} chars written, {st['think']} chars of thinking"
            print(f"[llm] {tag}: {msg}")
            if tag:
                update_status(_agent_of(tag), "working", f"{tag}: {msg}")
 
    threading.Thread(target=beat, daemon=True).start()
    try:
        with urllib.request.urlopen(req, timeout=idle_timeout) as resp:
            st["first_byte"] = time.time() - start
            if "json" in resp.headers.get("Content-Type", ""):  # server ignored streaming
                msg = json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]
                return msg.get("content") or ""
            for raw in resp:
                if time.time() - start > total_timeout:
                    raise RuntimeError("timed out: took too long")
                if think_limit and st["chars"] == 0 and time.time() - start > think_limit:
                    raise RuntimeError(f"timed out: still thinking after {int(think_limit)}s with no answer")
                line = raw.decode("utf-8", "ignore").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                for ch in chunk.get("choices", []):
                    d = ch.get("delta") or {}
                    piece = d.get("content") or ""
                    parts.append(piece)
                    st["chars"] += len(piece)
                    st["think"] += len(d.get("reasoning_content") or d.get("reasoning") or "")
                    st["finish"] = ch.get("finish_reason") or st["finish"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:200]}")
    finally:
        stop.set()
    text = "".join(parts)
    if not text.strip() and st["think"]:
        raise RuntimeError(f"model only produced thinking ({st['think']} chars) and no answer (finish={st['finish']})")
    return text
 
 
def _openai_compat(cfg, system, messages, max_tokens, json_mode, tag=None):
    key = os.getenv(cfg["api_key_env"])
    base = cfg.get("base_url") or PROVIDER_URLS.get(cfg["provider"])
    if not key:
        raise RuntimeError(f"Missing {cfg['api_key_env']} in .env")
    if not base:
        raise ValueError(f"Unknown provider: {cfg['provider']}")
    if json_mode:
        system = (system or "") + "\nRespond with valid JSON only."
    msgs = ([{"role": "system", "content": system}] if system else []) + messages
    url = base.rstrip("/") + "/chat/completions"
    idle, total = cfg.get("timeout", 90), cfg.get("total_timeout", 360)
    limit = min(max_tokens, cfg.get("max_output", max_tokens))
 
    def go(tokens):
        body = {"model": cfg["model"], "messages": msgs, "max_tokens": tokens, "stream": True,
                **cfg.get("extra_body", {})}
        gate = _NV_SEM if cfg["provider"] == "nvidia" else _OTHER_SEM
        with gate:
            return _stream_chat(url, key, body, idle, total, tag, cfg["model"], None, cfg.get("max_think_seconds", DEFAULT_THINK_SECONDS))
 
    try:
        text = go(limit)
    except RuntimeError as e:
        if "HTTP 400" in str(e) and "token" in str(e).lower() and limit > 8192:
            text = go(8192)
        else:
            raise
    return _strip_think(text)
 
 
def _call_once(cfg, system, messages, max_tokens, json_mode, tag=None):
    provider, model = cfg["provider"], cfg["model"]
    if messages and messages[0]["role"] != "user":
        messages = [{"role": "user", "content": "(conversation started)"}] + messages
 
    if provider == "groq":
        client = _client(provider, cfg["api_key_env"])
        msgs = ([{"role": "system", "content": system}] if system else []) + messages
        kwargs = dict(model=model, messages=msgs, max_tokens=max_tokens)
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if "gpt-oss" in model:
            kwargs["reasoning_effort"] = "low"  # keep thinking from eating the token budget
        try:
            r = client.chat.completions.create(**kwargs)
        except Exception as e:
            if "reasoning" not in str(e).lower() and not isinstance(e, TypeError):
                raise
            kwargs.pop("reasoning_effort", None)
            r = client.chat.completions.create(**kwargs)
        return r.choices[0].message.content
 
    if provider == "gemini":
        client = _client(provider, cfg["api_key_env"])
        from google.genai import types
        contents = [
            types.Content(role="user" if m["role"] == "user" else "model",
                          parts=[types.Part(text=m["content"])])
            for m in messages
        ]
        config = types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=max_tokens,
            response_mime_type="application/json" if json_mode else None,
        )
        return client.models.generate_content(model=model, contents=contents, config=config).text
 
    return _openai_compat(cfg, system, messages, max_tokens, json_mode, tag)
 
 
def llm_call(agent, prompt=None, *, system=None, messages=None, max_tokens=4000, json_mode=False):
    """One entry point for every agent. Tries the agent's model, then each entry in its "fallbacks" list."""
    primary = load_config()[agent]
    chain = [primary] + list(primary.get("fallbacks", []))
    if messages is None:
        messages = [{"role": "user", "content": prompt}]
 
    last = None
    for c in chain:
        label = f"{c['provider']}/{c['model']}"
        mk = (c["provider"], c["model"])
        if time.time() - _DEAD.get(mk, 0) < COOLDOWN:
            print(f"[llm] {agent}: skipping {label} (it did not respond a moment ago)")
            continue
        if not os.getenv(c["api_key_env"]):
            print(f"[llm] {agent}: skipping {label} (no {c['api_key_env']} in .env)")
            continue
        try:
            tries = 0
            while True:
                began = time.time()
                try:
                    text = _call_once(c, system, messages, max_tokens, json_mode, agent)
                    break
                except Exception as e:
                    msg = str(e)
                    if any(k in msg for k in OFFLINE) and not _online():
                        _wait_online(agent)  # a dead connection is not the model's fault: wait, then try again
                        continue
                    transient = any(k in msg for k in ("10054", "reset", "HTTP 502", "HTTP 503", "HTTP 504",
                                                       "HTTP 429", "RemoteDisconnected", "EOF"))
                    tries += 1
                    if tries == 1 and transient and time.time() - began < 45:  # only quick failures are retried
                        print(f"[llm] {agent}: {label} hiccup ({msg[:60]}) - retrying once")
                        time.sleep(RETRY_DELAY)
                        continue
                    raise
            if text and _strip_think(text):
                print(f"[llm] {agent} answered by {label}")
                return _strip_think(text)
            last = RuntimeError("empty response")
        except Exception as e:
            last = e
            err_s = str(e)
            if any(k in err_s for k in ("timed out", "only produced thinking", "HTTP 503", "HTTP 429", "HTTP 402", "HTTP 404", "HTTP 401")):
                _DEAD[mk] = time.time()
        print(f"[llm] {agent}: {label} failed ({last}) - trying the next one")
    raise RuntimeError(f"{agent}: every model in its list failed ({last})")
 
 
def llm_call_until(agent, prompt, is_done, *, max_tokens=16000, max_parts=4):
    """For long files: if the answer is cut off (is_done is False), ask the model to continue and stitch the parts."""
    code = extract_code(llm_call(agent, prompt, max_tokens=max_tokens))
    for _ in range(max_parts):
        if is_done(code):
            return code
        print(f"[llm] {agent}: answer was cut off, asking the model to continue...")
        ask = ("Your answer was cut off. Continue it. First repeat the last 3 lines you wrote exactly, "
               "then keep going until the file is complete. Output only code: no markdown fences, no explanation.")
        more = extract_code(llm_call(agent, messages=[{"role": "user", "content": prompt},
                                                      {"role": "assistant", "content": code},
                                                      {"role": "user", "content": ask}],
                                     max_tokens=max_tokens))
        for n in range(min(400, len(code), len(more)), 15, -1):  # drop the repeated overlap
            if code.endswith(more[:n]):
                more = more[n:]
                break
        else:
            more = "\n" + more
        code += more
    return code
 
 
def extract_code(text):
    """Pull code out of a ```fence``` if the model used one, otherwise return the text."""
    blocks = re.findall(r"```[a-zA-Z0-9_+-]*[ \t]*\r?\n(.*?)```", text, re.S)
    if blocks:
        return max(blocks, key=len).strip()
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
    return text.replace("```", "").strip()
 