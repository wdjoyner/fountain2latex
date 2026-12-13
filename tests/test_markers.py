#!/usr/bin/env python3
"""Tests for the review copy (--markers).

Run from the repository root:

    python3 -m unittest discover -s tests -v

One class checks the review copy against PAM's own marker code. It needs
a checkout of https://github.com/wdjoyner/pam, found through the
environment variable PAM_DIR or as a folder named "pam" beside this
repository, and is skipped without one:

    PAM_DIR=~/Projects/pam python3 -m unittest discover -s tests -v
"""

import html
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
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
needs_pdf_tools = unittest.skipUnless(
    f2l._HAVE_SCREENPLAIN and shutil.which('pdflatex')
    and shutil.which('pdftotext'),
    'screenplain, pdflatex or pdftotext is not installed')


def read(path):
    with open(path, encoding='utf-8', newline='') as fh:
        return fh.read()


def line_of(source, start):
    """Number (from 1) of the one line of `source` that starts with `start`."""
    hits = [n for n, ln in enumerate(source.splitlines(), 1)
            if ln.startswith(start)]
    assert len(hits) == 1, (start, hits)
    return hits[0]


MARK = re.compile(
    r'\\Mark(Above|Row)?(R)?(?:\{(\d+)\})?'
    r'\{((?:[^{}]|\{[^{}]*\})*)\}\{(\d+)\}')


def markers(tex):
    """{line number: (labels, kind, text that follows)} of review LaTeX.

    labels is the marker's text as printed ("Scene 1", "shot 02",
    "s00_stops", or several of these with spaces between); kind is '' for
    a marker beside its line, 'Above' for one in the blank line above and
    'Row' for one on a line of its own. A label printed with its own line
    number, as in "shot 01(17) s01_room", is also listed under that
    number (17), with kind 'Named'."""
    body = tex.split(r'\begin{document}', 1)[1]
    found = {}
    for m in MARK.finditer(body):
        labels = re.sub(r'\\MarkSized\{[\d.]+\}\{(.*)\}', r'\1', m.group(4))
        after = MARK.sub('', body[m.end():m.end() + 400])
        labels = labels.replace('\\_', '_')
        found[int(m.group(5))] = (labels, m.group(1) or '', after)
        for name, number in re.findall(
                r'(Scene \d+|shot \d+|[^\s()]+)\((\d+)\)', labels):
            found.setdefault(int(number), (name, 'Named', after))
    return found


# =============================================================================
# Line numbers through comment stripping (standard library only)
# =============================================================================

class NumberingTests(unittest.TestCase):

    def test_same_text_as_strip_comments(self):
        for path in (DONKEY, CHEKHOV):
            source = read(path)
            text, numbers = f2l.strip_comments_numbered(source)
            self.assertEqual(text, f2l.strip_comments(source))
            self.assertEqual(len(numbers), len(text.split('\n')))

    def test_numbers_are_those_of_the_source(self):
        source = ('Title: T\n'                              # 1
                  '\n'                                      # 2
                  '[[ CHARACTER: name=a ]]\n'               # 3
                  '[[ CHARACTER: name=b\n'                  # 4
                  '   build=x ]]\n'                         # 5
                  '\n'                                      # 6
                  'EXT. ROAD - DAY\n'                       # 7
                  '[[ CAMERA: FRAMING=wide ]]\n'            # 8
                  '\n'                                      # 9
                  'One. [[beat: a]]\n'                      # 10
                  '\n'                                      # 11
                  '/*\n'                                    # 12
                  'Cut text.\n'                             # 13
                  '*/\n'                                    # 14
                  '\n'                                      # 15
                  '/* gone */ Two.\n'                       # 16
                  'Three.\n')                               # 17
        text, numbers = f2l.strip_comments_numbered(source)
        got = {line: n for line, n in zip(text.split('\n'), numbers) if line}
        self.assertEqual(got, {'Title: T': 1, 'EXT. ROAD - DAY': 7,
                               'One.': 10, 'Two.': 16, 'Three.': 17})

    def test_file_without_comments(self):
        source = read(CHEKHOV)
        text, numbers = f2l.strip_comments_numbered(source)
        self.assertEqual(text, source)
        count = len(source.splitlines())
        self.assertEqual(numbers[:count], list(range(1, count + 1)))


