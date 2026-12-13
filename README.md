# fountain2latex
This python program uses screenplain (www.screenplain.com, also on gitbub) to help parse a fountain screenplay into latex, which then can be edited or directly compiled to a pdf. It's a Python command-line tool that converts [Fountain](https://fountain.io) screenplay files to LaTeX (`.tex`), producing Hollywood-standard screenplay formatting when compiled with `pdflatex`.

It uses [screenplain](https://github.com/vilcans/screenplain) as its Fountain parser, so it inherits screenplain's battle-tested handling of the Fountain spec. The LaTeX renderer is custom, giving you a fully editable `.tex` file you can diff, version-control, and customize.

It also reads **Fountain++**, that is, Fountain carrying [PAM](https://github.com/wdjoyner/pam) animation annotations such as `[[ CAMERA: ... ]]` and `[[beat: id]]`, and can write a copy of such a screenplay with the annotations taken out. See [Fountain++](#fountain-pam-annotations) below.

---

## Requirements

- Python 3.8+
- [screenplain](https://github.com/vilcans/screenplain)
- A LaTeX distribution with `pdflatex` (e.g. [TeX Live](https://www.tug.org/texlive/) or [MiKTeX](https://miktex.org/))

Install screenplain:

```bash
pip install screenplain
```

---

## Usage

```bash
python fountain2latex.py input.fountain
```

This produces `input.tex` in the same directory. Then compile:

```bash
pdflatex -interaction=nonstopmode input.tex
pdflatex -interaction=nonstopmode input.tex   # run twice to fix page numbers
```

---

## Options

| Flag | Description |
|------|-------------|
| `input` | Path to the `.fountain` source file (required) |
| `-o`, `--output` | Output `.tex` path (default: same stem as input) |
| `--title "..."` | Override the screenplay title |
| `--author "..."` | Override the author name |
| `--draft-date "..."` | Override the draft date |
| `--no-title-page` | Suppress title page generation |
| `--scene-numbers` | Print scene numbers in scene headings |
| `--debug-ast` | Dump the parsed element list to stdout and exit (useful for diagnosing parse issues) |
| `--strip-pam` | Write a Fountain file with the PAM annotations removed, and exit (no LaTeX) |
| `--strip-comments` | Write a Fountain file with every note and boneyard removed, and exit (no LaTeX) |
| `--pam-tag KEY` | With `--strip-pam`: treat `[[ KEY: ... ]]` as a PAM annotation too (repeatable) |
| `--markers` | Write a review copy, `STEM_review.tex`: the same pages with line numbers, scene and shot numbers and beat ids in the left margin |

---

## Fountain++ (PAM annotations)

A Fountain++ screenplay is an ordinary Fountain screenplay whose notes carry instructions for PAM:

```
[[ CHARACTER: name=donkey type=quadruped gender=female build=donkey ]]

EXT. VINEYARD ROAD - DAY

[[ CAMERA: FRAMING=medium | SUBJECT=Donkey ]]

The Donkey stops dead. Her ears go flat. [[beat: s00_stops]]

DONKEY
Buckle your seatbelt, Mr. Balaam.
```

Nothing special is needed to convert it. Before the screenplay is parsed, every `[[note]]` and `/* boneyard */` is removed, a whole line at a time where the line held nothing else. So an annotation never prints and never takes up space, wherever it stands: in a run of several lines, in a paragraph of its own, over several lines, at the end of a sentence, or directly above a character cue. The PDF is the same as it would be with no annotations at all.

### Cleaning a Fountain++ file

Two options write a Fountain file instead of LaTeX. They need only Python's standard library (not screenplain, not LaTeX), and they never change the input file.

```bash
python fountain2latex.py script.fountain --strip-pam
# writes script_clean.fountain

python fountain2latex.py script.fountain --strip-comments
# writes script_no_comments.fountain
```

Use `-o` to choose another name, or `-o -` to write to standard output.

| In the screenplay | `--strip-pam` | `--strip-comments` |
|-------------------|---------------|--------------------|
| `[[ CHARACTER: ... ]]`, `[[ CAMERA: ... ]]`, `[[beat: ...]]` and the other PAM annotations | removed | removed |
| Other notes, such as `[[Reminder: revise dialogue]]` | kept | removed |
| Boneyard, `/* commented-out scene */` | kept | removed |
| Sections (`# Act One`) and synopses (`= ...`) | kept | kept |
| Title page, dialogue, action, page breaks (`===`) | kept | kept |

The result for the example above, with either option:

```
EXT. VINEYARD ROAD - DAY

The Donkey stops dead. Her ears go flat.

DONKEY
Buckle your seatbelt, Mr. Balaam.
```

This is standard Fountain, for reading, for editors such as Highland or Fade In, or for a review without the animation instructions in the way. Keep the annotated file as the master copy and generate the clean file, the LaTeX and the PDF from it.

A note counts as a PAM annotation when it begins with one of these keys followed by a colon, in upper or lower case: `BEAT`, `CAMERA`, `CAPTION`, `CHARACTER`, `FOCUS`, `KIND`, `LIGHTING`, `MOOD`, `NEGATIVE`, `PHONE`, `PRODUCTION NOTE`, `SCENE POPULATION`, `SOUND`. Add another with `--pam-tag KEY`.

Lines that hold no comment are copied exactly. Where a comment is cut from a line, the space that went with it goes too, and a comment paragraph takes one of its two surrounding blank lines with it. Stripping a file twice gives the same result as stripping it once.

### Review copy: a PDF to read beside a PAM review video

A PAM review video (`pam_markers.py`, the `_review.mp4` file) has a slate along the bottom that says where the film is in the script:

```
Scene 3 · shot 03 · s02_stops · line 219
```

`--markers` makes a PDF in which that can be found.

```bash
python fountain2latex.py script.fountain --markers
# writes script_review.tex; script.tex is not touched

pdflatex -interaction=nonstopmode script_review.tex
pdflatex -interaction=nonstopmode script_review.tex
```

The review copy has the same pages as the ordinary PDF: every word is on the same page, in the same place. What it adds is in the left margin, in small gray type:

```
          Scene 3  205 | EXT. PALACE TERRACE OF MOAB - NEXT DAY
          shot 01  207 |
      s02_opening  209 | On the first hill, seven stone altars send greasy
                       | barbecue smoke into the sky. ...
          shot 03  217 |
        s02_stops  219 | She stops at the taxi stand. Balaam dismounts.
          shot 04  221 |
 s02_climbs_steps  223 | Over the Donkey's ears: Balaam climbs the terrace
                       | steps and bows. ...
```

(From The Donkey and Balaam; some lines left out.)

| In the margin | What it is |
|---------------|-----------|
| The number | The line of the `.fountain` file this line of the page comes from |
| `Scene 3` | The third scene heading of the file |
| `shot 03` | The third line of that scene with a `[[ CAMERA: ... ]]` note. A CAMERA note usually has a line to itself, which does not print, so its marker stands in the blank line above the next line that does |
| `s02_stops` | The id of a `[[beat: ...]]` note on that line |

Scenes, shots and lines are counted exactly as `pam_markers.py` counts them, so the slate and the page agree. Two things to know:

- Make the review copy from the same `.fountain` file the film was compiled from. In a PAM project that is `source/script.fountain`. If the script has been edited since the film was rendered, the line numbers have moved.
- The slate shows the line of whatever is most particular on screen: the line being spoken if there is one, else the beat's line, else the CAMERA note's, else the scene heading's. All four are numbered in the margin.

Less common cases: a note that does not print and has no blank line above the next printed line (a beat note between a character cue and the speech) is named beside that next line with its own number in brackets, as in `s00_seatbelt(33)`. Markers after the last printed line get lines of their own at the end. Labels on lines commented out in a boneyard are counted but not shown. In dual dialogue, the right-hand column's markers are in the right margin.

Each page's header names the file the numbers refer to.

#### Making both review copies at once

PAM has a ready-made script, `pam-review`, that checks a PAM project is up to date, makes this review PDF from the project's script, renders the film and makes the review video, in that order: see [Render a film with its review copies](https://github.com/wdjoyner/pam#render-a-film-with-its-review-copies). From PAM's folder, one line does everything:

```bash
./pam-review balak-balaam The_Donkey_and_Balaam "The Donkey and Balaam"
```

It needs a copy of this repository and a copy of PAM. It finds this repository by itself when the two folders are side by side (`~/Projects/pam` and `~/Projects/fountain2latex`, say); otherwise add `--f2l ~/path/to/fountain2latex`. It is the surest way to keep the PDF and the video in step, because it stops if the script has changed since the film's scenes were compiled.

---

## Fountain syntax supported

fountain2latex supports the core Fountain specification via screenplain. The examples below are drawn from Anton Chekhov's *The Proposal* (1888, public domain).

### Title page

```
Title: THE PROPOSAL
Author: Anton Chekhov
Draft date: 1888
Contact: Public Domain
Notes: A Jest in One Act. Translated from the Russian.
```

A title may run over several lines, for a subtitle or a series line. Each line is centered on its own line: the first at title size, the rest smaller. Italics (`*...*`) are kept. Bold markers (`**...**`) are dropped, so the title stays regular-weight Courier.

```
Title:
    **Finding Factor**
    *An Avatar Academy Film*
```

### Scene headings

```
INT. CHUBUKOV'S COUNTRY HOUSE - DAY
```

Force a scene heading with a leading `.`:

```
.FLASHBACK - THE MEADOWS - 1850
```

### Action

```
A well-appointed drawing room. STEPAN STEPANOVITCH CHUBUKOV,
a landowner, stands near a window. His neighbor, IVAN
VASSILEVITCH LOMOV, enters wearing a dress coat and white gloves.
He is nervous, excitable, and prone to palpitations.
```

### Character and dialogue

```
LOMOV
Thank you. And how are you, Stepan Stepanovitch?

CHUBUKOV
Oh, bearing up, bearing up, my angel, thanks to your
prayers and all the rest of it. Do sit down...
```

### Parentheticals

```
CHUBUKOV
(going to meet him, beaming)
Ivan Vassilevitch! What a surprise! My dear fellow!
```

### CONT'D

Write it directly as part of the character name — screenplain passes it through automatically:

```
LOMOV (CONT'D)
I am thirty-five years old. I need a quiet, settled life.
My heart is weak — I have palpitations all the time.
```

### Transitions

```
FADE IN:

FADE OUT.
```

Force a transition with `>`:

```
> SMASH CUT TO:
```

### Centered text

```
> THE END <
```

### Dual dialogue

Put `^` after the *second* character's name; that speech is set side by side with the one just before it.

```
CHUBUKOV
Ours!

LOMOV ^
Mine!
```

### Inline emphasis

```
The boundary is _clearly marked_ on the survey.

He speaks *very* quietly now.

She holds the document marked **DISPUTED**.
```

### Page breaks

```
===
```

### Line breaks in dialogue and action

A line break inside a speech or an action paragraph is kept. A speech written on three lines is set as one block with three lines, and the space after a speech is added once, at its end.

```
BALAAM
Look over there.
On that hill,
build seven altars.
```

### Notes and boneyard (stripped from output)

```
[[Reminder: Lomov's palpitations should escalate through the scene]]

/* This entire block is commented out
   and will not appear in output */
```

A note may run over several lines, but not over a blank line. See [Fountain++](#fountain-pam-annotations) for notes that carry PAM annotations.

### Sections (stripped from output)

Section headings (lines starting with `#`) are structural annotations used in writing tools. They are silently removed from the LaTeX output and do not appear in the compiled PDF.

```
# Act One
## The Proposal
```

---

## Formatting defaults

This package follows the US film-industry standard for screenplays: **12pt Courier on US Letter paper (8.5in × 11in)**, single spaced, with the margins and indents below. The generated `.tex` file compiles with plain `pdflatex`; no XeLaTeX, LuaLaTeX, or special fonts are needed.

Distances in the right-hand column are from the left edge of the paper.

| Element | Formatting | From the left edge |
|---------|-----------|--------------------|
| Paper | US Letter, 8.5in × 11in | |
| Page margins | 1.5in left, 1in right, 1in top and bottom | |
| Font | Courier 12pt, ten characters to the inch | |
| Line spacing | 12pt, six lines to the inch, 54 lines to a full page | |
| Scene headings | Bold, two blank lines above | 1.5in to 7.5in |
| Action | Ragged right, 60 characters wide | 1.5in to 7.5in |
| Character cues | Not bolded | 3.7in |
| Dialogue | 35 characters wide | 2.5in to 6in |
| Parentheticals | 24 characters wide; a second line starts under the first letter | 3.1in to 5.5in |
| Transitions | Flush right | ends at 7.5in |
| Page numbers | Upper right | ends at 7.5in |

One blank line separates one element from the next (two above a scene heading). There is no blank line between a character cue, its parenthetical and its speech.

The left margin is wider than the right on purpose: the extra half inch is where a printed script is punched and bound.

Three small things differ from the strictest form of the standard: scene headings are bold, the page number is set in a smaller size, and page 1 carries a number.

### Page breaks

A scene heading, a character cue and a parenthetical always stay on the same page as the text that follows them. A paragraph (an action paragraph or a speech) is not split across two pages; if it does not fit at the foot of a page, the whole paragraph moves to the next one. Only a paragraph longer than a page is split. Long speeches are not continued with (MORE) and (CONT'D).

---

## Customizing formatting

All formatting is controlled by LaTeX macros defined in the preamble of the generated `.tex` file — or equivalently in the `_PREAMBLE` string in `fountain2latex.py`. You can edit them directly without touching any Python logic.

Key macros:

```latex
\newcommand{\Scene}[1]{...}       % Scene headings
\newcommand{\Action}[1]{...}      % Action paragraphs
\newcommand{\Character}[1]{...}   % Character cues
\newcommand{\Dialogue}[1]{...}    % Dialogue lines
\newcommand{\Paren}[1]{...}       % Parentheticals
\newcommand{\Trans}[1]{...}       % Transitions
\newcommand{\Centered}[1]{...}    % Centered text
```

**Vertical spacing.** Every line sits on a 12pt grid, and the space above an element is a whole number of blank lines: `\vspace{\BlankLine}` at the top of `\Action`, `\Character`, `\Centered` and `\Trans`, and `\vspace{2\BlankLine}` at the top of `\Scene`. There is no `parskip` magic. For one blank line above scene headings instead of two, change `2\BlankLine` to `\BlankLine` in `\Scene`. The line spacing itself is the `12pt` in the redefinition of `\normalsize`, under "Line grid"; keep `\BlankLine` equal to it.

**Indents.** Every element is set by one helper macro, `\ScreenBlock{left indent}{right indent}{text}`, as an ordinary paragraph. Both indents are measured from the text area, which is 6in wide and starts 1.5in from the left edge of the paper. Dialogue, for instance, is `\ScreenBlock{1in}{1.5in}{#1}`: it starts 1in in and stops 1.5in short of the right margin, which leaves 3.5in. To move or widen a column, change those two numbers.

**Page margins.** These are in the `geometry` line near the top of the preamble.

---

## Example end-to-end

Given `the_proposal.fountain`:

```
Title: THE PROPOSAL
Author: Anton Chekhov
Draft date: 1888

FADE IN:

INT. CHUBUKOV'S COUNTRY HOUSE - DAY

A well-appointed drawing room. CHUBUKOV stands near a window.
LOMOV enters wearing a dress coat and white gloves.

CHUBUKOV
(going to meet him, beaming)
Ivan Vassilevitch! What a surprise! My dear fellow!

LOMOV
Thank you. And how are you, Stepan Stepanovitch?

CHUBUKOV
Oh, bearing up, bearing up, my angel, thanks to your
prayers and all the rest of it. Do sit down...

FADE OUT.
```

Run:

```bash
python fountain2latex.py the_proposal.fountain
pdflatex -interaction=nonstopmode the_proposal.tex
pdflatex -interaction=nonstopmode the_proposal.tex
```

The full play is included in this repo as `chekov_the-proposal_play-1988.fountain`, so you can also try:

```bash
python fountain2latex.py chekov_the-proposal_play-1988.fountain
pdflatex -interaction=nonstopmode chekov_the-proposal_play-1988.tex
pdflatex -interaction=nonstopmode chekov_the-proposal_play-1988.tex
```

---

## Debugging

If elements are being misclassified (e.g. a character name parsed as action, or a transition missed), use `--debug-ast` to inspect what screenplain produced:

```bash
python fountain2latex.py chekov_the-proposal_play-1988.fountain --debug-ast
```

Output begins:

```
=== TITLE PAGE ===
  Title: ['THE PROPOSAL']
  Author: ['Anton Chekhov']
  Draft date: ['1888']
  Contact: ['Public Domain']
  Notes: ['A Jest in One Act. Translated from the Russian.']

=== ELEMENTS (157) ===
  [000] PageBreak
  [001] Action: FADE IN:
  [002] Slug: INT. CHUBUKOV'S COUNTRY HOUSE - DAY
  [003] Action: A well-appointed drawing room. STEPAN STEPANOVITCH CHUBUKOV,
  ...
```

If a character name is not being recognized (e.g. it contains lowercase letters), prefix it with `@` in your Fountain source to force character classification:

```
@Natalia
(in a whisper)
He came to propose.
```

---

## Tests

The regression tests are in `tests/`. Run them from the top of the repository:

```bash
python -m unittest discover -s tests -v
```

The comment-stripping tests need only Python. The conversion tests are skipped if screenplain is not installed, and the tests that compile a PDF are skipped if `pdflatex` is not found. Among other things they check that adding annotations to a screenplay leaves the LaTeX unchanged, that stripping twice equals stripping once, and that no page ends on a character cue or a scene heading.

One group of tests checks the review copy against PAM itself: it builds the markers of every film project in a PAM checkout with PAM's own code and checks that each is on the page with the same label and line number. It runs if a checkout of [pam](https://github.com/wdjoyner/pam) is in a folder named `pam` beside this repository, or where `PAM_DIR` points, and is skipped otherwise:

```bash
PAM_DIR=~/Projects/pam python -m unittest discover -s tests -v
```

---

## AI agent skill

`skills/fountain2latex/SKILL.md` teaches an AI coding agent (Claude Code, Codex, Cursor and others) when and how to use this program: how to find and run it, the options that exist, how to check the PDF, and what the output does not do. It follows the open [Agent Skills](https://agentskills.io) format. The skill only gives instructions; `fountain2latex.py` still does the conversion, so Python, screenplain and (for a PDF) `pdflatex` are needed as usual.

Ways to use it:

- Give the file to your AI assistant, or point the assistant at it in this repository.
- Copy the `skills/fountain2latex` folder to where your agent looks for skills. For Claude Code in a project that is `.claude/skills/fountain2latex/`.
- Use the third-party [Skills CLI](https://github.com/vercel-labs/skills), which needs Node.js: `npx skills add wdjoyner/fountain2latex`.

If the command-line options change, update `SKILL.md` to match: a skill that lists options the program does not have is worse than no skill.

---

## Credits

- Fountain parsing by [screenplain](https://github.com/vilcans/screenplain) (Martin Vilcans), MIT license (also at screenplain.com)
- LaTeX renderer by David Joyner
- [Fountain format](https://fountain.io) by Stu Maschwitz and John August
- Example script: *The Proposal* by Anton Chekhov (1888, public domain)
