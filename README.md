# Rapid Serial Visual Reader

A small speed reader for Windows. It flashes text one word at a time in a strip that stays above your other windows. Each word is lined up on a fixed red anchor letter, so your eyes don't have to move. This is the Spritz-style rapid serial visual presentation (RSVP) technique.

It's built to be driven from the command line. A voice or desktop assistant can play text through it and control playback ("pause", "go back", "start from the part about X"). You can also use it by hand: copy some text and press the quick launcher.

- One Python script, standard library only (tkinter for the window).
- Every command returns immediately and prints one line of JSON.
- The reader keeps the last 20 texts and their positions, so you can replay parts later or ask follow-up questions.

## Requirements

- Windows 10 or 11.
- Python 3 with tkinter (tested with 3.11). The standard python.org installer includes both. `python` and `pythonw` must be on PATH, as they are by default.
- Optional, only to build the quick-launch `.exe`: the .NET Framework 4 C# compiler, `%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe`. It comes with Windows.

There's nothing to install with pip.

## Quick start

```bat
bin\rsvp.cmd play "Hello there. This is the speed reader."
```

The first command starts the reader in the background. It shows a black strip in the middle of the screen and plays the text.

The most useful ways in:

```bat
bin\rsvp.cmd play --clip                      :: whatever is on the clipboard
bin\rsvp.cmd play --file notes.txt --title "Notes"
type notes.txt | bin\rsvp.cmd play             :: from a pipe (UTF-8)
```

The examples use `bin\rsvp.cmd`, which runs `python rsvp.py`. Use its full path from other folders, or add `bin` to PATH.

## Commands

| Command | What it does |
|---|---|
| `play [text] [--clip \| --file F] [--title T]` | Read a new text. If it matches the latest text exactly, that text is replayed instead of being added again |
| `pause` / `resume` / `toggle` | Pause or continue |
| `back [N]` / `forward [N]` | Move N sentences (default 1) and play |
| `paragraph N\|current\|prev\|next` | Play from a paragraph (numbered from 1) |
| `seek "phrase"` | Play from the sentence containing a phrase. Case and punctuation are ignored. If there's no exact match, the sentence sharing the most words is used |
| `speed 600\|+25\|-25` | Set or nudge the speed (200–1000 wpm, remembered) |
| `emphasis on\|off\|toggle` | Turn optional emphasis on or off (see below) |
| `marks [text] [--clip \| --file F]` | Preview which words emphasis would pick. Doesn't open the window |
| `open ID [--at "phrase"]` | Go back to an earlier text, at its saved position or at a phrase |
| `status` | Current text, position, sentence, speed and state |
| `text [ID] [--numbered]` | The text as the reader split it, optionally with `[P1]` paragraph labels |
| `list` | The last 20 texts, newest first |
| `hide` / `quit` | Hide the window, or stop the reader. Text and positions are kept either way |

Keys while the window has focus:

| Key | Action |
|---|---|
| `Space` | Pause or resume |
| `←` / `→` | Back or forward one sentence |
| `↑` / `↓` | Speed up or down by 25 wpm |
| `E` | Turn emphasis on or off |
| `Esc` | Hide |

## Timing

The base time per word is `60000 / wpm` ms, starting at 550 wpm. Each word's time is then adjusted:

- **Sentence ends** (`. ? !`) get 2.5×.
- **Clause breaks** (`, ; :` and dashes) get 1.5×.
- **Words longer than 8 letters** get 1.3×.
- **Paragraph breaks** add three word-times.
- **Ease-in:** playback eases in from 60% speed over the first 8 words after each start or jump.

When paused, the strip shows the current sentence under the word. When a text ends, the window hides. All of these values are constants at the top of `rsvp.py`.

## Optional emphasis: negations, numbers and qualifiers

Some short words can flip a sentence's meaning, and they're easy to miss at speed ("did **not** finish", "**only** 3 of 12"). With `emphasis on`, words that match a short list are held 1.4× longer and drawn in amber. The red anchor letter stays red and in the same place, and the speed settings are unchanged. It's off by default.

