# Digital Color Paint Studio (DCPS)

**Paint and segment meshes for multicolor 3D printing.**  
Created by **Alexander Sinyagin (АСЪ)**.

DCPS started as a tool to prepare textured AI-generated miniatures and badges for four-head printing on Snapmaker U1. It also works with ordinary Blender meshes. It is an independent open-source project, not affiliated with Blender, Snapmaker, OrcaSlicer or Meshy.

> **2.3.11 branded release candidate — not a production guarantee.** Two alternative builds: the GitHub local-AI edition includes optional local SAM 3; the standalone edition has no external AI; the branded asset terms must be approved before Blender Extensions submission. Headless regression tests passed in Blender 4.3.2 on Linux. Interactive testing on Windows, later Blender versions and actual slicer/printing trials are still required. The default interface is English; choose Russian in add-on preferences. Some rare low-level diagnostics may remain Russian; native Blender UI chrome follows Blender’s locale. The Smart Card, primary native panel controls, tool menu and modal HUDs are localized. Native enum labels and tooltips also follow Blender’s interface language.

[Offline RU/EN HTML manual](docs/DCPS_Manual_2.3.11.html) · [Русское руководство](docs/README_RU.md) · [Release history](CHANGELOG.md) · [Testing](docs/TESTING.md) · [Contributing](CONTRIBUTING.md)

![Original procedural medallion, uncolored source and DCPS four-head material mapping](docs/demo.png)

*Actual Blender render, made from a 60 mm synthetic closed medallion using DCPS material mapping. Not a photograph of a print.*

## What it does

- Semantic map: persistent per-face object IDs, hierarchical object list, independent T1–T4 assignment, optional local multi-view SAM 3 and geometry completion, manual refinement, read-only Outliner mirror, PNG/JSON map export. Geometry-only mode in Standalone creates generic part names. Live AI inference not yet verified.

- Set up a visible four-head T1–T4 palette and save local combinations of filament presets. Export one saved set or all custom sets to JSON; merge imports with Skip, Keep both, or Replace. Automatic pre-import backup; imports never apply palettes. The Setup page keeps quick buttons and collapsible print settings.
- Import compatible filament JSON profiles and compatible colored 3MF objects or settings.
- Prepare any selected ordinary mesh as a working copy without altering the source.
- Segment by UV base color, existing materials, vertex colors, geometry or a combined analysis.
- Paint with brush, freehand lasso, Bézier curves, rectangles and strips, with through-selection and exact boundary refinement options.
- Relief lasso: sample a flat or curved base, outline raised text or details, and paint the tops and connected sidewalls without remeshing.
- Fill: the former Segments paint page, with existing smart fill, whole-segment fill, detail selection, merge and scissors.
- Detail lasso: hybrid clicks and freehand strokes in one outline; Enter or click the start to close. The legacy one-stroke Freehand option remains. After closing the outline, click foreground/background seeds, preview in head color, and paint without a shared base surface. Wheel up/down expands or contracts the colored preview in physical mm; Alt+wheel adjusts sensitivity.
- Smart Fill: select geometric surfaces by angle, relief, hybrid or source color; lasso and paint multiple recessed floors.
- Recolor connected segments or geometric details, merge/split segments, grow/shrink and smooth color boundaries.
- Clean small enclosed islands locally or across the whole mesh.
- Paint by intersecting with a closed mesh mask; surface, solid volume and perimeter modes.
- Save 3MF geometry with T1–T4 assignments or standard 3MF colors; inspect results in your slicer.

## Editions
| Feature | GitHub local-AI | Blender Extensions candidate |
|---|---|---|
| Core painting, segmentation, 3MF | Yes | Yes |
| English / Russian | Yes | Yes |
| Local multi-view SAM 3 | Optional | No |
| External Python + weights | Only for SAM 3 | None |
| Bundled model weights / automatic downloads | None | None |

Do not publish the local-AI ZIP to the official Extensions catalog without review and permission: its external runtime conflicts with the self-contained requirement (Terms of Service §5.2). The standalone candidate does not include that code.

## Install

1. Download the installable ZIP from the release assets (not the automatic GitHub source ZIP).
2. In Blender, go to **Edit → Preferences → Get Extensions**, open the menu at the top right and choose **Install from Disk**. Select the ZIP. Enable the extension if needed.
3. In the 3D viewport press **N** and choose **DCPS** (upgrades may retain **U1 Color** as the tab name). Disable older U1 Color Studio editions before installing; make a backup of important .blend files.

Minimum declared Blender version: **4.3.2**. Later versions are intended targets, not yet verified by this candidate's automated tests. Standalone requires no separate Python, model weights or network access. Local AI requires a compatible existing Python environment and local SAM 3 weights only for semantic selection.

## First model

| Russian tab | English | Action |
|---|---|---|
| Подгот. | Setup | Select nozzle and T1–T4; import filament profiles or existing printer settings |
| Сегм. | Segment | Select a model; choose source/method, preview, confirm. You may instead skip segmentation |
| Покрас | Paint | Choose a head and brush/lasso/volume/segments/boundary/cleanup; Shift+Q opens tool menu |
| Экспорт | Export | Select a prepared object and save colored 3MF |

For a mesh with existing materials use **По материалам → T1–T4** to explicitly assign each material. The working copy is saved in place while the source is hidden. Original and service meshes are excluded from export. Esc cancels an active tool; first preparation may leave an undoable copy.

For a small badge or miniature use the physical area thresholds carefully. Always inspect the slice preview: color regions smaller than a printable extrusion may not survive slicing.

## Standalone scope

- First target: four model heads, especially Snapmaker U1. This is not a universal printer driver.
- Formats: standard 3MF base materials, and experimental native Orca/Snapmaker Orca paint and part metadata. A complete printer/process/filament configuration is **not** embedded. Choose your actual printer, nozzle and profiles in your slicer before printing.
- The standalone build has no SAM 3 code or external runtime. The optional GitHub local-AI build restores semantic detail selection using existing weights (see [SAM 3 setup](docs/SAM3_EN.md)).
- Source geometry is not automatically repaired. Boolean operations depend on a suitable closed mask and target. Inspect physical shells and slicer results.
- JSON import and 3MF parsing are bounded; malicious inputs are not guaranteed harmless. Use trusted files.
- No telemetry, online service or background downloader is included. Filesystem access is used for explicit imports/exports and local presets.

## Build and test

From the repository root, using Blender 4.3.2 or newer:
```sh
python scripts/build.py --blender blender --edition both
python scripts/test.py --blender blender --edition both
```
The build script creates two alternative installable ZIPs in `dist/`, validates each and writes SHA-256. Both share the same extension ID for saved-scene compatibility; install only one edition. The full source is in `src/`; the self-contained candidate is in `standalone/`. The display catalog is `translations.json` in each source tree; no translated data IDs are written to meshes. The tests use factory-startup headless Blender and synthetic models. See [test matrix](docs/TESTING.md). The repository's license and third-party credits are in [LICENSE](LICENSE) and [NOTICE](src/u1_color_audit/NOTICE.txt).

## Discussion and support

Report reproducible issues with version, platform, operation, logs and a small non-sensitive sample model. Do not upload private client projects or slicer credentials. Ideas and pull requests are welcome. The project is intended to remain freely available under GPL-3.0-or-later; no donation or advertising UI is included.

Software license: **GPL-3.0-or-later**. Source code from the earlier U1 Color Studio is credited to Alexander Sinyagin. Remaining provenance checks are recorded in [publication checklist](docs/PUBLISH_RU.md) and must be completed by the maintainer before a public release.
