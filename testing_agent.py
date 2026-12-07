import json
import re
import subprocess
import sys
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
 
from llm_factory import llm_call, update_status
 
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr", "path", "circle", "rect", "line",
    "polygon", "polyline", "ellipse", "stop", "use",
}
 
# Runs inside a subprocess so a broken app.py can never hang or crash the pipeline.
HARNESS = r'''
import json, importlib.util
from pathlib import Path
results = []
def check(name, ok, detail=""):
    results.append({"name": name, "passed": bool(ok), "detail": str(detail)[:200]})
app = None
try:
    spec = importlib.util.spec_from_file_location("generated_app", "app.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    app = getattr(mod, "app", None)
    check("app.py imports and exposes a Flask object named app", app is not None, "no `app` variable")
except Exception as e:
    check("app.py imports and exposes a Flask object named app", False, repr(e))
if app is not None:
    app.testing = True
    c = app.test_client()
    r = c.post("/api/contact", json={"name": "A", "email": "a@b.com", "message": "hi"})
    j = r.get_json(silent=True) or {}
    check("POST valid data returns 200", r.status_code == 200, r.status_code)
    check("valid response has status 'success'", j.get("status") == "success", j)
    r = c.post("/api/contact", json={"name": "", "email": "a@b.com", "message": "hi"})
    check("empty field returns 400", r.status_code == 400, r.status_code)
    r = c.post("/api/contact", json={"name": "   ", "email": "a@b.com", "message": "hi"})
    check("whitespace-only field returns 400", r.status_code == 400, r.status_code)
    r = c.post("/api/contact", data="not json", content_type="text/plain")
    check("invalid body is rejected with 4xx (not a 500 crash)", 400 <= r.status_code < 500, r.status_code)
    r = c.open("/api/contact", method="OPTIONS",
               headers={"Origin": "http://localhost", "Access-Control-Request-Method": "POST"})
    check("CORS headers present", "Access-Control-Allow-Origin" in r.headers, "flask_cors missing?")
    if Path("index.html").exists():
        r = c.get("/")
        check("GET / serves index.html (200)", r.status_code == 200, r.status_code)
print("@@RESULTS@@" + json.dumps(results))
'''
 
 
class _HTMLAuditParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.unbalanced = None
        self.in_script = False
        self.scripts = []
        self._cur_script = []
        self.has_form = False
        self.has_textarea_msg = False
        self.has_submit = False
        self.ids = set()
        self.names = set()
        self.img_srcs = []
 
    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        amap = {k.lower(): (v or "") for k, v in attrs}
        if amap.get("id"):
            self.ids.add(amap["id"])
        if amap.get("name"):
            self.names.add(amap["name"])
        if t == "form":
            self.has_form = True
        elif t == "textarea" and (amap.get("id") == "message" or amap.get("name") == "message"):
            self.has_textarea_msg = True
        elif t == "button" or (t == "input" and amap.get("type", "").lower() == "submit"):
            self.has_submit = True
        elif t in ("img", "source") and amap.get("src"):
            self.img_srcs.append(amap["src"].strip())
        elif t == "script":
            self.in_script = True
            self._cur_script = []
 
        if t not in VOID_TAGS:
            self.stack.append(t)
 
    def handle_data(self, data):
        if self.in_script:
            self._cur_script.append(data)
 
    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "script" and self.in_script:
            self.scripts.append("".join(self._cur_script))
            self.in_script = False
            self._cur_script = []
        if t in VOID_TAGS:
            return
        if self.stack and self.stack[-1] == t:
            self.stack.pop()
        elif self.unbalanced is None:
            if t in self.stack:
                self.unbalanced = f"unclosed <{self.stack[-1]}> before </{t}>"
            else:
                self.unbalanced = f"unexpected </{t}>"
 
 
