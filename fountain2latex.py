#!/usr/bin/env python3
"""
fountain2latex.py
====================
Fountain → LaTeX converter using screenplain as the parser.

Output follows the US film-industry screenplay standard: 12pt Courier on
US Letter paper, single spaced (six lines to the inch), 1.5in left margin
and 1in on the other three sides, compiled with plain pdflatex.

Install dependency:
    pip install screenplain

Usage:
    python fountain2latex.py input.fountain
    python fountain2latex.py input.fountain -o output.tex
    python fountain2latex.py input.fountain --title "Too Nice to Die" --author "David Joyner"
    python fountain2latex.py input.fountain --scene-numbers
    python fountain2latex.py input.fountain --debug-ast

Compile output with:
    pdflatex -interaction=nonstopmode output.tex
    pdflatex -interaction=nonstopmode output.tex   # second pass fixes page numbers

Fountain++ (Fountain with PAM annotations such as [[ CAMERA: ... ]] and
[[beat: id]]) is accepted as input: every note and boneyard comment is
removed before the screenplay is parsed, so annotations never print and
never take up space. Two more modes write a cleaned Fountain file instead
of LaTeX; they need only the standard library, not screenplain:
    python fountain2latex.py input.fountain --strip-pam        # drop PAM annotations only
    python fountain2latex.py input.fountain --strip-comments   # drop every note and boneyard

--markers writes a review copy: the same pages, with the line number of
the Fountain file, the scene and shot numbers and the beat ids in the left
margin. They are numbered as the slate of a PAM review video numbers them
(pam_markers.py), so "Scene 3 · shot 04 · s02_climbs_steps · line 223" on
the slate can be found on the page.
    python fountain2latex.py input.fountain --markers          # writes input_review.tex

Known limits: a paragraph is not split across two pages unless it is
longer than a page, and a long speech is not continued with (MORE) /
(CONT'D). A character cue, a
parenthetical and a scene heading do stay with the text that follows them.

written March 2026 - claude (mostly) and wdj (for sneaky latex spacing)

"""

from __future__ import annotations

import argparse
import bisect
import io
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

# ---------------------------------------------------------------------------
# screenplain imports. The --strip-pam and --strip-comments modes must work
# without screenplain, so a missing install is reported only when a
# conversion to LaTeX is actually asked for (see main()).
# ---------------------------------------------------------------------------
try:
    from screenplain.parsers.fountain import parse as sp_parse
    from screenplain.types import (
        Screenplay, Slug, Action, Dialog, DualDialog,
        Transition, Section, PageBreak,
    )
    from screenplain.richstring import RichString, Segment, Bold, Italic, Underline
    _HAVE_SCREENPLAIN = True
except ImportError:
    _HAVE_SCREENPLAIN = False

_NO_SCREENPLAIN_MESSAGE = (
    "Error: screenplain is not installed.\n"
    "Install it with:  pip install screenplain"
)


# =============================================================================
# FOUNTAIN++ PREPROCESSOR (standard library only)
# =============================================================================
#
# Fountain has two kinds of non-printing comment:
#
#     [[ a note ]]            may run over several lines, but not over a
#                             blank line
#     /* boneyard */          may run over anything
#
# Fountain++ is ordinary Fountain whose notes carry instructions for PAM
# (https://github.com/wdjoyner/pam), for example
#
#     [[ CHARACTER: name=donkey type=quadruped ]]
#     [[ CAMERA: FRAMING=medium | SUBJECT=Donkey ]]
#     The Donkey stops dead. [[beat: s00_stops]]
#
# screenplain removes the text of a note but keeps the line it stood on.
# Left alone, a run of annotation lines turns into an empty paragraph,
# and an annotation line directly above a character cue or below a scene
# heading stops that cue or heading from being recognized. So comments are
# removed here first, a whole line at a time where the line held nothing
# else, and screenplain only ever sees clean Fountain.

# Keys of the notes PAM reads (the list in the fountain2pam.py docstring,
# plus FOCUS). A key is matched without regard to case and must be followed
# by a colon. Add more with --pam-tag.
PAM_TAGS: Tuple[str, ...] = (
    'BEAT', 'CAMERA', 'CAPTION', 'CHARACTER', 'FOCUS', 'KIND', 'LIGHTING',
    'MOOD', 'NEGATIVE', 'PHONE', 'PRODUCTION NOTE', 'SCENE POPULATION',
    'SOUND',
)

_EOL = r'(?:\r\n|\n|\r)'
_BONEYARD_RE = re.compile(r'/\*.*?\*/', re.DOTALL)
# A note: "[[", then anything up to the first "]]", never crossing a blank
# line (an empty line, or one holding a single space, as in screenplain).
_NOTE_RE = re.compile(
    r'\[\[(?:(?!\]\])(?!' + _EOL + r' ?' + _EOL + r')[\s\S])*\]\]'
)
_NOTE_KEY_RE = re.compile(r'\[\[\s*([^:\[\]]+?)\s*:')
_EOL_SPLIT_RE = re.compile(r'(\r\n|\n|\r)')


def _is_blank_line(body: str) -> bool:
    """True for a line that separates paragraphs (screenplain's rule)."""
    return body in ('', ' ')


def _normalize_tag(tag: str) -> str:
    return ' '.join(tag.upper().split())


def _is_pam_note(note: str, tags: Iterable[str]) -> bool:
    """True if `note` ("[[ KEY: ... ]]") has one of the PAM keys in `tags`."""
    match = _NOTE_KEY_RE.match(note)
    return bool(match) and _normalize_tag(match.group(1)) in tags


