## 2.3.11 — Semantic objects

- Persistent semantic hierarchy (legacy badge maps supported), independent object/filament display, object painting, grouping, merge, edit-mode subdivision, lock, map export, optional empty Outliner hierarchy.
- Optional single-process multi-prompt SAM 3 with multiple views, original face colors and conservative geometric sidewall completion. Standalone retains manual and geometry maps.
- Existing 3MF paint assignments remain authoritative; no duplicate print geometry.
- No live SAM 3 or Windows GUI acceptance test.

# 2.3.10 — Preset exchange / Перенос комплектов

- Export/import one saved set or the full custom library; conflict policies Skip, Keep both, Replace. Safe atomic writes, no automatic palette application, backup before import changes. Factory sets cannot be overwritten. Open presets folder.
- Four head/paint action buttons on Setup only; shared swatches and preset access remain. Printer settings import renamed, manual print parameters collapsed with compatibility warnings retained.

# 2.3.9 — Hybrid detail contour / Комбинированное лассо

- Rename the Paint tool page Segments → Fill / Сегменты → Заливка; internal enum and rainbow visualization stay unchanged.
- Detail Lasso defaults to Hybrid: mix straight clicks and freehand drags, Enter or click start to close, Backspace/Ctrl+Z undo last gesture. Old Freehand mode remains.
- Preserve seed-based fitting, physical wheel offset, transactional Enter commit and existing saved projects.

# 2.3.8 — Detail boundary wheel / Граница детали колесом

- Wheel up/down offsets the fitted detail preview on the surface; adjustable physical step (default 0.05 mm), signed HUD offset, O resets, Ctrl+Z undoes points or wheel steps.
- Lazy cached signed distance over existing manifold face adjacency, constrained by contour, allowed visible/wall surface and explicit negative points. No mesh cutting, no new dependencies.
- Sensitivity moved to Alt+wheel; Ctrl+wheel remains coverage and Shift+wheel remains zoom. Prior to a fitted preview the normal wheel zooms.
- Quick access from Detail Lasso to the established segment area editor for paint that has already been confirmed (merged segment is adjusted as a whole).
- Local AI and Standalone, both languages, offline manual and АСЪ branding retained.

# 2.3.7 — Detail lasso / Лассо по детали

- Third lasso mode: bounded geometric selection with positive/negative seeds, concave boundary sensitivity, adjustable coverage and weak optional current-color cues.
- First-hit depth guard, optional nearby hidden sidewalls, target-head preview, Ctrl+Z seed undo, transactional paint and automatic merging.
- Preserve relief fit failure diagnostics on Enter. No shared base plane or new dependencies; previous lasso modes, SAM3 and 3MF exporters remain available.
- Russian/English contextual manual and native/Smart Card panels. АСЪ standard retained.
- Selection follows existing mesh faces; visually verify fused surfaces and hidden walls before applying. Windows 5.3 modal testing remains pending.

# 2.3.6 — АСЪ About and offline manual

- Approved Orbit geometry and visible-spectrum wordmark in Smart Card; compact monogram in the native sidebar.
- Collapsible About, local RU/EN HTML manual, contextual chapter links, credits, manifest, changelog, source and issue-report instructions.
- User-triggered local file URL only; no online services, extra runtime packages or data transmission.
- Same extension identifier, original modeling, segmentation, painting, 3MF and SAM 3 logic. Branded candidate: asset distribution terms, Blender 5.3 Windows UI and extension-platform review remain pending.

# 2.3.5 — Relief lasso

- Paint → Lasso → By relief: sample the base, outline raised features, preview and paint their tops and hidden sidewalls.
- Local robust plane or quadratic base fitting from explicit points and visible perimeter samples; reject inconsistent supports.
- Height bounds from original polygon vertices, contact-edge-aware attachment of thin wall strips, physical height limit, floor/backside rejection.
- No remeshing, no additional dependencies. Single transactional material edit with protected heads and standard auto-join.
- Separate ordinary lasso mode remains available; identical tool in both editions, English/Russian UI.
- Limitations: local tangent/height approximation, face-level selection inside the screen contour (not a geometric cut or semantic detector), actual Windows 5.3.1 modal interaction pending.

# 2.3.4 — Smart Fill / geometric recess painting

- Paint → Segments → Smart: angle, local relief, adaptive hybrid and source-color fill.
- Multi-recess lasso: draw a boundary and sample the floor; same-height surfaces inside the outline are selected without painting raised letters.
- Hover/selection overlay, additive/subtractive clicks, threshold wheel, X-ray, one confirmed transaction, standard paint undo and protected heads.
- Cached mesh adjacency and physical-radius search; no additional dependencies and no remeshing.
- Both English and Russian; old segment and detail tools remain in the same page. SAM 3 and slicer export stay unchanged.
- Limitations: local tangent/height model is approximate for curved surfaces; selection is face-based, not sub-triangle; visible confirmation uses face-center raycasts. The large mesh benchmark measures geometry only, not full UI latency.

# 2.3.3 — Head preset application fix
- Selecting a saved preset now applies all four heads automatically by default. Turn off Apply on selection for preview/edit-only behavior.
- Presets from a different nozzle can be loaded for painting. The current nozzle remains unchanged; a visible compatibility warning identifies all affected heads. Export validation is unchanged.
- Apply targets the exact preset ID; stale or missing records cannot silently apply another preset.
- Visible success, warning, and error messages; active/pending status in both UI modes.
- Preserved preset library path/schema, full JSON, language settings, SAM 3 and existing color assignments.

# 2.3.2 (candidate)
- English default and Russian Smart Card language preference; localized core controls, hints, modal tools, head presets and reports.
- Restored optional local SAM 3 in GitHub build (local Python and existing Transformers or native checkpoint; no weights or auto-downloads).
- Alternative standalone package, no SAM 3 executable integration, for official Blender Extensions review.
- Preserves 2.3.1 safety checks, saved object IDs and 3MF behavior. External printer profiles remain excluded.
- Added local path / mock mask projection / language regression tests. Actual CUDA and Windows interaction await manual testing.

# Changelog

## 2.3.1 — first public release candidate
- Renamed the display name to Digital Color Paint Studio; preserved the extension ID and scene data.
- Removed the optional external SAM 3 runtime and private slicer configuration templates from the standalone package.
- Native paint/part export and standard 3MF export retain geometry and material assignments; select print profiles in the slicer.
- Added per-job cancellation tokens and stale-job progress isolation.
- Added ZIP/metadata size, XML declaration/nesting, geometry and assembly bounds; streaming base-material reader.
- Added checked temporary-file publication of 3MF output and non-overwriting report/export writes.
- Stopped assigning the software creator as the designer of exported models.
- Added public documentation, reproducible build/test scripts and issue templates.

## 2.3.0 — prior local development build
Model-first preparation and segmentation, direct painting of ordinary meshes, material-to-head mapping, color protection/replacement/isolation, original comparison, notebook-style tools and 3MF project integration. Earlier development history is preserved in NOTICE.txt. The experimental 2.3.0 package is not the public release.

## Known limitations
Russian-first interface; complete English localization pending. Automated Linux headless tests do not establish GUI, slicer or hardware compatibility. Some native calls take time to reach a cancellation check. Geometry and print paths require independent verification.
