"""rsvp: a tiny Spritz-style speed reader that Skydive (or anyone) drives from the command line.

    python rsvp.py play --clip             read whatever is on the clipboard
    python rsvp.py play --file notes.txt   (or: play "some text", or pipe text in)
    python rsvp.py pause | resume | hide | quit
    python rsvp.py back [N] | forward [N]  move N sentences and play
    python rsvp.py paragraph 3|prev|next   play from a paragraph
    python rsvp.py seek "phrase"           play from the sentence containing a phrase
    python rsvp.py speed 600|+25|-25
    python rsvp.py emphasis on|off         hold negations, numbers, qualifiers longer, in amber
    python rsvp.py marks --file x.txt      preview which words emphasis picks (no window)
    python rsvp.py status | list | text [--numbered] | open ID [--at "phrase"]

The first command starts the reader window in the background. Later commands talk to it over
localhost and print one line of JSON. Keys in the window: Space, Left/Right, Up/Down, Esc.
"""
import argparse
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

# ---- settings -------------------------------------------------------------------------------
PORT = 47613
WPM, WPM_MIN, WPM_MAX, WPM_STEP = 550, 200, 1000, 25
SENTENCE_PAUSE, CLAUSE_PAUSE, LONG_WORD_PAUSE = 2.5, 1.5, 1.3  # x one word's time
PARAGRAPH_PAUSE = 3.0      # extra word-times after a paragraph
LONG_WORD = 8              # letters
RAMP_WORDS = 8             # ease in from 60% speed over this many words after (re)starting
HISTORY = 20               # texts kept
EMPHASIS_HOLD = 1.4        # optional emphasis: x time for negations, numbers and qualifiers
EMPHASIS_COLOUR = "#ffc845"  # their letters turn amber; the anchor letter stays red
FONT, FONT_PX, SMALL_PX = "Consolas", 64, 16
WIDTH, HEIGHT = 1100, 240
HOME = Path(os.environ.get("RSVP_HOME") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "rsvp")

# ---- text -----------------------------------------------------------------------------------
ABBREVIATIONS = {"e.g.", "i.e.", "mr.", "mrs.", "ms.", "dr.", "vs."}


def split_text(text):
    """Text -> list of (word, paragraph, sentence). Blank lines separate paragraphs."""
    text = re.sub(r"(?m)^\s*#+\s*", "", text.replace("\r", "")).replace("*", "").replace("`", "")
    words, sent = [], 0
    paras = [p.split() for p in re.split(r"\n\s*\n", text)]
    for p, toks in enumerate(t for t in paras if t):
        for i, w in enumerate(toks):
            words.append((w, p, sent))
            ends = w.rstrip("\"')]").endswith((".", "!", "?")) and w.lower() not in ABBREVIATIONS
            if ends or i == len(toks) - 1:
                sent += 1
    return words


def anchor(word):
    """Index of the red letter: a little left of centre, by word length."""
    letters = [i for i, c in enumerate(word) if c.isalnum()]
    if not letters:
        return len(word) // 2
    n = letters[-1] - letters[0] + 1
    return min(letters[0] + (0 if n == 1 else 1 if n <= 5 else 2 if n <= 9 else 3 if n <= 13 else 4), letters[-1])


# Optional emphasis: a plain word-list heuristic for words that often change what a sentence
# means. It looks at single words only, so it misses phrasing ("fail to") and sometimes marks
# harmless uses ("one of them"). See `rsvp marks` to check what it picks.
NEGATIONS = {"not", "no", "never", "none", "nothing", "nobody", "nowhere", "neither", "nor",
             "without", "cannot", "hardly", "barely"}
NUMBER_WORDS = {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
                "ten", "eleven", "twelve", "twenty", "thirty", "forty", "fifty", "hundred",
                "thousand", "million", "billion", "half", "twice", "double", "triple", "percent"}
QUALIFIERS = {"only", "except", "unless", "but", "however", "although", "despite", "instead",
              "may", "might", "could", "possibly", "probably", "likely", "unlikely", "perhaps",
              "maybe", "always", "sometimes", "rarely", "usually", "all", "every", "some", "few",
              "most", "least", "almost", "nearly", "approximately", "roughly", "must"}


