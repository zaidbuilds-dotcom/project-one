"""The Frontend department: Creative Director -> Photographer -> Section builders (parallel) -> JS engineer -> Assembler -> Reviewer."""
import colorsys
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path
 
import creative_director
from image_factory import generate_image, image_ready
from llm_factory import llm_call, llm_call_until, load_config, update_status
 
ESSENTIAL = ("nav", "contact", "footer")
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr", "path", "circle", "rect", "line",
    "polygon", "polyline", "ellipse", "stop", "use",
}
 
 
def fill(template, **kw):
    for k, v in kw.items():
        template = template.replace(f"<<{k}>>", str(v))
    return template
 
 
def _json_from(text):
    return json.loads(text[text.index("{"): text.rindex("}") + 1])
 
 
def _log(msg, progress=None):
    print(f"[frontend team] {msg}")
    update_status("frontend", "working", msg, progress)
 
 
# ============================ Color & Contrast Helpers ============================
DEFAULT_PALETTE = {
    "primary": "#1f3a2e",
    "secondary": "#8a5a3c",
    "accent": "#c84b31",
    "bg": "#faf7f2",
    "surface": "#ffffff",
    "text": "#231f1c",
    "muted": "#6b645d",
}
 
 
def _hex_rgb(h):
    c = str(h or "").lstrip("#")
    if len(c) == 3:
        c = "".join(x * 2 for x in c)
    if len(c) < 6:
        return (0, 0, 0)
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
 
 
def _rel_lum(h):
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
 
    r, g, b = _hex_rgb(h)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)
 
 
def _contrast_ratio(h1, h2):
    l1, l2 = _rel_lum(h1), _rel_lum(h2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)
 
 
def _ink_for(bg_hex):
    return "#111111" if _rel_lum(bg_hex) > 0.36 else "#ffffff"
 
 
def _unpurple(h, fallback):
    r, g, b = (v / 255.0 for v in _hex_rgb(h))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    return fallback if (0.69 <= hue <= 0.89 and sat > 0.18 and 0.1 < light < 0.95) else h
 
 
def normalize_spec(spec):
    pal = {
        k: (spec.get("palette", {}).get(k)
            if re.fullmatch(r"#[0-9a-fA-F]{3,8}", str(spec.get("palette", {}).get(k, "")))
            else v)
        for k, v in DEFAULT_PALETTE.items()
    }
    pal = {k: _unpurple(v, DEFAULT_PALETTE[k]) for k, v in pal.items()}
 
    # Ensure readable contrast between bg and text/muted
    bg_light = _rel_lum(pal["bg"]) > 0.36
    if _contrast_ratio(pal["bg"], pal["text"]) < 4.5:
        pal["text"] = "#141210" if bg_light else "#F4F1EA"
    if _contrast_ratio(pal["bg"], pal["muted"]) < 3.0:
        pal["muted"] = "#5C5650" if bg_light else "#A69F95"
 
    fonts = {
        k: re.sub(r"[^A-Za-z0-9 ]", "", str(spec.get("fonts", {}).get(k, d))) or d
        for k, d in (("display", "Playfair Display"), ("body", "Inter"))
    }
    seen, secs = set(), []
    for s in spec.get("sections", []):
        sid = re.sub(r"[^a-z0-9-]", "", str(s.get("id", "")).lower())
        if not sid or sid in seen:
            continue
        seen.add(sid)
        kind = "contact_form" if sid == "contact" else str(s.get("kind", sid))
        secs.append({
            "id": sid,
            "kind": kind,
            "title": str(s.get("title", sid.title())),
            "brief": str(s.get("brief", "")),
            "images": [str(i) for i in s.get("images", [])],
        })
    name = spec.get("brand", {}).get("name", "Website")
    if "nav" not in seen:
        secs.insert(0, {"id": "nav", "kind": "nav", "title": "Navigation", "brief": f"Top navigation for {name}.", "images": []})
    if "contact" not in seen:
        secs.append({"id": "contact", "kind": "contact_form", "title": "Contact", "brief": "A contact form with name, email and message.", "images": []})
    if "footer" not in seen:
        secs.append({"id": "footer", "kind": "footer", "title": "Footer", "brief": f"Footer for {name}.", "images": []})
    nav_s = [x for x in secs if x["id"] == "nav"]
    foot = [x for x in secs if x["id"] == "footer"]
    mid = [x for x in secs if x["id"] not in ("nav", "footer")]
    while len(mid) > 8:  # keep the contact section, drop the last other one
        mid.pop(max(i for i, x in enumerate(mid) if x["id"] != "contact"))
    secs = nav_s + mid + foot
    return {
        "brand": spec.get("brand", {"name": name, "tagline": "", "tone": ""}),
        "palette": pal,
        "fonts": fonts,
        "style": str(spec.get("style", "")),
        "sections": secs,
        **{k: spec.get(k, "") for k in ("cursor", "signature", "scroll", "theme_object")},
        "images": spec.get("images", []),
    }
 
 