It's a deliberately simple heuristic, not language understanding:

- **Negations:** not, no, never, none, nothing, nobody, nowhere, neither, nor, without, cannot, hardly, barely, and any word ending in *n't*.
- **Numbers:** any word containing a digit, plus number words (zero to twelve, twenty to fifty, hundred, thousand, million, billion, half, twice, double, triple, percent).
- **Qualifiers:** only, except, unless, but, however, although, despite, instead, may, might, could, possibly, probably, likely, unlikely, perhaps, maybe, always, sometimes, rarely, usually, all, every, some, few, most, least, almost, nearly, approximately, roughly, must.

It looks at one word at a time, so it misses phrasing ("fail to", "far from") and sometimes marks words that don't matter ("one of them"). To see exactly what it picks for a text:

```bat
python rsvp.py marks --file demo\emphasis.txt
```

Demo:

```bat
bin\rsvp.cmd emphasis on
bin\rsvp.cmd play --file demo\emphasis.txt --title "Emphasis demo"
```

## Quick launcher (optional)

`bin\rsvp-quick.exe` is a tiny no-console launcher. Double-click it, or pin it to the taskbar and press `Win+<number>`, and it plays the current clipboard. With arguments, it passes them on instead (`rsvp-quick.exe play --file notes.md`). Errors appear in a message box. Use `rsvp.cmd` when you need the JSON reply.

The `.exe` isn't in the repo. Build it with the C# compiler that comes with Windows:

```bat
launcher\build-launcher.cmd          :: creates bin\rsvp-quick.exe; keeps an existing one
launcher\build-launcher.cmd force    :: rebuild anyway
```

It has to stay in `bin\`, because it looks for `..\rsvp.py`, and it needs `pythonw.exe` on PATH.

**Antivirus:** some antivirus software scans a new, unsigned `.exe` on its first launch. A rebuilt `.exe` counts as new, which is why the build script keeps an existing one unless you run it with `force`. Reader changes never need a rebuild, because all the logic is in `rsvp.py`. If a scan gets in the way, use a shortcut instead: it runs the signed `pythonw.exe` directly, with no separate `.exe`:

```bat
powershell -ExecutionPolicy Bypass -File launcher\make-shortcut.ps1   :: creates bin\rsvp-quick.lnk
```

## Using it from an assistant

`SKYDIVE.md` is written for an AI desktop assistant. It covers:

- getting text in without retyping it (copy it, then `play --clip`)
- rewriting tables and code into prose first
- which command matches each request, such as "go back" or "the part about X"
- returning to the original text after a follow-up answer

## How it works

`rsvp.py` is both the command-line tool and the reader:

- The first command starts `pythonw rsvp.py --reader` in the background. It owns the window and listens on `127.0.0.1:47613`.
- Each later command sends one line of JSON there and prints the reply.
- State (texts, positions, speed, emphasis) is saved to `%LOCALAPPDATA%\rsvp\state.json`, and errors go to `reader.log` in the same folder.
- If the reader is already running when you change `rsvp.py`, run `quit` so the next command starts it with the new code.

## Tests

```bat
python -m unittest discover -s tests
```

The tests cover splitting text, the anchor letter, timing, phrase search, emphasis, commands, saved state and the local socket. A stand-in for the window replaces the real one, so the tests don't open anything.

## Files

```
rsvp.py                     reader + command line (single file)
bin\rsvp.cmd                command-line launcher
launcher\rsvp-quick.cs      quick-launch .exe source
launcher\build-launcher.cmd builds bin\rsvp-quick.exe
launcher\make-shortcut.ps1  creates the bin\rsvp-quick.lnk alternative
demo\emphasis.txt           emphasis demo text
tests\test_rsvp.py          unit tests
SKYDIVE.md                  instructions for an assistant
SPEC.md                     design notes
```
