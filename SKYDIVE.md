# Using the rsvp speed reader (instructions for Skydive)

`rsvp` flashes text one word at a time in a strip on the user's screen. Run it by full path. `<repo>` stands for the folder this repository is in (for example `C:\path\to\rapid-serial-visual-reader`). Keep a filled-in copy of this file as `SKYDIVE.local.md`, which git ignores, if you want real paths for your own assistant:

```
<repo>\bin\rsvp.cmd <command> ...
```

Every command returns immediately and prints one line of JSON: `{"ok": true, ...}` or `{"ok": false, "error": "..."}`. The first command starts the reader window if it isn't running.

## Getting text in without typing it out

Pick the first one that fits:

1. **Clipboard (usual case).** Copy the text, then run `rsvp play --clip --title "<short label>"`.
   - For Claude Code's latest answer: type `/copy` in that Claude Code session, which copies the last response, then run `play --clip`.
   - For anything else on screen: select it and press Ctrl+C, then run `play --clip`.
   - Alternatively, launch `<repo>\bin\rsvp-quick.exe`, which is the same as `play --clip`. Prefer `rsvp.cmd` when you need the JSON reply.
   - Sending the same text twice replays it instead of adding a duplicate to the history.
2. **File.** If the text is in a file, run `rsvp play --file "C:\path\notes.md"`.
3. **Cleaned-up version.** Use this when the text has tables, code blocks, long lists or lots of symbols, because they read badly one word at a time. Write a prose version to a temp file and play that with `--file`:
   - **Tables:** one sentence per row ("Option A costs 5 dollars and is the fastest.").
   - **Code:** a one-line summary ("A 20-line Python function that retries the upload."), or skip it.
   - **Lists:** one short sentence per item.
   - **URLs and long paths:** shorten them ("the config file in the app repo").
   - **Symbols:** write them out (`->` becomes "to", `%` becomes "percent", `>=` becomes "at least").
   - Put blank lines between paragraphs. Paragraphs are what `paragraph N` jumps to.
4. **Short text.** `rsvp play "text here"` is fine for a sentence or two.

Avoid piping text into it from PowerShell 5.1, because non-ASCII characters can turn into `?`. Use `--clip` or `--file` instead.

## Turning what the user says into commands

| The user says | Run |
|---|---|
| "pause", "stop", "hold on" | `pause` |
| "go on", "resume", "continue" | `resume` |
| "go back", "say that again" | `back` (back one sentence). "Go back a bit more" is `back 3` |
| "skip ahead" | `forward` or `forward 3` |
| "go back to where it said X", "start from the part about X" | `seek "X"` (case and punctuation don't matter, and a rough match works) |
| "read the second paragraph again", "back to the start of this paragraph" | `paragraph 2` / `paragraph current` / `paragraph prev` |
| "faster" / "slower" | `speed +50` / `speed -50` (range 200–1000) |
| "read it from the top" | `paragraph 1` |
| "hide it", "close it" | `hide` (the text and position are kept) |
| "highlight the important words", "emphasis on/off" | `emphasis on` / `emphasis off`. This holds negations, numbers and qualifiers longer, in amber. It's a word-list heuristic, so don't describe it as understanding meaning |

The user can also use the keyboard in the window: Space pauses or resumes, Left/Right moves by a sentence, Up/Down changes speed, E turns emphasis on or off, and Esc hides it.

## Follow-up questions

- `status` shows where the reader is: `sentence` (the full current sentence), `paragraph`, `word`, `state` and `wpm`. Use it when the user asks about "this bit" or "what it just said".
- `text --numbered` gives the whole current text with `[P1]`, `[P2]` paragraph labels, so you can answer questions about it.
- To read your answer to the user, `pause` first, then `play` your answer (it becomes a new text, for example `t4`). Afterwards, return to where the user was with `open t3`, which resumes at the saved position. `open t3 --at "phrase"` starts at a phrase instead.
- `list` shows the last 20 texts with their ids, titles and saved positions.