class LabelTests(unittest.TestCase):

    def test_scene_shot_and_beat_labels(self):
        source = ('[[ CAMERA: before any scene ]]\n'        # 1
                  '\n'
                  'EXT. ROAD - DAY\n'                       # 3
                  '[[ CAMERA: FRAMING=wide ]]\n'            # 4
                  '\n'
                  'One. [[beat: s00_a]] Two. [[beat: s00_b]]\n'   # 6
                  '\n'
                  '[[ camera : FRAMING=close ]]\n'          # 8
                  '\n'
                  '.int. forced heading\n'                  # 10
                  '\n'
                  '[[ CAMERA: FRAMING=wide ]]\n'            # 12
                  '\n'
                  'Three. [[Reminder: not a beat]] [[BEAT: not lower case]]\n')
        self.assertEqual(f2l.pam_labels(source), {
            3: ['Scene 1'], 4: ['shot 01'], 6: ['s00_a', 's00_b'],
            8: ['shot 02'], 10: ['Scene 2'], 12: ['shot 01']})


# =============================================================================
# The review LaTeX (needs screenplain)
# =============================================================================

@needs_screenplain
class ReviewTests(unittest.TestCase):

    def test_ordinary_output_has_no_markers(self):
        tex = f2l.fountain_to_latex(read(DONKEY))
        self.assertNotIn('Mark', tex)
        self.assertNotIn('review copy', tex)

    def test_markers_of_the_fixture(self):
        source = read(DONKEY)
        found = markers(f2l.fountain_to_latex(
            source, markers=True, source_name='donkey.fountain'))

        heading = line_of(source, 'EXT. VINEYARD ROAD')
        self.assertEqual(found[heading][0], 'Scene 1')
        self.assertIn('EXT. VINEYARD ROAD - DAY', found[heading][2])

        # A CAMERA note on the line under the heading: shot 01, shown in
        # the blank line above the action that follows.
        self.assertEqual(found[heading + 1][:2], ('shot 01', 'Above'))

        road = line_of(source, 'A dusty road')
        self.assertEqual(found[road][:2], ('s00_road', ''))
        self.assertTrue(found[road][2].startswith('A dusty road'))

        stops = line_of(source, 'The Donkey stops dead.')
        self.assertEqual(found[stops][0], 's00_stops')
        self.assertEqual(found[stops - 2][:2], ('shot 02', 'Above'))

        # A beat note on a line of its own between a cue and its speech:
        # named beside the speech, with its own line number.
        cue = line_of(source, 'DONKEY')
        self.assertEqual(found[cue][0], '')
        self.assertEqual(found[cue - 1][:2], ('shot 03', 'Above'))
        self.assertEqual(found[cue + 2][0], 's00_seatbelt(%d)' % (cue + 1))
        self.assertIn('Buckle your seatbelt', found[cue + 2][2])

        foot = line_of(source, 'My foot!')
        self.assertEqual(found[foot][0], 's00_foot')

        # Sections, synopses, ordinary notes and boneyards get no marker.
        for hidden in ('# 0. THE ROAD', '= The Donkey', '[[Reminder',
                       'Seatbelt?'):
            self.assertNotIn(line_of(source, hidden), found)

    def test_every_printed_line_is_numbered_in_order(self):
        for path in (CHEKHOV, DONKEY):
            source = read(path)
            stripped, numbers = f2l.strip_comments_numbered(source)
            screenplay = f2l.sp_parse(io.StringIO(stripped))
            rows = f2l._printed_lines(screenplay)
            got = f2l._number_printed_lines(rows, stripped, numbers)
            self.assertTrue(all(got), path.name)
            self.assertEqual(got, sorted(set(got)), path.name)
            lines = source.splitlines()
            for (rich, _gap, _right), n in zip(rows, got):
                want = f2l._match_key(f2l._plain(rich))
                self.assertIn(want, f2l._match_key(
                    re.sub(r'\[\[.*?\]\]|/\*.*?\*/', '', lines[n - 1]))
                    + ' ' + ' '.join(f2l._match_keys(lines[n - 1])))

    def test_labels_in_a_boneyard_are_counted_but_not_shown(self):
        source = ('EXT. ONE - DAY\n\nA.\n\n'
                  '/*\nEXT. CUT - DAY\n[[ CAMERA: x ]]\n*/\n\n'
                  'EXT. THREE - DAY\n\nB.\n')
        found = markers(f2l.fountain_to_latex(source, markers=True))
        self.assertEqual([v[0] for _, v in sorted(found.items())],
                         ['Scene 1', '', 'Scene 3', ''])

    def test_markers_at_the_end_get_rows_of_their_own(self):
        source = 'EXT. ONE - DAY\n\nA.\n\n[[ CAMERA: x ]]\n'
        found = markers(f2l.fountain_to_latex(source, markers=True))
        self.assertEqual(found[5][:2], ('shot 01', 'Row'))


# =============================================================================
# Command line
# =============================================================================

