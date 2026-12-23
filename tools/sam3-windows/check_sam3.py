# SPDX-License-Identifier: GPL-3.0-or-later
"""Check CUDA, local runtime imports and existing model layout without loading weights."""
import os,sys,runpy
from pathlib import Path
os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1")
if len(sys.argv)!=2:
    raise SystemExit("Pass --runtime-only or an existing local model path.")
mode="Transformers"
if sys.argv[1]!="--runtime-only":
    resolver=runpy.run_path(str(Path(__file__).with_name("sam3_paths.py")))
    model,mode=resolver["resolve"](sys.argv[1])
    print("Model:",model)
    print("Backend:",mode)
import torch
print("Python:",sys.executable)
print("PyTorch:",torch.__version__,"CUDA:",torch.version.cuda)
if not torch.cuda.is_available():
    raise RuntimeError("CUDA unavailable. Check your NVIDIA driver and CUDA-enabled PyTorch.")
print("GPU:",torch.cuda.get_device_name(0))
print("GPU tensor test:",(torch.ones(1,device="cuda")+1).item())
if mode=="Native":
    from sam3.model_builder import build_sam3_image_model
    from sam3.model.sam3_image_processor import Sam3Processor
else:
    from transformers import Sam3Model, Sam3Processor
    import transformers
    print("Transformers:",transformers.__version__)
print("Runtime imports passed. Model weights not loaded.")
