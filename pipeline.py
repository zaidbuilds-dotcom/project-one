import json
import threading
from datetime import datetime
from pathlib import Path
 
import backend_agent
import concepts
import frontend_agent
import manager_agent
import testing_agent
from llm_factory import BASE_DIR, emit_data, load_config, update_status
 
 
def _output_root():
    """Sites are saved OUTSIDE the project folder. Change it with "_output_dir" in config.json."""
    custom = str(load_config().get("_output_dir", "")).strip()
    if not custom:
        return BASE_DIR.parent / "ProjectONE-Sites"
    root = Path(custom).expanduser()
    return root if root.is_absolute() else (BASE_DIR / root).resolve()
 
 
OUTPUT_ROOT = _output_root()
MAX_FIX_ROUNDS = 2
WAIT_MINUTES = 20
 
 
class Approval:
    """The client's choice from the dashboard. Switched on by dashboard_server.py; in terminal mode the first concept is used."""
    def __init__(self):
        self.enabled, self.decision, self._ev = False, None, threading.Event()
 
    def reset(self):
        self.decision = None
        self._ev.clear()
 
    def decide(self, action, cid="", feedback=""):
        self.decision = {"action": action, "id": cid, "feedback": feedback}
        self._ev.set()
 
    def wait(self, seconds):
        if not self._ev.wait(seconds):
            return None
        d, self.decision = self.decision, None
        self._ev.clear()
        return d
 
 
approval = Approval()
 
 
def _choose_concept(task, brief, out_dir):
    update_status("frontend", "working", "Designer: preparing three design directions...", 45)
    try:
        items = concepts.propose(task, brief, out_dir)
    except Exception as e:
        print(f"[concepts] skipped: {e}")
        return None
    (Path(out_dir) / "concepts.json").write_text(json.dumps(
        [{k: c[k] for k in ("id", "label", "spec", "image")} for c in items], ensure_ascii=False, indent=1), encoding="utf-8")
    approval.reset()
    concepts.announce(items)
    update_status("frontend", "working", "Waiting for you to choose a design...", 48)
    while True:
        d = approval.wait(WAIT_MINUTES * 60)
        if d is None:
            chosen = items[0]
            break
        if d["action"] == "choose":
            chosen = next((c for c in items if c["id"] == d["id"]), items[0])
            break
        idx = next((i for i, c in enumerate(items) if c["id"] == d["id"]), 0)
        emit_data("concept_revising", id=d["id"])
        try:
            items[idx] = concepts.revise(items[idx], d.get("feedback", ""), task, brief, out_dir)
        except Exception as e:
            print(f"[concepts] revision failed: {e}")
        concepts.announce(items)
    emit_data("concept_chosen", id=chosen["id"], label=chosen["label"])
    concepts.adopt(chosen, out_dir)
    return chosen["spec"]
 
 
def latest_run_dir():
    ptr = OUTPUT_ROOT / "latest.txt"
    if ptr.exists():
        d = OUTPUT_ROOT / ptr.read_text(encoding="utf-8").strip()
        if d.is_dir():
            return d
    return None
 
 
def run_pipeline(brief):
    """Manager -> Frontend -> Backend -> Testing (with fix loop). Never raises."""
    out_dir = OUTPUT_ROOT / datetime.now().strftime("run_%Y%m%d_%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    (OUTPUT_ROOT / "latest.txt").write_text(out_dir.name, encoding="utf-8")
    try:
        tasks = manager_agent.manager_agent(brief)
        (out_dir / "tasks.json").write_text(json.dumps(tasks, indent=4), encoding="utf-8")
        spec = _choose_concept(tasks["frontend_task"], brief, out_dir) if approval.enabled else None
        frontend_agent.frontend_agent(tasks["frontend_task"], out_dir, brief=brief, spec=spec)
        backend_agent.backend_agent(tasks["backend_task"], out_dir)
 
        for rnd in range(MAX_FIX_ROUNDS + 1):
            result = testing_agent.testing_agent(tasks["frontend_task"], tasks["backend_task"], out_dir)
            if result["passed"] or rnd == MAX_FIX_ROUNDS:
                break
            fb = result["failures"]
            if fb["backend"]:
                backend_agent.backend_agent(tasks["backend_task"], out_dir, "\n".join(fb["backend"]))
            if fb["frontend"]:
                frontend_agent.frontend_agent(tasks["frontend_task"], out_dir, "\n".join(fb["frontend"]), brief)
 
        if result["passed"]:
            update_status("all", "done", f"Pipeline complete - saved in {out_dir}", 100)
        else:
            update_status("all", "done", "Pipeline finished with failing tests - see qa_report.txt", 100)
        print(f"\n--- PROJECT ONE PIPELINE COMPLETE ({out_dir}) ---")
    except Exception as e:
        print(f"\n[pipeline error] {e}")
        update_status("all", "error", f"Pipeline stopped: {e}")
    return out_dir
 