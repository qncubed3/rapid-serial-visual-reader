"""Tests for rsvp. Run from the project folder:  python -m unittest discover -s tests"""
import json
import queue
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import rsvp  # noqa: E402

TEXT = ("The quick brown fox jumps. It lands softly, then runs away.\n\n"
        "Second paragraph starts here. Caching makes the second read fast.\n\n"
        "Third paragraph is short.")


class FakeView:
    """Stands in for the window: records drawing and runs timers on a fake clock."""

    def __init__(self):
        self.t, self.timers, self.n, self.drawn, self.hidden = 0, {}, 0, [], 0

    def show(self): pass
    def hide(self): self.hidden += 1
    def draw(self, word, a, context, progress, title, status, colour="white"):
        self.drawn.append((word, context, status))
        self.last = {"word": word, "anchor": a, "colour": colour}
    def cancel(self, h): self.timers.pop(h, None)

    def after(self, ms, fn):
        self.n += 1
        self.timers[self.n] = (self.t + ms, fn)
        return self.n

    def advance(self, ms):
        end = self.t + ms
        while self.timers and min(d for d, _ in self.timers.values()) <= end:
            h = min(self.timers, key=lambda k: self.timers[k][0])
            self.t, fn = self.timers.pop(h)
            fn()
        self.t = end


class TextTests(unittest.TestCase):
    def test_anchor(self):
        for word, i in {"a": 0, "it": 1, "house": 1, "houses": 2, "beautiful": 2,
                        "everywhere": 3, "internationally": 4, '"house,': 2}.items():
            self.assertEqual(rsvp.anchor(word), i, word)

    def test_split(self):
        words = rsvp.split_text(TEXT)
        self.assertEqual(words[0], ("The", 0, 0))
        self.assertEqual(words[-1], ("short.", 2, 4))
        self.assertEqual(rsvp.split_text("Ask Dr. Smith, e.g. later. Done")[-1], ("Done", 0, 1))

    def test_strips_stray_markdown(self):
        self.assertEqual([w for w, _, _ in rsvp.split_text("## Title\n\n**bold** `code`")],
                         ["Title", "bold", "code"])

    def test_paragraph_end_ends_sentence(self):
        self.assertEqual(rsvp.split_text("no full stop\n\nnext")[-1], ("next", 1, 1))

    def test_delay(self):
        self.assertAlmostEqual(rsvp.delay_ms("hi", False, 600), 100)
        self.assertAlmostEqual(rsvp.delay_ms("hi,", False, 600), 150)
        self.assertAlmostEqual(rsvp.delay_ms("done.", True, 600), 250 + 300)
        self.assertAlmostEqual(rsvp.delay_ms("extraordinary", False, 600), 130)
        self.assertAlmostEqual(rsvp.delay_ms("hi", False, 600, ramp=0), 100 / 0.6)

    def test_find_phrase(self):
        words = rsvp.split_text(TEXT)
        self.assertEqual(words[rsvp.find_phrase(words, "lands SOFTLY, then", 0)][0], "lands")
        self.assertLess(rsvp.find_phrase(words, "second", 0), rsvp.find_phrase(words, "second", len(words)))
        self.assertEqual(words[rsvp.find_phrase(words, "the bit about caching reads", 0)][0], "Caching")
        self.assertIsNone(rsvp.find_phrase(words, "zebra crossing", 0))


