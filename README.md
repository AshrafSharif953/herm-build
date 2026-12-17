# herm-build

Public build runner for a private Windows app. The workflow in
`.github/workflows/build-windows.yml` checks the private source out with a
token held as a repository secret, runs its test suite, packages it as an
MSIX on a `windows-latest` runner, and selftests the packaged executable.

This repository deliberately contains no source, no configuration with
secrets, and no build output. The package is attached to a release on the
private repository, never published here, because artifacts and releases in a
public repository are downloadable by anyone.
