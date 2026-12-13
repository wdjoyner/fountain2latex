---
name: fountain2latex
description: >
  Convert Fountain or Fountain++ screenplay files (.fountain) to editable
  LaTeX and, with pdflatex, to a PDF in screenplay format, using the
  fountain2latex.py script. Also removes PAM animation annotations
  ([[ CAMERA: ... ]], [[beat: id]]) or all notes and comments from a
  Fountain++ file to give clean standard Fountain. Use when asked to
  convert, typeset, format or print a Fountain screenplay, to make a
  screenplay PDF through LaTeX, or to strip annotations from a .fountain file.
license: MIT
compatibility: >
  Requires Python 3.8+ and the screenplain package (not needed for
  --strip-pam or --strip-comments). PDF output also requires pdflatex.
metadata:
  author: wdjoyner
  repository: https://github.com/wdjoyner/fountain2latex
---

# fountain2latex

`fountain2latex.py` is a single-file Python command-line program. It reads a
Fountain screenplay and writes a `.tex` file (12pt Courier on US Letter
paper) that compiles with plain `pdflatex`. It can also write a cleaned copy
of a Fountain++ screenplay. It never modifies its input file.

## 1. Find the program

Use `fountain2latex.py` from the root of the fountain2latex repository. If
this skill was installed on its own and the script is not at hand, get the
repository (ask the user first if you need permission to download):

```bash
git clone https://github.com/wdjoyner/fountain2latex.git
```

There is no package to install and no `fountain2latex` command: always run
the script with `python3 path/to/fountain2latex.py`.

## 2. Check what is installed

```bash
python3 -c "import screenplain"     # needed to produce LaTeX
pdflatex --version                  # needed only to produce a PDF
```

If screenplain is missing, install it with
`python3 -m pip install screenplain`. Where the system Python refuses
(an "externally managed environment"), use a virtual environment:

```bash
python3 -m venv .venv && .venv/bin/pip install screenplain
```

and run the script with `.venv/bin/python`. If `pdflatex` is missing, still
produce the `.tex` file and tell the user a LaTeX distribution (TeX Live,
MacTeX or MiKTeX) is needed for the PDF. Do not install one without asking.

## 3. Convert

```bash
python3 fountain2latex.py script.fountain            # writes script.tex
pdflatex -interaction=nonstopmode -halt-on-error script.tex
pdflatex -interaction=nonstopmode -halt-on-error script.tex
```

Run `pdflatex` twice (the second pass settles page numbers), from the
directory that holds the `.tex` file.

| Option | Purpose |
|--------|---------|
| `-o`, `--output FILE` | Output file (default: input name with `.tex`) |
| `--title "..."` | Override the title |
| `--author "..."` | Override the author |
| `--draft-date "..."` | Override the draft date |
| `--no-title-page` | Leave out the title page |
| `--scene-numbers` | Print scene numbers (`#12#` in the heading) |
| `--debug-ast` | Print the parsed elements and exit; no file is written |
| `--markers` | Write a review copy, `script_review.tex`: the same pages, with Fountain line numbers, scene and shot numbers and beat ids in the left margin |
| `--strip-pam` | Write Fountain with PAM annotations removed; no LaTeX |
| `--strip-comments` | Write Fountain with all notes and boneyards removed; no LaTeX |
| `--pam-tag KEY` | With `--strip-pam`: one more annotation key to remove (repeatable) |

These are all the options. Do not invent others.

Exit status: 0 success; 1 file not found, unreadable or unwritable, or
screenplain missing; 2 parse error; 3 render error.

## 4. Check the result

- `pdflatex` exited with status 0 and the log has no line starting with `!`.
- The PDF exists; report its page count (`pdfinfo script.pdf`, if available).
- Look at a page or two if you can: scene headings bold at the left margin,
  character cues indented toward the middle of the page, dialogue in a
  narrower column beneath them.

`pdflatex` leaves `script.aux` and `script.log` beside the PDF; they are
safe to delete once the PDF is good.

## 5. Fountain++ and cleaned copies

Fountain++ is Fountain whose notes carry instructions for the PAM animation
system, such as `[[ CHARACTER: name=donkey ... ]]`,
`[[ CAMERA: FRAMING=medium | SUBJECT=Donkey ]]` and `[[beat: s00_stops]]`.
It needs no special handling: every `[[note]]` and `/* boneyard */` is
removed before conversion and never prints or takes up space.

To give someone the screenplay without the annotations (for reading, for
an ordinary Fountain editor, or for a review):

```bash
python3 fountain2latex.py script.fountain --strip-pam
#   -> script_clean.fountain        PAM annotations removed; ordinary
#                                   notes and boneyards kept
python3 fountain2latex.py script.fountain --strip-comments
#   -> script_no_comments.fountain  every note and boneyard removed
```

Use `-o FILE` for another name, or `-o -` to write to standard output. The
annotated file remains the master copy: make changes there, and generate
the clean copy, the LaTeX and the PDF from it. Dialogue, action, sections,
synopses, the title page and page breaks are not altered.

### Review copy, to read beside a PAM review video

The slate of a PAM review video names where the film is in the script, for
example `Scene 3 · shot 04 · s02_climbs_steps · line 223`. To get a PDF in
which that can be found:

```bash
python3 fountain2latex.py script.fountain --markers   # writes script_review.tex
pdflatex -interaction=nonstopmode -halt-on-error script_review.tex
pdflatex -interaction=nonstopmode -halt-on-error script_review.tex
```

The pages are the same as the ordinary PDF's, word for word and break for
break. In the left margin, in small gray type, each line has its line
number in the `.fountain` file, and beside it "Scene n" at a scene heading,
"shot nn" where a `[[ CAMERA: ... ]]` note sits (in the blank line above
the next printed line), and the id of any `[[beat: id]]`. The numbering is
PAM's own (`pam_markers.py`). Make the review copy from the same
`.fountain` file the film was compiled from (in a PAM project,
`source/script.fountain`), or the line numbers will not match the slate.

## 6. What the output does and does not contain

- Printed: title page (Title, Author, Draft date, Contact), scene headings,
  action, character cues, parentheticals, dialogue, dual dialogue,
  transitions, centered text, forced page breaks (`===`), and bold, italic
  and underline emphasis.
- Not printed: notes, boneyards, section headings (`# Act One`), synopses
  (`= ...`), and title-page keys other than the four above.
- A paragraph is not split across two pages, and a long speech is not
  continued with (MORE) / (CONT'D). A character cue, a parenthetical and a
  scene heading always stay with what follows. Do not promise page breaks
  beyond that.

## 7. Changing the look

All formatting lives in the macros at the top of the generated `.tex` file
(`\Scene`, `\Action`, `\Character`, `\Dialogue`, `\Paren`, `\Trans`,
`\Centered`, and `\Dual...` for dual dialogue). For a one-off change, edit
the `.tex` file and recompile. For a lasting change, edit the same macros
in the `_PREAMBLE` string in `fountain2latex.py`. Rerunning the converter
overwrites the `.tex` file, so hand edits there are lost.

## 8. When something looks wrong

- An element is misread (a character cue set as action, say): run with
  `--debug-ast` to see how each paragraph was classified. Fountain needs a
  blank line before a character cue and before a scene heading. A cue with
  lower-case letters must be forced with a leading `@`.
- `pdflatex` stops on a Unicode character it has no glyph for (a zero-width
  space, some symbols, emoji): report the character and line to the user;
  change the screenplay text only if they agree.
- Anything else in the log starting with `!`: quote the error and the
  `.tex` line it names instead of guessing.
