"""What the public map gets when someone breaks the Sheet. No network; rows are fabricated.

    .venv/Scripts/python.exe tests/test_sync_actions.py
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sync_actions as s  # noqa: E402

HEADER = ["State", "URL", "Headline", "Description", "Last Updated", "Updated By"]
DEFAULT = ["DEFAULT", "https://example.org/default", "National", "National text", "", ""]


def row(state, url="", headline="", description=""):
    return [state, url, headline, description, "", ""]


def good(state, tag="new"):
    return row(state, f"https://example.org/{tag}", f"{state} {tag}", "Text")


def action(state, tag):
    return {"url": f"https://example.org/{tag}", "headline": f"{state} {tag}", "description": "Text"}


PREVIOUS = {
    "default": {"url": DEFAULT[1], "headline": DEFAULT[2], "description": DEFAULT[3]},
    "states": {"Ohio": action("Ohio", "old"), "Texas": action("Texas", "old")},
}


def run(state_values, default_values=None, known=None):
    """One --push run. Returns (exit code, published states or None, stderr)."""
    tabs = {"National Default Campaign": default_values or [HEADER, DEFAULT],
            "State Campaigns": state_values}
    sheets = MagicMock()
    sheets.return_value.__enter__.return_value.get_spreadsheet.return_value.worksheet = (
        lambda tab: MagicMock(get_all_values=lambda: tabs[tab]))
    err = io.StringIO()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "states.json"
        path.write_text(json.dumps(PREVIOUS), encoding="utf-8")
        with patch.object(s, "SheetsConnector", sheets), \
                patch.object(s, "publish_to_github", return_value="abcdef0") as publish, \
                patch.object(s, "STATES_JSON", path), patch.object(s, "REPO_ROOT", Path(tmp)), \
                patch.object(s, "KNOWN_PROBLEMS", known or {}), \
                patch.object(s, "load_dotenv"), \
                patch.dict("os.environ", {"GOOGLE_SHEET_ID": "x", "GITHUB_REPO": "o/r"}), \
                patch.object(sys, "argv", ["sync_actions.py", "--push"]), \
                redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = s.main()
    published = publish.call_args.args[0]["states"] if publish.called else None
    return code, published, err.getvalue()


class BadCells(unittest.TestCase):
    def test_bad_link_keeps_that_state_and_updates_the_rest(self):
        code, states, err = run([HEADER, row("Ohio", "A page title", "Ohio new", "Text"), good("Texas")])
        self.assertEqual(code, 1)
        self.assertEqual(states, {"Ohio": action("Ohio", "old"), "Texas": action("Texas", "new")})
        self.assertIn("'Ohio': the URL cell is not a link", err)

    def test_half_filled_row_keeps_the_published_action(self):
        code, states, _ = run([HEADER, row("Ohio", "", "Ohio new", "Text"), good("Texas")])
        self.assertEqual((code, states["Ohio"]), (1, action("Ohio", "old")))

    def test_misspelled_or_deleted_row_keeps_the_published_action(self):
        code, states, err = run([HEADER, good("Ohioo"), good("Texas")])
        self.assertEqual((code, states["Ohio"]), (1, action("Ohio", "old")))
        self.assertIn("'Ohioo': not a state name", err)

    def test_clearing_a_row_takes_the_state_down(self):
        code, states, _ = run([HEADER, row("Ohio"), good("Texas")])
        self.assertEqual((code, states), (0, {"Texas": action("Texas", "new")}))

    def test_known_problem_is_printed_but_does_not_fail_until_its_date(self):
        values = [HEADER, row("Georgia", "A page title", "G", "Text"), good("Ohio"), good("Texas")]
        code, states, err = run(values, known={"Georgia": date.max})
        self.assertEqual((code, sorted(states)), (0, ["Ohio", "Texas"]))
        self.assertIn("Georgia", err)
        self.assertEqual(run(values, known={"Georgia": date.min})[0], 1)


class BadTabs(unittest.TestCase):
    def test_renamed_header_publishes_nothing(self):
        for i, name in enumerate(s.REQUIRED_HEADERS):
            header = HEADER[:i] + ["Something else"] + HEADER[i + 1:]
            code, states, err = run([header, good("Ohio"), good("Texas")])
            self.assertEqual((code, states), (1, None), name)
            self.assertIn(f"'{name}' header is missing (it belongs in {'ABCD'[i]}1)", err)

    def test_emptied_tab_publishes_nothing(self):
        self.assertEqual(run([])[:2], (1, None))

    def test_rows_gone_but_header_left(self):
        self.assertEqual(run([HEADER])[:2], (1, None))  # every state held, so no change to push

    def test_unusable_default_row_keeps_the_published_default(self):
        code, states, err = run([HEADER, good("Ohio"), good("Texas")], [HEADER])
        self.assertEqual(code, 1)
        self.assertIn("DEFAULT", err)
        self.assertEqual(sorted(states), ["Ohio", "Texas"])


if __name__ == "__main__":
    unittest.main()
