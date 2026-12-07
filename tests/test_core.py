import tempfile
import unittest
from pathlib import Path

import creative_director
import dashboard_server
import frontend_team
import llm_factory
import testing_agent


class CoreTests(unittest.TestCase):
    def test_strip_think_removes_closed_and_leading_blocks(self):
        self.assertEqual(llm_factory._strip_think("<think>abc</think>hello"), "hello")
        self.assertEqual(llm_factory._strip_think("reasoning</think>  {\"ok\": 1}"), "{\"ok\": 1}")

    def test_contrast_and_unpurple_guards(self):
        spec = frontend_team.normalize_spec({
            "brand": {"name": "Volt", "tagline": "Fast"},
            "palette": {
                "primary": "#7b2cbf",  # purple -> replaced
                "accent": "#C6F432",   # bright lime
                "bg": "#0D0D0D",
                "text": "#111111",     # unreadable dark-on-dark -> auto-fixed
            },
            "sections": [{"id": "hero", "kind": "hero", "title": "Hero", "brief": "Hi"}],
        })
        self.assertNotEqual(spec["palette"]["primary"].lower(), "#7b2cbf")
        self.assertGreaterEqual(frontend_team._contrast_ratio(spec["palette"]["bg"], spec["palette"]["text"]), 4.5)
        self.assertEqual(frontend_team._ink_for("#C6F432"), "#111111")
        ids = [s["id"] for s in spec["sections"]]
        self.assertEqual(ids[0], "nav")
        self.assertIn("contact", ids)
        self.assertEqual(ids[-1], "footer")

    def test_creative_director_to_spec_cleans_and_binds_hero_image(self):
        spec = creative_director.to_spec({
            "summary": "Minimal bakery",
            "images": [{"id": "Hero Photo!", "prompt": "warm sourdough"}],
            "sections": [{"id": "hero", "kind": "hero", "title": "Hero", "layout": "Full bleed", "copy": "Fresh daily"}],
        })
        self.assertEqual(spec["images"][0]["id"], "herophoto")
        self.assertEqual(spec["sections"][0]["images"], ["herophoto"])

    def test_section_check_catches_external_urls_and_unbalanced_tags(self):
        s_ok = {"id": "hero", "kind": "hero", "title": "Hero"}
        bad_img = '<section id="hero"><img src="https://evil.com/x.jpg"></section>'
        self.assertIn("external image URL", frontend_team._check(bad_img, ".sec-hero{color:#111}", s_ok))

        bad_html = '<section id="hero"><div><span>Hi</section>'
        self.assertIn("unclosed", frontend_team._check(bad_html, ".sec-hero{color:#111}", s_ok))

    def test_testing_agent_frontend_and_backend_harness(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "assets").mkdir()
            (d / "assets" / "hero.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 1200)
            parts = {
                "nav": {"markup": '<header id="nav" class="nav"><a href="#hero">Brand</a><ul id="nav-menu"><li><a href="#contact">Contact</a></li></ul><button class="nav-toggle" aria-expanded="false" aria-controls="nav-menu" aria-label="Menu">Menu</button></header>', "css": ".nav{display:flex}"},
                "hero": {"markup": '<section id="hero" class="sec sec-hero"><img src="assets/hero.jpg" alt="Hero"><h1>Real Craft</h1></section>', "css": ".sec-hero{min-height:80vh}"},
                "contact": {"markup": '<section id="contact" class="sec sec-contact"><form id="contact-form"><label for="name">Name</label><input id="name" name="name"><label for="email">Email</label><input id="email" name="email" type="email"><label for="message">Message</label><textarea id="message" name="message"></textarea><button type="submit" id="submit-btn" class="btn btn-primary">Send</button><div id="form-status"></div></form></section>', "css": ".sec-contact{padding:4rem 0}"},
                "footer": {"markup": '<footer id="footer" class="sec sec-footer"><p>Brand</p></footer>', "css": ".sec-footer{padding:2rem 0}"},
            }
            spec = frontend_team.normalize_spec({
                "brand": {"name": "Brand", "tagline": "Craft"},
                "sections": [
                    {"id": "nav", "kind": "nav", "title": "Nav"},
                    {"id": "hero", "kind": "hero", "title": "Hero"},
                    {"id": "contact", "kind": "contact_form", "title": "Contact"},
                    {"id": "footer", "kind": "footer", "title": "Footer"},
                ],
            })
            html = frontend_team.assemble(spec, parts, "document.addEventListener('DOMContentLoaded',()=>{});")
            (d / "index.html").write_text(html, encoding="utf-8")
            (d / "app.py").write_text(
                "from pathlib import Path\n"
                "from flask import Flask, request, jsonify, send_from_directory\n"
                "from flask_cors import CORS\n"
                "app = Flask(__name__)\n"
                "CORS(app)\n"
                "BASE = Path(__file__).resolve().parent\n"
                "@app.route('/')\n"
                "def home(): return send_from_directory(BASE, 'index.html')\n"
                "@app.route('/api/contact', methods=['POST'])\n"
                "def contact():\n"
                "    data = request.get_json(silent=True)\n"
                "    if not isinstance(data, dict): return jsonify(status='error'), 400\n"
                "    vals = [str(data.get(k, '')).strip() for k in ('name', 'email', 'message')]\n"
                "    if not all(vals): return jsonify(status='error'), 400\n"
                "    return jsonify(status='success'), 200\n",
                encoding="utf-8",
            )
            fe = testing_agent._frontend_tests(d)
            be = testing_agent._backend_tests(d)
            self.assertTrue(all(ok for _, ok, _ in fe), [r for r in fe if not r[1]])
            self.assertTrue(all(ok for _, ok, _ in be), [r for r in be if not r[1]])

    def test_dashboard_routes(self):
        client = dashboard_server.app.test_client()
        with client.get("/") as r:
            self.assertEqual(r.status_code, 200)
        cfg = client.get("/api/config")
        self.assertEqual(cfg.status_code, 200)
        self.assertIn("models", cfg.get_json())
        self.assertEqual(client.get("/api/state").status_code, 200)


if __name__ == "__main__":
    unittest.main()
