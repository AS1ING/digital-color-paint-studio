# SPDX-License-Identifier: GPL-3.0-or-later
"""Isolated optional SAM3 inference process. No Blender imports or network calls.
An orthographic Z buffer maps every visible pixel to its source polygon.
"""
import os
import sys
import json
from pathlib import Path
import math
import numpy as np


# Isolated mode excludes the script directory; load only our own sibling module.
import importlib.util
_spec=importlib.util.spec_from_file_location("dcps_raster",Path(__file__).with_name("semantic_raster.py"))
_raster=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(_raster)
cameras,render=_raster.cameras,_raster.render

def aggregate(xyz,tri,owner,n,views,predict,progress=lambda i:None,size=896):
    pos=np.zeros(n,np.float64);seen=np.zeros(n,np.float64)
    for i,rot in enumerate(cameras(views)):
        progress(i+1)
        image,ids=render(xyz,tri,owner,rot,size)
        mask=np.asarray(predict(image),bool)
        if mask.shape!=ids.shape:raise ValueError("Размер ответа не совпал с проекцией")
        valid=ids>=0
        pixels=np.bincount(ids[valid],minlength=n)
        positive=np.bincount(ids[valid&mask],minlength=n)
        # Weight by projected area. Pixels behind the z-buffer are never
        # counted as negative. Suppress edge-on subpixel noise.
        pos+=positive
        seen+=pixels
    return (pos/np.maximum(seen,1)).astype(np.float32),seen.astype(np.float32)


def local_predictor(folder,query,confidence):
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"]="1"
    import torch
    from PIL import Image
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA недоступна. Проверьте драйвер NVIDIA и версию PyTorch")
    if Path(folder).is_file():
        if Path(folder).name.lower()!="sam3.pt":
            raise ValueError("Поддерживается официальный checkpoint sam3.pt")
        try:
            from sam3.model_builder import build_sam3_image_model
            from sam3.model.sam3_image_processor import Sam3Processor as NativeProcessor
        except ImportError as exc:
            raise RuntimeError(f"Для sam3.pt нужен Python с установленным SAM 3: {exc}") from exc
        model=build_sam3_image_model(checkpoint_path=str(folder),load_from_HF=False,
                                     device="cuda",eval_mode=True)
        processor=NativeProcessor(model,device="cuda",confidence_threshold=confidence)
        @torch.inference_mode()
        def predict(rgb, query_override=None):
            image=Image.fromarray(rgb)
            with torch.autocast(device_type="cuda",dtype=torch.bfloat16):
                state=processor.set_image(image)
                result=processor.set_text_prompt(state=state,prompt=query_override or query)
            masks=result["masks"]
            if not len(masks):return np.zeros(rgb.shape[:2],bool)
            return masks.reshape(-1,image.height,image.width).bool().any(dim=0).cpu().numpy()
        return predict
    from transformers import Sam3Model, Sam3Processor
    model=Sam3Model.from_pretrained(str(folder),local_files_only=True,use_safetensors=True,trust_remote_code=False).to("cuda").eval()
    processor=Sam3Processor.from_pretrained(str(folder),local_files_only=True,trust_remote_code=False)
    @torch.inference_mode()
    def predict(rgb, query_override=None):
        image=Image.fromarray(rgb)
        inputs=processor(images=image,text=query_override or query,return_tensors="pt").to(model.device)
        outputs=model(**inputs)
        result=processor.post_process_instance_segmentation(
            outputs,threshold=confidence,mask_threshold=.5,
            target_sizes=[(image.height,image.width)])[0]
        masks=result["masks"]
        if not len(masks):return np.zeros(rgb.shape[:2],bool)
        return masks.reshape(-1,image.height,image.width).bool().any(dim=0).cpu().numpy()
    return predict


def run(folder,model_dir):
    task=json.loads((folder/"task.json").read_text(encoding="utf-8"))
    def status(msg):
        (folder/"progress.txt").write_text(msg,encoding="utf-8")
    status("Загрузка SAM 3")
    queries=task.get("queries")
    query=task.get("query") or (queries[0] if queries else "")
    if not query.strip() or len(query)>120:raise ValueError("Check prompt")
    predict=local_predictor(model_dir,query,float(task["confidence"]))
    with np.load(folder/"input.npz",allow_pickle=False) as data:
        n=int(task['n']);views=int(task['views'])
        if queries is None:
            score,seen=aggregate(data["xyz"],data["tri"],data["owner"],n,views,predict,
                        lambda i:status(f"Ракурс {i} из {views}"))
        else:
            if not 1<=len(queries)<=32 or any(not isinstance(q,str) or not 1<=len(q)<=120 for q in queries):raise ValueError("Invalid prompts")
            xyz,tri,owner=data["xyz"],data["tri"],data["owner"]
            rgb=data["rgb"] if "rgb" in data else None
            score=np.zeros((len(queries),n),np.float32);seen=np.zeros(n,np.float32)
            for i,rot in enumerate(cameras(views)):
                status(f"Ракурс {i+1}/{views}")
                image,ids=render(xyz,tri,owner,rot,896,rgb)
                valid=ids>=0
                seen+=np.bincount(ids[valid],minlength=n).astype(np.float32)
                for k,query in enumerate(queries):
                    status(f"{i+1}/{views} · {k+1}/{len(queries)} · {query}")
                    mask=np.asarray(predict(image,query),bool)
                    if mask.shape!=ids.shape:raise ValueError("Invalid mask shape")
                    score[k]+=np.bincount(ids[valid&mask],minlength=n).astype(np.float32)
            score/=np.maximum(seen,1)[None,:]
    np.savez(folder/"result.npz",score=score,seen=seen)


if __name__=="__main__":
    folder=Path(sys.argv[1])
    try:run(folder,Path(sys.argv[2]))
    except Exception as exc:
        import traceback
        (folder/"error.txt").write_text(f"{type(exc).__name__} · {exc}"[:700],encoding="utf-8")
        traceback.print_exc()
        sys.exit(1)