def design(task, brief):
    return normalize_spec(creative_director.to_spec(creative_director.direct(task, brief)))
 
 
def make_images(spec, out_dir):
    """The photographer: generates the planned images into assets/ (skipped if Cloudflare is not set up)."""
    plan = [i for i in spec.get("images", []) if i.get("id") and i.get("prompt")][:8]
    if not plan or not image_ready():
        return {}
    found = {}
 
    def one(i):
        sid = re.sub(r"[^a-z0-9-]", "", str(i["id"]).lower()) or "img"
        target = Path(out_dir) / "assets" / f"{sid}.jpg"
        if not (target.exists() and target.stat().st_size > 1024):  # an approved concept photo is reused
            generate_image(f"{i['prompt']}, professional photography, no text, no watermark, no logos", target)
        return i["id"], f"assets/{sid}.jpg"
 
    with ThreadPoolExecutor(max_workers=2) as ex:
        for fut in [ex.submit(one, i) for i in plan]:
            try:
                k, v = fut.result()
                found[k] = v
                _log(f"Photographer: {len(found)}/{len(plan)} images ready", 53)
            except Exception as e:
                print(f"[frontend team] image skipped: {e}")
    return found
 
 
def _images_text(spec, s):
    av = spec.get("available", {})
    mine = {i: av[i] for i in s.get("images", []) if i in av}
    if not mine:
        return "IMAGES: none are available for this section. Use typography, CSS shapes and inline SVG only."
    plan = {i["id"]: i.get("prompt", "") for i in spec.get("images", [])}
    return ("IMAGES AVAILABLE (use ONLY these exact relative paths with <img src=\"...\" alt=\"...\" loading=\"lazy\"> and object-fit:cover):\n"
            + "\n".join(f"- {p}  (shows: {plan.get(i, '')})" for i, p in mine.items()))
 
 