def emphasis_kind(word):
    """'negation', 'number', 'qualifier' or None, from the word alone (case and punctuation ignored)."""
    w = word.lower().replace("\u2019", "'").strip(".,;:!?\"'()[]{}\u2014\u2013-\u2026")
    if any(c.isdigit() for c in w):
        return "number"
    if w in NEGATIONS or w.endswith("n't"):
        return "negation"
    if w in NUMBER_WORDS:
        return "number"
    if w in QUALIFIERS:
        return "qualifier"
    return None


def mark_preview(text):
    """Which words emphasis would pick, and the text with them [bracketed]."""
    words = [w for w, _, _ in split_text(text)]
    marked = [{"word": w, "kind": emphasis_kind(w), "index": i + 1}
              for i, w in enumerate(words) if emphasis_kind(w)]
    preview = " ".join(f"[{w}]" if emphasis_kind(w) else w for w in words)
    return {"marked": marked, "count": len(marked), "words": len(words), "preview": preview}


def delay_ms(word, para_end, wpm, ramp=RAMP_WORDS, emphasize=False):
    base = 60000 / wpm
    d = base
    if emphasize:
        d *= EMPHASIS_HOLD
    core = word.rstrip("\"')]")
    if core.endswith((".", "!", "?")):
        d *= SENTENCE_PAUSE
    elif core.endswith((",", ";", ":", "-", "\u2014", "\u2013")):
        d *= CLAUSE_PAUSE
    if sum(c.isalnum() for c in word) > LONG_WORD:
        d *= LONG_WORD_PAUSE
    if para_end:
        d += base * PARAGRAPH_PAUSE
    if ramp < RAMP_WORDS:
        d /= 0.6 + 0.4 * ramp / RAMP_WORDS
    return d


FILLER = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "is", "it", "that", "this",
          "about", "part", "bit", "where", "said", "says", "talks"}


def norm(w):
    return re.sub(r"\W", "", w.lower())


def find_phrase(words, phrase, near):
    """Index of the word where `phrase` starts (closest to `near`). Ignores case and punctuation.
    If there is no exact match, falls back to the sentence sharing the most words with it."""
    target = [norm(w) for w in phrase.split() if norm(w)]
    if not target:
        return None
    seq = [(i, norm(w)) for i, (w, _, _) in enumerate(words) if norm(w)]
    hits = [seq[k][0] for k in range(len(seq) - len(target) + 1)
            if [w for _, w in seq[k:k + len(target)]] == target]
    if hits:
        return min(hits, key=lambda i: abs(i - near))
    key = set(target) - FILLER or set(target)
    best, best_score = None, 0.0
    for s in sorted({s for _, _, s in words}):
        idx = [i for i, (_, _, ws) in enumerate(words) if ws == s]
        score = len(key & {norm(words[i][0]) for i in idx}) / len(key)
        if score > best_score:
            best, best_score = idx[0], score
    return best if best_score >= 0.5 else None


# ---- reader (playback and commands; the window is passed in as `view`) -----------------------
class ReaderError(Exception):
    pass


