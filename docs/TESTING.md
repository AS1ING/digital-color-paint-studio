## 2.3.11 semantic maps

- 17 regression scripts × 2 editions = 34 successful headless Blender 4.3.2 Linux runs.
- Persistent face-level semantic identifiers and legacy-map compatibility, selection, paint independence, lock, merge, manually assigned new detail, explicit paint refinement, Smart Card routes, PNG/JSON map, Outliner collection mirror, save/reopen, deterministic mocked AI fusion and geometry completion verified.
- Private real-model check (not bundled): badge #19, 1,362,416 faces, 22 semantic groups, 1.101 s for map reading/statistics, actual print assignments preserved. Not a benchmark of AI inference.
- Existing native painted 3MF and universal export/roundtrip tests passed in both editions.
- Actual local SAM3 inference on RTX 4090, interactive Blender 5.3.1 Windows, real slicer opening and printing remain pending. Geometry mode is non-semantic shape grouping, not a recognizer.
- AI works from a finite prompt catalogue with optional user queries; visual occlusions and ambiguous shapes can require manual correction. Outliner is a collection-only snapshot, not an editable second mesh hierarchy. Semantic locks cover the integrated face-paint paths, not arbitrary geometry editing or volume booleans.
- Both installation archives passed Blender extension validation and ZIP integrity checks. No model weights or private meshes included.

## 2.3.10 preset exchange / compact Setup

- 16 regression scripts × 2 editions = 32 successful headless Blender 4.3.2 Linux runs. Targeted final preset exchange and EN/RU layout runs supplement the full suite.
- Single and full user-library JSON round-trips preserve all four heads, flags, colors, roles, temperatures, profile names and embedded profile JSON. Existing legacy schema 1 files accepted; malformed files rejected before writing.
- Skip, Keep both, Replace, foreign-ID collision and factory protection tested. Existing file backups verified byte-for-byte, export refuses overwrite; merged library writes atomically with the existing timestamp guard. Import does not apply palettes or alter mesh face assignments.
- Preparation-only four quick buttons, shared palette, preset transfer routes, collapsed print settings and localization tested in mocked Smart Card layout and registered operators. Native file-browser interaction, OS folder opening and graphical Windows Blender 5.3.1 acceptance remain untested.
- Both installation archives validated and CRC-checked. No new dependencies or inference/print tests.

## 2.3.9 hybrid detail lasso and Fill

- 15 scripts × 2 editions = 30 successful headless Blender 4.3.2 Linux runs.
- New hybrid outline tests: click vs drag, small mouse jitter, hover without adding points, combining strokes and vertices, per-gesture undo, close at start/Enter, rejected degenerate outlines, navigation lock, seed routing, wheel expansion/contraction, explicit commit/cancel and legacy release-to-close.
- Modal input events were simulated with a mocked viewport and commit; geometric and material integrity is covered by the existing stepped-relief and physical-offset regressions. Real interactive GPU drawing and Windows Blender 5.3.1 acceptance are still pending.
- Paint page displayed as Fill / Заливка in both editions; existing SEGMENTS persisted identifier and rainbow visualization are unchanged.
- Both install archives pass extension manifest validation and CRC checks. No new dependencies, no new SAM3 inference or physical print test.

## 2.3.8 detail-lasso boundary offset

- 14 automated scripts × 2 editions = 28 successful headless Blender 4.3.2 Linux runs.
- Synthetic signed offset tests: monotonic growth/shrink, reversible offsets, original selection at zero, scope and negative-seed barriers, disconnected shells, wheel modifiers and local undo.
- Private real-mesh regression (not bundled): 1,516,654 triangles; initial selection 94,322 faces; +0.05 mm 98,025; −0.05 mm 89,266. Signed distance preparation 0.150 s; first-time 0.05 mm changes around 0.005–0.014 s excluding viewport redraw. Exact restoration at zero, original geometry and other face colors preserved on commit.
- Detail-lasso offset approximates distance on existing faces rather than cutting triangles. Explicit contour, visibility and protected/excluded faces constrain expansion.
- Both extension manifests validated. Windows Blender 5.3.1 live modal, viewport redraw performance and actual undo remain pending. No new SAM3 inference or physical print test.

## 2.3.7 detail lasso candidate

- 13 regression scripts × 2 editions = 26 successful Blender 4.3.2 Linux runs, including synthetic two-level relief: 220 of 220 expected faces, no background/rear faces, protected-color rollback, topology unchanged, all three lasso routes.
- Actual private 3MF test (not bundled): 758,329 vertices, 1,516,654 faces. First-hit lasso scope 121,455 faces; one positive body seed, 75% sensitivity/coverage selected 85,193 faces. Graph preparation 1.41 s, scope visibility 3.16 s, subsequent query 0.50–0.64 s; timing from headless Linux machine, not a 4090/Windows benchmark.
- Five positive marks selected 87,295 faces. On a separate test, 12 positive and 7 negative marks selected 92,018 faces and committed only those face assignments; every face outside the selection and mesh vertex/face counts remained unchanged. This is a functional integrity test, not a verified semantic ground truth. Visual check of the pigeon shows improved feather coverage; inspect thin edges, merged background and occluded sidewalls manually.
- Refined outline around the whole pigeon: 124,854 candidate faces; one seed selected 94,322 faces (0.418 s selection), six positive + six negative confirmed 94,406 faces and transactional paint preserved all other assignments and geometry. Visual approximation shows most of the pigeon including long feathers; small leaks/missed edges are still possible.
- Both editions keep same extension ID, АСЪ branding and offline bilingual manual; SAM3 retained only in Local AI. No new dependencies.
- Windows Blender 5.3.1 live modal, GPU overlay, actual Undo/Redo, SAM3 inference, Orca slicing and print remain untested. 3MF original was not modified.

