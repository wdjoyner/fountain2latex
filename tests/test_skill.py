#!/usr/bin/env python3
"""Keep skills/fountain2latex/SKILL.md in step with the program.

Run from the repository root:

    python3 -m unittest discover -s tests -v
"""

import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / 'skills' / 'fountain2latex' / 'SKILL.md'


class SkillTests(unittest.TestCase):

    def setUp(self):
        self.text = SKILL.read_text(encoding='utf-8')
        match = re.match(r'---\n(.*?)\n---\n', self.text, re.S)
        self.assertTrue(match, 'SKILL.md must start with YAML frontmatter')
        self.frontmatter = match.group(1)

    def test_name_matches_the_directory(self):
        # Agent Skills format: lower-case name, the same as the folder name.
        name = re.search(r'^name:\s*(\S+)\s*$', self.frontmatter, re.M).group(1)
        self.assertRegex(name, r'^[a-z0-9]+(-[a-z0-9]+)*$')
        self.assertLessEqual(len(name), 64)
        self.assertEqual(name, SKILL.parent.name)

    def test_required_fields(self):
        self.assertRegex(self.frontmatter, r'(?m)^description:')
        self.assertLess(len(self.text.splitlines()), 500)

    def test_options_match_the_program(self):
        usage = subprocess.run(
            [sys.executable, str(ROOT / 'fountain2latex.py'), '--help'],
            capture_output=True, text=True).stdout
        # Options as argparse lists them at the start of a help entry.
        in_program = set(re.findall(r'(?m)^\s+(?:-\w, )?(--[a-z][a-z-]*)', usage))
        in_program.discard('--help')
        in_skill = set(re.findall(r'`(?:-\w`, `)?(--[a-z][a-z-]*)', self.text))
        self.assertTrue(in_program)
        self.assertEqual(in_skill - in_program, set(),
                         'SKILL.md names options the program does not have')
        self.assertEqual(in_program - in_skill, set(),
                         'SKILL.md leaves out options the program has')


if __name__ == '__main__':
    unittest.main()
