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

Known limits: a paragraph is not split across two pages unless it is
longer than a page, and a long speech is not continued with (MORE) /
(CONT'D). A character cue, a
parenthetical and a scene heading do stay with the text that follows them.

written March 2026 - claude (mostly) and wdj (for sneaky latex spacing)

"""

from __future__ import annotations

import argparse
import io
import re
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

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

    # Cut the text into kept fragments; None marks a place something was cut.
    fragments: List[Optional[str]] = []
    pos = 0
    for start, end in spans:
        fragments.append(text[pos:start])
        fragments.append(None)
        pos = end
    fragments.append(text[pos:])

    # Regroup into lines. A line ending that was inside a comment is gone,
    # so one line here may be the two ends of several lines of the source.
    lines: List[Tuple[str, str, bool]] = []   # (body, line ending, deleted?)
    current: List[Optional[str]] = []

    def finish_line(eol: str) -> None:
        if None not in current:
            lines.append((''.join(current), eol, False))   # untouched line
        else:
            body = _join_around_cuts(current)
            deleted = not body.strip()
            lines.append((body, eol, deleted))
        current.clear()

    for fragment in fragments:
        if fragment is None:
            current.append(None)
            continue
        pieces = _EOL_SPLIT_RE.split(fragment)
        for i in range(0, len(pieces) - 1, 2):
            current.append(pieces[i])
            finish_line(pieces[i + 1])
        current.append(pieces[-1])
    finish_line('')

    out: List[str] = []
    previous_blank = True          # the start of the file counts as blank
    swallow_blank = False
    for body, eol, deleted in lines:
        if deleted:
            swallow_blank = swallow_blank or previous_blank
            continue
        if swallow_blank and _is_blank_line(body) and eol:
            swallow_blank = False
            continue
        swallow_blank = False
        out.append(body + eol)
        previous_blank = _is_blank_line(body)
    return ''.join(out)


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


def rich_lines_to_latex(lines) -> str:
    """Join a list of RichStrings with LaTeX line breaks."""
    return _join_latex_lines([richstring_to_latex(ln) for ln in lines])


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

def _render_slug(el: Slug, scene_numbers: bool) -> str:
    text = richstring_to_latex(el.line)
    if scene_numbers and el.scene_number:
        num = richstring_to_latex(el.scene_number)
        text = text + r'\hfill\textbf{' + num + r'}'
    return r'\Scene{' + text + r'}'


def _render_action(el: Action) -> str:
    text = rich_lines_to_latex(el.lines)
    if not text:
        # Nothing printable (for example a paragraph that held only
        # notes): emit nothing instead of an empty \Action{}.
        return ''
    if el.centered:
        return r'\Centered{' + text + r'}'
    return r'\Action{' + text + r'}'


def _render_dialog(el: Dialog, dual: bool = False) -> str:
    """Render a Dialog block: character name + blocks of dialogue/parens.

    Consecutive lines of speech go into ONE \\Dialogue, with a line break
    where the source has one, so the space the macro leaves after a speech
    is added once and not after every source line.

    With dual=True, use the \\Dual* macros, whose indents fit a half-page
    column instead of the full text width.
    """
    prefix = 'Dual' if dual else ''
    parts = ['\\' + prefix + 'Character{' + richstring_to_latex(el.character) + '}']
    speech: List[str] = []

    def flush_speech() -> None:
        text = _join_latex_lines(speech)
        if text:
            parts.append('\\' + prefix + 'Dialogue{' + text + '}')
        speech.clear()

    for is_paren, line in el.blocks:
        text = richstring_to_latex(line)
        if is_paren:
            flush_speech()
            # strip surrounding parens screenplain leaves in the text
            inner = text.lstrip('(').rstrip(')')
            parts.append('\\' + prefix + 'Paren{' + inner + '}')
        else:
            speech.append(text)
    flush_speech()
    return '\n'.join(parts)


def _render_dual_dialog(el: DualDialog) -> str:
    left = _render_dialog(el.left, dual=True)
    right = _render_dialog(el.right, dual=True)
    return (
        r'\begin{DualDialog}' + '\n'
        + left + '\n'
        + r'\columnbreak' + '\n'
        + right + '\n'
        + r'\end{DualDialog}'
    )


def _render_transition(el: Transition) -> str:
    return r'\Trans{' + richstring_to_latex(el.line) + r'}'


def _render_section(el: Section) -> str:
    # Section headings (lines starting with #) are structural annotations
    # in Fountain — suppress them from printed output entirely.
    return ''


def _render_page_break(_el: PageBreak) -> str:
    return r'\clearpage'


def _render_element(el, scene_numbers: bool) -> str:
    if isinstance(el, Slug):
        return _render_slug(el, scene_numbers)
    if isinstance(el, Action):
        return _render_action(el)
    if isinstance(el, Dialog):
        return _render_dialog(el)
    if isinstance(el, DualDialog):
        return _render_dual_dialog(el)
    if isinstance(el, Transition):
        return _render_transition(el)
    if isinstance(el, Section):
        return _render_section(el)
    if isinstance(el, PageBreak):
        return _render_page_break(el)
    # Fallback — shouldn't happen, but emit a comment so it's visible
    return '% [unhandled element: %s]' % type(el).__name__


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
) -> str:
    parts: List[str] = [_PREAMBLE, r'\begin{document}', '']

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
        parts.append(_render_element(el, scene_numbers))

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


def fountain_to_latex(source: str, **options) -> str:
    """Fountain or Fountain++ text in, LaTeX out. Options as render_latex."""
    return render_latex(parse_fountain(source), **options)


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
        '--debug-ast', dest='debug_ast',
        action='store_true', default=False,
        help='Dump parsed AST and exit',
    )
    args = ap.parse_args()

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
        screenplay = parse_fountain(source)
    except Exception as e:
        print(f'Parse error: {e}', file=sys.stderr)
        return 2

    if args.debug_ast:
        _dump_ast(screenplay)
        return 0

    try:
        tex = render_latex(
            screenplay,
            cli_title=args.title,
            cli_author=args.author,
            cli_draft_date=args.draft_date,
            include_title_page=args.include_title_page,
            scene_numbers=args.scene_numbers,
        )
    except Exception as e:
        print(f'Render error: {e}', file=sys.stderr)
        return 3

    dst = Path(args.output) if args.output else src.with_suffix('.tex')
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
    print(f'Compile: pdflatex -interaction=nonstopmode "{dst}"')
    return 0


if __name__ == '__main__':
    sys.exit(main())
