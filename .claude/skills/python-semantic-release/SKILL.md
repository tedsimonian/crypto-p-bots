---
name: python-semantic-release
description: "Use when setting up, configuring, running, or troubleshooting python-semantic-release (PSR) v9+. Use when creating GitHub Actions release workflows, writing conventional commits for version bumps, doing dry-run version checks, or debugging why a release didn't trigger. Triggers on: semantic release, version bump, release workflow, changelog generation, conventional commits, pypi publish."
---

# Python Semantic Release (v9+)

Automated versioning and release for Python projects using [python-semantic-release](https://github.com/python-semantic-release/python-semantic-release). Parses conventional commits to determine version bumps, updates changelogs, creates tags, and publishes releases.

---

## The Job

1. Configure `[tool.semantic_release]` in `pyproject.toml`
2. Write commits following Conventional Commits format
3. Run releases via CLI or GitHub Actions
4. Troubleshoot when releases don't trigger

---

## Command Reference

### CRITICAL: Global Flag Ordering

Global flags (`--noop`, `-v`) MUST come **before** the subcommand. PSR does not allow interspersed arguments.

```bash
# CORRECT
semantic-release --noop version
semantic-release -vv version --print

# WRONG - will fail or be ignored
semantic-release version --noop
semantic-release version -vv --print
```

### Commands

| Command | Purpose |
|---------|---------|
| `semantic-release version` | **Full release cycle**: stamp version, changelog, build, commit, tag, push, VCS release |
| `semantic-release publish` | Upload built artifacts to an **existing** VCS release (NOT for creating releases) |
| `semantic-release changelog` | Generate changelog only (no version bump) |
| `semantic-release generate-config` | Print default config |

### `version` vs `publish` (Common Mistake)

```bash
# WRONG: publish does NOT create releases
semantic-release publish  # Only uploads dist/* to existing GitHub Release

# CORRECT: version does the full release cycle
semantic-release version  # stamp + changelog + build + commit + tag + push + VCS release
```

`version` does everything in order:
1. Parse commits since last tag to determine bump level
2. Stamp new version in configured files (`version_toml`, `version_variables`)
3. Update changelog
4. Run `build_command` (if configured)
5. Create release commit
6. Create git tag
7. Push commit + tag to remote
8. Create VCS release (GitHub Release)

`publish` only uploads distribution files to an already-created VCS release.

### Dry Run / Preview

```bash
# See what would happen (no changes)
semantic-release --noop version

# Print the next version number only
semantic-release version --print

# Print next version with tag prefix (e.g., v1.2.3)
semantic-release version --print-tag

# Print current (last released) version
semantic-release version --print-last-released
```

### Selective Steps

```bash
# Full release, no push (local only)
semantic-release version --no-push

# Skip changelog
semantic-release version --no-changelog

# Skip build step
semantic-release version --skip-build

# No VCS release (still pushes tag)
semantic-release version --no-vcs-release

# Version stamp only (no commit, no tag, no push)
semantic-release version --no-commit --no-tag --no-changelog --skip-build
```

### Force Version Bumps

```bash
semantic-release version --major   # Force major bump
semantic-release version --minor   # Force minor bump
semantic-release version --patch   # Force patch bump

# Create prerelease
semantic-release version --as-prerelease --prerelease-token alpha
# e.g., 1.2.3 -> 1.3.0-alpha.1
```

---

## Conventional Commits

### Format

```
<type>(<scope>): <summary>

<body>

BREAKING CHANGE: <description>
Resolves: #123
```

### Type to Version Bump Mapping

| Type | Bump | Changelog Section |
|------|------|-------------------|
| `feat` | **Minor** | Features |
| `fix` | **Patch** | Bug Fixes |
| `perf` | **Patch** | Performance |
| `BREAKING CHANGE:` footer | **Major** | Breaking Changes |
| `feat!:` (bang notation) | **Major** | Breaking Changes |
| `docs`, `chore`, `ci`, `test`, `refactor`, `style`, `build` | None | (excluded or no bump) |

**Highest bump wins.** If commits since last tag include both `fix:` and `feat:`, the result is a minor bump.

### Examples

```bash
# Patch: 1.2.3 -> 1.2.4
git commit -m "fix: resolve order retry logic"

# Minor: 1.2.3 -> 1.3.0
git commit -m "feat(auth): add OAuth2 support"

# Major: 1.2.3 -> 2.0.0
git commit -m "feat(api)!: remove deprecated endpoint

BREAKING CHANGE: The /v1/users endpoint has been removed.
Use /v2/users instead."

# No release (chore type)
git commit -m "chore: update dev dependencies"
```

---

## Configuration (`pyproject.toml`)

### Minimal Setup

```toml
[tool.semantic_release]
version_toml = ["pyproject.toml:project.version"]
```

### Full Reference

```toml
[tool.semantic_release]
# Version stamping
version_toml = ["pyproject.toml:project.version"]
version_variables = ["src/mypackage/__init__.py:__version__"]

# Release settings
branch = "main"
commit_message = "chore(release): v{version}"
tag_format = "v{version}"
major_on_zero = true          # breaking change bumps 0.x -> 1.0 (not 0.x+1)
allow_zero_version = true     # allow 0.x.x versions

# Build
build_command = "python -m build"

# Commit parser
commit_parser = "conventional"  # default (was "angular" before v9.19)

# Remote
[tool.semantic_release.remote]
type = "github"
token = { env = "GH_TOKEN" }

# Changelog
[tool.semantic_release.changelog]
changelog_file = "CHANGELOG.md"
mode = "update"               # "update" inserts at flag, "init" overwrites
exclude_commit_patterns = [
    '''chore\(deps\): .+''',
]

# Commit parser options
[tool.semantic_release.commit_parser_options]
allowed_tags = ["feat", "fix", "refactor", "perf", "chore", "docs", "ci", "test", "style", "build"]
minor_tags = ["feat"]
patch_tags = ["fix", "perf"]
parse_squash_commits = true    # parse individual commits inside squash merges
ignore_merge_commits = true

# Multi-branch releases (optional)
[tool.semantic_release.branches.main]
match = "^(main|master)$"
prerelease = false

[tool.semantic_release.branches.alpha]
match = "^(feat|fix)/.+"
prerelease = true
prerelease_token = "alpha"
```

### Key Options

| Option | Default | Description |
|--------|---------|-------------|
| `version_toml` | `[]` | TOML files to stamp. Format: `"file:dotted.key"` |
| `version_variables` | `[]` | Python files to stamp. Format: `"file:variable"` |
| `commit_parser` | `"conventional"` | Parser: `conventional`, `emoji`, `scipy`, or `module:Class` |
| `tag_format` | `"v{version}"` | Git tag format |
| `major_on_zero` | `true` | Allow major bump at 0.x |
| `build_command` | `None` | Shell command run after version stamp, before commit |
| `assets` | `[]` | Extra files to include in release commit |

---

## GitHub Actions

### Using Official Action (Recommended)

```yaml
name: Release

on:
  push:
    branches: [main]

jobs:
  release:
    runs-on: ubuntu-latest
    concurrency: release          # Prevent race conditions
    permissions:
      id-token: write             # For trusted PyPI publishing
      contents: write             # For tags, releases, commits

    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0          # REQUIRED: full history for version detection

      - name: Semantic Release
        id: release
        uses: python-semantic-release/python-semantic-release@v9
        with:
          github_token: ${{ secrets.GITHUB_TOKEN }}

      # Optional: publish to PyPI (only if a release was made)
      - name: Publish to PyPI
        if: steps.release.outputs.released == 'true'
        uses: pypa/gh-action-pypi-publish@release/v1

      # Optional: upload dist to GitHub Release
      - name: Upload to GitHub Release
        if: steps.release.outputs.released == 'true'
        uses: python-semantic-release/publish-action@v9
        with:
          github_token: ${{ secrets.GITHUB_TOKEN }}
          tag: ${{ steps.release.outputs.tag }}
```

**Action Outputs:**

| Output | Description |
|--------|-------------|
| `released` | `"true"` if a new version was released |
| `version` | New version number (e.g., `1.2.3`) |
| `tag` | New tag (e.g., `v1.2.3`) |

### Using CLI in Actions (with uv)

```yaml
name: Release

on:
  push:
    branches: [main]

jobs:
  release:
    runs-on: ubuntu-latest
    concurrency: release
    permissions:
      contents: write

    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - uses: astral-sh/setup-uv@v4

      - name: Install dependencies
        run: uv sync --group dev

      - name: Configure git
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"

      - name: Release
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: uv run semantic-release version
```

### Branch Protection Workaround

If branch protection blocks the release commit, use a PAT with admin permissions:

```yaml
- uses: actions/checkout@v4
  with:
    fetch-depth: 0
    token: ${{ secrets.RELEASE_PAT }}  # PAT with repo admin scope

- uses: python-semantic-release/python-semantic-release@v9
  with:
    github_token: ${{ secrets.RELEASE_PAT }}
```

---

## Local Release Workflow

```bash
# 1. Ensure you're on the release branch, up to date
git checkout main && git pull origin main

# 2. Preview what would happen (SAFE - no changes)
uv run semantic-release --noop version

# 3. See the next version number
uv run semantic-release version --print

# 4a. Full release (commits, tags, pushes, creates GH release)
uv run semantic-release version

# 4b. OR: local only (no push)
uv run semantic-release version --no-push
# Then review and push manually:
git log --oneline -3
git push origin main --follow-tags
```

---

## Troubleshooting

### "No release will be made"

1. **No bump-triggering commits**: Only `feat:`, `fix:`, `perf:`, or `BREAKING CHANGE:` trigger releases. `chore:`, `docs:`, `refactor:` do NOT.
2. **Wrong branch**: Check `branch` config matches your current branch.
3. **Tag format mismatch**: Existing tags must match `tag_format`.

```bash
# Debug: see what PSR detects
semantic-release -vv version --print
git tag -l                          # check existing tags
git log --oneline v1.0.0..HEAD     # commits since last tag
```

### Version not stamped

- Verify `version_toml` path: `"pyproject.toml:project.version"` requires `[project] version = "x.y.z"` in pyproject.toml.
- For non-TOML files, use `version_variables` instead.

### Changelog not updating

- With `mode = "update"`: ensure `insertion_flag` text exists in the changelog file.
- Check `exclude_commit_patterns` — your commits might be excluded.

### GitHub Action fails

- **Missing `fetch-depth: 0`**: Without full history, PSR can't find tags.
- **Missing permissions**: Need `contents: write` at minimum.
- **`GITHUB_TOKEN` vs PAT**: `GITHUB_TOKEN` can't push to protected branches or trigger other workflows. Use a PAT for those cases.

---

## Common Mistakes

| Mistake | Fix |
|---------|-----|
| Using `publish` to create releases | Use `version` — `publish` only uploads artifacts |
| `semantic-release version --noop` | Global flags go first: `semantic-release --noop version` |
| `--no-commit --no-tag` as dry run | This MODIFIES files! Use `--noop` or `--print` instead |
| Missing `fetch-depth: 0` in CI | PSR needs full git history to find tags and parse commits |
| No `concurrency: release` in CI | Race condition if multiple pushes happen quickly |
| Commit message typo `Feat:` | Types are case-sensitive — use lowercase `feat:` |
| `angular` parser in new projects | Deprecated since v9.19 — use `conventional` (now the default) |
| Force-pushing main to rollback | Revert with `git revert` instead; never force-push shared branches |

---

## Quick Reference Card

```bash
# === DRY RUN ===
semantic-release --noop version          # full dry run
semantic-release version --print         # just print next version
semantic-release version --print-tag     # print with tag prefix

# === RELEASE ===
semantic-release version                 # full release
semantic-release version --no-push       # local only
semantic-release version --patch         # force patch bump
semantic-release version --minor         # force minor bump
semantic-release version --major         # force major bump

# === PUBLISH ARTIFACTS ===
semantic-release publish                 # upload dist/ to existing GH Release

# === DEBUG ===
semantic-release -vv version --print     # verbose output
semantic-release generate-config --pyproject  # show default config

# === WITH UV ===
uv run semantic-release --noop version
uv run semantic-release version --print
uv run semantic-release version
```

---

## Environment Variables

| Variable | Purpose |
|----------|---------|
| `GH_TOKEN` | GitHub authentication (default) |
| `GITLAB_TOKEN` | GitLab authentication |
| `GITEA_TOKEN` | Gitea authentication |
| `NEW_VERSION` | Auto-set during `build_command` execution |
