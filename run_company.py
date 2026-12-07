"""Terminal mode. (For the dashboard, run dashboard_server.py instead.)"""
from client_agent import chat_with_client
from llm_factory import mark_start, update_status
from pipeline import run_pipeline

if __name__ == "__main__":
    mark_start()
    update_status("client", "working", "Waiting for the customer...")
    brief = chat_with_client()
    if brief:
        run_pipeline(brief)
    else:
        update_status("all", "error", "Cancelled before the brief was finished")