class Reader:
    def __init__(self, view, state_file=None):
        self.view, self.state_file = view, state_file
        self.texts, self.current, self.wpm, self.next_id = [], None, WPM, 1
        self.playing, self.timer, self.ramp, self.visible = False, None, 0, False
        self.cache, self.emphasis = {}, False
        try:
            s = json.loads(state_file.read_text(encoding="utf-8"))
            self.texts, self.current, self.wpm, self.next_id = s["texts"], s["current"], s["wpm"], s["next_id"]
            self.emphasis = bool(s.get("emphasis", False))
        except (AttributeError, OSError, ValueError, KeyError):
            pass

    def save(self):
        if self.state_file:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps({"texts": self.texts, "current": self.current, "wpm": self.wpm,
                                                   "next_id": self.next_id, "emphasis": self.emphasis}),
                                       encoding="utf-8")

    def handle(self, cmd, args=None):
        fn = getattr(self, "cmd_" + str(cmd), None)
        if fn is None:
            return {"ok": False, "error": f"unknown command {cmd!r}"}
        try:
            result = fn(**(args or {}))
        except ReaderError as e:
            return {"ok": False, "error": str(e)}
        self.save()
        return {"ok": True, **(result or {})}

    # -- helpers --
    def text(self, id=None):
        for t in self.texts:
            if t["id"] == (id or self.current):
                return t
        raise ReaderError(f"no text {id!r}; see list" if id else "nothing loaded yet; use play first")

    def words(self, t):
        if t["id"] not in self.cache:
            self.cache[t["id"]] = split_text(t["text"])
        return self.cache[t["id"]]

    def info(self):
        t = self.text()
        words = self.words(t)
        _, para, sent = words[t["pos"]]
        return {"id": t["id"], "title": t["title"], "wpm": self.wpm, "emphasis": self.emphasis,
                "state": "playing" if self.playing else "finished" if t["done"] else "paused",
                "word": t["pos"] + 1, "words": len(words),
                "paragraph": para + 1, "paragraphs": words[-1][1] + 1,
                "sentence": " ".join(w for w, _, s in words if s == sent)}

    def stop(self):
        if self.timer is not None:
            self.view.cancel(self.timer)
            self.timer = None
        self.playing = False

    def show(self):
        self.view.show()
        self.visible = True

    def draw(self):
        t = self.text()
        words = self.words(t)
        pos = t["pos"]
        word, _, sent = words[pos]
        context = ""
        if not self.playing:  # show the sentence around the current word
            context = " ".join(w for i, (w, _, s) in enumerate(words) if s == sent and abs(i - pos) <= 12)
        status = f"{self.wpm} wpm" + ("  \u00b7  emphasis" if self.emphasis else "") + \
                 ("  \u00b7  paused" if not self.playing else "")
        colour = EMPHASIS_COLOUR if self.emphasis and emphasis_kind(word) else "white"
        self.view.draw(word, anchor(word), context, (pos + 1) / len(words), t["title"] or t["id"], status, colour)

    # -- playback --
    def start(self, pos):
        t = self.text()
        self.stop()
        t["pos"], t["done"] = max(0, min(pos, len(self.words(t)) - 1)), False
        self.playing, self.ramp = True, 0
        self.show()
        self.step()

    def step(self):
        t = self.text()
        words = self.words(t)
        pos = t["pos"]
        self.draw()
        para_end = pos + 1 == len(words) or words[pos + 1][1] != words[pos][1]
        word = words[pos][0]
        emphasize = self.emphasis and emphasis_kind(word) is not None
        self.timer = self.view.after(int(delay_ms(word, para_end, self.wpm, self.ramp, emphasize)), self.advance)

    def advance(self):
        self.timer = None
        if not self.playing:
            return
        t = self.text()
        if t["pos"] + 1 >= len(self.words(t)):
            self.playing, t["done"] = False, True
            self.view.draw("\u25a0", None, "", 1.0, t["title"] or t["id"], f"{self.wpm} wpm")
            self.timer = self.view.after(1000, self.hide_after_finish)
            self.save()
            return
        t["pos"] += 1
        self.ramp += 1
        self.step()

    def hide_after_finish(self):
        self.timer = None
        self.view.hide()
        self.visible = False

    def sentence_start(self, words, sent):
        return next(i for i, (_, _, s) in enumerate(words) if s == sent)

    # -- commands --
    def cmd_play(self, text, title=None):
        if not split_text(text or ""):
            raise ReaderError("no words in text")
        if self.texts and self.texts[-1]["text"] == text:  # same text again: replay it, no duplicate
            t = self.texts[-1]
            t["title"] = title or t["title"]
        else:
            t = {"id": f"t{self.next_id}", "title": title, "text": text, "pos": 0, "done": False}
            self.next_id += 1
            self.texts = (self.texts + [t])[-HISTORY:]
            self.cache = {k: v for k, v in self.cache.items() if any(x["id"] == k for x in self.texts)}
        self.current = t["id"]
        self.start(0)
        words = self.words(t)
        seconds = sum(delay_ms(w, False, self.wpm) for w, _, _ in words) / 1000
        return {"id": t["id"], "words": len(words), "seconds": round(seconds)}

    def cmd_pause(self):
        self.text()
        self.stop()
        self.show()
        self.draw()
        return self.info()

    def cmd_resume(self):
        t = self.text()
        self.start(0 if t["done"] else t["pos"])
        return self.info()

    def cmd_toggle(self):
        return self.cmd_pause() if self.playing else self.cmd_resume()

    def cmd_back(self, n=1):
        t = self.text()
        words = self.words(t)
        self.start(self.sentence_start(words, max(0, words[t["pos"]][2] - int(n))))
        return self.info()

    def cmd_forward(self, n=1):
        t = self.text()
        words = self.words(t)
        self.start(self.sentence_start(words, min(words[-1][2], words[t["pos"]][2] + int(n))))
        return self.info()

    def cmd_paragraph(self, which):
        t = self.text()
        words = self.words(t)
        p, last = words[t["pos"]][1], words[-1][1]
        target = {"current": p, "prev": max(0, p - 1), "next": min(last, p + 1)}.get(str(which))
        if target is None:
            if not str(which).isdigit() or not 1 <= int(which) <= last + 1:
                raise ReaderError(f"paragraph must be 1-{last + 1}, current, prev or next")
            target = int(which) - 1
        self.start(next(i for i, (_, wp, _) in enumerate(words) if wp == target))
        return self.info()

    def cmd_seek(self, phrase):
        t = self.text()
        words = self.words(t)
        i = find_phrase(words, phrase, t["pos"])
        if i is None:
            raise ReaderError(f"phrase not found: {phrase!r}")
        self.start(self.sentence_start(words, words[i][2]))
        return self.info()

    def cmd_speed(self, value):
        v = str(value).strip()
        try:
            wpm = self.wpm + int(v) if v[:1] in "+-" else int(v)
        except ValueError:
            raise ReaderError(f"bad speed {value!r}: use 600, +25 or -50")
        self.wpm = max(WPM_MIN, min(WPM_MAX, wpm))
        if self.visible and not self.playing and self.current:
            self.draw()
        return {"wpm": self.wpm}

    def cmd_emphasis(self, mode="toggle"):
        mode = str(mode or "toggle").lower()
        if mode not in ("on", "off", "toggle"):
            raise ReaderError("emphasis takes on, off or toggle")
        self.emphasis = not self.emphasis if mode == "toggle" else mode == "on"
        if self.visible and not self.playing and self.current:
            self.draw()
        return {"emphasis": self.emphasis}

    def cmd_open(self, id, at=None):
        t = self.text(id)
        words = self.words(t)
        pos = 0 if t["done"] else t["pos"]
        if at:
            i = find_phrase(words, at, pos)
            if i is None:
                raise ReaderError(f"phrase not found in {id}: {at!r}")
            pos = self.sentence_start(words, words[i][2])
        self.current = id
        self.start(pos)
        return self.info()

    def cmd_hide(self):
        self.stop()
        self.view.hide()
        self.visible = False
        return {}

    def cmd_status(self):
        return self.info() if self.current else {"state": "idle", "wpm": self.wpm}

    def cmd_text(self, id=None, numbered=False):
        t = self.text(id)
        paras = {}
        for w, p, _ in self.words(t):
            paras.setdefault(p, []).append(w)
        return {"id": t["id"], "text": "\n\n".join((f"[P{p + 1}] " if numbered else "") + " ".join(ws)
                                                   for p, ws in paras.items())}

    def cmd_list(self):
        return {"texts": [{"id": t["id"], "title": t["title"], "words": len(self.words(t)),
                           "word": t["pos"] + 1, "finished": t["done"], "current": t["id"] == self.current}
                          for t in reversed(self.texts)]}


