from pathlib import Path

from llm_factory import extract_code, llm_call, update_status


def backend_agent(task, out_dir, feedback=None):
    update_status("backend", "working", "Fixing server issues..." if feedback else "Writing Flask...", 65)
    print("\n--- Backend AI is building the server ---")

    prompt = """
    You are the Backend Developer AI for Project ONE.
    Write ONLY the raw Python code for a Flask server. Do not include markdown formatting like ```python.

    STRICT RULES YOU MUST FOLLOW:
    1. Import Path from pathlib, Flask, request, jsonify, send_from_directory, and CORS (from flask_cors import CORS).
    2. Initialize the Flask app as a module-level variable named `app` and enable CORS for all routes.
    3. Define BASE_DIR = Path(__file__).resolve().parent.
       Serve the static website when visited directly:
       - `@app.route("/")` returns `send_from_directory(BASE_DIR, "index.html")`
       - `@app.route("/assets/<path:filename>")` returns `send_from_directory(BASE_DIR / "assets", filename)`
    4. Create a POST route exactly at '/api/contact'.
    5. It must accept JSON data with 'name', 'email', and 'message'. Read it with `request.get_json(silent=True)` and treat a missing or non-dict body as `{}`.
    6. Strip string values (and treat non-strings as empty). Check if any of `name`, `email`, `message` is empty after `.strip()`. Also reject an email without `@`. If invalid, return JSON `{"status": "error", "error": "..."}` with a 400 status code.
    7. Print the received data to the terminal.
    8. Return a JSON response `{"status": "success", "message": "Message received"}` with a 200 status code.
    9. Run the app on host '0.0.0.0' and port 5000, but ONLY inside `if __name__ == '__main__':`.
    10. DO NOT use SQLAlchemy, databases, or external email services. Keep it simple.

    Task: <<TASK>>
    """.replace("<<TASK>>", str(task))
    if feedback:
        prompt += ("\n\nYour previous version FAILED these automated tests. "
                   "Fix ALL of them and output the complete corrected file:\n" + feedback)

    code = None
    for _ in range(3):
        code = extract_code(llm_call("backend_agent", prompt, max_tokens=8000))
        try:
            compile(code, "app.py", "exec")
            break
        except SyntaxError as e:
            print(f"[backend] syntax error, asking AI to fix: {e}")
            prompt += f"\n\nYour last answer had a SyntaxError ({e}). Output the full corrected code only."
    else:
        raise RuntimeError("Backend AI kept producing invalid Python")

    (Path(out_dir) / "app.py").write_text(code, encoding="utf-8")
    print("Backend code saved to app.py")
    update_status("backend", "active", "Server complete", 78)
