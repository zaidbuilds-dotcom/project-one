import atexit
import json
import subprocess
import sys
import threading
import time
 
from flask import Flask, Response, abort, jsonify, request, send_file, send_from_directory
 
from client_agent import GREETING, ClientChat
from llm_factory import BASE_DIR, EVENTS_PATH, get_models, mark_start
from pipeline import OUTPUT_ROOT, approval, latest_run_dir, run_pipeline
 
app = Flask(__name__)
state = {"chat": None, "running": False}
lock = threading.Lock()
FILES = ("index.html", "app.py", "qa_report.txt", "tasks.json")
preview = {"proc": None}
 
 
def stop_preview():
    """Stop the generated site's backend (frees port 5000)."""
    p = preview["proc"]
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
    preview["proc"] = None
 
 
atexit.register(stop_preview)
 
 
def read_events():
    if not EVENTS_PATH.exists():
        return []
    # drop the last element: it is "" or a line that is still being written
    return EVENTS_PATH.read_text(encoding="utf-8").split("\n")[:-1]
 
 
def last_start(lines):
    pos = 0
    for i, l in enumerate(lines):
        try:
            if json.loads(l).get("kind") == "start":
                pos = i
        except ValueError:
            pass
    return pos
 
 
@app.route("/")
def index():
    return send_file(BASE_DIR / "dashboard_html.html")
 
 
@app.route("/stream")
def stream():
    lines = read_events()
    last = request.headers.get("Last-Event-ID", "")
    pos = int(last) + 1 if last.isdigit() and int(last) < len(lines) else last_start(lines)
 
    def gen():
        nonlocal pos
        last_size = -1
        yield "retry: 2000\n\n"
        while True:
            cur_size = EVENTS_PATH.stat().st_size if EVENTS_PATH.exists() else 0
            if cur_size != last_size:
                last_size = cur_size
                lines = read_events()
                if pos > len(lines):
                    pos = 0
                while pos < len(lines):
                    yield f"id: {pos}\ndata: {lines[pos]}\n\n"
                    pos += 1
            yield ": keep-alive\n\n"
            time.sleep(0.4)
 
    return Response(gen(), mimetype="text/event-stream", headers={"Cache-Control": "no-cache"})
 
 
@app.route("/api/config")
def config():
    return jsonify(models=get_models(), greeting=GREETING)
 
 
@app.route("/api/state")
def get_state():
    return jsonify(running=state["running"])
 
 
@app.route("/api/chat", methods=["POST"])
def chat():
    msg = (request.get_json(silent=True) or {}).get("message", "").strip()
    if not msg:
        return jsonify(error="Empty message"), 400
    with lock:
        if state["running"]:
            return jsonify(error="The team is still building - please wait."), 409
        if state["chat"] is None:
            stop_preview()
            state["chat"] = ClientChat()
            mark_start()
        session = state["chat"]
    try:
        reply, ready = session.send(msg)
    except Exception as e:
        return jsonify(error=f"Client AI failed: {e}"), 502
    if ready:
        with lock:
            state["chat"], state["running"] = None, True
        brief = session.brief()
 
        def worker():
            try:
                run_pipeline(brief)
            finally:
                state["running"] = False
 
        threading.Thread(target=worker, daemon=True).start()
    return jsonify(reply=reply, ready=ready)
 
 
@app.route("/api/reset", methods=["POST"])
def reset():
    with lock:
        if state["running"]:
            return jsonify(error="The team is still building."), 409
        state["chat"] = None
    stop_preview()
    mark_start()
    return jsonify(ok=True)
 
 
@app.route("/api/preview/start", methods=["POST"])
def preview_start():
    d = latest_run_dir()
    if not d or not (d / "index.html").exists():
        return jsonify(error="No website has been built yet."), 404
    stop_preview()
    if (d / "app.py").exists():
        with open(d / "server.log", "w", encoding="utf-8") as log:
            proc = subprocess.Popen([sys.executable, "app.py"], cwd=d, stdout=log, stderr=subprocess.STDOUT)
        time.sleep(1.5)
        if proc.poll() is not None:
            tail = (d / "server.log").read_text(encoding="utf-8", errors="ignore")[-400:]
            return jsonify(error=f"The site's backend could not start (is port 5000 busy?): {tail}"), 500
        preview["proc"] = proc
    return jsonify(url="/preview/")
 
 
@app.route("/preview/")
@app.route("/preview/<path:name>")
def preview_file(name="index.html"):
    d = latest_run_dir()
    if not d:
        abort(404)
    return send_from_directory(d, name)
 
 
@app.route("/api/concept/choose", methods=["POST"])
def concept_choose():
    approval.decide("choose", str((request.get_json(silent=True) or {}).get("id", "")))
    return jsonify(ok=True)
 
 
@app.route("/api/concept/revise", methods=["POST"])
def concept_revise():
    j = request.get_json(silent=True) or {}
    approval.decide("revise", str(j.get("id", "")), str(j.get("feedback", ""))[:600])
    return jsonify(ok=True)
 
 
@app.route("/api/files")
def files():
    d = latest_run_dir()
    out = []
    if d:
        out = [{"name": n, "size": (d / n).stat().st_size} for n in FILES if (d / n).exists()]
    return jsonify(out)
 
 
@app.route("/api/file/<name>")
def file(name):
    d = latest_run_dir()
    if name not in FILES or not d or not (d / name).exists():
        return Response("(not generated yet)", status=404, mimetype="text/plain")
    return Response((d / name).read_text(encoding="utf-8"), mimetype="text/plain")
 
 
if __name__ == "__main__":
    EVENTS_PATH.write_text("", encoding="utf-8")
    approval.enabled = True  # the dashboard asks the client to choose a design
    print("--- Project ONE dashboard ---")
    print(f"Websites are saved in: {OUTPUT_ROOT}")
    print("Open http://127.0.0.1:8000 and talk to the Client AI there.")
    app.run(host="127.0.0.1", port=8000, threaded=True, debug=False)
 