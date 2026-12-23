# Optional local SAM 3 (GitHub edition only)

The local-AI edition uses the user's already installed SAM 3 model through a separate Python process. The model weights, external Python and its dependencies are **not included**. No model download or copying is initiated by DCPS. No image, mesh, or text prompt is sent to an online service. Use only a model and Python environment you trust, and follow the model's separate license. Prefer safetensors. Native .pt checkpoints can contain executable pickle data; never use untrusted checkpoints.

## Set up

1. Install the local-AI extension ZIP. Under **Edit → Preferences → Add-ons → Digital Color Paint Studio**, choose **English** or **Русский** and expand the optional local SAM 3 settings.
2. **Python for SAM 3** must point to a Python executable, not to the model folder. Use an existing suitable SAM3 environment if it already has the required dependencies. An isolated Windows setup is supplied under `tools/sam3-windows/`: run `Setup_SAM3_Windows.cmd` only if you need that environment. It asks for permission, installs libraries into `%USERPROFILE%\U1-SAM3\.venv`, does not change ComfyUI and does not download the model. It expects Python 3.12 x64 and an NVIDIA driver compatible with CUDA 12.8. The pinned Transformers 5.3.0 / PyTorch 2.10.0 stack is a proposed setup; Windows/CUDA testing remains required.
3. **SAM 3 model folder / cache**: select your existing model folder. For Transformers, it must contain config.json, processor_config.json, tokenizer.json (or vocab.json + merges.txt), and model.safetensors (or supported shards and index). Supported model_type values include sam3 and sam3_video. If sam3.pt is also present, the complete Transformers model has priority.
4. **Checkpoint file (optional)**: leave blank when using a complete model folder. Explicit model.safetensors selects Transformers. Explicit sam3.pt selects the native Sam3 backend and requires its separately installed official package, not just Transformers.
5. Press **Check local paths**. It verifies files and paths, not GPU inference. For runtime CUDA and imports, run Check_SAM3.cmd using the isolated environment. No weights are loaded by the check.

## Paint a semantic detail

Select a visible mesh. Choose **Segment → Shape details / SAM 3**, or **Paint → Fill → Whole detail**. Set **Method: By name · SAM 3**. Choose Face, Hair, Hands, Arms, Legs, Clothing, Text, or **Custom prompt** (short English description). Choose 6 views for a first attempt or 10–14 views for more coverage, and use the default thresholds initially. Choose T1–T4 or dominant color. Press **Find locally**. Each viewpoint is rendered as shaded geometry; pixel masks are projected to the triangles and combined. Review the regions, click to select, and press Enter to paint or Esc to cancel.

Semantic recognition is approximate: it does not understand the true 3D topology of a whole object, may miss occluded surfaces, and can group repeated letters or parts incorrectly. Use geometric selection, lasso and brush to refine results. Inference is not verified on RTX 4090 in this release environment.

## References

- SAM 3 model: https://huggingface.co/facebook/sam3 (separate license and access conditions)
- Transformers API: https://huggingface.co/docs/transformers/v5.3.0/en/model_doc/sam3
- PyTorch setup: https://pytorch.org/get-started/previous-versions/