def _remove_spans(text: str, spans: List[Tuple[int, int]]) -> str:
    """Delete the character ranges `spans` from `text` and tidy up.

    * A line left with nothing but white space is deleted outright, line
      ending included, so it cannot turn into an empty paragraph.
    * Where a comment sat between two spaces, or at either end of a line,
      the space that went with it is removed too ("stops. [[beat: x]]"
      becomes "stops."). Lines with no comment on them are never altered.
    * A comment paragraph that stood between two blank lines takes one of
      the blank lines with it.
    """
    if not spans:
        return text
    return _remove_spans_mapped(text, spans)[0]


def _remove_spans_mapped(
    text: str, spans: List[Tuple[int, int]]
) -> Tuple[str, List[int]]:
    """_remove_spans, and where each line of the result came from.

    The second value has one entry per line of the result: the offset in
    `text` of the first character of that line that is not white space
    (of the start of the line, if it has none).
    """
    # Cut the text into kept fragments, each with its offset in `text`;
    # None marks a place something was cut.
    fragments: List[Optional[Tuple[int, str]]] = []
    pos = 0
    for start, end in spans:
        fragments.append((pos, text[pos:start]))
        fragments.append(None)
        pos = end
    fragments.append((pos, text[pos:]))

    # Regroup into lines. A line ending that was inside a comment is gone,
    # so one line here may be the two ends of several lines of the source.
    lines: List[Tuple[str, str, bool, int]] = []  # body, ending, deleted?, origin
    current: List[Optional[Tuple[int, str]]] = []

    def finish_line(eol: str) -> None:
        pieces = [None if c is None else c[1] for c in current]
        origin = next((c[0] for c in current if c is not None), 0)
        for c in current:
            if c is not None and c[1].strip():
                origin = c[0] + len(c[1]) - len(c[1].lstrip())
                break
        if None not in pieces:
            lines.append((''.join(pieces), eol, False, origin))  # untouched
        else:
            body = _join_around_cuts(pieces)
            lines.append((body, eol, not body.strip(), origin))
        current.clear()

    for fragment in fragments:
        if fragment is None:
            current.append(None)
            continue
        offset, piece = fragment
        parts = _EOL_SPLIT_RE.split(piece)
        for i in range(0, len(parts) - 1, 2):
            current.append((offset, parts[i]))
            finish_line(parts[i + 1])
            offset += len(parts[i]) + len(parts[i + 1])
        current.append((offset, parts[-1]))
    finish_line('')

    out: List[str] = []
    origins: List[int] = []
    previous_blank = True          # the start of the file counts as blank
    swallow_blank = False
    for body, eol, deleted, origin in lines:
        if deleted:
            swallow_blank = swallow_blank or previous_blank
            continue
        if swallow_blank and _is_blank_line(body) and eol:
            swallow_blank = False
            continue
        swallow_blank = False
        out.append(body + eol)
        origins.append(origin)
        previous_blank = _is_blank_line(body)
    return ''.join(out), origins


def _join_around_cuts(fragments: List[Optional[str]]) -> str:
    """Join the kept fragments of one line, closing the gaps the cuts left."""
    out = ''
    after_cut = False
    for fragment in fragments:
        if fragment is None:
            after_cut = True
            continue
        if after_cut and fragment:
            if (not out or out[-1] in ' \t') and fragment[0] in ' \t':
                fragment = fragment.lstrip(' \t')
            after_cut = False
        out += fragment
    if after_cut:                  # the line ended with a comment
        out = out.rstrip(' \t')
    return out


def _strip_once(source: str, pam_only: bool, tags: frozenset) -> str:
    boneyards = [m.span() for m in _BONEYARD_RE.finditer(source)]
    if pam_only:
        # Boneyards stay, and so does any annotation commented out in one.
        spans = [
            m.span() for m in _NOTE_RE.finditer(source)
            if _is_pam_note(m.group(), tags)
            and not any(b0 < m.end() and m.start() < b1 for b0, b1 in boneyards)
        ]
        return _remove_spans(source, spans)
    # As in screenplain: boneyards go first, then notes are looked for in
    # what is left.
    source = _remove_spans(source, boneyards)
    return _remove_spans(source, [m.span() for m in _NOTE_RE.finditer(source)])


def _strip(source: str, pam_only: bool, tags: Iterable[str]) -> str:
    tags = frozenset(_normalize_tag(t) for t in tags)
    # Repeat until nothing changes, so that stripping twice always gives
    # the same text as stripping once.
    while True:
        stripped = _strip_once(source, pam_only, tags)
        if stripped == source:
            return stripped
        source = stripped


def strip_pam(source: str, extra_tags: Iterable[str] = ()) -> str:
    """Remove PAM annotations from Fountain++ text; keep everything else.

    Ordinary notes ("[[Reminder: revise dialogue]]") and boneyards are
    kept, as are sections, synopses, the title page and page breaks.
    """
    return _strip(source, True, PAM_TAGS + tuple(extra_tags))


def strip_comments(source: str) -> str:
    """Remove every [[note]] and /* boneyard */ from Fountain text.

    Sections, synopses, the title page and page breaks are kept. This is
    also what the LaTeX conversion runs on its input before parsing.
    """
    return _strip(source, False, ())


def _line_starts(text: str) -> List[int]:
    """Offsets at which the lines of `text` start (lines as stripping
    counts them: ended by LF, CR or CRLF)."""
    return [0] + [m.end() for m in _EOL_SPLIT_RE.finditer(text)]