# ============================ Foundation CSS (code, not AI) ============================
def foundation_css(spec):
    p, f = spec["palette"], spec["fonts"]
    accent_ink = _ink_for(p["accent"])
    primary_ink = _ink_for(p["primary"])
    return fill("""
:root { --primary:<<primary>>; --primary-ink:<<primary_ink>>; --secondary:<<secondary>>;
  --accent:<<accent>>; --accent-ink:<<accent_ink>>; --bg:<<bg>>; --surface:<<surface>>;
  --text:<<text>>; --muted:<<muted>>; --font-display:'<<display>>', Georgia, serif;
  --font-body:'<<body>>', system-ui, -apple-system, 'Segoe UI', sans-serif; --radius:18px;
  --ease:cubic-bezier(.16,1,.3,1); --shadow:0 24px 60px rgba(0,0,0,.12); }
*,*::before,*::after { box-sizing:border-box; margin:0; padding:0 }
html { scroll-behavior:smooth; scroll-padding-top:84px }
body { font-family:var(--font-body); background:var(--bg); color:var(--text); line-height:1.65;
  -webkit-font-smoothing:antialiased; overflow-x:clip }
main { overflow-x:clip }
h1,h2,h3,h4 { font-family:var(--font-display); line-height:1.1; letter-spacing:-.01em }
img,svg { max-width:100%; display:block }
img { object-fit:cover }
a { color:inherit }
ul { list-style:none }
.container { width:min(1180px, 100% - 48px); margin-inline:auto }
.sec { padding:clamp(72px, 10vw, 140px) 0; position:relative }
.eyebrow { display:inline-block; font-size:.78rem; font-weight:600; letter-spacing:.18em; text-transform:uppercase; color:var(--accent); margin-bottom:16px }
.btn { display:inline-flex; align-items:center; justify-content:center; gap:8px; padding:14px 30px; border-radius:999px; font:600 .95rem var(--font-body); text-decoration:none; border:2px solid transparent; cursor:pointer; transition:transform .4s var(--ease), box-shadow .4s var(--ease), background .3s, color .3s }
.btn-primary { background:var(--accent); color:var(--accent-ink); box-shadow:0 10px 28px color-mix(in srgb, var(--accent) 32%, transparent) }
.btn-primary:hover { transform:translateY(-3px); box-shadow:0 16px 36px color-mix(in srgb, var(--accent) 42%, transparent) }
.btn-ghost { background:transparent; color:var(--primary); border-color:var(--primary) }
.btn-ghost:hover { background:var(--primary); color:var(--primary-ink); transform:translateY(-3px) }
.btn[disabled] { opacity:.6; cursor:not-allowed }
.nav { transition:background .35s var(--ease), box-shadow .35s var(--ease), border-color .35s var(--ease) }
.nav.scrolled { background:color-mix(in srgb, var(--bg) 88%, transparent); backdrop-filter:blur(12px); box-shadow:0 8px 30px rgba(0,0,0,.08) }
.nav a.active { color:var(--accent) }
@media (max-width:860px) { #nav-menu.open { display:flex !important; flex-direction:column } }
#form-status { margin-top:14px; min-height:1.4em; font-size:.95rem; font-weight:500; transition:opacity .25s }
#form-status.sending { color:var(--muted) }
#form-status.ok { color:#1f8a4c }
#form-status.err { color:#c8321e }
.reveal { opacity:0; transform:translateY(32px); transition:opacity .9s var(--ease), transform .9s var(--ease); transition-delay:var(--d, 0s) }
.reveal.in { opacity:1; transform:none }
.no-js .reveal { opacity:1; transform:none }
:focus-visible { outline:3px solid var(--accent); outline-offset:3px }
.p1-cursor { position:fixed; left:0; top:0; z-index:9999; pointer-events:none; will-change:transform }
html.has-cursor, html.has-cursor * { cursor:none !important }
@media (prefers-reduced-motion: reduce) { *,*::before,*::after { animation-duration:.01ms !important; transition-duration:.01ms !important; scroll-behavior:auto !important } .reveal { opacity:1; transform:none } }
""", **p, **f, accent_ink=accent_ink, primary_ink=primary_ink)
 
 
# ============================ 2. SECTION BUILDERS ============================
BUILDER = """You are a senior designer-developer at an award-winning web studio. Build ONE section of a website.
 
GLOBAL DESIGN SYSTEM (its CSS already exists; use it):
- CSS variables: --primary --primary-ink --secondary --accent --accent-ink --bg --surface --text --muted --font-display --font-body --radius --ease --shadow
- Classes: .container (centered width), .btn .btn-primary .btn-ghost, .eyebrow (small label), .reveal (fade-up on scroll; add to blocks)
Art direction: <<style>>
Brand: <<brand>>
 
YOUR SECTION: id="<<id>>", kind=<<kind>>, title: <<title>>
What to build, with the real copy to use: <<brief>>
 
OUTPUT FORMAT (strict): the HTML markup of this one section, FOLLOWED BY exactly one <style> block holding only this
section's CSS. No <html>, <head>, <body> or <script> tags and no markdown. <<wrapper>>
HOUSE RULES (non-negotiable):
<<house>>
<<images>>
RULES:
1. Prefix EVERY CSS selector with <<scope>> so nothing clashes with other sections.
2. Make it look bespoke and architectural—never a generic template: strong type scale, hairline rules, editorial asymmetry,
   high-contrast typography, generous spacing, inline SVG accents where needed.
3. Motion: @keyframes for subtle ambient polish, smooth hover/focus states on links and buttons, .reveal on blocks,
   staggered delays with style="--d:.1s".
4. Fully responsive with @media rules (360px, 768px, 1100px). No horizontal scrolling. Reserve top padding on the hero if nav is fixed.
5. NO external image URLs (never use http:// or https:// in <img src> or CSS url()). Use ONLY the exact relative image paths listed above plus CSS and inline SVG. Use the EXACT COPY given and add no extra text.
   Add data-motion="short description" to any element that should open, close, slide or scale while scrolling (the JS engineer animates it).
6. Semantic HTML, labels on inputs, aria-labels on icon-only buttons.
7. For the JavaScript engineer, use these data attributes when relevant: filter tabs data-tab="x" with items data-category="x";
   add-to-cart buttons data-add-to-cart data-name="..." data-price="12.50"; a cart button data-cart-open;
   a table-booking form id="booking-form".
<<extra>>"""
 
