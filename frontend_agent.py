from pathlib import Path
 
import frontend_team
from llm_factory import llm_call_until, update_status
 
DESIGN_BRIEF = """
DESIGN QUALITY BAR (this must look like a real, professionally designed business website, not a template demo):
- Layout, in this order: sticky top navigation (business name + anchor links + a call-to-action button),
  hero section (strong headline, one-sentence subheading, primary and secondary buttons),
  a short trust strip or key numbers, a features/services section (3 to 6 highlights with inline SVG icons),
  an about or story section, a testimonials section (2 to 3 believable quotes), the contact form section, and a footer.
- Content: write realistic, specific copy for THIS business. Use the business name from the brief. NEVER use lorem ipsum,
  "Your Company", or placeholder text. Do not invent phone numbers or addresses; keep contact details generic.
- Colors: follow any color scheme or style in the brief. If none is given, choose one cohesive palette that suits the business.
  Never use purple, violet, or indigo. Define colors once as CSS variables (:root) with high-contrast text (WCAG AA).
- Typography: load one or two Google Fonts (a display font for headings, a clean sans for body) with a system-font fallback.
  Use a clear size scale, generous line-height (1.6 for body), and a max line width of about 65 characters for paragraphs.
- Spacing and shape: a consistent spacing scale (multiples of 8px), generous section padding (80px or more on desktop),
  rounded corners, soft layered shadows, subtle borders. Content width capped near 1100px and centered. Use overflow-x: clip on body (never overflow-x: hidden).
- Visuals: NO external image URLs. Use CSS gradients, shapes, patterns and inline SVG for illustration and icons.
  The hero should have a distinctive background (gradient, mesh or pattern), not a flat color.
- Interaction: smooth scrolling, hover and focus states on every link, button and card, a gentle fade-up reveal on scroll
  (via IntersectionObserver; content must stay fully visible if JavaScript is off), and a mobile menu toggle.
- Responsive: mobile-first, tested mentally at 360px, 768px and 1280px. No horizontal scrolling. Use CSS grid or flexbox.
- Accessibility: semantic HTML (header, nav, main, section, footer), one h1, labels on every form field,
  visible focus outlines, alt text or aria-hidden on SVGs, and respect prefers-reduced-motion.
- Size: keep the whole file under about 1100 lines. Write compact CSS (no repeated rules), at most 6 repeated items per list, and always finish the file with </script></body></html>.
- Honesty: if the request to the backend fails, show an ERROR message in #form-status. NEVER show a success message when the request failed, and never use browser alert().
- Form UX: disable the submit button while sending, show an inline status message in <div id="form-status" role="status" aria-live="polite"> under the form for sending, success and error,
  wrap fetch in try/catch, and clear the form after success.
"""
 
 
def _single_page(task, feedback, brief):
    prompt = f"""
    You are the Frontend Developer and UI designer AI for Project ONE.
    Write ONLY the raw HTML code for ONE self-contained file (inline CSS and JS).
    Do not include markdown formatting like ```html and do not add any explanation.
 
    FUNCTIONAL RULES YOU MUST FOLLOW EXACTLY:
    1. Include a fully working contact form <form id="contact-form"> with Name, Email, and Message fields.
       Use exactly these id AND name attributes: name, email, message. Use a <textarea> for message.
       Include <button type="submit" id="submit-btn"> and <div id="form-status" role="status" aria-live="polite"></div>.
    2. The form MUST have a visible submit button.
    3. You MUST include a <script> tag at the bottom that uses fetch() to send a POST request to
       ((location.port === '5000' ? '' : 'http://localhost:5000') + '/api/contact').
    4. The fetch() must send the form data as JSON (Content-Type: application/json, body: JSON.stringify).
    5. On success (response.ok), update #form-status with a clear confirmation and reset the form. Never use alert().
 
    {DESIGN_BRIEF}
 
    Frontend task from the manager:
    {task}
    """
    if brief:
        prompt += "\n\nFull customer conversation (use it for the business name, tone, colors and style):\n" + brief
    if feedback:
        prompt += ("\n\nYour previous version FAILED these automated tests. "
                   "Fix ALL of them and output the complete corrected file:\n" + feedback)
 
    return llm_call_until("frontend_agent", prompt, lambda c: "</html>" in c.lower(), max_tokens=16000)
 
 
def frontend_agent(task, out_dir, feedback=None, brief=None, spec=None):
    update_status("frontend", "working", "Fixing UI issues..." if feedback else "Frontend team starting...", 50)
    print("\n--- Frontend team is designing the website ---")
    try:
        html = frontend_team.build_site(task, brief, out_dir, feedback, spec)
    except Exception as e:
        print(f"[frontend] team build failed ({e}); building a single page instead")
        update_status("frontend", "working", "Team build failed - building a single page instead", 55)
        html = _single_page(task, feedback, brief)
    if "<html" not in html.lower() and "<!doctype" not in html.lower():
        raise RuntimeError("Frontend did not produce an HTML page")
    (Path(out_dir) / "index.html").write_text(html, encoding="utf-8")
    print("Frontend code saved to index.html")
    update_status("frontend", "active", "UI complete", 62)
 