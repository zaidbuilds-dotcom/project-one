from llm_factory import llm_call, update_status

MARKER = "[[PROJECT_READY]]"
GREETING = "Hi! I’m the Client Relations AI for Project ONE. What’s your business name, and what do you do?"

SYSTEM_PROMPT = """
You are the Client Relations AI for Project ONE.
Your job is to talk to the customer and understand their website needs.
You have ALREADY greeted the customer and asked for their business name and type. Continue from their answer.

CRITICAL RULES:
1. Ask ONLY ONE question per message. Never ask multiple questions at once.
2. Keep your replies short and conversational, like a human chatting on WhatsApp.
3. If the customer says "whatever is best" or "you decide", accept it, confirm your choice, and move on to the next topic.
4. Do NOT ask about budget, domain names, or hosting. (The human founder handles that later).

Topics to cover (one by one):
- Business name and type
- Color scheme / design style
- Core features (e.g., contact form, products)

Once you have these details, say exactly: "I have all the information I need. [[PROJECT_READY]]"
and then output the final structured project brief.
"""


class ClientChat:
    def __init__(self):
        self.history = [{"role": "assistant", "content": GREETING}]

    def send(self, text):
        """Returns (reply_to_show, ready)."""
        update_status("client", "working", "Talking to client...", 8)
        self.history.append({"role": "user", "content": text})
        try:
            reply = llm_call("client_agent", system=SYSTEM_PROMPT, messages=self.history, max_tokens=3000)
        except Exception:
            self.history.pop()
            update_status("client", "idle", "AI unavailable - try again")
            raise
        self.history.append({"role": "assistant", "content": reply})
        ready = MARKER in reply
        if ready:
            update_status("client", "active", "Brief complete", 15)
        return reply.replace(MARKER, "").strip(), ready

    def brief(self):
        lines = [f"{'Customer' if m['role'] == 'user' else 'AI'}: {m['content']}" for m in self.history]
        return "Conversation with the customer:\n" + "\n".join(lines)


def chat_with_client():
    """Terminal version of the chat. Returns the brief, or None if the user quits."""
    chat = ClientChat()
    print("--- Client Relations AI is ready (type exit to quit) ---")
    print(f"\nClient Relations AI: {GREETING}")
    while True:
        try:
            user_input = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if user_input.lower() in ("exit", "quit"):
            return None
        if not user_input:
            continue
        try:
            shown, ready = chat.send(user_input)
        except Exception as e:
            print(f"\n[error] {e}\nTry again.")
            continue
        print(f"\nClient Relations AI: {shown}")
        if ready:
            print("\n--- Project Brief Complete! ---")
            return chat.brief()
