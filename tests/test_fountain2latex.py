#!/usr/bin/env python3
"""Regression tests for fountain2latex.

Run from the repository root:

    python3 -m unittest discover -s tests -v

The comment-stripping tests need only the standard library. Tests that
convert to LaTeX are skipped if screenplain is not installed, and tests
that compile a PDF are skipped if pdflatex (or pdftotext) is not found.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fountain2latex as f2l  # noqa: E402

SCRIPT = ROOT / 'fountain2latex.py'
CHEKHOV = ROOT / 'chekov_the-proposal_play-1988.fountain'
DONKEY = ROOT / 'tests' / 'fixtures' / 'donkey.fountain'

needs_screenplain = unittest.skipUnless(
    f2l._HAVE_SCREENPLAIN, 'screenplain is not installed')
needs_pdflatex = unittest.skipUnless(
    f2l._HAVE_SCREENPLAIN and shutil.which('pdflatex'),
    'screenplain or pdflatex is not installed')


def read(path):
    with open(path, encoding='utf-8', newline='') as fh:
        return fh.read()


def body(tex):
    """The LaTeX after the preamble (which is the same for every script)."""
    return tex.split(r'\begin{document}', 1)[1]


def annotate(source):
    """Scatter non-printing Fountain++ annotations through Fountain text.

    Adds an inline beat note to every third line, an annotation line of
    its own directly above every fifth line (so some land above character
    cues and inside paragraphs), and a two-line annotation paragraph after
    every fourth blank line.
    """
    out = []
    lines = blanks = 0
    in_title_page = True
    for line in source.split('\n'):
        if line == '':
            out.append(line)
            in_title_page = False
            blanks += 1
            if blanks % 4 == 0:
                out += ['[[ CAMERA: FRAMING=wide | SUBJECT=ensemble ]]',
                        '[[ CHARACTER: name=extra%d type=human ]]' % blanks,
                        '']
            continue
        lines += 1
        if not in_title_page and lines % 5 == 0:
            out.append('[[ CAMERA: FRAMING=medium | SUBJECT=speaker ]]')
        if lines % 3 == 0:
            line += ' [[beat: s00_b%d]]' % lines
        out.append(line)
    return '\n'.join(out)


# =============================================================================
# Comment stripping (standard library only)
# =============================================================================

class StripTests(unittest.TestCase):

    def test_consecutive_annotation_lines_leave_nothing(self):
        src = ('Title: T\n\n'
               '[[ CHARACTER: name=a ]]\n[[ CHARACTER: name=b ]]\n'
               '[[ CHARACTER: name=c ]]\n\n'
               'EXT. ROAD - DAY\n\nAction.\n')
        want = 'Title: T\n\nEXT. ROAD - DAY\n\nAction.\n'
        self.assertEqual(f2l.strip_pam(src), want)
        self.assertEqual(f2l.strip_comments(src), want)

    def test_single_annotation_paragraph(self):
        src = 'One.\n\n[[ CAMERA: FRAMING=wide ]]\n\nTwo.\n'
        self.assertEqual(f2l.strip_pam(src), 'One.\n\nTwo.\n')

    def test_inline_note_at_end_of_line(self):
        src = 'The Donkey stops dead. Her ears go flat. [[beat: s00_stops]]\n'
        self.assertEqual(f2l.strip_pam(src),
                         'The Donkey stops dead. Her ears go flat.\n')

    def test_inline_note_in_mid_sentence(self):
        self.assertEqual(f2l.strip_pam('She stops. [[beat: x]] Ears flat.\n'),
                         'She stops. Ears flat.\n')
        self.assertEqual(f2l.strip_pam('[[beat: x]] She stops.\n'),
                         'She stops.\n')
        self.assertEqual(f2l.strip_pam('A [[beat: x]] [[beat: y]] B\n'),
                         'A B\n')

    def test_annotation_line_inside_a_paragraph(self):
        src = 'DONKEY\n[[beat: s00_seatbelt]]\nBuckle your seatbelt.\n'
        self.assertEqual(f2l.strip_pam(src), 'DONKEY\nBuckle your seatbelt.\n')
        src = 'EXT. ROAD - DAY\n[[ CAMERA: FRAMING=wide ]]\n\nAction.\n'
        self.assertEqual(f2l.strip_pam(src), 'EXT. ROAD - DAY\n\nAction.\n')

    def test_multiline_note(self):
        src = ('[[ CHARACTER: name=donkey type=quadruped\n'
               'gender=female build=donkey ]]\n\nEXT. ROAD - DAY\n')
        self.assertEqual(f2l.strip_pam(src), 'EXT. ROAD - DAY\n')
        src = 'Start [[beat: a\nb]] end.\n'
        self.assertEqual(f2l.strip_pam(src), 'Start end.\n')

    def test_note_does_not_cross_a_blank_line(self):
        # Fountain: a note cannot contain an empty line, so this is text.
        src = 'A [[ CAMERA: unfinished\n\nB ]] C\n'
        self.assertEqual(f2l.strip_comments(src), src)

    def test_strip_pam_keeps_ordinary_notes_and_boneyards(self):
        src = ('[[Reminder: revise dialogue]]\n\n'
               '[[ CAMERA: FRAMING=wide ]]\n\n'
               '/* Commented-out scene */\n\n'
               'Action. [[beat: x]] [[fix this]]\n')
        self.assertEqual(
            f2l.strip_pam(src),
            '[[Reminder: revise dialogue]]\n\n'
            '/* Commented-out scene */\n\n'
            'Action. [[fix this]]\n')
        self.assertEqual(f2l.strip_comments(src), 'Action.\n')

    def test_pam_keys_are_case_insensitive_and_need_a_colon(self):
        for note in ('[[beat: x]]', '[[BEAT: x]]', '[[ Camera : a=b ]]',
                     '[[ scene  population: 3 ]]', '[[PRODUCTION NOTE: x]]'):
            self.assertEqual(f2l.strip_pam(note + '\n\nA.\n'), 'A.\n', note)
        for note in ('[[Camera should be closer here]]', '[[beat]]',
                     '[[SETUP: the sandal]]', '[[#9 | BEAT: Debate]]'):
            src = note + '\n\nA.\n'
            self.assertEqual(f2l.strip_pam(src), src, note)

    def test_extra_pam_tags(self):
        src = '[[ WARDROBE: robe ]]\n\nA.\n'
        self.assertEqual(f2l.strip_pam(src), src)
        self.assertEqual(f2l.strip_pam(src, ['wardrobe']), 'A.\n')

    def test_annotation_inside_a_boneyard_is_left_alone_by_strip_pam(self):
        src = '/*\n[[ CAMERA: FRAMING=wide ]]\nOld action.\n*/\n\nA.\n'
        self.assertEqual(f2l.strip_pam(src), src)
        self.assertEqual(f2l.strip_comments(src), 'A.\n')

    def test_boneyard_forms(self):
        self.assertEqual(
            f2l.strip_comments('One.\n\n/*\nINT. GARAGE - DAY\n\nCut.\n*/\n\nTwo.\n'),
            'One.\n\nTwo.\n')
        self.assertEqual(
            f2l.strip_comments('He lifts his hat. /* was: tablet */ She plods on.\n'),
            'He lifts his hat. She plods on.\n')
        self.assertEqual(
            f2l.strip_comments('A /* x\ny */\nB\n'), 'A\nB\n')

    def test_structure_is_preserved(self):
        src = ('Title: T\nAuthor: A\n\n# Act One\n\n= Synopsis.\n\n'
               'EXT. ROAD - DAY\n\nAction.\n\n===\n\n> THE END <\n')
        self.assertEqual(f2l.strip_comments(src), src)
        self.assertEqual(f2l.strip_pam(src), src)

    def test_untouched_lines_are_not_altered(self):
        # Trailing spaces, tabs, a two-space "blank" line and CRLF line
        # endings all survive on lines that hold no comment.
        src = ('DONKEY  \r\n\r\nSTEEL\r\nLine one.\r\n  \r\nLine two.\r\n\r\n'
               '\tIndented.   \r\n[[beat: x]]\r\n')
        self.assertEqual(
            f2l.strip_pam(src),
            'DONKEY  \r\n\r\nSTEEL\r\nLine one.\r\n  \r\nLine two.\r\n\r\n'
            '\tIndented.   \r\n')

    def test_file_without_comments_is_returned_unchanged(self):
        chekhov = read(CHEKHOV)
        self.assertEqual(f2l.strip_pam(chekhov), chekhov)

    def test_fixture(self):
        donkey = read(DONKEY)
        pam = f2l.strip_pam(donkey)
        for gone in ('CHARACTER:', 'CAMERA:', 'beat:'):
            self.assertNotIn(gone, pam)
        self.assertIn('[[Reminder: revise this line of dialogue]]', pam)
        self.assertIn('/* was: with his hat */', pam)
        clean = f2l.strip_comments(donkey)
        self.assertNotIn('[[', clean)
        self.assertNotIn('/*', clean)
        self.assertIn('# 0. THE ROAD TO MOAB', clean)
        self.assertIn('= The Donkey sees the Angel', clean)
        self.assertIn('\nDONKEY\nBuckle your seatbelt, Mr. Balaam.\n', clean)
        self.assertIn('\nEXT. VINEYARD ROAD - DAY\n\nA dusty road', clean)
        self.assertNotIn('\n\n\n', clean)

    def test_idempotent(self):
        # C(C(s)) = C(s)
        samples = [read(DONKEY), read(CHEKHOV), annotate(read(CHEKHOV)),
                   '/[[x]]* odd */ text\n', '[[a [[b]] c]]\n', '[[ [[x]] ]]\n']
        for s in samples:
            for strip in (f2l.strip_pam, f2l.strip_comments):
                once = strip(s)
                self.assertEqual(strip(once), once)

    def test_stripping_undoes_annotation(self):
        chekhov = read(CHEKHOV).replace('\r\n', '\n')
        self.assertFalse(any(line != line.rstrip()
                             for line in chekhov.split('\n')))
        self.assertEqual(f2l.strip_pam(annotate(chekhov)), chekhov)


# =============================================================================
# Command line
# =============================================================================

class CommandLineTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='f2l-test-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.src = self.tmp / 'script.fountain'
        shutil.copy(DONKEY, self.src)

    def run_cli(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            capture_output=True, text=True, cwd=self.tmp, env=env)

    def test_strip_pam_default_output(self):
        before = self.src.read_bytes()
        result = self.run_cli(self.src, '--strip-pam')
        self.assertEqual(result.returncode, 0, result.stderr)
        out = self.tmp / 'script_clean.fountain'
        self.assertEqual(read(out), f2l.strip_pam(read(DONKEY)))
        self.assertEqual(self.src.read_bytes(), before)
        self.assertFalse((self.tmp / 'script.tex').exists())

    def test_strip_comments_default_output(self):
        result = self.run_cli(self.src, '--strip-comments')
        self.assertEqual(result.returncode, 0, result.stderr)
        out = self.tmp / 'script_no_comments.fountain'
        self.assertEqual(read(out), f2l.strip_comments(read(DONKEY)))

    def test_output_option_and_stdout(self):
        out = self.tmp / 'named.fountain'
        result = self.run_cli(self.src, '--strip-comments', '-o', out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(out.exists())
        result = self.run_cli(self.src, '--strip-comments', '-o', '-')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f2l.strip_comments(read(DONKEY)))

    def test_never_overwrites_the_input(self):
        before = self.src.read_bytes()
        for mode in (['--strip-pam'], ['--strip-comments'], []):
            result = self.run_cli(self.src, *mode, '-o', self.src)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('refusing to overwrite', result.stderr)
            self.assertEqual(self.src.read_bytes(), before)

    def test_strip_modes_are_exclusive(self):
        result = self.run_cli(self.src, '--strip-pam', '--strip-comments')
        self.assertNotEqual(result.returncode, 0)

    def test_pam_tag_option(self):
        self.src.write_text('[[ WARDROBE: robe ]]\n\nA.\n', encoding='utf-8')
        result = self.run_cli(self.src, '--strip-pam', '--pam-tag', 'WARDROBE',
                              '-o', '-')
        self.assertEqual(result.stdout, 'A.\n')

    def test_strip_modes_work_without_screenplain(self):
        # A stand-in "screenplain" that cannot be imported.
        fake = self.tmp / 'fake'
        fake.mkdir()
        (fake / 'screenplain.py').write_text(
            'raise ImportError("screenplain hidden for this test")\n')
        env = dict(os.environ, PYTHONPATH=str(fake))
        result = self.run_cli(self.src, '--strip-comments', '-o', '-', env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f2l.strip_comments(read(DONKEY)))
        # ... while a LaTeX conversion says what is missing.
        result = self.run_cli(self.src, env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIn('screenplain is not installed', result.stderr)


# =============================================================================
# Fountain / Fountain++ to LaTeX (needs screenplain)
# =============================================================================

@needs_screenplain
class LatexTests(unittest.TestCase):

    def convert(self, source, **options):
        options.setdefault('include_title_page', False)
        return body(f2l.fountain_to_latex(source, **options))

    def assert_no_empty_paragraphs(self, tex):
        self.assertNotIn(r'{\\', tex)      # line break with no line before it
        self.assertNotIn(r'\\}', tex)      # line break with no line after it
        self.assertNotIn(r'\Action{}', tex)
        self.assertNotIn(r'\Dialogue{}', tex)

    def test_ordinary_fountain_is_unchanged(self):
        tex = self.convert(read(CHEKHOV))
        counts = {m: tex.count('\\' + m + '{') for m in (
            'Scene', 'Action', 'Character', 'Dialogue', 'Paren', 'Trans',
            'Centered')}
        self.assertEqual(counts, {
            'Scene': 1, 'Action': 37, 'Character': 118, 'Dialogue': 118,
            'Paren': 41, 'Trans': 0, 'Centered': 0})
        self.assert_no_empty_paragraphs(tex)

    def test_single_camera_annotation(self):
        plain = self.convert('One.\n\nTwo.\n')
        self.assertEqual(
            self.convert('One.\n\n[[ CAMERA: FRAMING=wide ]]\n\nTwo.\n'), plain)

    def test_eight_consecutive_character_annotations(self):
        notes = ''.join('[[ CHARACTER: name=c%d type=human ]]\n' % i
                        for i in range(8))
        plain = self.convert('EXT. ROAD - DAY\n\nAction.\n')
        tex = self.convert(notes + '\nEXT. ROAD - DAY\n\nAction.\n')
        self.assertEqual(tex, plain)
        self.assert_no_empty_paragraphs(tex)

    def test_inline_beat_annotation(self):
        tex = self.convert('She stops. Her ears go flat. [[beat: s00_stops]]\n')
        self.assertIn(r'\Action{She stops. Her ears go flat.}', tex)

    def test_annotation_above_cue_and_below_heading(self):
        tex = self.convert(
            'EXT. ROAD - DAY\n[[ CAMERA: FRAMING=wide ]]\n\n'
            '[[ CAMERA: FRAMING=close ]]\nDONKEY\n[[beat: x]]\n'
            'Buckle your seatbelt.\n')
        self.assertIn(r'\Scene{EXT. ROAD - DAY}', tex)
        self.assertIn(r'\Character{DONKEY}', tex)
        self.assertIn(r'\Dialogue{Buckle your seatbelt.}', tex)
        self.assertNotIn(r'\Action', tex)

    def test_multiline_note(self):
        tex = self.convert('[[ CHARACTER: name=donkey\nbuild=donkey ]]\n\n'
                           'One. [[beat: a\nb]] Two.\n')
        self.assertIn(r'\Action{One. Two.}', tex)
        self.assert_no_empty_paragraphs(tex)

    def test_notes_and_boneyards_never_print(self):
        tex = self.convert(read(DONKEY))
        for hidden in ('CAMERA', 'CHARACTER:', 'beat', 'Reminder', 'Seatbelt?',
                       'was: with his hat', 'THE ROAD TO MOAB'):
            self.assertNotIn(hidden, tex)
        self.assertIn(r'\Character{DONKEY}', tex)
        self.assertIn(r'\Dialogue{Buckle your seatbelt, Mr. Balaam.}', tex)
        self.assertIn(r'\clearpage', tex)
        self.assert_no_empty_paragraphs(tex)

    def test_annotation_invariance(self):
        # F(A(s)) = F(s): adding non-printing annotations changes nothing.
        for path in (CHEKHOV, DONKEY):
            source = read(path)
            self.assertEqual(
                f2l.fountain_to_latex(annotate(source)),
                f2l.fountain_to_latex(source), path.name)

    def test_strip_invariance(self):
        # F(C(s)) = F(s): the clean Fountain file gives the same LaTeX.
        source = read(DONKEY)
        for strip in (f2l.strip_pam, f2l.strip_comments):
            self.assertEqual(f2l.fountain_to_latex(strip(source)),
                             f2l.fountain_to_latex(source))

    def test_multiline_dialogue_is_one_block(self):
        tex = self.convert('BALAAM\nLook over there.\nOn that hill,\n'
                           'build seven altars.\n')
        self.assertEqual(tex.count(r'\Dialogue{'), 1)
        self.assertIn(
            r'\Dialogue{Look over there.\\On that hill,\\build seven altars.}',
            tex)

    def test_parenthetical_splits_dialogue_blocks(self):
        tex = self.convert('BALAAM\n(pointing)\nLook over there.\nOn that hill.\n'
                           '(beat)\nSeven altars.\n')
        self.assertEqual(
            [line for line in tex.split('\n') if line.startswith('\\')][:5],
            [r'\Character{BALAAM}', r'\Paren{pointing}',
             r'\Dialogue{Look over there.\\On that hill.}', r'\Paren{beat}',
             r'\Dialogue{Seven altars.}'])

    def test_dual_dialogue(self):
        tex = self.convert('CHUBUKOV\nOurs!\nOurs, I say!\n\nLOMOV ^\nMine!\n')
        self.assertIn(r'\begin{DualDialog}', tex)
        self.assertIn(r'\DualDialogue{Ours!\\Ours, I say!}', tex)
        self.assertIn(r'\DualDialogue{Mine!}', tex)

    def test_blank_line_kept_inside_action(self):
        # A line of two spaces keeps a blank line inside one paragraph.
        tex = self.convert('Line one.\n  \nLine two.\n')
        self.assertIn(r'\Action{Line one.\\\mbox{}\\Line two.}', tex)

    def test_page_break(self):
        self.assertIn(r'\clearpage', self.convert('One.\n\n===\n\nTwo.\n'))

    def test_cues_and_headings_keep_with_next(self):
        preamble = f2l.fountain_to_latex('A.\n').split(r'\begin{document}')[0]
        # \Scene, \Character, \Paren, \DualCharacter and \DualParen end
        # with \nobreak.
        import re
        self.assertEqual(len(re.findall(r'(?m)^\s*\\nobreak\s*$', preamble)), 5)


# =============================================================================
# Compiling (needs screenplain, pdflatex; one test also needs pdftotext)
# =============================================================================

@needs_pdflatex
class CompileTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='f2l-test-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def compile(self, source, name='script'):
        (self.tmp / (name + '.tex')).write_text(
            f2l.fountain_to_latex(source), encoding='utf-8')
        result = subprocess.run(
            ['pdflatex', '-interaction=nonstopmode', '-halt-on-error',
             name + '.tex'],
            capture_output=True, text=True, errors='replace', cwd=self.tmp)
        log = result.stdout
        self.assertEqual(result.returncode, 0, log[-2000:])
        self.assertNotIn('LaTeX Error', log)
        self.assertNotIn('Underfull', log)
        self.assertNotIn('Overfull', log)
        return self.tmp / (name + '.pdf')

    def test_fountain_plus_plus_compiles(self):
        self.compile(read(DONKEY))

    def test_chekhov_compiles(self):
        self.compile(read(CHEKHOV))

    def test_annotated_chekhov_compiles(self):
        self.compile(annotate(read(CHEKHOV)))

    def test_blank_line_and_multiline_dialogue_compile(self):
        self.compile('Line one.\n  \nLine two.\n\n'
                     'BALAAM\nLook over there.\nOn that hill,\n'
                     'build seven altars.\n\n'
                     'CHUBUKOV\nOurs!\nOurs, I say!\n\nLOMOV ^\nMine!\n')

    def line_tops(self, pdf):
        """[(top of line in points, text of line)] for page 1 of `pdf`."""
        import html
        import re
        xml = subprocess.run(
            ['pdftotext', '-bbox-layout', '-l', '1', str(pdf), '-'],
            capture_output=True, text=True).stdout
        lines = []
        for m in re.finditer(r'<line [^>]*yMin="([\d.]+)"[^>]*>(.*?)</line>',
                             xml, re.S):
            words = re.findall(r'<word[^>]*>(.*?)</word>', m.group(2))
            lines.append((float(m.group(1)), html.unescape(' '.join(words))))
        return sorted(lines)

    @unittest.skipUnless(shutil.which('pdftotext'), 'pdftotext is not installed')
    def test_spacing_does_not_depend_on_the_length_of_a_block(self):
        # The distance from one element to the next must be the same
        # whether a block has one line or several.
        long_text = ' '.join(['Many words go on here to fill the lines.'] * 6)
        pdf = self.compile(
            'CUEONE\nShort.\n\n'
            'CUETWO\n' + long_text + '\n\n'
            'CUETHREE\nShort again.\n\n'
            'Actone.\n\n'
            'Acttwo. ' + long_text + '\n\n'
            'Actthree.\n\n'
            'Actfour.\n\n'
            'CUEFOUR\nLast.\n', name='spacing')
        lines = self.line_tops(pdf)
        first_words = [text.split()[0].rstrip('.') for _, text in lines]

        def index(word):
            self.assertEqual(first_words.count(word), 1, word)
            return first_words.index(word)

        def drop_after(word):
            """Distance from the line starting with `word` to the next line."""
            return lines[index(word) + 1][0] - lines[index(word)][0]

        def gap_before(word):
            """Distance from the line above to the line starting with `word`."""
            return lines[index(word)][0] - lines[index(word) - 1][0]

        # character cue -> first line of its speech
        self.assertAlmostEqual(drop_after('CUEONE'), drop_after('CUETWO'), delta=0.3)
        # end of a speech -> next cue (after a 1-line and a multi-line speech)
        self.assertAlmostEqual(gap_before('CUETWO'), gap_before('CUETHREE'), delta=0.3)
        # action paragraph -> action paragraph
        self.assertAlmostEqual(gap_before('Acttwo'), gap_before('Actthree'), delta=0.3)
        self.assertAlmostEqual(gap_before('Actthree'), gap_before('Actfour'), delta=0.3)
        # and a paragraph gap is wider than the line spacing inside one
        self.assertGreater(gap_before('Actfour'), drop_after('Acttwo') + 2)

    def line_boxes(self, pdf, page=1):
        """Lines of one page of `pdf`, top to bottom, as dicts with the
        edges in inches (left, right) and points (top), and the text."""
        import html
        import re
        xml = subprocess.run(
            ['pdftotext', '-bbox-layout', '-f', str(page), '-l', str(page),
             str(pdf), '-'], capture_output=True, text=True).stdout
        boxes = []
        for m in re.finditer(
                r'<line xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" '
                r'yMax="[\d.]+">(.*?)</line>', xml, re.S):
            words = re.findall(r'<word[^>]*>(.*?)</word>', m.group(4))
            boxes.append({'top': float(m.group(2)),
                          'left': float(m.group(1)) / 72,
                          'right': float(m.group(3)) / 72,
                          'text': html.unescape(' '.join(words))})
        return sorted(boxes, key=lambda b: b['top'])

    @unittest.skipUnless(shutil.which('pdftotext'), 'pdftotext is not installed')
    def test_standard_layout(self):
        # US screenplay format, measured on the page: 1.5in left margin and
        # 1in right; cue at 3.7in, parenthetical at 3.1in and dialogue from
        # 2.5in to 6in, all from the left edge of the paper; lines 12pt
        # apart; one blank line between elements, two above a scene heading.
        filler = ' '.join(['Plenty of words go here to fill out the lines.'] * 5)
        pdf = self.compile(
            'INT. ROOMONE - DAY\n\n'
            'Actone. ' + filler + '\n\n'
            'CUEONE\n'
            '(parenone, with enough words that it has to wrap around)\n'
            'Dialone. ' + filler + '\n\n'
            'Acttwo.\n\n'
            '> CUT TO:\n\n'
            'INT. ROOMTWO - DAY\n\n'
            'Actthree.\n', name='layout')
        page = self.line_boxes(pdf)
        header, lines = page[0], page[1:]
        self.assertEqual(header['text'], '1.')

        def index(start):
            hits = [i for i, b in enumerate(lines) if b['text'].startswith(start)]
            self.assertEqual(len(hits), 1, start)
            return hits[0]

        def block(start, stop):
            return lines[index(start):index(stop)]

        def gap(start):
            """Points from the line above to the line that starts `start`."""
            return lines[index(start)]['top'] - lines[index(start) - 1]['top']

        inch = dict(delta=0.03)
        action = block('Actone', 'CUEONE')
        paren = block('(parenone', 'Dialone')
        speech = block('Dialone', 'Acttwo')
        self.assertGreater(len(action), 2)
        self.assertGreater(len(paren), 1)
        self.assertGreater(len(speech), 4)

        # left and right edges
        self.assertAlmostEqual(lines[index('INT. ROOMONE')]['left'], 1.5, **inch)
        for b in action:
            self.assertAlmostEqual(b['left'], 1.5, **inch)
            self.assertLessEqual(b['right'], 7.5 + 0.01)
        self.assertGreater(max(b['right'] for b in action), 7.0)
        self.assertAlmostEqual(lines[index('CUEONE')]['left'], 3.7, **inch)
        self.assertAlmostEqual(paren[0]['left'], 3.1, **inch)
        for b in paren[1:]:      # further lines start under the first letter
            self.assertAlmostEqual(b['left'], 3.2, **inch)
        self.assertLessEqual(max(b['right'] for b in paren), 5.5 + 0.01)
        for b in speech:
            self.assertAlmostEqual(b['left'], 2.5, **inch)
            self.assertLessEqual(b['right'], 6.0 + 0.01)
        self.assertGreater(max(b['right'] for b in speech), 5.5)
        self.assertAlmostEqual(lines[index('CUT TO:')]['right'], 7.5, **inch)
        self.assertAlmostEqual(header['right'], 7.5, **inch)

        # the line grid: 12pt lines, blank lines between elements
        line, blank = 12.0, 24.0
        pt = dict(delta=0.6)
        for group in (action, paren, speech):
            for above, below in zip(group, group[1:]):
                self.assertAlmostEqual(below['top'] - above['top'], line, **pt)
        self.assertAlmostEqual(gap('Actone'), blank, **pt)      # heading -> action
        self.assertAlmostEqual(gap('CUEONE'), blank, **pt)      # action -> cue
        self.assertAlmostEqual(gap('(parenone'), line, **pt)    # cue -> parenthetical
        self.assertAlmostEqual(gap('Dialone'), line, **pt)      # parenthetical -> speech
        self.assertAlmostEqual(gap('Acttwo'), blank, **pt)      # speech -> action
        self.assertAlmostEqual(gap('CUT TO:'), blank, **pt)     # action -> transition
        self.assertAlmostEqual(gap('INT. ROOMTWO'), 36.0, **pt)  # two blank lines
        self.assertAlmostEqual(gap('Actthree'), blank, **pt)

    @unittest.skipUnless(shutil.which('pdftotext'), 'pdftotext is not installed')
    def test_fifty_four_lines_to_the_page(self):
        long_text = ' '.join('Sentence number %d of a very long paragraph.' % i
                             for i in range(150))
        pdf = self.compile(long_text + '\n', name='full')
        lines = self.line_boxes(pdf)[1:]
        self.assertEqual(len(lines), 54)
        self.assertAlmostEqual(lines[0]['top'] / 72, 1.09, delta=0.05)
        self.assertLess(lines[-1]['top'] / 72, 9.92)    # baseline within 10in

    def test_block_longer_than_a_page_is_split(self):
        long_text = ' '.join('Sentence number %d of a very long paragraph.' % i
                             for i in range(150))
        self.compile('Short.\n\n' + long_text + '\n\nALICE\n' + long_text + '\n')

    @unittest.skipUnless(shutil.which('pdftotext'), 'pdftotext is not installed')
    def test_no_cue_or_heading_left_at_the_foot_of_a_page(self):
        # 150 short scenes; every possible page position gets exercised.
        scenes = []
        for i in range(150):
            scenes.append('INT. ROOM %d - DAY\n\n' % i
                          + 'Action line.\n\n' * (i % 3)
                          + 'ALICE\n(aside)\nA speech of a few words.\n\n'
                          + 'BOB\nA reply.\n')
        pdf = self.compile('\n'.join(scenes))
        text = subprocess.run(['pdftotext', '-layout', str(pdf), '-'],
                              capture_output=True, text=True).stdout
        pages = [p for p in text.split('\f') if p.strip()]
        self.assertGreater(len(pages), 5)
        for number, page in enumerate(pages, 1):
            last = [ln for ln in page.split('\n') if ln.strip()][-1].strip()
            self.assertFalse(
                last in ('ALICE', 'BOB', '(aside)') or last.startswith('INT.'),
                'page %d ends with %r' % (number, last))


if __name__ == '__main__':
    unittest.main()