def _backend_tests(out_dir):
    if not (out_dir / "app.py").exists():
        return [("app.py exists", False, "file not found")]
    try:
        p = subprocess.run([sys.executable, "-c", HARNESS], cwd=out_dir,
                           capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return [("app.py loads without blocking", False,
                 "timed out - app.run() must be inside `if __name__ == '__main__':`")]
    m = re.search(r"@@RESULTS@@(.*)", p.stdout)
    if not m:
        return [("test harness ran", False, (p.stderr or p.stdout)[-300:])]
    return [(r["name"], r["passed"], r["detail"]) for r in json.loads(m.group(1))]
 
 
def _frontend_tests(out_dir):
    f = out_dir / "index.html"
    if not f.exists():
        return [("index.html exists", False, "file not found")]
    h = f.read_text(encoding="utf-8", errors="ignore")
    low = h.lower()
 
    parser = _HTMLAuditParser()
    parse_err = None
    try:
        parser.feed(h)
        parser.close()
    except Exception as e:
        parse_err = str(e)
 
    js_all = "\n".join(parser.scripts).lower()
    balanced = parse_err is None and parser.unbalanced is None and not parser.stack
    balance_detail = parse_err or parser.unbalanced or (f"unclosed <{parser.stack[-1]}>" if parser.stack else "")
 
    bad_imgs = []
    for src in parser.img_srcs:
        if re.match(r"^(https?:)?//", src, re.I):
            bad_imgs.append(f"external URL {src}")
        elif src.startswith("assets/") and not (out_dir / src).exists():
            bad_imgs.append(f"missing file {src}")
 
    missing = []
    for ref in set(re.findall(r"""(?:src|href)=["']([^"'#?]+\.(?:svg|png|jpe?g|webp|gif|css|js|json|woff2?))["']""", h, re.I)
                   + re.findall(r"""url\(\s*["']?([^"')#?]+\.(?:svg|png|jpe?g|webp|gif|woff2?))""", h, re.I)
                   + re.findall(r"""["']([\w./-]+\.(?:svg|png|jpe?g|webp|gif))["']""", js_all, re.I)):
        if not re.match(r"^(https?:|//|data:|mailto:)", ref, re.I) and not (out_dir / ref.lstrip("./")).exists():
            missing.append(ref)
 
    has_api_contact = (
        ("fetch(" in js_all)
        and ("/api/contact" in js_all)
        and ("http://localhost:5000" in js_all)
        and ("post" in js_all)
    )
 
    return [
        ("file is complete (ends with </html>)", low.rstrip().endswith("</html>"), "the page was cut off"),
        ("HTML tags are balanced and well-formed", balanced, balance_detail),
        ("page contains a <form>", parser.has_form, ""),
        ("name field has id/name 'name'", "name" in parser.ids or "name" in parser.names, "use id and name = name"),
        ("email field has id/name 'email'", "email" in parser.ids or "email" in parser.names, "use id and name = email"),
        ("message is a <textarea> with id/name 'message'", parser.has_textarea_msg, ""),
        ("visible submit button", parser.has_submit, ""),
        ("inline #form-status container exists", "form-status" in parser.ids, "add <div id='form-status'>"),
        ("fetch() POSTs to /api/contact (with localhost:5000 fallback)", has_api_contact, ""),
        ("sends JSON (JSON.stringify + application/json)",
         "json.stringify" in js_all and "application/json" in js_all, ""),
        ("no jarring alert() popups and checks response.ok",
         "alert(" not in js_all and re.search(r"\b\w+\.ok\b", js_all) is not None,
         "replace alert() with #form-status and check response.ok"),
        ("no external image URLs and all local assets exist", not bad_imgs, ", ".join(bad_imgs)),
        ("every local file the page refers to exists (cursor, icons, fonts)", not missing,
         "missing local file(s): " + ", ".join(sorted(missing)) + " - draw it as inline SVG in the script instead"),
    ]
 
 
def testing_agent(frontend_task, backend_task, out_dir):
    """Really tests the generated files. Returns {"passed", "failures", "report"}."""
    out_dir = Path(out_dir)
    update_status("testing", "working", "Running backend tests...", 85)
    print("\n--- Testing AI is running real tests ---")
    backend = _backend_tests(out_dir)
    update_status("testing", "working", "Checking the frontend...", 90)
    frontend = _frontend_tests(out_dir)
 
    failures = {
        "backend": [f"{n}: {d}" for n, ok, d in backend if not ok],
        "frontend": [f"{n}: {d}" for n, ok, d in frontend if not ok],
    }
    total = len(backend) + len(frontend)
    bad = len(failures["backend"]) + len(failures["frontend"])
    passed = bad == 0
 
    lines = ["QA TEST REPORT - Project ONE", f"Generated: {datetime.now():%Y-%m-%d %H:%M:%S}",
             f"VERDICT: {'Ready for Delivery' if passed else 'Needs Fixes'} ({total - bad}/{total} tests passed)", ""]
    for title, rows in (("BACKEND", backend), ("FRONTEND", frontend)):
        lines.append(title)
        for n, ok, d in rows:
            lines.append(f"  [{'PASS' if ok else 'FAIL'}] {n}" + (f" - {d}" if d and not ok else ""))
        lines.append("")
    try:
        summary = llm_call("testing_agent",
                           "Write a 3-sentence QA summary based ONLY on these real test results:\n" + "\n".join(lines),
                           max_tokens=1500)
        lines += ["SUMMARY", summary]
    except Exception as e:
        print(f"[testing] summary skipped: {e}")
    report = "\n".join(lines)
 
    print("\n--- QA Report ---\n" + report)
    (out_dir / "qa_report.txt").write_text(report, encoding="utf-8")
    update_status("testing", "active", f"{total - bad}/{total} tests passed", 95)
    return {"passed": passed, "failures": failures, "report": report}
 