def strip_comments_numbered(source: str) -> Tuple[str, List[int]]:
    """strip_comments, and the line of `source` each remaining line is from.

    Returns the stripped text and, for each of its lines, a line number in
    `source` counted from 1. Lines are counted the way Python's
    str.splitlines counts them, which is how pam_markers.py numbers the
    lines of a script.
    """
    counted = [0]
    for line in source.splitlines(keepends=True)[:-1]:
        counted.append(counted[-1] + len(line))

    text = source
    numbers = [bisect.bisect_right(counted, o) for o in _line_starts(source)]
    while True:
        starts = _line_starts(text)
        no_yard, origins = _remove_spans_mapped(
            text, [m.span() for m in _BONEYARD_RE.finditer(text)])
        # line of `text` -> its number, or the number its first printing
        # character has when `text` is still the source itself
        if text is source:
            mid = [bisect.bisect_right(counted, o) for o in origins]
        else:
            mid = [numbers[bisect.bisect_right(starts, o) - 1] for o in origins]
        starts = _line_starts(no_yard)
        stripped, origins = _remove_spans_mapped(
            no_yard, [m.span() for m in _NOTE_RE.finditer(no_yard)])
        new = [mid[bisect.bisect_right(starts, o) - 1] for o in origins]
        if stripped == text:
            return text, numbers
        text, numbers = stripped, new


# =============================================================================
# LATEX UTILITIES
# =============================================================================

_LATEX_SPECIAL = {
    '\\': r'\textbackslash{}',
    '{':  r'\{',
    '}':  r'\}',
    '$':  r'\$',
    '&':  r'\&',
    '%':  r'\%',
    '#':  r'\#',
    '_':  r'\_',
    '^':  r'\^{}',
    '~':  r'\textasciitilde{}',
    '<':  r'\textless{}',
    '>':  r'\textgreater{}',
}


def _escape(text: str) -> str:
    """Escape LaTeX-special characters in a plain string."""
    result = []
    for ch in text:
        result.append(_LATEX_SPECIAL.get(ch, ch))
    return ''.join(result)


def richstring_to_latex(rs: RichString) -> str:
    """
    Convert a screenplain RichString (with styled Segments) into LaTeX.
    screenplain already parsed bold/italic/underline for us.
    """
    parts = []
    for seg in rs.segments:
        text = _escape(seg.text)
        styles = seg.styles
        if Bold in styles and Italic in styles:
            text = r'\textbf{\textit{' + text + r'}}'
        elif Bold in styles:
            text = r'\textbf{' + text + r'}'
        elif Italic in styles:
            text = r'\textit{' + text + r'}'
        if Underline in styles:
            text = r'\underline{' + text + r'}'
        parts.append(text)
    return ''.join(parts)


def _join_latex_lines(texts: List[str]) -> str:
    """Join already-converted lines with LaTeX line breaks.

    Empty lines at either end are dropped: a "\\\\" with no text before it
    stops pdflatex ("There's no line here to end"), and one with no text
    after it adds a stray blank line. An empty line in the middle (Fountain
    keeps one where the source line holds two spaces) is set as a real
    blank line.
    """
    texts = list(texts)
    while texts and not texts[0].strip():
        texts.pop(0)
    while texts and not texts[-1].strip():
        texts.pop()
    return r'\\'.join(t if t.strip() else r'\mbox{}' for t in texts)


def _marked(rs: RichString, marks: Optional[Dict[int, str]]) -> str:
    """richstring_to_latex, with the line's review marker in front of it."""
    text = richstring_to_latex(rs)
    if marks and text.strip():
        return marks.get(id(rs), '') + text
    return text


def rich_lines_to_latex(lines, marks: Optional[Dict[int, str]] = None) -> str:
    """Join a list of RichStrings with LaTeX line breaks."""
    return _join_latex_lines([_marked(ln, marks) for ln in lines])


def plain_escape(text: str) -> str:
    """Escape a plain Python string (not a RichString) for LaTeX."""
    return _escape(text)


# =============================================================================
# LATEX PREAMBLE
# =============================================================================

_PREAMBLE = r"""\documentclass[12pt,letterpaper]{article}

%% ---- Packages ----
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{courier}
\usepackage[top=1in, bottom=1in, left=1.5in, right=1in]{geometry}
\usepackage{fancyhdr}
\usepackage{multicol}

%% ---- Page style ----
\pagestyle{fancy}
\fancyhf{}
\renewcommand{\headrulewidth}{0pt}
\fancyhead[R]{\footnotesize\thepage.}
\setlength{\headheight}{14pt}

%% ---- Font: Courier throughout ----
\renewcommand{\familydefault}{\ttdefault}

%% ---- Line grid ----
% A screenplay page is single-spaced 12pt Courier: six lines and ten
% characters to the inch. LaTeX's own 12pt size sets lines 14.5pt apart,
% so the line spacing is set to 12pt here. Elements are separated by whole
% blank lines; \BlankLine is the height of one.
\makeatletter
\renewcommand{\normalsize}{%
  \@setfontsize\normalsize{12pt}{12pt}%
  \let\@listi\@listI
}
\makeatother
\normalsize
\setlength{\parskip}{0pt}
\newlength{\BlankLine}
\setlength{\BlankLine}{12pt}

%% ---- Screenplay macros ----
% Indents are measured from the left margin, which is 1.5in from the edge
% of the page; the text area is 6in wide.

% One block of screenplay text: #1 = left indent, #2 = right indent,
% #3 = the text. It is an ordinary paragraph, not a \parbox, so every line
% sits on the line grid, whatever the length of the block.
% \interlinepenalty keeps a block on one page (a block longer than a page
% is still split).
\newcommand{\ScreenBlock}[3]{%
  \par
  \begingroup
    \raggedright
    \leftskip=#1\relax
    \advance\rightskip by #2\relax
    \interlinepenalty=9999
    \noindent #3\par
  \endgroup
}

% \nobreak after a scene heading, a character cue and a parenthetical keeps
% each on the same page as the text that follows it.

% Scene heading: two blank lines above. (The blank line below it, like the
% one below every element, is the one the next element puts above itself.)
\newcommand{\Scene}[1]{%
  \vspace{2\BlankLine}%
  \ScreenBlock{0pt}{0pt}{\textbf{#1}}%
  \nobreak
}

% Action paragraph: the full 6in.
\newcommand{\Action}[1]{%
  \vspace{\BlankLine}%
  \ScreenBlock{0pt}{0pt}{#1}%
}

% Centered action
\newcommand{\Centered}[1]{%
  \vspace{\BlankLine}%
  \par
  \begingroup
    \centering
    \interlinepenalty=9999
    \noindent #1\par
  \endgroup
}

% Character cue: 3.7in from the edge of the page.
\newcommand{\Character}[1]{%
  \vspace{\BlankLine}%
  \ScreenBlock{2.2in}{0pt}{#1}%
  \nobreak
}

% Dialogue: 2.5in from the edge of the page, 3.5in wide.
\newcommand{\Dialogue}[1]{%
  \ScreenBlock{1in}{1.5in}{#1}%
}

% Parenthetical: 3.1in from the edge of the page, 2.4in wide. A second line
% starts under the first letter, not under the bracket (0.6em is the width
% of one Courier character).
\newcommand{\Paren}[1]{%
  \ScreenBlock{\dimexpr 1.6in + 0.6em\relax}{2in}{\hspace*{-0.6em}(#1)}%
  \nobreak
}

% Dual dialogue: the same elements, with indents sized to a half-page
% column (inside multicols the line width is the column width).
\setlength{\columnsep}{0.3in}
\setlength{\multicolsep}{0pt}
\raggedcolumns  % don't stretch the shorter column to match the taller one
\newenvironment{DualDialog}%
  {\vspace{\BlankLine}\begin{multicols}{2}}%
  {\end{multicols}}
\newcommand{\DualCharacter}[1]{%
  \ScreenBlock{0.8in}{0pt}{#1}%
  \nobreak
}

\newcommand{\DualDialogue}[1]{%
  \ScreenBlock{0pt}{0pt}{#1}%
}

\newcommand{\DualParen}[1]{%
  \ScreenBlock{\dimexpr 0.4in + 0.6em\relax}{0pt}{\hspace*{-0.6em}(#1)}%
  \nobreak
}

% Transition (flush right)
\newcommand{\Trans}[1]{%
  \vspace{\BlankLine}%
  \noindent\hfill #1\par%
}
"""