# ---- window ---------------------------------------------------------------------------------
class Window:
    def __init__(self):
        import tkinter as tk
        import tkinter.font
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on scaled displays
        except Exception:
            pass
        self.root = root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        k = root.winfo_fpixels("1i") / 96  # display scale
        self.w, self.h = int(WIDTH * k), int(HEIGHT * k)
        root.geometry(f"{self.w}x{self.h}+{(root.winfo_screenwidth() - self.w) // 2}+{(root.winfo_screenheight() - self.h) // 2}")
        c = self.canvas = tk.Canvas(root, width=self.w, height=self.h, bg="black", highlightthickness=0)
        c.pack()
        big, small = (FONT, -int(FONT_PX * k)), (FONT, -int(SMALL_PX * k))
        self.cw = tk.font.Font(root, font=big).measure("0")
        self.ax, cy, gap = int(self.w * 0.36), int(self.h * 0.42), int(FONT_PX * k * 0.75)
        c.create_rectangle(0, 0, self.w - 1, self.h - 1, outline="#333")
        c.create_line(self.ax, cy - gap - 14 * k, self.ax, cy - gap, fill="#444", width=2)
        c.create_line(self.ax, cy + gap, self.ax, cy + gap + 14 * k, fill="#444", width=2)
        self.left = c.create_text(0, cy, anchor="e", font=big, fill="white")
        self.mid = c.create_text(self.ax, cy, anchor="center", font=big, fill="#ff2a2a")
        self.right = c.create_text(0, cy, anchor="w", font=big, fill="white")
        self.ctx = c.create_text(self.w // 2, cy + gap + 26 * k, anchor="n", font=small, fill="#888",
                                 width=self.w - 50 * k, justify="center")
        self.title = c.create_text(12 * k, 10 * k, anchor="nw", font=small, fill="#444")
        self.status = c.create_text(self.w - 12 * k, 10 * k, anchor="ne", font=small, fill="#444")
        self.bar = c.create_rectangle(0, self.h - 4 * k, 0, self.h, fill="#2ea043", outline="")

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide(self):
        self.root.withdraw()

    def after(self, ms, fn):
        return self.root.after(ms, fn)

    def cancel(self, handle):
        self.root.after_cancel(handle)

    def draw(self, word, a, context, progress, title, status, text_colour="white"):
        c = self.canvas
        if a is None:  # plain centred symbol, e.g. the end marker
            left, mid, right, colour = "", word, "", "#666"
        else:
            left, mid, right, colour = word[:a], word[a], word[a + 1:], "#ff2a2a"
        c.itemconfigure(self.left, text=left, fill=text_colour)
        c.itemconfigure(self.right, fill=text_colour)
        c.coords(self.left, self.ax - self.cw / 2, c.coords(self.mid)[1])
        c.itemconfigure(self.mid, text=mid, fill=colour)
        c.itemconfigure(self.right, text=right)
        c.coords(self.right, self.ax + self.cw / 2, c.coords(self.mid)[1])
        c.itemconfigure(self.ctx, text=context)
        c.itemconfigure(self.title, text=title)
        c.itemconfigure(self.status, text=status)
        c.coords(self.bar, 0, c.coords(self.bar)[1], self.w * progress, self.h)