@needs_screenplain
class CommandLineTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='f2l-test-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.src = self.tmp / 'script.fountain'
        shutil.copy(DONKEY, self.src)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            capture_output=True, text=True, cwd=self.tmp)

    def test_default_name_keeps_the_clean_file(self):
        self.assertEqual(self.run_cli(self.src).returncode, 0)
        clean = (self.tmp / 'script.tex').read_text(encoding='utf-8')
        result = self.run_cli(self.src, '--markers')
        self.assertEqual(result.returncode, 0, result.stderr)
        review = (self.tmp / 'script_review.tex').read_text(encoding='utf-8')
        self.assertEqual((self.tmp / 'script.tex').read_text(encoding='utf-8'),
                         clean)
        self.assertIn(r'\Mark{s00\_road}', review)
        self.assertIn('lines of script.fountain', review)
        self.assertEqual(result.stderr, '')

    def test_output_option(self):
        out = self.tmp / 'named.tex'
        self.assertEqual(
            self.run_cli(self.src, '--markers', '-o', out).returncode, 0)
        self.assertIn(r'\Mark', out.read_text(encoding='utf-8'))

    def test_not_with_the_strip_modes(self):
        for mode in ('--strip-pam', '--strip-comments'):
            result = self.run_cli(self.src, '--markers', mode)
            self.assertNotEqual(result.returncode, 0)


# =============================================================================
# The compiled review copy (needs screenplain, pdflatex, pdftotext)
# =============================================================================

def annotate(source):
    """Chekhov as a Fountain++ script: a CAMERA paragraph after every third
    blank line and a beat note at the end of every fourth line."""
    out, blanks, lines = [], 0, 0
    for line in source.split('\n'):
        if line == '':
            out.append(line)
            blanks += 1
            if blanks > 1 and blanks % 3 == 0:
                out += ['[[ CAMERA: FRAMING=medium | SUBJECT=speaker ]]', '']
            continue
        lines += 1
        if blanks and lines % 4 == 0:
            line += ' [[beat: s00_b%d]]' % lines
        out.append(line)
    return '\n'.join(out)


@needs_pdf_tools
class CompiledReviewTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='f2l-test-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def compile(self, name, tex):
        (self.tmp / (name + '.tex')).write_text(tex, encoding='utf-8')
        result = subprocess.run(
            ['pdflatex', '-interaction=nonstopmode', '-halt-on-error',
             name + '.tex'],
            capture_output=True, text=True, errors='replace', cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stdout[-2000:])
        for bad in ('LaTeX Error', 'Underfull', 'Overfull'):
            self.assertNotIn(bad, result.stdout)
        return self.tmp / (name + '.pdf')

    def words(self, pdf):
        """Per page: (top, left, word) of every word, in points."""
        xml = subprocess.run(['pdftotext', '-bbox', str(pdf), '-'],
                             capture_output=True, text=True).stdout
        pages = []
        for page in xml.split('<page ')[1:]:
            pages.append(sorted(
                (round(float(top), 1), round(float(left), 1), html.unescape(w))
                for left, top, w in re.findall(
                    r'<word xMin="([\d.]+)" yMin="([\d.]+)"[^>]*>(.*?)</word>',
                    page)))
        return pages

    def both(self, source):
        clean = self.compile('clean', f2l.fountain_to_latex(source))
        review = self.compile('review', f2l.fountain_to_latex(
            source, markers=True, source_name='script.fountain'))
        return self.words(clean), self.words(review)

    def test_pages_are_the_same_with_and_without_markers(self):
        # Every word of the screenplay is on the same page, at the same
        # place, in the review copy: the markers only add to the margins.
        margin, header = 107.5, 60.0      # left margin 1.5in; below header
        # The third script is one long paragraph of hard-broken lines, so
        # the first page is exactly full; its lines have deep characters
        # ("|") and some start with spaces, which LaTeX drops.
        full = 'EXT. ROAD - DAY\n\n' + '\n'.join(
            '%sLine %d, a deep | bar and gjpqy. [[beat: s00_b%d]]'
            % ('    ' if n % 3 == 0 else '', n, n) for n in range(1, 121))
        for source in (read(DONKEY), annotate(read(CHEKHOV)), full):
            clean, review = self.both(source)
            self.assertEqual(len(clean), len(review))
            in_margins = 0
            for page, (a, b) in enumerate(zip(clean, review), 1):
                inside = [w for w in b if w[1] >= margin and w[0] > header]
                self.assertEqual([w for w in a if w[0] > header], inside,
                                 'page %d' % page)
                in_margins += len([w for w in b if w[1] < margin])
            self.assertGreater(in_margins, 20)     # the markers are there

    def test_markers_are_in_the_margin_beside_their_lines(self):
        source = read(DONKEY)
        _clean, review = self.both(source)
        page = review[1]                              # after the title page
        left_margin = [w for w in page if w[1] < 107.5 and w[0] > 60.0]

        def top_of(word, margin):
            hits = [t for t, x, w in page
                    if w == word and (x < 107.5) == margin]
            self.assertEqual(len(hits), 1, word)
            return hits[0]

        # the number and the beat id are on the line they belong to
        # (a 6pt marker on the baseline of a 12pt line starts about 4pt lower)
        stops = line_of(source, 'The Donkey stops dead.')
        text_top = top_of('stops', margin=False)
        self.assertAlmostEqual(top_of(str(stops), margin=True) - text_top,
                               4.4, delta=1.5)
        self.assertAlmostEqual(top_of('s00_stops', margin=True) - text_top,
                               4.4, delta=1.5)
        # and the shot marker is one line (12pt) above it
        shot = [t for t, x, w in left_margin if w == str(stops - 2)]
        self.assertEqual(len(shot), 1)
        self.assertAlmostEqual(top_of(str(stops), margin=True) - shot[0],
                               12.0, delta=0.3)
        # nothing is printed in the outer quarter inch of the paper
        self.assertGreater(min(x for _t, x, _w in left_margin), 18.0)