# =============================================================================
# TITLE PAGE RENDERER
# =============================================================================

def _render_title_page(
    screenplay: Screenplay,
    cli_title: Optional[str],
    cli_author: Optional[str],
    cli_draft_date: Optional[str],
) -> str:
    """Build a LaTeX title page from screenplain's title_page dict."""

    def get(key: str) -> str:
        """Pull a title-page value as plain escaped text."""
        vals = screenplay.title_page.get(key, [])
        return plain_escape(' '.join(str(v) for v in vals))

    def get_rich(key: str) -> str:
        rs_list = screenplay.get_rich_attribute(key)
        return r'\\'.join(richstring_to_latex(rs) for rs in rs_list)

    def title_lines() -> List[str]:
        """Title as a list of LaTeX lines.

        A Fountain title may span several lines (a main title, then a
        subtitle or series line) and may carry inline emphasis. Each source
        line becomes its own centered line. Bold markers are dropped, so the
        title stays regular-weight Courier; italics are kept.
        """
        if cli_title:
            raw = [cli_title]
        else:
            raw = (screenplay.title_page.get('Title')
                   or screenplay.title_page.get('title') or [])
        out = []
        for v in raw:
            text = str(v).strip()
            if not text:
                continue
            # ***x*** -> *x*; **x** and __x__ -> x (no bold on a title page)
            text = re.sub(r'\*\*\*(.+?)\*\*\*', r'*\1*', text)
            text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
            text = re.sub(r'__(.+?)__', r'\1', text)
            # Split on *italic* spans and escape each piece separately.
            pieces = re.split(r'\*(.+?)\*', text)
            out.append(''.join(
                (r'\textit{' + plain_escape(piece) + '}') if i % 2
                else plain_escape(piece)
                for i, piece in enumerate(pieces) if piece
            ))
        return out

    title = title_lines()
    author = cli_author or get('Author') or get('author') or get('Authors')
    draft_date = cli_draft_date or get('Draft date') or get('Draft Date')
    contact = get('Contact') or get('contact')

    lines = [
        r'\begin{titlepage}',
        r'\centering',
        r'\vspace*{2in}',
    ]
    # Main title first; any further title lines (subtitle, series) smaller.
    for i, tline in enumerate(title):
        size = r'\LARGE\mdseries ' if i == 0 else r'\large\mdseries '
        gap = '[18pt]' if i == len(title) - 1 else '[8pt]'
        lines.append('{' + size + tline + r'}\\' + gap)
    if author:
        lines.append(r'{\large Written by}\\[6pt]')
        lines.append(r'{\large ' + author + r'}\\[12pt]')
    if draft_date:
        lines.append(r'{\normalsize ' + draft_date + r'}\\[6pt]')
    if contact:
        lines.append(r'\vfill')
        lines.append(r'\raggedright\small ' + contact)
    lines += [
        r'\end{titlepage}',
        r'\setcounter{page}{1}',
    ]
    return '\n'.join(lines)


# =============================================================================
# ELEMENT RENDERERS
# =============================================================================

def _render_slug(el: Slug, scene_numbers: bool, marks=None) -> str:
    text = _marked(el.line, marks)
    if scene_numbers and el.scene_number:
        num = richstring_to_latex(el.scene_number)
        text = text + r'\hfill\textbf{' + num + r'}'
    return r'\Scene{' + text + r'}'


def _render_action(el: Action, marks=None) -> str:
    text = rich_lines_to_latex(el.lines, marks)
    if not text:
        # Nothing printable (for example a paragraph that held only
        # notes): emit nothing instead of an empty \Action{}.
        return ''
    if el.centered:
        return r'\Centered{' + text + r'}'
    return r'\Action{' + text + r'}'