WRAPPERS = {
    "nav": ('Use <header id="nav" class="nav"> ... </header> with the logo, <ul id="nav-menu"> holding links <a href="#id"> to '
            'these sections: <<ids>>, a call-to-action button, and <button class="nav-toggle" aria-expanded="false" '
            'aria-controls="nav-menu" aria-label="Menu"> for mobile. Keep the nav single-row, clean, and fixed to the top.', ".nav"),
    "footer": ('Use <footer id="footer" class="sec sec-footer"> ... </footer>.', ".sec-footer"),
}
CONTACT_EXTRA = ('CONTACT FORM (required, exact): <form id="contact-form" novalidate> with <input id="name" name="name" required>, <input id="email" '
                 'name="email" type="email" required>, <textarea id="message" name="message" required>, <button type="submit" id="submit-btn" '
                 'class="btn btn-primary">, and <div id="form-status" role="status" aria-live="polite"></div> under the form. '
                 'Each input has a <label for=...>. Style the inputs and status area cleanly for neutral, sending, success (.ok) and error (.err) states.')
 
 
def _builder_prompt(spec, s, notes=None):
    kind_key = s["id"] if s["id"] in WRAPPERS else s["kind"] if s["kind"] in WRAPPERS else None
    wrapper = fill(WRAPPERS[kind_key][0], ids=", ".join(x["id"] for x in spec["sections"] if x["id"] not in ("nav", "footer"))) \
        if kind_key else f'Use <section id="{s["id"]}" class="sec sec-{s["id"]}"> ... </section>.'
    scope = WRAPPERS[kind_key][1] if kind_key else f".sec-{s['id']}"
    extra = CONTACT_EXTRA if s["kind"] == "contact_form" else ""
    if notes:
        extra += "\nIMPORTANT fixes requested by the quality director (apply all of them): " + notes
    return fill(BUILDER, style=spec["style"], brand=json.dumps(spec["brand"], ensure_ascii=False), id=s["id"],
                kind=s["kind"], title=s["title"], brief=s["brief"], wrapper=wrapper, scope=scope, extra=extra,
                house=creative_director.HOUSE_RULES, images=_images_text(spec, s))
 
 
def _split(frag):
    css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", frag, re.S | re.I))
    markup = re.sub(r"<style[^>]*>.*?</style>", "", frag, flags=re.S | re.I).strip()
    return markup, css
 
 
class _TagBalanceParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.unbalanced = None
        self.img_srcs = []
 
    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in ("img", "source"):
            for k, v in attrs:
                if k.lower() in ("src", "srcset") and v:
                    self.img_srcs.append(v.strip())
        if t not in VOID_TAGS:
            self.stack.append(t)
 
    def handle_endtag(self, tag):
        t = tag.lower()
        if t in VOID_TAGS:
            return
        if self.stack and self.stack[-1] == t:
            self.stack.pop()
        elif self.unbalanced is None:
            if t in self.stack:
                self.unbalanced = f"unclosed <{self.stack[-1]}> before </{t}>"
            else:
                self.unbalanced = f"unexpected </{t}>"
 
 
