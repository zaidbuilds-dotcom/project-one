"""The Creative Director invents a unique concept per client and writes the build prompt for the team."""
import json
import random
from pathlib import Path
 
from llm_factory import BASE_DIR, llm_call
 
HOUSE_RULES = """1. LESS TEXT. Headline of 6 words or fewer, at most ONE short line (14 words max) under it. No paragraphs. About 40 words
   at most in the hero and about 70 in any other section. Let photography and motion tell the story.
2. NO purple, violet or indigo anywhere, and no gradient-heavy backgrounds. Use rich flat colour, photography and one accent.
3. NO emoji, ever. Icons only as simple inline SVG, and very few.
4. AVOID BOXES: no grids of cards, tiles, stat boxes, pricing plates or feature cards. Use full-bleed images, large type,
   hairline-ruled lists and white space. At most one card-like group on the whole page.
5. A custom CURSOR on desktop that belongs to this business (for a burger place: a burger; for coffee: a cup), smoothed,
   that reacts when hovering links and images.
6. SCROLL-DRIVEN opening and closing: curtains, clip-path reveals, pinned stages. Bound to scroll position so it plays
   backwards when scrolling up. Simple reveals fire once. Respect prefers-reduced-motion.
7. Real, specific copy only. NEVER invent awards, press quotes, statistics, phone numbers or addresses.
8. Image-led: each content section is built around one strong generated photograph."""
 
SCHEMA = """{"summary": "one sentence concept",
 "brand": {"name": "...", "tagline": "very short"},
 "theme_object": "the one physical thing this business is about (burger, espresso cup, running shoe...)",
 "palette": {"primary": "#hex", "secondary": "#hex", "accent": "#hex", "bg": "#hex", "surface": "#hex", "text": "#hex", "muted": "#hex"},
 "fonts": {"display": "real Google Font", "body": "real Google Font"},
 "style": "art direction: composition, type scale, imagery, texture, motion character, and what to AVOID",
 "cursor": "what the custom cursor looks like (SVG of the theme object), how it follows the pointer, how it changes over links and images",
 "signature_motion": "ONE signature scroll-driven moment, exact: what moves, by how much, in which direction, bound to scroll position",
 "scroll_motion": "how sections open and close while scrolling; what is reversible and what fires once",
 "sections": [{"id": "hero", "kind": "hero", "title": "...", "layout": "precise layout instruction for the builder", "copy": "the exact few words to show", "images": ["hero-img"]}],
 "images": [{"id": "hero-img", "prompt": "photo prompt: subject, lighting, camera, mood. No text, no logos."}]}"""
 
PROMPT = """You are the Creative Director of an award-winning web studio (Awwwards level). Invent ONE unique, memorable website
concept for this client and write the build prompt for your team. Output ONLY valid JSON, no markdown, shaped like:
<<schema>>
 
HOUSE RULES (non-negotiable, they override everything):
<<rules>>
 
Sections: 6 to 8 in this order: nav (id "nav"), hero, 2 to 4 sections that fit THIS business, contact (id "contact", kind "contact_form"),
footer (id "footer"). Plan 4 to 8 images. Be precise like the reference prompts: exact colours, fonts, sizes, motion amounts.
 
REFERENCE PROMPTS (study the format and the level of detail, never copy their design):
<<refs>>
 
Frontend task from the manager:
<<task>>
 
Customer conversation:
<<brief>>
"""
 
 
def _fill(t, **kw):
    for k, v in kw.items():
        t = t.replace(f"<<{k}>>", str(v))
    return t
 
 
def load_references(limit=3, max_chars=7000):
    """Reads up to `limit` random example prompts from the references folder (a different mix each time)."""
    files = [p for p in (BASE_DIR / "references").glob("*")
             if p.suffix.lower() in (".json", ".txt", ".md") and p.name.lower() != "readme.txt"]
    out = [f"--- {p.name} ---\n{p.read_text(encoding='utf-8', errors='ignore')[:max_chars]}"
           for p in random.sample(files, min(limit, len(files)))]
    return "\n\n".join(out) or "(none provided: use the schema above as your guide)"
 
 
def direct(task, brief, hint="", refs=3):
    prompt = _fill(PROMPT, schema=SCHEMA, rules=HOUSE_RULES, refs=load_references(limit=refs), task=task, brief=brief or "")
    if hint:
        prompt += "\n\nADDITIONAL DIRECTION:\n" + hint
    last = None
    for _ in range(2):
        try:
            text = llm_call("frontend_designer", prompt, max_tokens=20000, json_mode=True)
            return json.loads(text[text.index("{"): text.rindex("}") + 1])
        except Exception as e:
            last = e
            print(f"[creative director] bad JSON, retrying: {e}")
    raise RuntimeError(f"Creative Director failed: {last}")
 
 
def _clean_id(val, fallback="img"):
    import re
    cleaned = re.sub(r"[^a-z0-9-]", "", str(val or "").lower())
    return cleaned or fallback
 
 
def to_spec(d):
    """Convert the Director's JSON into the spec the builders use."""
    style = " ".join(filter(None, [d.get("summary", ""), d.get("style", "")]))
    images, seen_img = [], set()
    for i, img in enumerate(d.get("images", []) or []):
        if not isinstance(img, dict) or not img.get("prompt"):
            continue
        iid = _clean_id(img.get("id"), f"img-{i + 1}")
        if iid in seen_img:
            continue
        seen_img.add(iid)
        images.append({"id": iid, "prompt": str(img["prompt"]).strip()})
 
    valid_ids = {img["id"] for img in images}
    secs = []
    for s in d.get("sections", []) or []:
        if not isinstance(s, dict):
            continue
        sid = _clean_id(s.get("id"), "")
        if not sid:
            continue
        sec_imgs = [_clean_id(x, "") for x in (s.get("images") or [])]
        sec_imgs = [x for x in sec_imgs if x in valid_ids]
        if (sid == "hero" or s.get("kind") == "hero") and not sec_imgs and images:
            sec_imgs = [images[0]["id"]]
        secs.append({
            "id": sid,
            "kind": str(s.get("kind", sid)),
            "title": str(s.get("title", sid.title())),
            "brief": f"LAYOUT: {s.get('layout', '')}\nEXACT COPY (use these words, add no more): {s.get('copy', '')}",
            "images": sec_imgs,
        })
    return {"brand": {**d.get("brand", {}), "tone": d.get("theme_object", "")}, "palette": d.get("palette", {}),
            "fonts": d.get("fonts", {}), "style": style, "sections": secs, "cursor": d.get("cursor", ""),
            "signature": d.get("signature_motion", ""), "scroll": d.get("scroll_motion", ""),
            "images": images, "theme_object": d.get("theme_object", "")}
 