# =============================================================================
# Agreement with PAM's own marker code (needs a checkout of pam)
# =============================================================================

def find_pam():
    for candidate in (os.environ.get('PAM_DIR'), ROOT.parent / 'pam'):
        if candidate and (Path(candidate).expanduser() / 'pam_markers.py').exists():
            return Path(candidate).expanduser()
    return None


PAM = find_pam()


def load_pam(pam_dir):
    """pam/markers.py and pam_markers.py, loaded without the rest of PAM
    (so Manim is not needed)."""
    package = types.ModuleType('pam')
    package.__path__ = []
    sys.modules['pam'] = package

    def load(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module

    package.markers = load('pam.markers', pam_dir / 'pam' / 'markers.py')
    return package.markers, load('pam_markers', pam_dir / 'pam_markers.py')


@needs_screenplain
@unittest.skipUnless(PAM, 'no checkout of pam (set PAM_DIR)')
class PamAgreementTests(unittest.TestCase):
    """Every marker PAM puts on the slate of a review video is on the page
    of the review copy, with the same label beside the same line number."""

    def check_project(self, project):
        recorder, pam_markers = load_pam(PAM)
        scenes = []
        scene_files = sorted(project.glob('scene*.json'),
                             key=lambda p: int(re.search(r'\d+', p.stem).group()))
        for path in scene_files:
            # as pam_player.py does when PAM_MARKERS=1: one call a step
            rec = recorder.Recorder(scene=path.stem, fps=15)
            for frame, step in enumerate(json.loads(path.read_text())):
                rec.observe(step, frame)
            rec.frames = 10 ** 6
            scenes.append({'frames': rec.frames, 'markers': rec.to_dict(),
                           'name': path.stem})
        marks = pam_markers.film_markers(scenes)
        script = read(project / 'source' / 'script.fountain')
        pam_markers.locate(script, marks)
        found = markers(f2l.fountain_to_latex(script, markers=True))

        located = [m for m in marks if m.get('src_line')]
        self.assertGreater(len(located), 0.9 * len(marks))
        if os.environ.get('PAM_VERBOSE'):
            kinds = [m['kind'] for m in located]
            print('\n%s: %d scenes, %d shots, %d cues, %d lines located by '
                  'PAM (%d not located)' % (
                      project.name, kinds.count('scene'), kinds.count('shot'),
                      kinds.count('cue'), kinds.count('line'),
                      len(marks) - len(located)))
        for m in located:
            where = '%s %s, line %d' % (m['kind'], m['label'], m['src_line'])
            self.assertTrue(m['src_line'] in found, where)
            labels, _kind, after = found[m['src_line']]
            if m['kind'] == 'scene':
                title = pam_markers.scene_title(m['scene'])
                self.assertTrue((labels + ' ').startswith(title + ' '), where)
            elif m['kind'] == 'shot':
                self.assertTrue(labels.endswith(m['label']), where)
            elif m['kind'] == 'cue':
                self.assertIn(m['label'], labels.split(), where)
            else:   # a line of dialogue: its words are on that line
                text = re.sub(r'\\[A-Za-z]+ ?|[{}\\]', '', after)
                self.assertIn(pam_markers._norm(m['note'])[:28],
                              pam_markers._norm(text), where)

        # and the line number of every slate is on the page
        total = max(m['film_frame'] for m in marks) + 30
        for _a, _b, state in pam_markers.states(marks, total, 15.0):
            line = pam_markers.source_line(state)
            if line:
                self.assertTrue(line in found,
                                pam_markers.slate_lines(state)[0])

    def test_projects(self):
        projects = [p.parent.parent
                    for p in sorted(PAM.glob('projects/*/source/script.fountain'))
                    if list(p.parent.parent.glob('scene*.json'))]
        self.assertTrue(projects)
        for project in projects:
            with self.subTest(project=project.name):
                self.check_project(project)


if __name__ == '__main__':
    unittest.main()
