# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np

def cameras(count):
    # First view matches the user's current viewing direction. Preserve its
    # vertical axis for the ring, include back and both poles.
    yield np.eye(3)
    if count==1:return
    ring=4 if count==6 else 8
    for i in range(1,ring):
        a=2*np.pi*i/ring
        c,s=np.cos(a),np.sin(a)
        yield np.array([[c,0,-s],[0,1,0],[s,0,c]])
    for side in (-1,1):
        yield np.array([[1.,0,0],[0,0,-side],[0,side,0]])
    if count==14:
        for i in range(4):
            a=np.pi*(.25+.5*i)
            c,s=np.cos(a),np.sin(a)
            elev=(1 if i%2==0 else -1)*np.pi/4
            d,e=np.sin(elev),np.cos(elev)
            yield np.array([[c,0,-s],[-d*s,e,-d*c],[e*s,d,e*c]])


def render(xyz,tri,owner,rotation,size=896,face_rgb=None):
    """Project and rasterize both winding orders, with bounded candidate batches."""
    xyz=xyz@rotation.T
    span=float(np.ptp(xyz[:,:2],axis=0).max())
    if not span>0:raise ValueError("Пустая проекция")
    xyz=(xyz-(xyz.min(0)+xyz.max(0))*.5)*(.91*size/span)
    xyz[:,1]*=-1
    xyz[:,:2]+=(size-1)*.5
    depth=np.full(size*size,-np.inf,np.float64)
    hit=np.full(size*size,-1,np.int32)
    light=np.array([-.36,-.56,.74])
    shade=np.zeros(len(tri),np.float32)
    for start in range(0,len(tri),40000):
        a=xyz[tri[start:start+40000]]
        d=a[:,1]-a[:,0];e=a[:,2]-a[:,0]
        normal=np.cross(d,e)
        det=normal[:,2].copy()
        normal[det<0]*=-1
        normal/=np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),1.e-10)
        shade[start:start+len(a)]=.27+.54*np.maximum(0,normal@light)+.19*normal[:,2]
        low=np.ceil(a[:,:,:2].min(1)).astype(np.int32)
        high=np.floor(a[:,:,:2].max(1)).astype(np.int32)
        dims=np.maximum(0,high-low+1)
        # Restrict long narrow triangles to their covered scan-line spans.
        # This avoids visiting a giant bounding box just for a few pixels.
        rows=dims[:,1].copy()
        rows[(np.abs(det)<1.e-12)|(dims[:,0]==0)]=0
        prefix=np.cumsum(rows,dtype=np.int64)
        for begin in range(0,int(prefix[-1]),160000):
            off=np.arange(begin,min(begin+160000,int(prefix[-1])))
            row_tri=np.searchsorted(prefix,off,side="right")
            ys=high[row_tri,1]+1+off-prefix[row_tri]
            # Three signed linear inequalities in x from barycentric u,v,w.
            ax=a[row_tri,0,0]
            dy=ys-a[row_tri,0,1]
            u0=-dy*e[row_tri,0]/det[row_tri]
            v0=dy*d[row_tri,0]/det[row_tri]
            ux=e[row_tri,1]/det[row_tri]
            vx=-d[row_tri,1]/det[row_tri]
            lo=low[row_tri,0].astype(np.float64)
            hi=high[row_tri,0].astype(np.float64)
            for B,M in ((u0,ux),(v0,vx),(1.-u0-v0,-ux-vx)):
                cut=ax+np.divide(-1.e-8-B,M,out=np.zeros_like(B),where=M!=0)
                lo=np.where(M>0,np.maximum(lo,cut),lo)
                hi=np.where(M<0,np.minimum(hi,cut),hi)
                hi[(M==0)&(B<-1.e-8)]=-1.
            left=np.ceil(np.clip(lo,0,size)).astype(np.int32)
            right=np.floor(np.clip(hi,-1,size-1)).astype(np.int32)
            count=np.maximum(0,right-left+1)
            spans=np.cumsum(count,dtype=np.int64)
            for j in range(0,int(spans[-1]),350000):
                jj=np.arange(j,min(int(spans[-1]),j+350000))
                k=np.searchsorted(spans,jj,side="right")
                ix=right[k]+1+jj-spans[k]
                dx=ix-ax[k];u=u0[k]+ux[k]*dx;v=v0[k]+vx[k]*dx
                face=row_tri[k]
                z=a[face,0,2]+u*d[face,2]+v*e[face,2]
                idp=ix+size*ys[k]
                np.maximum.at(depth,idp,z)
                front=z==depth[idp]
                hit[idp[front]]=face[front]+start
    valid=hit>=0
    img=np.full((size*size,3),244,np.uint8)
    base=np.array([226.,215.,196.]) if face_rgb is None else face_rgb[owner[hit[valid]]]
    img[valid]=(shade[hit[valid],None]*base).clip(0,255).astype(np.uint8)
    ids=np.full(size*size,-1,np.int32)
    ids[valid]=owner[hit[valid]]
    return img.reshape(size,size,3),ids.reshape(size,size)


