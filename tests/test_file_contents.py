# Copyright (c) Qualcomm Technologies, Inc.
# SPDX-License-Identifier: BSD-3-Clause

"""Tests for rules/file_contents.py."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from src.gitignore import load_gitignore_matcher
from src.reporter import Reporter
from src.rules.file_contents import (
    _compile_skip_patterns,
    _file_contains,
    _find_files,
    _should_skip_path,
    run,
)


class TestFileContentsRule(unittest.TestCase):
    def setUp(self):
        self.reporter = Reporter()

    def _make_repo(self, files: dict[str, str]) -> str:
        """Create a temporary repo with files mapping path→content."""
        tmp = tempfile.mkdtemp()
        for rel_path, content in files.items():
            path = Path(tmp) / rel_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        return tmp

    def test_passes_when_pattern_found(self):
        """Rule passes when the pattern is found in a matched file."""
        repo = self._make_repo(
            {"README.md": "This project is released under the MIT license."}
        )
        result = run(
            repo_path=repo,
            rule_name="readme-references-license",
            level="error",
            options={
                "globsAll": ["README*"],
                "content": "license|notice",
                "flags": ["IGNORECASE"],
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_fails_when_pattern_missing(self):
        """Rule fails when the pattern is absent from a matched file."""
        repo = self._make_repo({"README.md": "Hello world."})
        result = run(
            repo_path=repo,
            rule_name="readme-references-license",
            level="error",
            options={
                "globsAll": ["README*"],
                "content": "license|notice",
                "flags": ["IGNORECASE"],
            },
            reporter=self.reporter,
        )
        self.assertFalse(result.passed)
        self.assertEqual(result.level, "error")

    def test_file_starts_with_line_count(self):
        """lineCount restricts the search to the first N lines."""
        content = "\n".join(
            ["# Copyright Qualcomm Technologies, Inc."] + ["code"] * 20
        )
        repo = self._make_repo({"src/main.py": content})
        result = run(
            repo_path=repo,
            rule_name="source-qualcomm-license-headers-exist",
            level="warning",
            options={
                "globsAll": ["src/*.py"],
                "content": "Qualcomm",
                "lineCount": 5,
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_line_count_does_not_match_later_content(self):
        """lineCount prevents matching content beyond the first N lines."""
        content = "\n".join(["code"] * 10 + ["# Copyright Qualcomm"])
        repo = self._make_repo({"src/main.py": content})
        result = run(
            repo_path=repo,
            rule_name="source-qualcomm-license-headers-exist",
            level="warning",
            options={
                "globsAll": ["src/*.py"],
                "content": "Qualcomm",
                "lineCount": 5,
            },
            reporter=self.reporter,
        )
        self.assertFalse(result.passed)

    def test_no_newline_file_is_fully_read(self) -> None:
        """Issue #34: a line limit still reads the final bytes of one line."""
        content = (
            'Search.setIndex({"data":"'
            + "x" * (400 * 1024)
            + '"});/* Copyright Qualcomm */'
        )
        self.assertNotIn("\n", content)
        with tempfile.TemporaryDirectory() as repo:
            path = Path(repo) / "searchindex.js"
            path.write_text(content, encoding="utf-8")
            pattern = re.compile(r"Copyright Qualcomm \*/$")
            for line_count in (None, 1):
                with self.subTest(line_count=line_count):
                    self.assertTrue(_file_contains(path, pattern, line_count))

    def test_no_newline_file_missing_header_is_reported(self) -> None:
        """Issue #34: non-empty files without newlines are checked."""
        content = 'Search.setIndex({"data":"' + "x" * (400 * 1024) + '"});'
        self.assertNotIn("\n", content)
        with tempfile.TemporaryDirectory() as repo:
            path = Path(repo) / "docs" / "searchindex.js"
            path.parent.mkdir()
            path.write_text(content, encoding="utf-8")
            for line_count in (None, 1):
                with self.subTest(line_count=line_count):
                    result = run(
                        repo_path=repo,
                        rule_name="source-license-headers-exist",
                        level="error",
                        options={
                            "globsAll": ["**/*.js"],
                            "content": "Copyright",
                            "lineCount": line_count,
                        },
                        reporter=Reporter(),
                    )
                    self.assertFalse(result.passed)
                    self.assertEqual(result.file_path, "docs/searchindex.js")
                    self.assertEqual(result.level, "error")

    def test_no_matching_files_with_fail_on_non_existent(self):
        """fail-on-non-existent causes failure when no files match."""
        repo = self._make_repo({})
        result = run(
            repo_path=repo,
            rule_name="readme-references-license",
            level="error",
            options={
                "globsAll": ["README*"],
                "content": "license",
                "fail-on-non-existent": True,
            },
            reporter=self.reporter,
        )
        self.assertFalse(result.passed)

    def test_no_matching_files_without_flag_passes(self):
        """Without fail-on-non-existent, no matching files is a pass."""
        repo = self._make_repo({})
        result = run(
            repo_path=repo,
            rule_name="readme-references-license",
            level="error",
            options={
                "globsAll": ["README*"],
                "content": "license",
                "fail-on-non-existent": False,
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_skips_node_modules(self):
        """Files inside node_modules/ are not checked."""
        repo = self._make_repo(
            {"node_modules/pkg/index.js": "// no copyright here"}
        )
        result = run(
            repo_path=repo,
            rule_name="source-qualcomm-license-headers-exist",
            level="warning",
            options={
                "globsAll": ["**/*.js"],
                "content": "Qualcomm",
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_source_in_dot_directory_is_discovered_and_reported(self) -> None:
        """Issue #35: globbing finds dot-directory source with missing headers."""
        with tempfile.TemporaryDirectory() as repo:
            root = Path(repo)
            files = {
                ".github/lava/render.py": (
                    "# SPDX-License-Identifier: BSD-3-Clause\n"
                ),
                "src/main.py": (
                    "# Copyright Qualcomm\n"
                    "# SPDX-License-Identifier: BSD-3-Clause\n"
                ),
                ".git/hooks/helper.py": "print('internal hook')\n",
            }
            for rel_path, content in files.items():
                path = root / rel_path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            discovered = {
                str(path.relative_to(root))
                for path in _find_files(root, ["**/*.py"])
            }
            self.assertEqual(
                discovered, {".github/lava/render.py", "src/main.py"}
            )
            result = run(
                repo_path=repo,
                rule_name="source-license-headers-exist",
                level="error",
                options={
                    "globsAll": ["**/*.py"],
                    "patterns": ["Copyright", "SPDX-License-Identifier"],
                    "lineCount": 5,
                },
                reporter=Reporter(),
            )
            self.assertFalse(result.passed)
            self.assertEqual(result.file_path, ".github/lava/render.py")
            self.assertEqual(result.level, "error")
            self.assertIn("'Copyright' not found", result.message)

    def test_source_in_dot_directory_with_complete_header_passes(self) -> None:
        """Issue #35: discovered dot-directory source can satisfy the policy."""
        with tempfile.TemporaryDirectory() as repo:
            root = Path(repo)
            path = root / "src" / ".tools" / "helper.py"
            path.parent.mkdir(parents=True)
            path.write_text(
                "# Copyright Qualcomm\n"
                "# SPDX-License-Identifier: BSD-3-Clause\n",
                encoding="utf-8",
            )
            self.assertEqual(_find_files(root, ["**/*.py"]), [path])
            result = run(
                repo_path=repo,
                rule_name="source-license-headers-exist",
                level="error",
                options={
                    "globsAll": ["**/*.py"],
                    "patterns": ["Copyright", "SPDX-License-Identifier"],
                    "lineCount": 5,
                },
                reporter=Reporter(),
            )
            self.assertTrue(result.passed)

    def test_skip_paths_matching_extension(self):
        """Files with a skipped extension are not checked."""
        repo = self._make_repo(
            {
                "src/main.py": "# Copyright Qualcomm",
                "src/data.bin": "no copyright here",
            }
        )
        result = run(
            repo_path=repo,
            rule_name="source-qualcomm-license-headers-exist",
            level="warning",
            options={
                "globsAll": ["src/*"],
                "content": "Qualcomm",
                "skip-paths-matching": [r"\.bin$"],
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_skip_paths_matching_regex(self):
        """Files whose path matches a skip regex are not checked."""
        repo = self._make_repo(
            {
                "src/main.py": "# Copyright Qualcomm",
                "src/generated/auto.py": "no copyright here",
            }
        )
        result = run(
            repo_path=repo,
            rule_name="source-qualcomm-license-headers-exist",
            level="warning",
            options={
                "globsAll": ["**/*.py"],
                "content": "Qualcomm",
                "skip-paths-matching": ["generated/"],
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_skip_paths_matching_leading_dot_config_regex(self) -> None:
        """Issue #33: a leading-dot regex excludes config files."""
        repo = self._make_repo(
            {
                "src/main.ts": "// Copyright Qualcomm\n",
                "packages/api/jest.config.mjs": "export default {};\n",
            }
        )
        result = run(
            repo_path=repo,
            rule_name="source-license-headers-exist",
            level="error",
            options={
                "globsAll": ["**/*"],
                "content": "Copyright",
                "skip-paths-matching": [r".*\.config\.(ts|js|mjs|cjs)$"],
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_skip_paths_matching_leading_dot_declaration_regex(self) -> None:
        """Issue #33: the object schema honours a leading-dot regex."""
        repo = self._make_repo(
            {
                "src/main.ts": "// Copyright Qualcomm\n",
                "packages/react-app/src/shared/types/global.d.ts": (
                    "declare const version: string;\n"
                ),
            }
        )
        result = run(
            repo_path=repo,
            rule_name="source-license-headers-exist",
            level="error",
            options={
                "globsAll": ["**/*"],
                "content": "Copyright",
                "skip-paths-matching": {"patterns": [r".*\.d\.ts$"]},
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_skip_paths_matching_reported_patterns(self) -> None:
        """Honour the exact regexes and dot-directory paths from issue #33."""
        cases = [
            (r".*.config\.(js|ts)", "eslint.config.js"),
            (
                r".*.config\.(js|ts)",
                "packages/electron-app/electron-builder.config.ts",
            ),
            (r".*.d\.ts", "packages/react-app/src/vite-env.d.ts"),
            # The unescaped dot also matches build.ts, as in Repolinter.
            (r".*.d\.ts", "packages/common/codemod/build.ts"),
            (
                r".*.spec\.",
                "packages/common/core/src/filter-control.api.spec.ts",
            ),
            (".tmp/", ".tmp/generated.ts"),
            (".tmp/", "packages/api/.tmp/generated.ts"),
        ]
        for pattern, skipped_path in cases:
            with self.subTest(pattern=pattern, path=skipped_path):
                repo = self._make_repo(
                    {
                        "src/main.ts": "// Copyright Qualcomm\n",
                        skipped_path: "export default {};\n",
                    }
                )
                result = run(
                    repo_path=repo,
                    rule_name="source-license-headers-exist",
                    level="error",
                    options={
                        "globsAll": ["**/*"],
                        "content": "Copyright",
                        "skip-paths-matching": {"patterns": [pattern]},
                    },
                    reporter=Reporter(),
                )
                self.assertTrue(result.passed)

    def test_skip_patterns_preserve_regex_search_semantics(self) -> None:
        """Keep filename, directory, wildcard, anchor and case semantics."""
        cases = [
            ("uthash.h", "src/uthash.h", True),
            ("babel.config.js", "packages/ui/babel.config.js", True),
            ("build/", "packages/api/build/generated.ts", True),
            ("node_modules/", "node_modules/pkg/index.js", True),
            ("generated/", "src/generated/code.ts", True),
            # A leading dot is a regex wildcard, not extension shorthand.
            (".bin", "src/dataXbin.backup", True),
            (r"\.bin$", "src/data.bin", True),
            (r"\.bin$", "src/data.bin.backup", False),
            (r"\.bin$", "src/dataXbin", False),
            (r".*\.config\.js$", "eslint.CONFIG.js", False),
            (r".*\.config\.js$", "src/main.js", False),
        ]
        for pattern, path, expected in cases:
            with self.subTest(pattern=pattern, path=path):
                compiled = _compile_skip_patterns([pattern], "header")
                self.assertEqual(_should_skip_path(path, compiled), expected)

    def test_invalid_skip_regex_warns_and_valid_patterns_still_apply(
        self,
    ) -> None:
        """An invalid leading-dot regex warns without disabling valid skips."""
        repo = self._make_repo(
            {
                "src/main.ts": "export const value = 1;\n",
                "eslint.config.js": "export default {};\n",
            }
        )
        with self.assertLogs(
            "src.rules.file_contents", level="WARNING"
        ) as logs:
            result = run(
                repo_path=repo,
                rule_name="source-license-headers-exist",
                level="error",
                options={
                    "globsAll": ["**/*"],
                    "content": "Copyright",
                    "skip-paths-matching": [r".*[", r".*\.config\.js$"],
                },
                reporter=self.reporter,
            )
        self.assertFalse(result.passed)
        self.assertEqual(
            [failure.file_path for failure in result], ["src/main.ts"]
        )
        self.assertIn("source-license-headers-exist", logs.output[0])
        self.assertIn("invalid skip pattern '.*['", logs.output[0])

    def test_skip_binary_files_option(self):
        """skip-binary-files skips files detected as binary by magic."""
        repo = self._make_repo({})
        # Write a minimal ELF64 header — libmagic identifies this as binary
        elf = bytearray(64)
        elf[0:4] = b"\x7fELF"
        elf[4] = 2
        elf[5] = 1
        elf[6] = 1
        elf[16:18] = b"\x02\x00"
        elf[18:20] = b"\x3e\x00"
        elf[20:24] = b"\x01\x00\x00\x00"
        (Path(repo) / "tool").write_bytes(bytes(elf))
        result = run(
            repo_path=repo,
            rule_name="source-qualcomm-license-headers-exist",
            level="warning",
            options={
                "globsAll": ["*"],
                "content": "Qualcomm",
                "skip-binary-files": True,
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_broken_symlink_skipped_gracefully(self):
        """A broken symlink in the glob results is skipped, not raised."""
        repo = self._make_repo({"README.md": "license"})
        broken = Path(repo) / "EXTRA.md"
        broken.symlink_to("/nonexistent/path")
        result = run(
            repo_path=repo,
            rule_name="readme-references-license",
            level="error",
            options={
                "globsAll": ["*.md"],
                "content": "license",
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_custom_fail_message_used_on_failure(self):
        """fail-message overrides the default failure message."""
        repo = self._make_repo({"README.md": "Hello world."})
        result = run(
            repo_path=repo,
            rule_name="readme-references-license",
            level="error",
            options={
                "globsAll": ["README*"],
                "content": "license",
                "fail-message": "README must reference the license.",
            },
            reporter=self.reporter,
        )
        self.assertFalse(result.passed)
        self.assertEqual(result.message, "README must reference the license.")

    def test_globsall_all_files_must_match(self):
        """globsAll requires every matched file to contain the pattern."""
        repo = self._make_repo(
            {
                "src/good.py": "# Copyright Qualcomm",
                "src/bad.py": "print('hello')",
            }
        )
        result = run(
            repo_path=repo,
            rule_name="source-qualcomm-license-headers-exist",
            level="warning",
            options={
                "globsAll": ["src/*.py"],
                "content": "Qualcomm",
            },
            reporter=self.reporter,
        )
        self.assertFalse(result.passed)
        self.assertIn("bad.py", result.file_path or "")

    def test_patterns_list_all_must_match_passes(self):
        """repolint 'patterns' list uses AND semantics: all patterns must match.

        A file containing both Copyright and SPDX should pass.
        """
        repo = self._make_repo(
            {
                "src/main.py": (
                    "# Copyright (c) Qualcomm Technologies, Inc.\n"
                    "# SPDX-License-Identifier: BSD-3-Clause\n"
                )
            }
        )
        result = run(
            repo_path=repo,
            rule_name="source-license-headers-exist",
            level="error",
            options={
                "globsAll": ["src/*.py"],
                "patterns": [
                    "Copyright(\\s)*(\\(c\\)|©)?",
                    "SPDX-License-Identifier",
                ],
                "flags": "i",
                "lineCount": 5,
                "succeed-on-non-existent": True,
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_patterns_list_and_semantics_fails_when_one_missing(self):
        """'patterns' AND semantics: file with only one pattern fails.

        This is the key regression: a file that contains only the SPDX line
        but not the Copyright notice must FAIL (not pass under OR semantics).
        """
        repo = self._make_repo(
            {"src/main.py": "# SPDX-License-Identifier: Apache-2.0\n"}
        )
        result = run(
            repo_path=repo,
            rule_name="source-license-headers-exist",
            level="error",
            options={
                "globsAll": ["src/*.py"],
                "patterns": [
                    "Copyright(\\s)*(\\(c\\)|©)?",
                    "SPDX-License-Identifier",
                ],
                "flags": "i",
                "lineCount": 5,
            },
            reporter=self.reporter,
        )
        self.assertFalse(result.passed)

    def test_patterns_list_fails_when_none_match(self):
        """'patterns' list fails when no pattern is found in any file."""
        repo = self._make_repo({"src/main.py": "print('hello')"})
        result = run(
            repo_path=repo,
            rule_name="source-license-headers-exist",
            level="error",
            options={
                "globsAll": ["src/*.py"],
                "patterns": [
                    "Copyright",
                    "SPDX-License-Identifier",
                ],
                "flags": "i",
                "lineCount": 5,
            },
            reporter=self.reporter,
        )
        self.assertFalse(result.passed)

    def test_flags_as_string_ignorecase(self):
        """flags='i' string (repolint format) enables case-insensitive match."""
        repo = self._make_repo({"README.md": "Licensed under Apache"})
        result = run(
            repo_path=repo,
            rule_name="readme-references-license",
            level="error",
            options={
                "globsAll": ["README*"],
                "content": "license",
                "flags": "i",
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_succeed_on_non_existent_passes_when_no_files(self):
        """succeed-on-non-existent=True passes when no files match the glob."""
        repo = self._make_repo({})
        result = run(
            repo_path=repo,
            rule_name="source-license-headers-exist",
            level="error",
            options={
                "globsAll": ["**/*.py"],
                "content": "Copyright",
                "succeed-on-non-existent": True,
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_skip_paths_matching_as_dict(self):
        """skip-paths-matching as a dict with 'patterns' key is handled."""
        repo = self._make_repo(
            {
                "src/main.py": "# Copyright Qualcomm",
                "build/generated.py": "no copyright here",
            }
        )
        result = run(
            repo_path=repo,
            rule_name="source-qualcomm-license-headers-exist",
            level="warning",
            options={
                "globsAll": ["**/*.py"],
                "content": "Qualcomm",
                "skip-paths-matching": {"patterns": ["build/"]},
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_empty_files_are_skipped(self):
        """Zero-byte files are skipped, matching repolinter behaviour.

        An empty __init__.py cannot contain a copyright header but should
        not cause the rule to fail — repolinter skips them silently.
        """
        repo = self._make_repo(
            {
                "src/__init__.py": "",
                "src/main.py": (
                    "# Copyright (c) Qualcomm Technologies, Inc.\n"
                    "# SPDX-License-Identifier: BSD-3-Clause\n"
                ),
            }
        )
        result = run(
            repo_path=repo,
            rule_name="source-license-headers-exist",
            level="error",
            options={
                "globsAll": ["src/*.py"],
                "patterns": [
                    "Copyright(\\s)*(\\(c\\)|©)?",
                    "SPDX-License-Identifier",
                ],
                "flags": "i",
                "lineCount": 5,
            },
            reporter=self.reporter,
        )
        self.assertTrue(result.passed)

    def test_gitignored_file_excluded_from_content_check(self):
        """A gitignored file is not scanned, so its content can't fail."""
        repo = self._make_repo(
            {
                "README.md": "MIT license",
                "generated/report.md": "just some notes",
                ".gitignore": "generated/\n",
            }
        )
        matcher = load_gitignore_matcher(Path(repo), respect_gitignore=True)
        result = run(
            repo_path=repo,
            rule_name="all-md-reference-license",
            level="error",
            options={
                "globsAll": ["**/*.md"],
                "content": "license",
                "flags": ["IGNORECASE"],
            },
            reporter=self.reporter,
            ignore_matcher=matcher,
        )
        self.assertTrue(result.passed)

    def test_gitignored_file_scanned_when_not_respected(self):
        """Without a matcher, the gitignored file is scanned and fails."""
        repo = self._make_repo(
            {
                "README.md": "MIT license",
                "generated/report.md": "just some notes",
                ".gitignore": "generated/\n",
            }
        )
        result = run(
            repo_path=repo,
            rule_name="all-md-reference-license",
            level="error",
            options={
                "globsAll": ["**/*.md"],
                "content": "license",
                "flags": ["IGNORECASE"],
            },
            reporter=self.reporter,
            ignore_matcher=None,
        )
        self.assertFalse(result.passed)

    def test_reports_all_offending_files(self):
        """Rule reports all files that are missing the required content."""
        repo = self._make_repo(
            {
                "file1.txt": "Hello",
                "file2.txt": "World",
                "file3.txt": "License here",
            }
        )
        result = run(
            repo_path=repo,
            rule_name="content-check",
            level="error",
            options={
                "globsAll": ["*.txt"],
                "content": "License",
            },
            reporter=self.reporter,
        )
        self.assertFalse(result.passed)
        # result should be a RuleResultList containing 2 failures (file1 and file2)
        self.assertTrue(isinstance(result, list))
        self.assertEqual(result.__class__.__name__, "RuleResultList")
        self.assertEqual(len(result), 2)
        paths = {r.file_path for r in result}
        self.assertIn("file1.txt", paths)
        self.assertIn("file2.txt", paths)
        self.assertNotIn("file3.txt", paths)


if __name__ == "__main__":
    unittest.main()
