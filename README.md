# Project ONE

An AI-powered web agency where specialized AI agents collaborate to interview a client, design and build a bespoke website + Flask backend, generate custom photography, and run automated QA tests—powered entirely by free-tier LLM and image APIs.

## Team Architecture

1. **Client Relations AI** (`client_agent.py`) — Interviews the customer one question at a time until requirements are complete.
2. **Manager AI** (`manager_agent.py`) — Breaks the brief into `frontend_task`, `backend_task`, and `testing_task`.
3. **Frontend Department** (`creative_director.py` + `frontend_team.py` + `image_factory.py`)
   - **Creative Director**: Crafts a custom design spec inspired by `references/` and strict anti-slop house rules.
   - **Photographer**: Generates bespoke images via Cloudflare Workers AI (`@cf/black-forest-labs/flux-1-schnell`).
   - **Section Builders**: Build each section in parallel with tag-balance, asset, and word-count validation.
   - **Quality Reviewer**: Audits the assembled sections and sends targeted fixes back to builders.
   - **JS Engineer + Assembler**: Combines deterministic core plumbing (`P1`, mobile nav, scroll reveal, contact form) with bespoke scroll choreography and custom cursor.
4. **Backend AI** (`backend_agent.py`) — Generates a Flask server (`app.py`) serving `index.html`, `assets/`, and `POST /api/contact`.
5. **Testing AI** (`testing_agent.py`) — Runs real Flask `test_client()` checks in an isolated subprocess plus HTML/asset audits, triggering up to 2 automated fix rounds.

## Setup

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file with your free API keys:

```env
GROQ_API_KEY=...
GEMINI_API_KEY=...
MOTHER_GEMINI_KEY=...
NVIDIA_API_KEY=...
CLOUDFLARE_ACCOUNT_ID=...
CLOUDFLARE_API_TOKEN=...
```

## Run

- **Dashboard (recommended):**
  ```bash
  python dashboard_server.py
  ```
  Open `http://127.0.0.1:8000` in your browser.
- **Terminal mode:**
  ```bash
  python run_company.py
  ```
- **Model & image diagnostics:**
  ```bash
  python check_models.py
  python check_images.py
  ```
- **Offline self-tests:**
  ```bash
  python -m unittest discover -s tests -v
  ```

Generated websites are saved outside the repo in `../ProjectONE-Sites` (configurable via `_output_dir` in `config.json`).
