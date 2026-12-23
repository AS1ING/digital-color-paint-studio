# SPDX-License-Identifier: GPL-3.0-or-later
"""Local connected-component updates for surface editing."""
import numpy as np
from . import mesh_engine as m


def links(mesh):
    return m._uv_links(mesh, bool(mesh.get('u1_join_uv',False)))


def dense(labels):
    _, remap = np.unique(labels,return_inverse=True)
    return remap.reshape(-1).astype(np.int32), int(remap.max()+1) if remap.size else 0


def join_painted(mesh, labels, tools, painted, flags, old=None, connection=None):
    """Join only across a same-tool edge contacted by the current edit.
    Existing deliberate cuts elsewhere are not erased; islands never join by proximity.
    """
    if not painted.any():
        return labels,int(labels.max()+1),flags
    a,b,ea,eb,_ = links(mesh) if connection is None else connection
    join=(labels[a]!=labels[b])&(tools[a]==tools[b])&(painted[a]|painted[b])
    if not join.any():
        return labels,int(labels.max()+1),flags
    n=int(labels.max()+1)
    comp=m._face_components(np.zeros(n,np.uint8),labels[a[join]],labels[b[join]],n)
    result,count=dense(comp[labels])
    before=labels if old is None else old
    # Refresh the relations affected by union, leaving non-segment seams elsewhere.
    diff=(before[a]!=before[b])!=(result[a]!=result[b])
    merged=(labels[a]!=labels[b])&(result[a]==result[b])
    idx=diff|merged
    now=result[a[idx]]!=result[b[idx]]
    flags=flags.copy()
    flags[ea[idx]]=now;flags[eb[idx]]=now
    return result,count,flags


def changed_partition(mesh, old, desired, tools, changed, flags, auto_join=None):
    """Split only affected source/destination regions into connected pieces."""
    a,b,ea,eb,_=connection=links(mesh)
    affected=np.unique(np.r_[old[changed],desired[changed]])
    local=np.isin(desired, affected)
    same=local[a]&local[b]&(desired[a]==desired[b])&(tools[a]==tools[b])
    idx=np.cumsum(local,dtype=np.int32)-1
    nlocal=int(local.sum())
    comp=m._face_components(np.zeros(nlocal,np.uint8),idx[a[same]],idx[b[same]],nlocal)
    result=desired.copy()
    result[local]=int(max(old.max(),desired.max())+1)+comp
    result,count=dense(result)
    flags=flags.copy()
    diff=(old[a]!=old[b])!=(result[a]!=result[b])
    now=result[a[diff]]!=result[b[diff]]
    flags[ea[diff]]=now;flags[eb[diff]]=now
    if auto_join is not None and auto_join.any():
        result,count,flags=join_painted(mesh,result,tools,auto_join,flags,connection=connection)
    return result,count,flags
