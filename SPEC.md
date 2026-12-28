# rsvp: spec (kept simple on purpose)

A small speed reader that Skydive, the author's voice-driven desktop assistant (any assistant that can run commands works), calls from the command line. One Python script, standard library only. Nothing to install.

## What it does

- Flashes text one word at a time in a centred strip that stays on top of other windows: black background, large white monospace text, and a red anchor letter that stays in a fixed spot. Tick marks above and below the anchor, a thin green progress bar, and the title and wpm in small text.
- Speed starts at 550 wpm (range 200–1000, steps of 25) and the last speed is remembered. Longer pauses at sentence ends (2.5×), commas (1.5×), long words (1.3×) and paragraph breaks (+3 word-times). Playback eases in over the first 8 words.
- When paused, the current sentence appears under the word. When a text finishes, the window hides, but the text and position are kept.
- It keeps the last 20 texts with their positions, so Skydive can play an answer to a follow-up question and then return to the original.

- **Optional emphasis**, off by default. Negations, numbers and a short list of qualifiers are held 1.4× longer and drawn in amber. The anchor letter and speed settings are unchanged. It's a transparent single-word heuristic, previewed with `marks`, and makes no claim to understand meaning.
- **Quick launcher:** `bin\rsvp-quick.exe`, built from `launcher\rsvp-quick.cs` with the C# compiler that comes with Windows, plays the clipboard. `bin\rsvp-quick.lnk` is an alternative with no separate exe.

## Who does what

- **Skydive** chooses the text, cleans up awkward content (tables, code) when needed, and turns the user's voice requests into commands. See SKYDIVE.md.
- **rsvp** plays plain text. Its only cleanup is splitting on blank lines into paragraphs and removing stray `*`, `#` and backticks.

## Commands

`play` (`--clip` | `--file` | text | stdin, plus `--title`), `emphasis on|off|toggle`, `marks`, `pause`, `resume`, `toggle`, `back [N]`, `forward [N]`, `paragraph N|current|prev|next`, `seek "phrase"`, `speed 600|+N|-N`, `open ID [--at "phrase"]`, `hide`, `status`, `text [ID] [--numbered]`, `list`, `quit`. Each prints one line of JSON.

## How it works

`rsvp.py` is both the command-line tool and the reader:

- The first command starts `pythonw rsvp.py --reader` in the background. That process shows a tkinter window and listens on `127.0.0.1:47613`.
- Each command sends one line of JSON there and prints the reply.
- State is saved in `%LOCALAPPDATA%\rsvp\state.json`.

## Not doing (for now)

Markdown or table parsing (that's Skydive's job), config files, splitting long words, adding text to a text that's already playing, and installing onto PATH.
