import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
 
import concepts
import frontend_team
import pipeline
 
RAW = {"summary": "Burger bar", "brand": {"name": "Smash Co", "tagline": "Stacked right"}, "theme_object": "burger",
       "palette": {"primary": "#1b1b1b", "accent": "#c8321e", "bg": "#f5efe6", "text": "#1b1b1b"}, "fonts": {"display": "Bebas Neue", "body": "Inter"},
       "style": "bold", "cursor": "burger", "signature_motion": "bun parts", "scroll_motion": "curtains",
       "sections": [{"id": "hero", "kind": "hero", "title": "Hero", "layout": "x", "copy": "Smash", "images": ["hero-img"]}],
       "images": [{"id": "hero-img", "prompt": "smash burger"}]}
 
 
class ConceptTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        concepts.creative_director.direct = lambda task, brief, hint="", refs=3: (self.calls.append(hint), json.loads(json.dumps(RAW)))[1]
        concepts.generate_image = lambda prompt, path, **k: (Path(path).parent.mkdir(parents=True, exist_ok=True), Path(path).write_bytes(b"\xff\xd8\xff" + b"0" * 2000))
        concepts.image_ready = lambda: True
 
    def test_three_directions_with_previews_and_public_view(self):
        with tempfile.TemporaryDirectory() as t:
            items = concepts.propose("task", "brief", t)
            self.assertEqual([c["id"] for c in items], ["c1", "c2", "c3"])
            self.assertTrue(all((Path(t) / c["image"]).exists() for c in items))
            pub = concepts.public(items)
            self.assertEqual(pub[0]["name"], "Smash Co")
            self.assertTrue(pub[0]["image"].startswith("/preview/concepts/"))
            self.assertEqual(set(pub[0]["palette"]), {"primary", "accent", "bg", "text"})
 
    def test_adopt_copies_preview_into_assets_and_photographer_reuses_it(self):
        with tempfile.TemporaryDirectory() as t:
            c = concepts.propose("task", "brief", t)[1]
            concepts.adopt(c, t)
            self.assertTrue((Path(t) / "assets" / "hero-img.jpg").exists())
            made = []
            frontend_team.image_ready = lambda: True
            frontend_team.generate_image = lambda *a, **k: made.append(a)
            self.assertEqual(frontend_team.make_images(c["spec"], t), {"hero-img": "assets/hero-img.jpg"})
            self.assertEqual(made, [])  # nothing regenerated
 
    def test_approval_choose_and_revise_flow(self):
        with tempfile.TemporaryDirectory() as t:
            pipeline.approval.enabled = True
            concepts.revise = lambda c, fb, task, brief, out: {**c, "label": c["label"] + " (revised)"}
 
            def client():
                time.sleep(0.3)
                pipeline.approval.decide("revise", "c2", "darker")
                time.sleep(0.4)
                pipeline.approval.decide("choose", "c2")
 
            threading.Thread(target=client, daemon=True).start()
            spec = pipeline._choose_concept("task", "brief", Path(t))
            self.assertEqual(spec["brand"]["name"], "Smash Co")
            saved = json.loads((Path(t) / "concepts.json").read_text())
            self.assertEqual(len(saved), 3)
            events = [json.loads(l)["kind"] for l in Path(pipeline.__file__).with_name("events.jsonl").read_text().splitlines()]
            for k in ("concepts", "concept_revising", "concept_chosen"):
                self.assertIn(k, events)
            pipeline.approval.enabled = False
 
 
 
class MissingFileCheck(unittest.TestCase):
    def test_missing_cursor_file_is_reported(self):
        import testing_agent
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "index.html").write_text('<!DOCTYPE html><html><body><form id="contact-form"><textarea id="message" name="message"></textarea>'
                                          '<button type="submit">Go</button><div id="form-status"></div></form>'
                                          '<script>const c=new Image();c.src="cursor.svg";fetch("http://localhost:5000/api/contact",{method:"POST"})</script></body></html>', encoding="utf-8")
            rows = {n: (ok, dd) for n, ok, dd in testing_agent._frontend_tests(d)}
            ok, detail = rows["every local file the page refers to exists (cursor, icons, fonts)"]
            self.assertFalse(ok)
            self.assertIn("cursor.svg", detail)
            (d / "cursor.svg").write_text("<svg/>")
            rows = {n: (ok, dd) for n, ok, dd in testing_agent._frontend_tests(d)}
            self.assertTrue(rows["every local file the page refers to exists (cursor, icons, fonts)"][0])
 
 
if __name__ == "__main__":
    unittest.main()
 