def serve(sock, inbox):
    """Accept one JSON request per connection and pass it to the window thread."""
    while True:
        try:
            conn, _ = sock.accept()
        except OSError:  # socket closed
            return
        with conn:
            try:
                req = json.loads(conn.makefile("rb").readline())
                reply = queue.Queue()
                inbox.put((req, reply))
                conn.sendall((json.dumps(reply.get(timeout=15)) + "\n").encode())
            except Exception as e:
                try:
                    conn.sendall((json.dumps({"ok": False, "error": str(e)}) + "\n").encode())
                except OSError:
                    pass


def run_reader():
    HOME.mkdir(parents=True, exist_ok=True)
    sys.stdout = sys.stderr = open(HOME / "reader.log", "a", encoding="utf-8", buffering=1)
    try:
        sock = socket.create_server(("127.0.0.1", PORT))  # fails if a reader is already running
    except OSError:
        return
    win = Window()
    reader = Reader(win, HOME / "state.json")
    inbox = queue.Queue()
    threading.Thread(target=serve, args=(sock, inbox), daemon=True).start()

    def poll():
        while not inbox.empty():
            req, reply = inbox.get()
            if req.get("cmd") == "quit":
                reply.put({"ok": True, "state": "quit"})
                win.root.after(100, win.root.destroy)
                continue
            try:
                reply.put(reader.handle(req.get("cmd"), req.get("args")))
            except Exception as e:
                reply.put({"ok": False, "error": f"{type(e).__name__}: {e}"})
        win.root.after(20, poll)

    keys = {"<space>": ("toggle", {}), "<Left>": ("back", {}), "<Right>": ("forward", {}),
            "<Up>": ("speed", {"value": f"+{WPM_STEP}"}), "<Down>": ("speed", {"value": f"-{WPM_STEP}"}),
            "<Escape>": ("hide", {}), "e": ("emphasis", {})}
    for key, (cmd, args) in keys.items():
        win.root.bind(key, lambda e, cmd=cmd, args=args: reader.handle(cmd, args))
    poll()
    win.root.mainloop()
    reader.save()