def _render_dialog(el: Dialog, dual: bool = False, marks=None) -> str:
    """Render a Dialog block: character name + blocks of dialogue/parens.

    Consecutive lines of speech go into ONE \\Dialogue, with a line break
    where the source has one, so the space the macro leaves after a speech
    is added once and not after every source line.

    With dual=True, use the \\Dual* macros, whose indents fit a half-page
    column instead of the full text width.
    """
    prefix = 'Dual' if dual else ''
    parts = ['\\' + prefix + 'Character{' + _marked(el.character, marks) + '}']
    speech: List[str] = []

    def flush_speech() -> None:
        text = _join_latex_lines(speech)
        if text:
            parts.append('\\' + prefix + 'Dialogue{' + text + '}')
        speech.clear()

    for is_paren, line in el.blocks:
        text = richstring_to_latex(line)
        mark = marks.get(id(line), '') if marks and text.strip() else ''
        if is_paren:
            flush_speech()
            # strip surrounding parens screenplain leaves in the text
            inner = text.lstrip('(').rstrip(')')
            parts.append('\\' + prefix + 'Paren{' + mark + inner + '}')
        else:
            speech.append(mark + text)
    flush_speech()
    return '\n'.join(parts)


def _render_dual_dialog(el: DualDialog, marks=None) -> str:
    left = _render_dialog(el.left, dual=True, marks=marks)
    right = _render_dialog(el.right, dual=True, marks=marks)
    return (
        r'\begin{DualDialog}' + '\n'
        + left + '\n'
        + r'\columnbreak' + '\n'
        + right + '\n'
        + r'\end{DualDialog}'
    )


def _render_transition(el: Transition, marks=None) -> str:
    return r'\Trans{' + _marked(el.line, marks) + r'}'


def _render_section(el: Section) -> str:
    # Section headings (lines starting with #) are structural annotations
    # in Fountain — suppress them from printed output entirely.
    return ''


def _render_page_break(_el: PageBreak) -> str:
    return r'\clearpage'


def _render_element(el, scene_numbers: bool, marks=None) -> str:
    if isinstance(el, Slug):
        return _render_slug(el, scene_numbers, marks)
    if isinstance(el, Action):
        return _render_action(el, marks)
    if isinstance(el, Dialog):
        return _render_dialog(el, marks=marks)
    if isinstance(el, DualDialog):
        return _render_dual_dialog(el, marks)
    if isinstance(el, Transition):
        return _render_transition(el, marks)
    if isinstance(el, Section):
        return _render_section(el)
    if isinstance(el, PageBreak):
        return _render_page_break(el)
    # Fallback — shouldn't happen, but emit a comment so it's visible
    return '% [unhandled element: %s]' % type(el).__name__


# =============================================================================
# REVIEW MARKERS (--markers)
# =============================================================================
#
# A review copy has the same pages as the ordinary PDF, with small gray
# markers in the left margin:
#
#     Scene 3  212 | EXT. PALACE TERRACE OF MOAB - NEXT DAY
#     shot 03  217 |
#   s02_stops  219 | She stops at the taxi stand. Balaam dismounts.
#
# The number is the line of the Fountain file. "Scene n", "shot nn" and the
# beat id are found the way pam_markers.py finds them for the slate of a
# review video (its locate function), so the two can be read side by side:
#
#   * scene n is the n-th line that looks like a scene heading;
#   * shot nn is the nn-th line of that scene with a [[ CAMERA: ... ]] note;
#   * a beat is named by the id in its [[beat: id]] note.
#
# A CAMERA note usually has a line to itself, which does not print. Its
# marker goes in the blank line above the next thing that does print.

_REVIEW_PREAMBLE = r"""
%% ---- Review markers (--markers) ----
% Markers sit in the left margin and take up no room: the pages break
% exactly where they break without them.
\usepackage{color}
\definecolor{MarkGray}{gray}{0.35}
\newcommand{\MarkFont}{\normalfont\ttfamily\fontsize{6pt}{6pt}\selectfont\color{MarkGray}}
% Labels too long for the margin at 6pt are set smaller: \MarkSized{pt}{text}.
\newcommand{\MarkSized}[2]{{\fontsize{#1pt}{#1pt}\selectfont #2}}
\fancyhead[L]{\MarkFont review copy: the numbers in the margin are lines of @SOURCE@}

% How a marker is set. It goes into the page straight after the line it is
% written in (\vadjust), which is the one place whose left edge is the
% left margin whatever the indent of the line. To add nothing to the
% height of the page, the line is given the depth of a "g" (which most
% lines have anyway), the marker is moved up by that much, and the box
% that holds it has no height and that same depth.
\newlength{\MarkDepth}
\settodepth{\MarkDepth}{g}
\newcommand{\MarkStrut}{\vrule width 0pt height 0pt depth \MarkDepth\relax}
\newcommand{\MarkBox}[1]{%
  \MarkStrut
  \vadjust{\kern-\MarkDepth\vbox to 0pt{\vss\hbox to \hsize{#1\MarkStrut}}}%
}

% \MarkAbove{n}{labels}{line number}: a marker n lines above the line it
% is written in (n = 0: beside that line).
\newcommand{\MarkAbove}[3]{%
  \MarkBox{\llap{\smash{\raise #1\BlankLine
    \hbox{\MarkFont #2\hskip 0.06in\hbox to 0.22in{\hss #3}}}\hskip 0.08in}\hfil}%
}
\newcommand{\Mark}[2]{\MarkAbove{0}{#1}{#2}}

% The same in the right margin, for the right-hand column of dual dialogue.
\newcommand{\MarkAboveR}[3]{%
  \MarkBox{\hfil\rlap{\hskip 0.08in\smash{\raise #1\BlankLine
    \hbox{\MarkFont\hbox to 0.22in{#3\hss}\hskip 0.06in #2}}}}%
}
\newcommand{\MarkR}[2]{\MarkAboveR{0}{#1}{#2}}

% A marker with no printed line to stand beside (at the end of the script).
\newcommand{\MarkRow}[2]{\par\noindent\Mark{#1}{#2}\mbox{}\par}
"""