def _check(markup, css, s, available=None):
    low = markup.lower()
    plain = re.sub(r"<svg.*?</svg>|<[^>]+>", " ", markup, flags=re.S | re.I)
    if re.search("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50]", markup):
        return "it contains an emoji (never allowed)"
    limit = {"hero": 55, "nav": 40, "footer": 80, "contact_form": 90}.get(s["kind"], 90)
    if len(plain.split()) > limit:
        return f"it has {len(plain.split())} words; the maximum is {limit}. Cut the text drastically and let images and motion carry it"
    if len(re.findall(r'class="[^"]*(?:card|tile|plate|stat-box|feature-box)', low)) > 4:
        return "it uses too many card/tile boxes; use full-bleed images, big type and hairline lists instead"
    if "<script" in low:
        return "it contains a <script> tag (not allowed)"
    if not re.search(rf"""id=["']{re.escape(s['id'])}["']""", markup):
        return f'the root element must have id="{s["id"]}"'
 
    parser = _TagBalanceParser()
    try:
        parser.feed(markup)
        parser.close()
    except Exception as e:
        return f"invalid HTML ({e})"
    if parser.unbalanced:
        return f"unbalanced HTML ({parser.unbalanced})"
    if parser.stack:
        return f"unclosed <{parser.stack[-1]}> tag (the markup is incomplete)"
 
    for src in parser.img_srcs:
        if re.match(r"^(https?:)?//", src, re.I):
            return f"it uses an external image URL ({src}); use ONLY local assets/... paths or inline SVG"
        if available is not None and src.startswith("assets/") and src not in set(available.values()):
            return f"it references missing image '{src}'; use ONLY paths from IMAGES AVAILABLE"
    if re.search(r"url\(\s*['\"]?https?://", css, re.I):
        return "the CSS uses an external url() image; remove external URLs"
 
    if not css.strip() or css.count("{") != css.count("}"):
        return "the CSS is missing or incomplete"
    if s["id"] == "nav" and ('id="nav-menu"' not in low.replace("'", '"') or "nav-toggle" not in low):
        return "the nav must include id=\"nav-menu\" and class=\"nav-toggle\""
    if s["kind"] == "contact_form":
        for need in ('id="name"', 'id="email"', "<textarea", 'id="message"', 'id="submit-btn"', 'id="contact-form"', 'id="form-status"'):
            if need not in low.replace("'", '"'):
                return f"the contact form is missing {need}"
    return None
 
 
def build_section(spec, idx, s, notes=None):
    a, b = ("frontend_builder_a", "frontend_builder_b") if idx % 2 == 0 else ("frontend_builder_b", "frontend_builder_a")
    prompt, err = _builder_prompt(spec, s, notes), None
    available = spec.get("available")
    for agent in (a, b, "frontend_agent"):
        p = prompt if not err else prompt + f"\n\nYour previous attempt was rejected because {err}. Output the complete corrected section."
        frag = llm_call_until(agent, p, lambda c: c.rstrip().lower().endswith("</style>"), max_tokens=14000)
        markup, css = _split(frag)
        err = _check(markup, css, s, available=available)
        if not err:
            return markup, css
        print(f"[frontend team] section '{s['id']}' rejected ({err})")
    raise RuntimeError(f"section '{s['id']}' failed: {err}")
 
 
def build_all(spec, only=None, notes_by_id=None, parts=None, base_progress=52):
    parts = dict(parts or {})
    todo = [(i, s) for i, s in enumerate(spec["sections"]) if (only is None or s["id"] in only)]
    done = 0
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(build_section, spec, i, s, (notes_by_id or {}).get(s["id"])): s for i, s in todo}
        for fut in as_completed(futs):
            s = futs[fut]
            done += 1
            try:
                parts[s["id"]] = dict(zip(("markup", "css"), fut.result()))
                _log(f"Builders: '{s['title']}' ready ({done}/{len(todo)})", base_progress + int(6 * done / max(1, len(todo))))
            except Exception as e:
                if s["id"] in ESSENTIAL:
                    raise
                print(f"[frontend team] skipping section '{s['id']}': {e}")
    return parts
 
 
