# Contributing to Digital Color Paint Studio

Thank you for helping improve open-source tools for digital craftsmanship.

1. Open an issue describing a real use case and a reproducible procedure.
2. Fork and create a feature branch; keep a change small and testable.
3. Use Blender's bundled Python and libraries; avoid external executable or online dependencies in the standalone extension.
4. Keep Blender data access on its main thread; never add global handlers or destructive edits without cleanup and tests.
5. Run `python scripts/test.py` and `python scripts/build.py` from the repository root. Add regression tests for changed behavior.
6. Explain what you tested and what remains untested in your pull request. Confirm the right to contribute your code under GPL-3.0-or-later. Cite external algorithms and their licensing. Do not add images/assets to the extension without compatible CC0 provenance.
7. Do not commit proprietary profiles, user paths, private client models, API credentials, model weights or generated build artifacts.

The project maintains a free standalone edition. Donations and sponsorship are optional and external to the UI.