# pam_markers.py: _HEADING, and the CAMERA and beat patterns of locate().
_PAM_HEADING_RE = re.compile(r'^\s*\.?(INT|EXT|EST|INT\./EXT|I/E)[ .]', re.I)
_PAM_CAMERA_RE = re.compile(r'\[\[\s*CAMERA\s*:', re.I)
_PAM_BEAT_RE = re.compile(r'\[\[\s*beat\s*:\s*(.*?)\s*\]\]')


def pam_labels(source: str) -> Dict[int, List[str]]:
    """{line number: labels} for the lines of a Fountain++ script that the
    slate of a PAM review video can name: "Scene n" for the n-th scene
    heading, "shot nn" for the nn-th CAMERA line of its scene, and the id
    of each [[beat: id]]. Lines are counted from 1, as str.splitlines
    splits them."""
    lines = source.splitlines()
    labels: Dict[int, List[str]] = {}
    heads = [i for i, ln in enumerate(lines) if _PAM_HEADING_RE.match(ln)]
    for n, head in enumerate(heads, 1):
        labels.setdefault(head + 1, []).append('Scene %d' % n)
        end = heads[n] if n < len(heads) else len(lines)
        shot = 0
        for i in range(head, end):
            if '[[' in lines[i] and _PAM_CAMERA_RE.search(lines[i]):
                shot += 1
                labels.setdefault(i + 1, []).append('shot %02d' % shot)
    for i, ln in enumerate(lines):
        for match in _PAM_BEAT_RE.finditer(ln):
            labels.setdefault(i + 1, []).append(match.group(1))
    return labels


class Review:
    """What a review copy adds to the LaTeX (see review_markers)."""

    def __init__(self, marks: Dict[int, str], trailing: List[str],
                 source_name: str = '', unplaced: int = 0):
        self.marks = marks              # id(RichString) -> LaTeX put before it
        self.trailing = trailing        # LaTeX lines after the last element
        self.source_name = source_name
        self.unplaced = unplaced        # printed lines not found in the source


def _printed_lines(screenplay) -> List[Tuple[RichString, bool, bool]]:
    """Every line the screenplay prints, in order, as (line, has a blank
    line above it, is in the right-hand column of dual dialogue)."""
    out: List[Tuple[RichString, bool, bool]] = []

    def dialog(el, right=False):
        out.append((el.character, True, right))
        for _is_paren, line in el.blocks:
            out.append((line, False, right))

    for el in screenplay:
        if isinstance(el, Slug):
            out.append((el.line, True, False))
        elif isinstance(el, Action):
            first = True
            for line in el.lines:
                if str(_plain(line)).strip():
                    out.append((line, first, False))
                    first = False
        elif isinstance(el, Dialog):
            dialog(el)
        elif isinstance(el, DualDialog):
            dialog(el.left)
            dialog(el.right, right=True)
        elif isinstance(el, Transition):
            out.append((el.line, True, False))
    return [row for row in out if _plain(row[0]).strip()]


def _plain(rs: RichString) -> str:
    return ''.join(seg.text for seg in rs.segments)


def _match_key(text: str) -> str:
    """Text reduced to what survives Fountain parsing: no emphasis marks or
    escapes, tabs and runs of spaces folded, case ignored."""
    text = re.sub(r'[*_\\]', '', text.expandtabs(4))
    return ' '.join(text.split()).casefold()


def _match_keys(source_line: str) -> Tuple[str, ...]:
    """The forms a source line can take once parsed: as written, and with
    its Fountain markers (leading . ! @ > ~, trailing < ^, #scene number#)
    taken off."""
    bare = source_line.strip()
    bare = re.sub(r'\s*#[^#\s][^#]*#\s*$', '', bare)
    bare = re.sub(r'^[.!@>~]\s*', '', bare)
    bare = re.sub(r'\s*[<^]$', '', bare)
    return (_match_key(source_line), _match_key(bare))


def _number_printed_lines(rows, stripped: str, numbers: List[int]) -> List[int]:
    """The source line number of each printed line (0 where it cannot be
    found). Printed lines and source lines come in the same order, so each
    is looked for a little way on from the one before."""
    lines = _EOL_SPLIT_RE.split(stripped)[::2]
    keys = [_match_keys(ln) if ln.strip() else None for ln in lines]
    # Sections (#), synopses (=) and page breaks (===) do not normally
    # print, so passing over one does not count against the search.
    free = [bool(ln.strip()) and ln.lstrip()[0] in '#=' for ln in lines]
    result: List[int] = []
    cursor = 0
    for n, (rich, _gap, _right) in enumerate(rows):
        want = _match_key(_plain(rich))
        # The first printed line may be a title page away. After that the
        # next line that can print is normally the one; a few more are
        # tried in case a line before it could not be matched.
        reach = len(lines) if n == 0 else 12
        found = 0
        seen = 0
        for j in range(cursor, len(lines)):
            if keys[j] is None:
                continue
            if want in keys[j]:
                found = numbers[j] if j < len(numbers) else 0
                cursor = j + 1
                break
            if not free[j]:
                seen += 1
            if seen >= reach:
                break
        result.append(found)
    return result


def _mark_labels(labels: List[str], right: bool = False) -> str:
    """The labels of one marker as LaTeX, set small enough to stay on the
    paper: there are about 71pt for them in the left margin and 35pt in
    the right, and a Courier character is 0.6 of its point size wide."""
    text = ' '.join(labels)
    room = 35.0 if right else 71.0
    if len(text) * 3.6 <= room:
        return _escape(text)
    size = max(2.5, int(room / (0.6 * len(text)) * 10) / 10.0)
    return r'\MarkSized{%.1f}{%s}' % (size, _escape(text))