# ============================ 3. JS ENGINEER ============================
JS = """You are the JavaScript engineer of the same studio. Write the BESPOKE motion and interactive features for this page.
NOTE: Mobile nav toggle, .reveal IntersectionObserver, active nav highlighting, and #contact-form submission are ALREADY handled by core JS. Do NOT duplicate them and do NOT use alert().
 
Output ONLY raw JavaScript: no <script> tags, no markdown. Wrap everything in
document.addEventListener('DOMContentLoaded', () => { ... }); and guard every query because an element may not exist.
 
PAGE MARKUP:
<<markup>>
 
BUILD ALL OF THESE THAT APPLY:
1. CUSTOM CURSOR (only when P1.fine and not P1.reduced): <<cursor>>
   Build it as ONE fixed element with class p1-cursor holding inline SVG (never emoji or images), smoothed with lerp in
   requestAnimationFrame, add class has-cursor to <html> only while it is active, and change its look over a, button, [data-cursor] and images.
2. SIGNATURE MOTION: <<signature>>
3. SCROLL MOTION: <<scroll>>  Also implement EVERY element that has a data-motion attribute as its value describes.
   All scroll motion must be bound to scroll position through P1.onScroll with P1.progress / P1.stage (so it reverses), and
   respect P1.reduced (show finished state when reduced motion is requested).
4. Filter tabs (if data-tab / data-category exist): filter smoothly on click and update active state.
5. Cart drawer (only if data-add-to-cart buttons exist): working in-memory cart slide-in drawer styled by an injected <style>,
   quantities, line totals, empty state, and checkout message noting ordering is a demo (no server yet).
6. Booking form (only if #booking-form exists): validate and show an inline confirmation inside the page (never alert()).
7. Any subtle micro-interactions the markup suggests.
 
Helpers already defined (do NOT redefine): window.P1 = { clamp(v,a,b), lerp(a,b,t), progress(el) 0..1 as el crosses the viewport,
stage(el) 0..1 across a tall sticky section, onScroll(fn) rAF-throttled and called once immediately, fine, reduced }.
<<feedback>>"""
 
 
def build_js(markup, spec, feedback=None):
    prompt = fill(
        JS,
        markup=markup,
        cursor=spec.get("cursor", ""),
        signature=spec.get("signature", ""),
        scroll=spec.get("scroll", ""),
        feedback=("\nA previous version failed these automated tests; fix them:\n" + feedback) if feedback else "",
    )
    ok = lambda c: c.count("{") == c.count("}") and c.count("(") == c.count(")") and c.rstrip().endswith(("});", "}());", ");"))
    js = llm_call_until("frontend_js", prompt, ok, max_tokens=16000)
    js = re.sub(r"</?script[^>]*>", "", js, flags=re.I).strip()
    return js
 
 
# ============================ 4. ASSEMBLER (plain code) ============================
P1_JS = """window.P1={clamp:(v,a=0,b=1)=>Math.min(b,Math.max(a,v)),lerp:(a,b,t)=>a+(b-a)*t,
progress(el){const r=el.getBoundingClientRect(),h=innerHeight;return P1.clamp((h-r.top)/(h+r.height))},
stage(el){const r=el.getBoundingClientRect();return P1.clamp(-r.top/Math.max(1,r.height-innerHeight))},
onScroll(fn){let q=0;const run=()=>{q=0;fn()};addEventListener('scroll',()=>{if(!q)q=requestAnimationFrame(run)},{passive:true});addEventListener('resize',run);fn()},
fine:matchMedia('(hover:hover) and (pointer:fine)').matches,reduced:matchMedia('(prefers-reduced-motion: reduce)').matches};"""
 
