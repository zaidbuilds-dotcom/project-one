"""Concept studio: three different design directions, each with a preview photo, for the client to choose from."""
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
 
import creative_director
import frontend_team
from image_factory import generate_image, image_ready
from llm_factory import emit_data
 
ANGLES = [
    ("c1", "Bold and typographic", "Concept direction A: bold, high-contrast and typographic. Giant type is the main graphic and the signature scroll moment is dramatic."),
    ("c2", "Warm and photographic", "Concept direction B: warm, tactile and photographic. Full-bleed photography leads, and the motion is slower and softer."),
    ("c3", "Minimal and precise", "Concept direction C: minimal, architectural and precise. Restrained palette, lots of white space, one elegant signature motion."),
]
 
 
def _hero_image(spec):
    imgs = spec.get("images") or []
    hero = next((s for s in spec["sections"] if s["kind"] == "hero"), None)
    ids = (hero or {}).get("images") or []
    return next((i for i in imgs if i["id"] in ids), imgs[0] if imgs else None)
 
 
def _preview(cid, spec, out_dir):
    pick = _hero_image(spec)
    if not pick or not image_ready():
        return None
    rel = f"concepts/{cid}.jpg"
    try:
        generate_image(f"{pick['prompt']}, professional photography, no text, no watermark, no logos", Path(out_dir) / rel)
        return rel
    except Exception as e:
        print(f"[concepts] preview image skipped: {e}")
        return None
 
 
def _make(cid, label, hint, task, brief, out_dir):
    raw = creative_director.direct(task, brief, hint=hint + " It must look clearly different from the other two directions.", refs=1)
    spec = frontend_team.normalize_spec(creative_director.to_spec(raw))
    return {"id": cid, "label": label, "spec": spec, "image": _preview(cid, spec, out_dir)}
 
 
def propose(task, brief, out_dir):
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = [ex.submit(_make, cid, label, hint, task, brief, out_dir) for cid, label, hint in ANGLES]
        out = []
        for f in futs:
            try:
                out.append(f.result())
            except Exception as e:
                print(f"[concepts] one direction failed: {e}")
    if not out:
        raise RuntimeError("no design direction could be created")
    return out
 
 
def revise(concept, feedback, task, brief, out_dir):
    hint = ("REVISE this concept for the client. Current concept:\n" + json.dumps(concept["spec"], ensure_ascii=False)[:6000]
            + f"\nClient feedback: {feedback}\nOutput the complete revised JSON in the same schema. Keep what the client did not criticise.")
    raw = creative_director.direct(task, brief, hint=hint, refs=1)
    spec = frontend_team.normalize_spec(creative_director.to_spec(raw))
    return {"id": concept["id"], "label": concept["label"] + " (revised)", "spec": spec, "image": _preview(concept["id"], spec, out_dir)}
 
 
def public(items):
    out = []
    for c in items:
        s = c["spec"]
        out.append({"id": c["id"], "label": c["label"], "name": s["brand"].get("name", ""), "tagline": s["brand"].get("tagline", ""),
                    "summary": s.get("style", "")[:230], "motion": str(s.get("signature", ""))[:170],
                    "palette": {k: s["palette"][k] for k in ("primary", "accent", "bg", "text")},
                    "fonts": [s["fonts"]["display"], s["fonts"]["body"]], "image": f"/preview/{c['image']}" if c.get("image") else None})
    return out
 
 
def announce(items):
    emit_data("concepts", items=public(items))
 
 
def adopt(chosen, out_dir):
    """Copies the approved preview photo into assets/ so the site reuses it as its hero image."""
    pick = _hero_image(chosen["spec"])
    src = Path(out_dir) / chosen["image"] if chosen.get("image") else None
    if pick and src and src.exists():
        sid = re.sub(r"[^a-z0-9-]", "", str(pick["id"]).lower()) or "img"
        (Path(out_dir) / "assets").mkdir(parents=True, exist_ok=True)
        shutil.copy(src, Path(out_dir) / "assets" / f"{sid}.jpg")
 