def review_markers(source: str, screenplay, stripped: str,
                   numbers: List[int], source_name: str = '') -> Review:
    """Work out the margin markers of a review copy of `screenplay`, which
    was parsed from `stripped`, whose lines are lines `numbers` of
    `source` (see strip_comments_numbered)."""
    rows = _printed_lines(screenplay)
    row_numbers = _number_printed_lines(rows, stripped, numbers)
    labels = pam_labels(source)
    printed = {n for n in row_numbers if n}
    # Labeled lines that do not print (a CAMERA note on a line of its own),
    # waiting for the next line that does. Lines commented out in a
    # boneyard are counted, as PAM counts them, but not shown.
    hidden = set()
    for match in _BONEYARD_RE.finditer(source):
        first = len(source[:match.start()].splitlines()) or 1
        last = len(source[:match.end()].splitlines())
        hidden.update(range(first, last + 1))
    waiting = sorted(n for n in labels if n not in printed and n not in hidden)

    marks: Dict[int, str] = {}
    for (rich, gap_above, right), number in zip(rows, row_numbers):
        if not number:
            continue
        side = 'R' if right else ''
        before = []
        while waiting and waiting[0] < number:
            before.append(waiting.pop(0))
        own = list(labels.get(number, []))
        tex = ''
        if gap_above and before:
            # In the blank line above: the nearest one, with any others
            # named to its left, each with its own line number.
            others = ['%s(%d)' % (lab, n)
                      for n in before[:-1] for lab in labels[n]]
            tex = r'\MarkAbove%s{1}{%s}{%d}' % (
                side, _mark_labels(others + labels[before[-1]], right),
                before[-1])
        elif before:
            # no blank line above this one: name them here, with their lines
            own = ['%s(%d)' % (lab, n) for n in before for lab in labels[n]] + own
        tex = r'\Mark%s{%s}{%d}' % (
            side, _mark_labels(own, right), number) + tex
        if not gap_above:
            # A line that follows a line break: LaTeX drops the spaces it
            # starts with, and must still do so with a marker in front.
            tex += r'\ignorespaces '
        marks[id(rich)] = tex

    trailing = []
    if waiting:
        trailing.append(r'\vspace{\BlankLine}')
        trailing += [r'\MarkRow{%s}{%d}' % (_mark_labels(labels[n]), n)
                     for n in waiting]
    return Review(marks, trailing, source_name,
                  unplaced=sum(1 for n in row_numbers if not n))


# =============================================================================
# TOP-LEVEL RENDERER
# =============================================================================

def render_latex(
    screenplay: Screenplay,
    cli_title: Optional[str] = None,
    cli_author: Optional[str] = None,
    cli_draft_date: Optional[str] = None,
    include_title_page: bool = True,
    scene_numbers: bool = False,
    review: Optional[Review] = None,
) -> str:
    """LaTeX for a parsed screenplay. `review` (see review_markers) adds
    the margin markers of a review copy."""
    marks = review.marks if review else None
    parts: List[str] = [_PREAMBLE]
    if review:
        parts.append(_REVIEW_PREAMBLE.replace(
            '@SOURCE@', _escape(review.source_name or 'the Fountain file')))
    parts += [r'\begin{document}', '']

    has_title_info = (
        cli_title or cli_author
        or screenplay.title_page.get('Title')
        or screenplay.title_page.get('title')
        or screenplay.title_page.get('Author')
        or screenplay.title_page.get('author')
    )
    if include_title_page and has_title_info:
        parts.append(_render_title_page(screenplay, cli_title, cli_author, cli_draft_date))
        parts.append('')

    for el in screenplay:
        parts.append(_render_element(el, scene_numbers, marks))
    if review:
        parts += review.trailing

    parts += ['', r'\end{document}']
    return '\n'.join(parts)


# =============================================================================
# DEBUG AST DUMP
# =============================================================================

def _dump_ast(screenplay: Screenplay) -> None:
    print("=== TITLE PAGE ===")
    for k, v in screenplay.title_page.items():
        print(f"  {k}: {v}")
    print(f"\n=== ELEMENTS ({len(screenplay.paragraphs)}) ===")
    for i, el in enumerate(screenplay):
        t = type(el).__name__
        if isinstance(el, Slug):
            print(f"  [{i:03d}] {t}: {el.line}")
        elif isinstance(el, Action):
            preview = str(el.lines[0])[:60] if el.lines else ''
            print(f"  [{i:03d}] {t}{'(centered)' if el.centered else ''}: {preview}")
        elif isinstance(el, Dialog):
            print(f"  [{i:03d}] {t}: char={el.character}, blocks={len(el.blocks)}")
        elif isinstance(el, DualDialog):
            print(f"  [{i:03d}] {t}: left={el.left.character} | right={el.right.character}")
        elif isinstance(el, Transition):
            print(f"  [{i:03d}] {t}: {el.line}")
        elif isinstance(el, Section):
            print(f"  [{i:03d}] {t}(level={el.level}): {el.text}")
        elif isinstance(el, PageBreak):
            print(f"  [{i:03d}] {t}")
        else:
            print(f"  [{i:03d}] {t}")


# =============================================================================
# CLI
# =============================================================================

def parse_fountain(source: str) -> Screenplay:
    """Parse Fountain or Fountain++ text into a screenplain Screenplay.

    Notes and boneyards are removed first (see strip_comments), so they can
    never reach the printed page or disturb the parse.
    """
    return sp_parse(io.StringIO(strip_comments(source)))


def fountain_to_latex(source: str, markers: bool = False,
                      source_name: str = '', **options) -> str:
    """Fountain or Fountain++ text in, LaTeX out. Options as render_latex.

    With markers=True the result is a review copy (see review_markers);
    source_name is the file name its page header gives.
    """
    if not markers:
        return render_latex(parse_fountain(source), **options)
    stripped, numbers = strip_comments_numbered(source)
    screenplay = sp_parse(io.StringIO(stripped))
    review = review_markers(source, screenplay, stripped, numbers, source_name)
    return render_latex(screenplay, review=review, **options)