P1_CORE_JS = """document.addEventListener('DOMContentLoaded',()=>{
  const nav=document.getElementById('nav'),menu=document.getElementById('nav-menu'),toggle=document.querySelector('.nav-toggle');
  if(toggle&&menu){
    toggle.addEventListener('click',()=>{const open=menu.classList.toggle('open');toggle.setAttribute('aria-expanded',String(open));});
    menu.querySelectorAll('a').forEach(a=>a.addEventListener('click',()=>{menu.classList.remove('open');toggle.setAttribute('aria-expanded','false');}));
    document.addEventListener('keydown',e=>{if(e.key==='Escape'&&menu.classList.contains('open')){menu.classList.remove('open');toggle.setAttribute('aria-expanded','false');}});
  }
  const navLinks=nav?[...nav.querySelectorAll('a[href^="#"]')]:[];
  const sections=navLinks.map(a=>document.querySelector(a.getAttribute('href'))).filter(Boolean);
  P1.onScroll(()=>{
    if(nav)nav.classList.toggle('scrolled',scrollY>40);
    let cur=sections[0];
    for(const sec of sections){if(sec.getBoundingClientRect().top<=140)cur=sec;}
    navLinks.forEach(a=>a.classList.toggle('active',cur&&a.getAttribute('href')==='#'+cur.id));
  });
  const reveals=[...document.querySelectorAll('.reveal')];
  if(P1.reduced||!('IntersectionObserver' in window)){reveals.forEach(el=>el.classList.add('in'));}
  else{
    const io=new IntersectionObserver(entries=>{entries.forEach(e=>{if(e.isIntersecting){e.target.classList.add('in');io.unobserve(e.target);}});},{threshold:0.08});
    reveals.forEach(el=>io.observe(el));
  }
  const form=document.getElementById('contact-form');
  if(form){
    const nameEl=document.getElementById('name'),emailEl=document.getElementById('email'),msgEl=document.getElementById('message');
    const btn=document.getElementById('submit-btn'),status=document.getElementById('form-status');
    const apiBase=(location.port==='5000')?'':'http://localhost:5000';
    form.addEventListener('submit',async ev=>{
      ev.preventDefault();
      const name=(nameEl?.value||'').trim(),email=(emailEl?.value||'').trim(),message=(msgEl?.value||'').trim();
      if(!name||!email||!message){
        if(status){status.className='err';status.textContent='Please complete your name, email, and message.';}
        return;
      }
      if(btn)btn.disabled=true;
      if(status){status.className='sending';status.textContent='Sending your message...';}
      try{
        const res=await fetch(apiBase+'/api/contact',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,email,message})});
        const data=await res.json().catch(()=>({}));
        if(res.ok){
          if(status){status.className='ok';status.textContent='Message sent successfully. We will reply soon.';}
          form.reset();
        }else{
          if(status){status.className='err';status.textContent=data.error||'Could not send message. Please check your details.';}
        }
      }catch(err){
        if(status){status.className='err';status.textContent='Unable to reach the server right now. Please try again.';}
      }finally{
        if(btn)btn.disabled=false;
      }
    });
  }
});"""
 
 
def assemble(spec, parts, js):
    b, f = spec["brand"], spec["fonts"]
    fam = "&".join(f"family={n.replace(' ', '+')}:wght@300;400;500;600;700" for n in dict.fromkeys((f["display"], f["body"])))
    order = [s["id"] for s in spec["sections"] if s["id"] in parts]
    styles = "\n".join(f"/* {i} */\n{parts[i]['css']}" for i in order)
    body = "\n\n".join(parts[i]["markup"] for i in order)
    nav = "nav" in order
    main_ids = [i for i in order if i not in ("nav", "footer")]
    body = (parts["nav"]["markup"] + "\n<main>\n" + "\n\n".join(parts[i]["markup"] for i in main_ids) + "\n</main>\n" +
            (parts["footer"]["markup"] if "footer" in parts else "")) if nav else "<main>\n" + body + "\n</main>"
    title = re.sub(r"[<>]", "", f"{b.get('name', 'Website')} | {b.get('tagline', '')}".strip(" |"))
    safe_js = f"try{{\n{js}\n}}catch(e){{console.error('P1 motion:',e);}}" if js.strip() else ""
    return f"""<!DOCTYPE html>
<html lang="en" class="no-js">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?{fam}&display=swap" rel="stylesheet">
<style>
{foundation_css(spec)}
</style>
<style>
{styles}
</style>
</head>
<body>
{body}
<script>
document.documentElement.classList.remove('no-js');
{P1_JS}
{P1_CORE_JS}
{safe_js}
</script>
</body>
</html>
"""
 
 
# ============================ 5. REVIEWER ============================
REVIEW = """You are the quality director of a premium web design studio. Review this website against a top-tier UI/UX standard.
Output ONLY JSON: {"issues": [{"section": "<section id>", "problem": "...", "fix": "a concrete instruction for the builder"}]}
Report at most 4 issues, and only real, significant problems: weak visual hierarchy, generic card-grid layout, clashing with the
palette or fonts, missing hover or animation, broken responsiveness, placeholder copy, or markup the JavaScript cannot hook into.
Return an empty list if the work is excellent.
 
Design spec: <<spec>>
 
Sections (markup and CSS):
<<page>>"""
 
 
def review(spec, parts):
    page = "\n\n".join(
        f"=== {i} ===\n{parts[i]['markup']}\n<style>{parts[i]['css']}</style>"
        for i in [s["id"] for s in spec["sections"] if s["id"] in parts]
    )
    try:
        data = _json_from(
            llm_call(
                "frontend_reviewer",
                fill(REVIEW, spec=json.dumps({k: spec[k] for k in ("brand", "palette", "fonts", "style")}, ensure_ascii=False), page=page),
                max_tokens=4000,
                json_mode=True,
            )
        )
        return {i["section"]: f"{i['problem']} -> {i['fix']}" for i in data.get("issues", []) if i.get("section") in parts}
    except Exception as e:
        print(f"[frontend team] review skipped: {e}")
        return {}
 
 
