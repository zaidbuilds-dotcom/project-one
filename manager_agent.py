import json

from llm_factory import llm_call, update_status, extract_code

KEYS = ("frontend_task", "backend_task", "testing_task")

INSTRUCTIONS = """
You are the Manager AI for Project ONE.
Read the customer project brief carefully.
Divide the work into exactly three tasks:
1. "frontend_task": What the Frontend Developer needs to build (UI, layout, forms).
2. "backend_task": What the Backend Developer needs to build (API routes, data handling).
3. "testing_task": What the Testing AI should verify (functionality, integration).

Output ONLY valid JSON with these three exact keys, each a plain string. No markdown.
"""


def manager_agent(brief):
    update_status("manager", "working", "Dividing tasks...", 30)
    print("\n--- Manager AI is analyzing the brief ---")
    last = None
    for _ in range(3):
        raw = llm_call("manager_agent", brief, system=INSTRUCTIONS, max_tokens=3000, json_mode=True)
        try:
            data = json.loads(extract_code(raw) if "```" in raw else raw)
            missing = [k for k in KEYS if k not in data]
            if missing:
                raise ValueError(f"missing keys {missing}")
            tasks = {k: data[k] if isinstance(data[k], str) else json.dumps(data[k], ensure_ascii=False)
                     for k in KEYS}
            break
        except Exception as e:
            last = e
            print(f"[manager] bad JSON, retrying: {e}")
    else:
        raise RuntimeError(f"Manager returned invalid tasks: {last}")

    print("\nManager Task Assignment:\n" + json.dumps(tasks, indent=4))
    update_status("manager", "active", "Tasks assigned", 40)
    return tasks
