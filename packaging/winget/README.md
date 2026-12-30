# Winget Submission Guide for `pyvessy`

Once your first GitHub Release containing `pyvessy-<version>-windows-x86_64.zip` is published, submit the initial manifest to `microsoft/winget-pkgs` using [`wingetcreate`](https://github.com/microsoft/winget-create):

```powershell
winget install Microsoft.WingetCreate
wingetcreate new https://github.com/SezarTheGreat/pyvessy/releases/download/v0.1.0/pyvessy-0.1.0-windows-x86_64.zip
```

Use these values when prompted:
- **PackageIdentifier**: `SezarTheGreat.PyVessy`
- **PackageName**: `PyVessy`
- **Publisher**: `SezarTheGreat`
- **InstallerType**: `zip`
- **NestedInstallerType**: `portable`
- **NestedInstallerFiles**:
  - `RelativeFilePath`: `pyvessy.exe`
  - `PortableCommandAlias`: `pyvessy`
  - Add a second alias for `pvs` (pointing to `pyvessy.exe`)
- **License**: `MIT`

After the first PR is merged into `microsoft/winget-pkgs`, the `update-winget` job in `.github/workflows/release.yml` will automatically open PRs for future releases as long as the `WINGET_TOKEN` repository secret is configured.
