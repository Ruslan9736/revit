# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- **Same Places**: finds the same elements on other floors by category, type and
  X/Y, and saves them as a selection set per floor. Revit greys out add-in buttons
  inside Edit Group, while Manage > Selection > Load still works there, so the set
  carries the result into the group.
- **Tag Rooms**: tags the untagged rooms of the active plan and moves each tag to
  its room reference. It handles rooms in groups and rooms of visible Revit links.
  A tag hidden in the view still counts, so a room never gets a second tag.
- **Joinery Views**: creates a set of sections, elevations, a callout and a 3D view
  for each selected element. Elevations are drawn from the sides that a probe grid
  measures as free, because the model does not record which side is the front.
- **Create Package**: series numbering (`XXYYYY`), and the view template chosen in
  a dialog now decides the package code, the name suffix and the series number.
- Support for Revit 2027.

### Changed
- The repository, the interface and all documentation are now in English.
- The documentation lives in one README per tool. The separate documentation site
  was removed.

### Removed
- Tools no longer in use and the library code that only they needed.