def _write_stripped(args, src: Path, source: str) -> int:
    """The --strip-pam / --strip-comments modes: write clean Fountain."""
    if args.strip_pam:
        text = strip_pam(source, args.pam_tags)
        suffix = '_clean'
    else:
        text = strip_comments(source)
        suffix = '_no_comments'

    if args.output == '-':
        sys.stdout.write(text)
        return 0

    dst = Path(args.output) if args.output else src.with_name(
        src.stem + suffix + '.fountain')
    if dst.resolve() == src.resolve():
        print(
            f'Error: refusing to overwrite the input file: {src}\n'
            'Give a different name with -o.',
            file=sys.stderr,
        )
        return 1
    try:
        with dst.open('w', encoding='utf-8', newline='') as fh:
            fh.write(text)
    except OSError as e:
        print(f'Error writing {dst}: {e}', file=sys.stderr)
        return 1
    print(f'Written: {dst}')
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog='fountain2latex',
        description='Convert a Fountain or Fountain++ screenplay to LaTeX '
                    '(uses screenplain parser), or write a copy of it with '
                    'the comments removed.',
    )
    ap.add_argument('input', help='Input .fountain file')
    ap.add_argument(
        '-o', '--output',
        help='Output file (default: same stem, .tex). With --strip-pam the '
             'default is STEM_clean.fountain, with --strip-comments '
             'STEM_no_comments.fountain; "-" writes those to standard output.',
    )
    strip = ap.add_mutually_exclusive_group()
    strip.add_argument(
        '--strip-pam', dest='strip_pam',
        action='store_true', default=False,
        help='Write Fountain with the PAM annotations removed '
             '([[ CAMERA: ... ]], [[beat: id]], ...) and exit; ordinary '
             'notes and boneyards are kept. No LaTeX is produced.',
    )
    strip.add_argument(
        '--strip-comments', dest='strip_comments',
        action='store_true', default=False,
        help='Write Fountain with every [[note]] and /* boneyard */ removed '
             'and exit. No LaTeX is produced.',
    )
    ap.add_argument(
        '--pam-tag', dest='pam_tags', action='append', default=[],
        metavar='KEY',
        help='With --strip-pam: also treat [[ KEY: ... ]] as a PAM '
             'annotation (repeatable). Built in: ' + ', '.join(PAM_TAGS) + '.',
    )
    ap.add_argument('--title', help='Override title')
    ap.add_argument('--author', help='Override author')
    ap.add_argument('--draft-date', dest='draft_date', help='Override draft date')
    ap.add_argument(
        '--no-title-page', dest='include_title_page',
        action='store_false', default=True,
        help='Suppress title page',
    )
    ap.add_argument(
        '--scene-numbers', dest='scene_numbers',
        action='store_true', default=False,
        help='Print scene numbers in headings',
    )
    ap.add_argument(
        '--markers', dest='markers',
        action='store_true', default=False,
        help='Write a review copy (default name STEM_review.tex): the same '
             'pages, with the line number of the Fountain file, the scene '
             'and shot numbers and the beat ids in the left margin, numbered '
             'as the slate of a PAM review video numbers them.',
    )
    ap.add_argument(
        '--debug-ast', dest='debug_ast',
        action='store_true', default=False,
        help='Dump parsed AST and exit',
    )
    args = ap.parse_args()
    if args.markers and (args.strip_pam or args.strip_comments):
        ap.error('--markers cannot be used with --strip-pam or --strip-comments')

    src = Path(args.input)
    if not src.exists():
        print(f'Error: file not found: {src}', file=sys.stderr)
        return 1

    try:
        # newline='' keeps the file's own line endings for the strip modes.
        with src.open(encoding='utf-8', newline='') as fh:
            source = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        print(f'Error reading {src}: {e}', file=sys.stderr)
        return 1

    if args.strip_pam or args.strip_comments:
        return _write_stripped(args, src, source)

    if not _HAVE_SCREENPLAIN:
        print(_NO_SCREENPLAIN_MESSAGE, file=sys.stderr)
        return 1

    try:
        if args.markers:
            stripped, numbers = strip_comments_numbered(source)
            screenplay = sp_parse(io.StringIO(stripped))
        else:
            screenplay = parse_fountain(source)
    except Exception as e:
        print(f'Parse error: {e}', file=sys.stderr)
        return 2

    if args.debug_ast:
        _dump_ast(screenplay)
        return 0

    review = None
    try:
        if args.markers:
            review = review_markers(source, screenplay, stripped, numbers,
                                    src.name)
        tex = render_latex(
            screenplay,
            cli_title=args.title,
            cli_author=args.author,
            cli_draft_date=args.draft_date,
            include_title_page=args.include_title_page,
            scene_numbers=args.scene_numbers,
            review=review,
        )
    except Exception as e:
        print(f'Render error: {e}', file=sys.stderr)
        return 3

    if args.output:
        dst = Path(args.output)
    elif args.markers:
        dst = src.with_name(src.stem + '_review.tex')
    else:
        dst = src.with_suffix('.tex')
    if dst.resolve() == src.resolve():
        print(f'Error: refusing to overwrite the input file: {src}',
              file=sys.stderr)
        return 1
    try:
        dst.write_text(tex, encoding='utf-8')
    except OSError as e:
        print(f'Error writing {dst}: {e}', file=sys.stderr)
        return 1

    print(f'Written: {dst}')
    if review and review.unplaced:
        print(f'Note: {review.unplaced} printed line(s) could not be matched '
              f'to a line of {src.name} and have no marker.', file=sys.stderr)
    print(f'Compile: pdflatex -interaction=nonstopmode "{dst}"')
    return 0


if __name__ == '__main__':
    sys.exit(main())