## 2.3.6 branded candidate

All 12 automated scripts ran in each edition (24 runs) on Blender 4.3.2 Linux in isolated factory startup. The added About regression tests check both languages, all 40 anchor targets, local URI, mock browser opening, chapter routing, icon files, About toggle and Smart Card layout. Both extension archives pass Blender manifest validation. Interactive rendering, browser mobile/desktop screenshots, Blender 5.3 Windows and physical printer tests have not been verified. No actual SAM 3 inference performed.

# Testing / release matrix

The automated test suite runs against synthetic geometry and isolated Blender settings. It is not a security audit or an actual sliced-toolpath test.

| Check | 2.3.5 candidate |
|---|---|
| Blender 4.3.2 Linux: install extension ZIP, enable, initialize raw model; registration, disable/re-enable | Pass |
| Model-first preparation, selected-source shape/UV preview, material mapping, original comparison, locking, isolation, save/reopen | Pass |
| Whole-model fill, volume surface/solid/perimeter, repeated volume, joined/separate physical bodies | Pass |
| Enclosed color cleanup and protected islands | Pass |
| Preset CRUD and mocked layout of all six paint pages | Pass |
| Standard 3MF and both native geometry/paint archive formats: zip integrity, reimport via DCPS, head assignments | Pass |
| Invalid archive paths, duplicate names, DTD, oversized configuration; failed-write cleanup; existing file preserved; old cancellation token isolation | Pass |
| Smart Fill: connected recess, inter-letter floor, source color, lasso scope, protected head, unchanged topology, four mode layouts | Pass |
| Relief lasso: two disconnected raised parts, planar and curved bases, outlier samples, sidewalls / thin contact skirt, protected heads, separate UI mode | Pass |
| Direct mouse/keyboard interaction, actual Undo/Redo during long jobs | Pending |
| Windows Blender 5.3.1 | Pending |
| Windows/Linux latest LTS and macOS | Pending |
| Open and slice generated files in OrcaSlicer 2.5.4 and Snapmaker Orca | Pending |
| Actual 0.2/0.4 mm four-head test print and output color comparison | Pending |

All eleven test scripts ran successfully for both editions in the isolated local suite; the GitHub Actions workflow template has not yet executed on GitHub.

Tests from the previous local development build are included alongside `check_public.py`. Use `python scripts/test.py`. Record manual test date, exact Blender/slicer/OS version, relevant input type/triangle count, expected and actual result. Test clean install and updating a copy of 2.3.0 .blend.

### Manual acceptance cases
1. Clean install; disable/re-enable; reopen the Preferences panel.
2. Prepare raw mesh, textured Meshy-like model, separate materials, vertex colors; compare original; save/reopen.
3. Every tool from the side tab and Shift+Q. Brush/lasso straight edge, Bézier, X-ray, undo/redo, cancel during preview, switch active object and scene. Verify no overlay, handler or lock survives disabling.
4. Prepare dense 1.5M-triangle model, start segmentation/export, cancel, undo/reload and immediately start another job; inspect memory and stale results.
5. Volume surface and joined/independent bodies; inspect closed shells and no accidentally exported masks/backups.
6. Open each generated 3MF in actual slicer, confirm scale, head mapping and correct printer/nozzle/process/filaments. Print sample only after checking sliced preview.
7. Test on a restricted/read-only extension directory, non-ASCII Windows path, removable drive, output filename collision and invalid ZIP.
8. Verify permissions, no network/third-party downloads, and no commercial UI. Review code provenance before public upload.

A successful round trip in DCPS is not a guarantee of actual Orca compatibility.

### 2.3.3 additions
- English/Russian display checks and unchanged face and segment assignments.
- All six Paint tool pages; mixed SAM3 checkpoint resolution with empty synthetic files; preference for complete safetensors; explicit native checkpoint; simulated multi-view mask reprojection.
- No inference weights, CUDA GPU, Windows Blender, interactive mouse session or slicer tested in this environment.
- Standalone source has no SAM 3 inference process.

### 2.3.3 preset regression
Saved 0.2 mm four-head preset, 0.4 mm scene, UI dropdown commit, automatic and manual application, warning, unchanged export guard, exact missing-ID rejection, unchanged per-face assignments and preset library bytes.

### 2.3.4 smart fill benchmark
- Synthetic flat 60 mm sheet, 4,004,450 triangles, 5 mm local radius: 4.144 s index construction and 0.074 s geometric query (87,348 selected faces) in Blender 4.3.2 Linux. Excludes view raycasting, GPU preview and the transactional commit. Not a benchmark on the target Windows machine.
- Interactive mouse/keyboard use, curved real reliefs and Windows 5.3.1 still require acceptance testing.

### 2.3.5 relief lasso benchmark
- Synthetic flat 60 mm sheet, 4,004,450 triangles, 87,348 local candidate faces: 8.932 s index construction and 0.192 s vertex classification in Blender 4.3.2 Linux. Excludes view raycasting, GPU preview, base fit and commit. Headless regression suite was running concurrently.
- On synthetic planar and curved exclamation fixtures, selected all 148 quads and all 296 triangles respectively, with zero base/back faces selected, including thin contact wall strips. This does not certify performance on arbitrary noisy AI meshes.
