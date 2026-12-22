from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import update_profile as profile


def release(day, **fields):
    return {
        "tag_name": f"v{day}",
        "published_at": f"2026-01-{day:02}T12:00:00Z",
        "draft": False,
        "prerelease": False,
        "name": f"v{day}: New feature",
        **fields,
    }


def response(entries, **fields):
    payload = {"schema_version": 1, "handle": "bardisty", "entries": entries, **fields}
    return BytesIO(json.dumps(payload).encode())


class ProfileTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "README.md"
        self.original = (
            b"Bio\r\n<!-- releases:start -->\r\nOld\r\n<!-- releases:end -->\r\n"
            b"Manual text\r\n<!-- setup:start -->\r\nOld setup\r\n<!-- setup:end -->\r\nFooter"
        )
        self.path.write_bytes(self.original)

    def test_new_public_releases_replace_only_the_list(self):
        project = dict(full_name="bardisty/ficha", private=False, fork=False, archived=False)
        responses = {
            "users/bardisty/repos": [
                project,
                dict(project, full_name="bardisty/private", private=True),
                dict(project, full_name="bardisty/archive", archived=True),
                dict(project, full_name="bardisty/fork", fork=True),
                dict(project, full_name="bardisty/bardisty"),
            ],
            "repos/bardisty/ficha/releases": [
                release(1), release(6, draft=True), release(3), release(5, prerelease=True), release(2)
            ],
            "repos/ymmv-fyi/ymmv/releases": [release(4, name="YMMV v4", body="### Added\n- **Faster sync.**")],
        }
        with patch("update_profile.pages", side_effect=responses.__getitem__):
            profile.update(self.path, "releases")
            result = self.path.read_bytes()
            self.assertTrue(result.startswith(b"Bio\r\n<!-- releases:start -->\r\n"))
            self.assertTrue(result.endswith(self.original.split(b"Old\r\n")[1]))
            self.assertEqual(result.count(b"/releases/tag/"), 3)
            self.assertIn(b"Faster sync\r\n- [ficha v3]", result)
            self.assertLess(result.index(b"[YMMV v4]"), result.index(b"[ficha v3]"))
            self.assertLess(result.index(b"[ficha v3]"), result.index(b"[ficha v2]"))
            with patch.object(Path, "write_bytes") as write:
                profile.update(self.path, "releases")
                write.assert_not_called()

    @patch("update_profile.urlopen")
    def test_setup_is_public_ordered_and_idempotent(self, fetch):
        entries = [
            {"key": "version-manager", "value": "mise"},
            {"key": "editor", "value": "Zed"},
            {"key": "os", "value": "Ubuntu (WSL)"},
            {"key": "theme", "value": "base16_bright"},
            {"key": "font", "value": "Lilex"},
            {"key": "shell", "value": "bash"},
            {"key": "browser", "value": "Zen"},
            {"key": "terminal", "value": "Warp"},
            {"key": "ai-tool", "value": "T3 Code"},
        ]
        fetch.side_effect = [response(entries), response(entries)]
        profile.update(self.path, "setup")
        request = fetch.call_args.args[0]
        self.assertEqual(request.full_url, "https://ymmv.fyi/api/v1/u/bardisty")
        self.assertFalse(request.has_header("Authorization"))
        line = (
            "**Currently using** `Zed` `T3 Code` `Warp` `bash` `mise` `Zen` `Lilex` `Ubuntu (WSL)`"
            "\u2002[Full setup](https://ymmv.fyi/bardisty)"
        ).encode("utf-8")
        self.assertEqual(self.path.read_bytes(), self.original.replace(b"Old setup", line))
        with patch.object(Path, "write_bytes") as write:
            profile.update(self.path, "setup")
            write.assert_not_called()

    @patch("update_profile.urlopen")
    def test_sparse_setup_and_markdown_in_tool_names(self, fetch):
        fetch.return_value = response([{"key": "editor", "value": "A`B\n[link](url)"}])
        profile.update(self.path, "setup")
        self.assertIn("**Currently using** ``A`B [link](url)``\u2002[Full setup]", self.path.read_text(encoding="utf-8"))

    @patch("update_profile.urlopen")
    def test_setup_failure_keeps_previous_values(self, fetch):
        entries = [{"key": "terminal", "value": "Warp"}]
        cases = [
            TimeoutError(), BytesIO(b"invalid"), response(entries, schema_version=2),
            response(entries, handle="somebody_else"), response([]), response([{"key": "editor"}]),
        ]
        for case in cases:
            fetch.side_effect = [case]
            with self.assertRaises((TimeoutError, ValueError)):
                profile.update(self.path, "setup")
            self.assertEqual(self.path.read_bytes(), self.original)

    def test_bad_markers_or_failed_fetch_leave_readme_intact(self):
        with patch("update_profile.pages", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                profile.update(self.path, "releases")
            self.assertEqual(self.path.read_bytes(), self.original)
            for bad in (b"No markers", self.original + b"\n<!-- setup:end -->",
                        self.original.replace(b"<!-- releases:end -->", b"<!-- setup:start -->")):
                self.path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    profile.update(self.path)
                self.assertEqual(self.path.read_bytes(), bad)

    def test_generated_notes_prefer_user_facing_changes(self):
        body = """<!-- auto-generated -->
## What's Changed
* deps: bump library by @dependabot[bot] in https://github.com/bardisty/ficha/pull/533
### Model pricing
* pricing: add Opus 5.6 and Sonnet 5.6 by @bardisty in https://github.com/bardisty/ficha/pull/535
**Full Changelog**: https://github.com/bardisty/ficha/compare/v1...v2"""
        item = release(2, name="v2", body=body)
        self.assertEqual(profile.summary(item, "ficha"), "Pricing for Opus 5.6 and Sonnet 5.6")
        self.assertEqual(profile.notes_summary(body.split("###")[0]), "Dependency updates")

    def test_generated_fixes_and_fallbacks(self):
        item = release(2, name=None, body="* fix(ui): restore colors by @user in https://github.com/a/b/pull/9")
        self.assertEqual(profile.summary(item, "ficha"), "Restore colors")
        item["body"] = "**Full Changelog**: https://github.com/a/b/compare/v1...v2"
        self.assertTrue(profile.entry("a/b", item, "Track costs").endswith("  Track costs"))
        self.assertTrue(profile.entry("a/b", item).endswith("  See release details"))

    def test_release_content_is_plain_text(self):
        item = release(1, tag_name="test/v1", name="test/v1: Fix [UI] <br>\n*layout*")
        self.assertEqual(
            profile.entry("bardisty/ficha", item),
            "- [ficha test/v1](https://github.com/bardisty/ficha/releases/tag/test%2Fv1)<br>\n"
            r"  Fix \[UI\] &lt;br&gt; \*layout\*",
        )
