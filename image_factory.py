"""Free image generation through Cloudflare Workers AI (FLUX.1 schnell). Needs two values in .env:
CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN."""
import base64
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
 
import llm_factory  # noqa: F401  (loads .env)
 
MODEL = "@cf/black-forest-labs/flux-1-schnell"
 
 
def image_ready():
    return bool(os.getenv("CLOUDFLARE_API_TOKEN") and os.getenv("CLOUDFLARE_ACCOUNT_ID"))
 
 
def generate_image(prompt, path, steps=6, url=None, retries=2):
    """Generates one image and saves it to `path`. Raises RuntimeError if every attempt fails."""
    token, account = os.getenv("CLOUDFLARE_API_TOKEN"), os.getenv("CLOUDFLARE_ACCOUNT_ID")
    if not url:
        if not (token and account):
            raise RuntimeError("Missing CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNT_ID in .env")
        url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}"
    body = json.dumps({"prompt": prompt[:2000], "steps": steps}).encode("utf-8")
    msg = "unknown error"
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers={
                "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                raw, ctype = r.read(), r.headers.get("Content-Type", "")
            if ctype.startswith("image/"):
                data = raw
            else:
                j = json.loads(raw)
                img = (j.get("result") or {}).get("image") or j.get("image")
                if not img:
                    raise RuntimeError(f"no image in the response: {str(j)[:150]}")
                data = base64.b64decode(img)
            if len(data) < 1024 or not (data.startswith(b"\xff\xd8\xff") or data.startswith(b"\x89PNG") or data[:4] == b"RIFF"):
                raise RuntimeError("invalid or empty image bytes returned")
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(data)
            return Path(path)
        except urllib.error.HTTPError as e:
            msg = f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:150]}"
        except Exception as e:
            msg = str(e)
        if attempt < retries:
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(msg)
 