# ============================ The Whole Department ============================
def _sections_needing_fix(spec, parts, feedback):
    notes = {}
    av = spec.get("available")
    for s in spec["sections"]:
        sid = s["id"]
        if sid not in parts:
            notes[sid] = feedback
            continue
        err = _check(parts[sid]["markup"], parts[sid]["css"], s, available=av)
        if err:
            notes[sid] = f"{err}. Also ensure: {feedback}"
        elif sid in feedback.lower() or (s["kind"] == "contact_form" and any(k in feedback.lower() for k in ("form", "name", "email", "message", "submit"))):
            notes[sid] = feedback
    if not notes:
        contact = next((s for s in spec["sections"] if s["kind"] == "contact_form"), None)
        if contact:
            notes[contact["id"]] = feedback
    return notes
 
 
def build_site(task, brief, out_dir, feedback=None, spec=None):
    t_start, reuse_js = time.time(), None
    budget = float(load_config().get("_frontend_budget_minutes", 30)) * 60
    state_path = Path(out_dir) / "_frontend_state.json"
    if feedback and state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        spec, parts = state["spec"], state["parts"]
        notes = _sections_needing_fix(spec, parts, feedback)
        light = {s["id"] for s in spec["sections"] if s["kind"] in ("contact_form", "footer", "nav")}
        if state.get("js") and set(notes) <= light:  # the bespoke motion does not depend on these sections
            reuse_js = state["js"]
            if any(k in feedback.lower() for k in ("local file", "script", "javascript", "cursor")):
                reuse_js = None  # the failure is in the scripts, so they must be rebuilt
        _log(f"Fixing {len(notes)} section(s) from QA feedback...", 54)
        parts = build_all(spec, only=set(notes), notes_by_id=notes, parts=parts)
    else:
        _log("Designer: planning the look and the sections...", 50)
        spec = spec or design(task, brief)
        _log(f"Designer: {len(spec['sections'])} sections planned for {spec['brand'].get('name', 'the site')}", 52)
        spec["available"] = make_images(spec, out_dir)
        parts = build_all(spec)
        rounds = int(load_config().get("_frontend_review_rounds", 1))
        for _ in range(rounds):
            if time.time() - t_start > budget:
                _log("Time budget used up: skipping the review step", 59)
                break
            _log("Reviewer: checking quality...", 59)
            issues = review(spec, parts)
            if not issues:
                break
            _log(f"Reviewer: sending {len(issues)} fixes back to the builders", 60)
            parts = build_all(spec, only=set(issues), notes_by_id=issues, parts=parts, base_progress=60)
    order = [s["id"] for s in spec["sections"] if s["id"] in parts]
    if reuse_js:
        _log("Reusing the existing scripts (only the form section changed)", 61)
        js = reuse_js
    else:
        _log("JavaScript engineer: wiring up the interactions...", 61)
        js = build_js("\n".join(parts[i]["markup"] for i in order), spec, feedback)
    html = assemble(spec, parts, js)
    state_path.write_text(json.dumps({"spec": spec, "parts": parts, "js": js}, ensure_ascii=False), encoding="utf-8")
    return html
 