# ---- command line ---------------------------------------------------------------------------
def send(req):
    """Send one request to the reader, starting it first if it isn't running."""
    try:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # let the reader take focus
    except Exception:
        pass
    deadline = None
    while True:
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=20) as s:
                s.sendall((json.dumps(req) + "\n").encode())
                return json.loads(s.makefile("rb").readline())
        except ConnectionRefusedError:
            if req["cmd"] == "quit":
                return {"ok": True, "state": "not running"}
            if deadline is None:
                pythonw = Path(sys.executable).with_name("pythonw.exe")
                subprocess.Popen([str(pythonw if pythonw.exists() else sys.executable), __file__, "--reader"],
                                 creationflags=getattr(subprocess, "DETACHED_PROCESS", 0), close_fds=True)
                deadline = time.time() + 10
            if time.time() > deadline:
                return {"ok": False, "error": "could not start the reader"}
            time.sleep(0.2)


def read_clipboard():
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    try:
        return root.clipboard_get()
    except tk.TclError:  # empty, or not text
        return ""
    finally:
        root.destroy()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["--reader"]:
        return run_reader()
    p = argparse.ArgumentParser(prog="rsvp", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["play", "pause", "resume", "toggle", "back", "forward", "paragraph", "seek",
                                   "speed", "emphasis", "marks", "open", "hide", "status", "text", "list", "quit"])
    p.add_argument("arg", nargs="*", help="text / N / paragraph / phrase / speed / on|off / id")
    p.add_argument("--clip", action="store_true", help="play, marks: read the text from the clipboard")
    p.add_argument("--file", help="play, marks: read the text from this UTF-8 file")
    p.add_argument("--title", help="play: label shown in list")
    p.add_argument("--at", help="open: start at the sentence containing this phrase")
    p.add_argument("--numbered", action="store_true", help="text: prefix paragraphs with [P1], [P2], ...")
    a = p.parse_args(argv)
    arg = " ".join(a.arg)
    args = {}
    if a.cmd in ("play", "marks"):
        if a.clip:
            arg = read_clipboard()
            if not arg.strip():
                return report({"ok": False, "error": "the clipboard has no text to read"})
            a.title = a.title or "Clipboard"
        elif a.file:
            arg = Path(a.file).read_text(encoding="utf-8-sig")
        elif not arg and not sys.stdin.isatty():
            arg = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        if a.cmd == "marks":  # offline preview of what emphasis would pick; no window
            return report({"ok": True, **mark_preview(arg)})
        args = {"text": arg, "title": a.title}
    elif a.cmd == "emphasis":
        args = {"mode": arg or "toggle"}
    elif a.cmd in ("back", "forward"):
        args = {"n": int(arg or 1)}
    elif a.cmd in ("paragraph", "seek", "speed"):
        args = {{"paragraph": "which", "seek": "phrase", "speed": "value"}[a.cmd]: arg}
    elif a.cmd == "open":
        args = {"id": arg, "at": a.at}
    elif a.cmd == "text":
        args = {"id": arg or None, "numbered": a.numbered}
    return report(send({"cmd": a.cmd, "args": args}))


def report(reply):
    """Print the reply as JSON; without a console (quick launcher), show errors in a message box."""
    if sys.stdout is not None:
        print(json.dumps(reply))
    elif not reply.get("ok"):
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("rsvp", reply.get("error", "something went wrong"))
        root.destroy()
    return 0 if reply.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