class EmphasisTests(unittest.TestCase):
    def test_kinds(self):
        cases = {"not": "negation", "Never,": "negation", "don't": "negation", "isn\u2019t.": "negation",
                 "without": "negation", "42": "number", "3.5%": "number", "$20,": "number",
                 "twelve": "number", "half": "number", "only": "qualifier", "Unless": "qualifier",
                 "might": "qualifier", "almost": "qualifier", "(except)": "qualifier"}
        for word, kind in cases.items():
            self.assertEqual(rsvp.emphasis_kind(word), kind, word)

    def test_ordinary_words_are_not_marked(self):
        for word in ("the", "notable", "nothingness", "only-child", "knot", "cannon", "mayor", "known", "—"):
            self.assertIsNone(rsvp.emphasis_kind(word), word)

    def test_hold_is_on_top_of_existing_timing(self):
        self.assertAlmostEqual(rsvp.delay_ms("not", False, 600, emphasize=True), 100 * rsvp.EMPHASIS_HOLD)
        self.assertAlmostEqual(rsvp.delay_ms("not.", False, 600, emphasize=True), 100 * rsvp.EMPHASIS_HOLD * 2.5)
        self.assertAlmostEqual(rsvp.delay_ms("not", False, 600), 100)

    def test_mark_preview(self):
        res = rsvp.mark_preview("It does not cost 5 dollars, only 3.")
        self.assertEqual([(m["word"], m["kind"]) for m in res["marked"]],
                         [("not", "negation"), ("5", "number"), ("only", "qualifier"), ("3.", "number")])
        self.assertEqual(res["preview"], "It does [not] cost [5] dollars, [only] [3.]")

    def test_reader_off_by_default_then_on(self):
        view = FakeView()
        r = rsvp.Reader(view)
        r.wpm = 600
        r.handle("play", {"text": "Do not stop."})
        view.advance(170)                                  # "Do" (eased in) -> "not"
        self.assertEqual(view.last["word"], "not")
        self.assertEqual(view.last["colour"], "white")
        self.assertFalse(r.handle("status")["emphasis"])
        self.assertTrue(r.handle("emphasis", {"mode": "on"})["emphasis"])
        r.handle("seek", {"phrase": "do not"})            # restart the sentence with emphasis on
        view.advance(170)
        self.assertEqual(view.last["word"], "not")
        self.assertEqual(view.last["colour"], rsvp.EMPHASIS_COLOUR)
        self.assertEqual(view.last["anchor"], rsvp.anchor("not"))  # anchor letter unchanged
        self.assertIn("emphasis", view.drawn[-1][2])
        self.assertEqual(r.handle("status")["wpm"], 600)            # speed setting unchanged

    def test_emphasis_holds_marked_word_longer(self):
        def time_on_second_word(emphasis):
            view = FakeView()
            r = rsvp.Reader(view)
            r.wpm, r.emphasis = 600, emphasis
            r.handle("play", {"text": "Do not stop now."})
            view.advance(167)                       # first word: 100 / 0.6
            start = view.t
            while view.last["word"] == "not":
                view.advance(1)
            return view.t - start
        plain, held = time_on_second_word(False), time_on_second_word(True)
        self.assertAlmostEqual(held / plain, rsvp.EMPHASIS_HOLD, delta=0.05)

    def test_toggle_errors_and_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "state.json"
            r = rsvp.Reader(FakeView(), f)
            self.assertTrue(r.handle("emphasis")["emphasis"])      # toggle
            self.assertFalse(r.handle("emphasis", {"mode": "sideways"})["ok"])
            self.assertTrue(rsvp.Reader(FakeView(), f).emphasis)
            self.assertFalse(r.handle("emphasis", {"mode": "off"})["emphasis"])


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.view = FakeView()
        self.r = rsvp.Reader(self.view)
        self.r.wpm = 600

    def play(self, text=TEXT, **kw):
        res = self.r.handle("play", {"text": text, **kw})
        self.assertTrue(res["ok"], res)
        return res

    def word(self):
        return self.r.info()["sentence"], self.view.drawn[-1][0]

    def test_play_to_end_then_hide(self):
        self.assertEqual(self.play("one two three.")["words"], 3)
        self.assertEqual(self.view.drawn[-1][0], "one")
        self.view.advance(170)  # first word eases in: 100 / 0.6 ms
        self.assertEqual(self.view.drawn[-1][0], "two")
        self.view.advance(5000)
        self.assertEqual(self.view.drawn[-1][0], "\u25a0")
        self.assertEqual(self.r.handle("status")["state"], "finished")
        self.assertEqual(self.view.hidden, 1)

    def test_pause_resume(self):
        self.play()
        self.view.advance(1000)
        res = self.r.handle("pause")
        pos = res["word"]
        self.assertEqual(res["state"], "paused")
        self.assertTrue(self.view.drawn[-1][1])  # sentence shown while paused
        self.view.advance(5000)
        self.assertEqual(self.r.handle("status")["word"], pos)
        self.assertEqual(self.r.handle("resume")["state"], "playing")

    def test_navigation(self):
        self.play()
        self.assertEqual(self.r.handle("forward", {"n": 3})["sentence"], "Caching makes the second read fast.")
        self.assertEqual(self.r.handle("back")["sentence"], "Second paragraph starts here.")
        self.assertEqual(self.r.handle("back", {"n": 9})["word"], 1)
        self.assertEqual(self.r.handle("paragraph", {"which": "3"})["sentence"], "Third paragraph is short.")
        self.assertEqual(self.r.handle("paragraph", {"which": "prev"})["paragraph"], 2)
        self.assertFalse(self.r.handle("paragraph", {"which": "7"})["ok"])

    def test_seek(self):
        self.play()
        res = self.r.handle("seek", {"phrase": "runs away"})
        self.assertEqual((res["sentence"], res["state"]), ("It lands softly, then runs away.", "playing"))
        self.assertFalse(self.r.handle("seek", {"phrase": "zebra"})["ok"])

    def test_speed(self):
        self.assertEqual(self.r.handle("speed", {"value": "+25"})["wpm"], 625)
        self.assertEqual(self.r.handle("speed", {"value": "-25"})["wpm"], 600)
        self.assertEqual(self.r.handle("speed", {"value": "5000"})["wpm"], 1000)
        self.assertFalse(self.r.handle("speed", {"value": "fast"})["ok"])

    def test_follow_up_then_return(self):
        self.play(title="original")
        self.r.handle("forward", {"n": 2})
        pos = self.r.handle("pause")["word"]
        self.assertEqual(self.play("An answer to your question.")["id"], "t2")
        self.assertEqual(self.r.handle("open", {"id": "t1"})["word"], pos)
        res = self.r.handle("open", {"id": "t1", "at": "third paragraph"})
        self.assertEqual(res["sentence"], "Third paragraph is short.")
        self.assertEqual([t["id"] for t in self.r.handle("list")["texts"]], ["t2", "t1"])
        self.assertFalse(self.r.handle("open", {"id": "t9"})["ok"])

    def test_same_text_again_replays_without_duplicate(self):
        self.play("Copy me.", title="Clipboard")
        self.view.advance(5000)
        res = self.play("Copy me.", title="Clipboard")
        self.assertEqual(res["id"], "t1")
        self.assertEqual(self.r.handle("status")["state"], "playing")
        self.assertEqual(len(self.r.handle("list")["texts"]), 1)
        self.assertEqual(self.play("Something new.")["id"], "t2")

    def test_history_limit(self):
        for i in range(rsvp.HISTORY + 3):
            self.play(f"text {i}.")
        texts = self.r.handle("list")["texts"]
        self.assertEqual(len(texts), rsvp.HISTORY)
        self.assertEqual(texts[0]["id"], f"t{rsvp.HISTORY + 3}")

    def test_text_numbered(self):
        self.play()
        text = self.r.handle("text", {"numbered": True})["text"]
        self.assertTrue(text.startswith("[P1] The quick"))
        self.assertTrue(text.endswith("\n\n[P3] Third paragraph is short."))

    def test_errors(self):
        self.assertEqual(self.r.handle("status")["state"], "idle")
        self.assertFalse(self.r.handle("pause")["ok"])
        self.assertFalse(self.r.handle("play", {"text": "  "})["ok"])
        self.assertFalse(self.r.handle("bogus")["ok"])

    def test_state_is_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "state.json"
            r = rsvp.Reader(FakeView(), f)
            r.handle("play", {"text": TEXT, "title": "saved"})
            r.handle("forward", {"n": 2})
            r.handle("speed", {"value": "700"})
            r.handle("pause")
            r2 = rsvp.Reader(FakeView(), f)
            st = r2.handle("status")
            self.assertEqual((st["title"], st["word"], st["wpm"]), ("saved", r.info()["word"], 700))
            self.assertEqual(r2.handle("play", {"text": "next."})["id"], "t2")
            f.write_text("{broken", encoding="utf-8")
            self.assertEqual(rsvp.Reader(FakeView(), f).handle("status")["state"], "idle")


class ServerTests(unittest.TestCase):
    def test_round_trip(self):
        sock = socket.create_server(("127.0.0.1", 0))
        inbox = queue.Queue()
        threading.Thread(target=rsvp.serve, args=(sock, inbox), daemon=True).start()
        r = rsvp.Reader(FakeView())

        def pump():
            req, reply = inbox.get()
            reply.put(r.handle(req["cmd"], req["args"]))
        threading.Thread(target=pump, daemon=True).start()
        with socket.create_connection(sock.getsockname()) as c:
            c.sendall((json.dumps({"cmd": "play", "args": {"text": "h\u00e9llo."}}) + "\n").encode())
            self.assertTrue(json.loads(c.makefile("rb").readline())["ok"])
        sock.close()


if __name__ == "__main__":
    unittest.main()
