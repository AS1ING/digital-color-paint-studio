# Blender Extensions submission copy — draft

**Name:** Digital Color Paint Studio  
**Tagline:** Paint and segment meshes for multicolor 3D printing  
**Maintainer:** Alexander Sinyagin  
**Version:** 2.3.11 (candidate)  
**License:** GPL-3.0-or-later  
**Tags:** Import-Export, Mesh, Material, 3D View

## Short description
Prepare multicolor 3D-printable meshes directly in Blender: assign up to four printing heads, segment textured meshes and refine material regions with interactive paint tools.

## Description
Digital Color Paint Studio is an independent open-source tool for multicolor mesh preparation, created by Alexander Sinyagin. It grew out of work on miniature badges for four-head printers. Start from an ordinary selected Blender mesh or a compatible colored 3MF. Configure T1–T4, preserve the original, segment by texture/color/geometry or paint manually.

Features include material-to-head mapping, brush and lasso painting, Bézier boundaries, connected-detail selection, volume stencils, region growth/shrink and cleanup of small color islands. Export standard 3MF colors or experimental slicer-specific geometry and material assignments.

The extension runs locally with Blender's bundled libraries and does not require network access, external Python or AI models. English is the default interface language, with a Russian Smart Card option and bilingual quick-start documentation. The first target is four-head printing; it is not affiliated with Blender, Snapmaker or OrcaSlicer.

**Important:** this candidate was tested headlessly with Blender 4.3.2 on Linux. Verify your Blender version and slicer before production use. Select and verify printer, nozzle and print profiles in your slicer; full slicer profiles are not bundled. Inspect the sliced result before printing.

## Permission text
Files: Import and export 3MF, filament profiles and local presets.

## Images
The original demo render is supplied as docs/demo.png (actual four-head mapping, not a physical print). Capture and upload actual screenshots of the candidate UI before submission. Show only features shipped in this build. Do not use the Blender logo, third-party logos or images of the private SAM 3 edition.
