---
name: release-pyvessy
description: >-
  Publish a new PyVessy release across PyPI, GitHub Releases (Nuitka cross-platform binaries),
  Scoop, Homebrew, and Winget by bumping versions, committing, tagging vX.Y.Z, and pushing.
  Use when the user asks to release, cut a version, publish a new build, or push updates to
  PyPI / package managers.
---

# Release PyVessy

A regular `git push origin main` does **not** trigger `.github/workflows/release.yml`.
All builds and releases only run when a **`v*` tag** is pushed.

## Procedure

1. **Check current state**
   ```powershell
   git status --short
   git tag --list | Select-Object -Last 5
   Select-String -Path pyproject.toml,src\pyvessy\__init__.py -Pattern "version"
   ```
   Confirm the working tree is clean (or include only intended changes) and identify the next semver version (e.g., `0.1.2`).

2. **Bump the version in BOTH files**
   Update both to the exact same version before tagging (otherwise `uv build` packages the old version and PyPI rejects the duplicate upload):
   - `pyproject.toml`: `version = "X.Y.Z"`
   - `src/pyvessy/__init__.py`: `__version__ = "X.Y.Z"`

3. **Run tests (if not already run for this commit)**
   ```powershell
   uv run pytest -q
   ```

4. **Commit, tag, and push**
   ```powershell
   git add pyproject.toml src/pyvessy/__init__.py
   git commit -m "Bump version to X.Y.Z"
   git tag vX.Y.Z
   git push origin main
   git push origin vX.Y.Z
   ```
   *(If re-tagging an existing unreleased version, use `git tag -f vX.Y.Z` and `git push -f origin vX.Y.Z`.)*

5. **Verify the release pipeline**
   Direct the user to `https://github.com/SezarTheGreat/pyvessy/actions` to monitor:
   - `Publish to PyPI` (Trusted Publishing)
   - `Build` matrix (`windows-x86_64`, `linux-x86_64`, `macos-arm64`, `macos-x86_64`)
   - `Create GitHub Release` (archives + `SHA256SUMS.txt`)
   - `Update Scoop bucket` / `Update Homebrew tap` (runs when `TAP_PUSH_TOKEN` is set)
   - `Update Winget package` (runs when `WINGET_TOKEN` is set)

## Workflow Editing Guardrail
When editing `.github/workflows/release.yml`, never reference `env.*` in a **job-level** `if:` condition — GitHub Actions rejects the workflow file immediately. Always guard optional-secret steps with `if: env.HAS_TOKEN == 'true'` at the **step level**.
