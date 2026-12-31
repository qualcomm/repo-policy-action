# repo-policy-action

A GitHub composite action that enforces repository policy checks for Qualcomm open-source projects. It replaces the archived [`todogroup/repolinter-action`](https://github.com/todogroup/repolinter-action) and its underlying [`todogroup/repolinter`](https://github.com/todogroup/repolinter) engine, both of which were officially archived by TODOGroup in February 2026.

## Background

### Why this exists

Qualcomm's reusable workflow suite ([`qcom-reusable-workflows`](https://github.com/qualcomm/qcom-reusable-workflows)) previously used `todogroup/repolinter-action@v1` to enforce repository best-practice standards across open-source projects. That tool is now archived, carries known CVEs in its npm dependency chain, and has had no active development since 2021. This action is its purpose-built replacement.

Rather than forking and maintaining the original Node.js codebase, we implemented the subset of checks Qualcomm actually uses in Python — a language already familiar to the majority of contributors on the team. We also took the opportunity to drop checks that are already covered by other actions in the Qualcomm reusable workflow suite (see [Rule Coverage](#rule-coverage) below).

This action is deliberately scoped to **structural repository policy** — it does not duplicate the per-PR copyright diff check, SAST, or dependency scanning that other tools in the suite handle.

### Design decisions

**Python over shell scripts.** The checks are implementable in shell (`grep`, `find`, `jq`) but Python offers significantly better maintainability: real JSON parsing, testable units with `pytest`, clearer error handling, and familiar syntax for the team. `python3` is pre-installed on all GitHub-hosted runners so no setup step is required.

**Composite action wrapping a Python script.** The `action.yml` defines a composite action that simply invokes `python3 src/main.py`. This keeps the action self-contained in one repository, avoids Docker image build times, and makes local testing straightforward (`python3 src/main.py --repo-path .`).

**Backwards-compatible config format.** The action parses a strict subset of the `repolint.json` schema from the original repolinter tool. Existing repo-root overrides using supported rule types can be reused without format conversion. Broader file coverage can produce additional findings; see [Migration from Repolinter](#migration-from-repolinter). A simpler config format is planned for a future v2 release.

**No Scorecard duplication.** OpenSSF Scorecard (run weekly via `ossf/scorecard-action`) covers some of the same ground — License file detection, Binary-Artifacts detection. This action retains those checks as a per-PR gate (Scorecard only runs on a schedule and posts to the Security tab; it does not block merges). The two are complementary, not duplicative.

---

## Migration from Repolinter

Config compatibility does not guarantee identical findings. Even with the
same configuration and repository commit, repo-policy-action can check
files that Repolinter silently skipped. These are expected coverage
improvements that can reveal missing license headers during migration.

### Source files inside dot-directories

Repolinter's default globbing excludes dot-prefixed path components.
repo-policy-action includes them: a `globsAll` pattern such as `**/*.py`
can match `.github/lava/render.py` and Python files in other dot-directories.
Normal exclusions still apply, including built-in skip directories such as
`.git/`, `node_modules/`, and `build/`, [`.gitignore` handling](#gitignore-handling),
and the rule's `skip-paths-matching` options.

A newly discovered file must satisfy all configured header patterns. For
example, an SPDX identifier alone does not satisfy a rule that also
requires a copyright notice. Add the required header if the file is in
scope for the policy. If policy owners decide to exempt it, append an
explicit exclusion to the affected rule's `options.skip-paths-matching.patterns`
in a [local config override](#config-resolution-order) or the shared policy
config. This options fragment excludes one file:

```json
{
  "skip-paths-matching": {
    "patterns": ["^\\.github/lava/render\\.py$"]
  }
}
```

Preserve the rule's other options and existing exclusions. To exempt the
whole `.github/` directory, use the regex `^\.github/` instead. These
patterns match repository-relative paths; backslashes must be escaped
in JSON, as shown above.

See [issue #35](https://github.com/qualcomm/repo-policy-action/issues/35)
for the verified migration comparison.

### Non-empty files without newline characters

Repolinter's `file-starts-with` reader silently skips non-empty files
containing no newline (`\n`) characters. repo-policy-action reads such a
file as one line, so a positive `lineCount` includes its entire content.
This can reveal missing headers in minified JavaScript or generated files
such as a Sphinx `docs/searchindex.js`. Zero-byte files are still skipped
by content checks.

If the generated file is in scope for the policy, ensure its generation
step supplies the required header. If policy owners decide to exempt it,
append a narrow path exclusion to the affected rule's
`options.skip-paths-matching.patterns` in a local override or the shared
config. For example, this options fragment excludes the search index:

```json
{
  "skip-paths-matching": {
    "patterns": ["^docs/searchindex\\.js$"]
  }
}
```

Preserve the rule's other options and existing exclusions. Generated files
are subject to the same scan exclusions as other files; being generated
or containing no newlines does not itself exempt a file from header checks.
This reading behavior is independent of dot-directory discovery and
applies at any matched path.

See [issue #34](https://github.com/qualcomm/repo-policy-action/issues/34)
for the verified migration comparison.

---

## Usage

```yaml
- uses: qualcomm/repo-policy-action@v1
  with:
    config_url: https://raw.githubusercontent.com/qualcomm/.github/main/repolint.json
```

This action is typically called via the [`reusable-repolinter-check.yml`](https://github.com/qualcomm/qcom-reusable-workflows/blob/main/.github/workflows/reusable-repolinter-check.yml) workflow in `qcom-reusable-workflows` rather than directly.

### Inputs

| Input | Required | Default | Description |
|---|---|---|---|
| `config_file` | No | — | Path to a local `repo-policy.json` or `repolint.json` override at the repo root |
| `config_url` | No | Qualcomm default config URL | URL to fetch the default policy config from if no local config is found |
| `fail-on-error` | No | `true` | Exit non-zero when any `error`-level rule fails |
| `fail-on-warning` | No | `false` | Exit non-zero when any `warning`-level rule fails |
| `report-path` | No | | Write JSON results to a new file |
| `respect-gitignore` | No | `true` | Skip files and directories matched by the repository's `.gitignore` files when evaluating rules |

### `.gitignore` handling

By default the action honours the repository's `.gitignore` files (root and
nested), so locally-present-but-ignored paths — build output, coverage
reports, vendored dependencies — are excluded from every rule's scan. This
prevents false failures from files that are not part of the tracked source.
Set `respect-gitignore: false` (or pass `--no-respect-gitignore` when running
locally) to scan the full working tree regardless of `.gitignore`.

### Config resolution order

1. `repo-policy.json` at repo root (reserved for the forthcoming native format)
2. `repolint.json` at repo root (backwards-compatible override)
3. URL from `config_url` input (the Qualcomm org default config)

### Extending a policy

`repolint.json` supports the repolinter-compatible `extends` key. Use it to
inherit a shared policy and override only the rules that differ:

```json
{
  "extends": "https://raw.githubusercontent.com/qualcomm/.github/main/repolint.json",
  "rules": {
    "source-license-headers-exist": {
      "level": "error",
      "rule": {
        "options": {
          "skip-paths-matching": {
            "patterns": ["generated/"]
          }
        }
      }
    }
  }
}
```

The action resolves an `extends` value relative to the config that declares
it: a relative path uses that file's directory, and a relative URL uses that
URL's directory. Absolute HTTP(S) URLs are fetched directly.

Objects merge recursively, with child values taking precedence. Arrays merge
by index to match repolinter's `lodash.merge` behavior. For example, a parent
array `['build/', 'node_modules/', 'uthash.h']` and a child array
`['generated/']` produce `['generated/', 'node_modules/', 'uthash.h']`.

The action rejects inheritance cycles and chains with more than 20 parent
configs. It emits a configuration error if any parent cannot be loaded.

---

## Rule Coverage

### Rules implemented by this action

| Rule | Level | Notes |
|---|---|---|
| `license-file-exists` | error | LICENSE, COPYING, NOTICE, etc. |
| `readme-file-exists` | error | |
| `readme-references-license` | error | README body must contain "license" or "notice" |
| `source-qualcomm-license-headers-exist` | warning | Whole-repo scan of all source files |
| `contributing-file-exists` | warning | |
| `code-of-conduct-file-exists` | warning | |
| `changelog-file-exists` | warning | |
| `github-issue-template-exists` | warning | |
| `github-pull-request-template-exists` | warning | |
| `integrates-with-ci` | warning | |
| `test-directory-exists` | warning | |
| `binaries-not-present` | warning | Also covered weekly by Scorecard |
| Language metadata rules (×8) | warning/error | Conditional on detected language; Rust is `error`, others `warning` |

### Rules intentionally excluded

| Rule | Reason |
|---|---|
| `source-license-headers-exist` (changed files) | Covered by `copyright-license-checker-action` on PR diffs |
| `source-qualcomm-license-headers-exist` (changed files) | Same — covered by `copyright-license-checker-action` |
| `license-detectable-by-licensee` | Disabled (`off`) in the default Qualcomm config |

---

## Local Development

### Prerequisites

- Python 3.13+
- [libmagic](https://github.com/ahupp/python-magic#installation) (required by `python-magic`; pre-installed on `ubuntu-latest` runners, `brew install libmagic` on macOS)

### Set up a development environment

Dependencies are declared in `pyproject.toml` and locked in `uv.lock`.
With [uv](https://docs.astral.sh/uv/) (recommended), install the project plus
its dev tools into a managed environment:

```bash
uv sync
```

Or with the standard library `venv` + `pip`, using the generated
`requirements-dev.txt` (regenerated from the lock via `uv export`):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

### Run checks locally

```bash
uv run src/main.py --repo-path /path/to/your/repo   # with uv
python3 src/main.py --repo-path /path/to/your/repo  # with an activated venv
```

### Write a JSON report

Set the action input `report-path` or pass `--report-path policy-results.json`
on the command line. The destination must be a new file in an existing
directory. The report is a JSON array with one entry per evaluated rule.
Each entry has an `id`, a `result` of `pass` or `fail`, and a `files` list
of repository-relative paths when individual files were flagged. The report
is written even when policy failures cause a nonzero exit.

### Run tests

```bash
uv run pytest tests/   # with uv
pytest tests/          # with an activated venv
```

> `requirements.txt` and `requirements-dev.txt` are generated from
> `pyproject.toml` + `uv.lock` via `uv export`. To change dependencies, edit
> `pyproject.toml`, then run `uv lock` and regenerate the exports — don't edit
> the requirements files by hand.

---

## Config Format (v1 — repolint.json subset)

The action parses a subset of the [repolinter v2 JSON schema](https://github.com/todogroup/repolinter/blob/main/docs/schema.md). Only rule types present in the Qualcomm default config are supported. Unsupported rule types are skipped with a warning log rather than failing.

**Supported rule types:**

| Type | Description |
|---|---|
| `file-existence` | Check that at least one file matching a glob pattern exists |
| `file-starts-with` | Check that matching files begin with a specific string or regex |
| `file-contents` | Check that matching files contain a specific string or regex |
| `no-file-type-exists` | Check that no files with a given extension exist |
| `directory-existence` | Check that at least one directory matching a pattern exists |

**Not supported (not in use):**

- `license-detectable-by-licensee` — requires the `licensee` Ruby gem
- `fix` blocks — repolinter-action never executed fixes; neither does this action

### Excluding files from content checks

For `file-starts-with` and `file-contents`, `skip-paths-matching` contains
regular expressions searched against repository-relative file paths. A file
is excluded when any pattern matches. Patterns are case-sensitive, including
when the content check uses case-insensitive flags.

The repolinter object form is supported:

```json
"skip-paths-matching": {
  "patterns": [
    ".*\\.config\\.(ts|js|mjs|cjs)$",
    ".*\\.d\\.ts$",
    ".*\\.spec\\.",
    "(^|/)\\.tmp/"
  ]
}
```

These patterns exclude config files, TypeScript declaration files, spec
files, and files inside `.tmp/` directories. JSON requires each regex
backslash to be escaped as `\\`. A direct list of pattern strings is also
supported: `"skip-paths-matching": ["generated/"]`.

Every entry is interpreted as a regex, including entries beginning with
`.`. To match a literal dot, use `\.`; to match a file extension exactly,
anchor the regex with `$`, for example `"\\.bin$"` in JSON. Bare `.bin` is
a regex with a wildcard dot and no suffix anchor. Likewise, an exact
filename pattern such as `babel.config.js` should escape its dots:
`"(^|/)babel\\.config\\.js$"`.

Invalid skip regexes produce a warning and are ignored; the remaining
patterns are still applied.

---

## Roadmap

### v1.x (currently under development)

- Full rule coverage for all checks in the Qualcomm default `repolint.json`
- Backwards-compatible `repolint.json` config format
- Per-PR CI gate with GitHub Annotations output
- Language detection via file-extension frequency counting

### v2.x (planned)

**Cleaner config format.** The `repolint.json` schema was designed for a much richer rule engine than this action needs. A simplified YAML-based `repo-policy.yml` config is planned with a cleaner schema, better error messages, and first-class support for Qualcomm-specific rule types. A conversion script and migration guide will ship alongside it. The default config in `qualcomm/.github` will be migrated to the new format; `repolint.json` parsing will be retained for at least one full major version after migration.

**Expanded language detection.** The current extension-counting heuristic will be replaced with a more accurate detection approach, potentially leveraging the GitHub Linguist data directly via the API, for better conditional rule triggering on mixed-language repos.

**Per-rule suppressions.** Allow individual rules to be suppressed inline (e.g. via a comment in the config) with a required justification string, rather than requiring a full config override file. This reduces the overhead for repos that have a legitimate reason to deviate from one specific rule.

---

## Versioning

This action follows semantic versioning. The major version tag (`v1`) is kept pointing to the latest `v1.x.x` release, consistent with the convention used by other Qualcomm reusable actions.

## License

repo-policy-action is licensed under the [BSD-3-clause License](https://spdx.org/licenses/BSD-3-Clause.html). See [LICENSE.txt](LICENSE.txt) for the full license text.

## Contributing

For information on how to contribute to repo-policy-action, please see [CONTRIBUTING.md](CONTRIBUTING.md).

## Getting in Contact

Please contact us via GitHub if you have questions, suggestions, or issues:

* [Report an Issue on GitHub](../../issues)
* [Open a Discussion on GitHub](../../discussions)
