# SPDX-License-Identifier: GPL-3.0-or-later
"""Subpixel brush contours. Solve the 2D union once per stroke, not on every mouse move."""
import math
import numpy as np
from mathutils.geometry import convex_hull_2d, delaunay_2d_cdt


def simplify(path, error=.4):
    a = np.asarray(path, np.float64).reshape(-1, 2)
    if len(a) < 2:
        return a
    a = a[np.r_[True, (np.diff(a, axis=0)**2).sum(1) > 1.e-9]]
    if len(a) < 3:
        return a
    keep = np.zeros(len(a), bool)
    keep[[0, -1]] = True
    pairs = [(0, len(a)-1)]
    while pairs:
        i, j = pairs.pop()
        if j <= i+1:
            continue
        v, pts = a[j]-a[i], a[i+1:j]-a[i]
        t = np.clip((pts@v) / max(float(v@v), 1.e-30), 0., 1.)
        delta = pts - t[:, None]*v
        distance = np.einsum('ij,ij->i', delta, delta)
        k = int(distance.argmax())
        if distance[k] > error**2:
            mid = i+1+k
            keep[mid] = True
            pairs.extend(((i, mid), (mid, j)))
    return a[keep]


def disc(radius):
    # Sagitta smaller than 0.16 screen pixels, with cardinal points included.
    n = 4*max(4, math.ceil(math.pi/(4*math.acos(1.-.16/max(radius, 1.)))))
    angles = np.arange(n)*math.tau/n
    return np.column_stack((np.cos(angles), np.sin(angles)))*radius


def ccw(v, ids):
    p = v[ids]
    q = np.roll(p, -1, axis=0)
    return ids if np.sum(p[:, 0]*q[:, 1]-q[:, 0]*p[:, 1]) > 0 else ids[::-1]


def boundary(path, radius):
    """The union of swept discs includes self-overlap once and leaves unpainted holes."""
    line = simplify(path, min(.42, radius*.08))
    off = disc(radius)
    n = len(off)
    verts = (line[:, None, :]+off).reshape(-1, 2)
    if len(line) == 1:
        return np.stack((np.roll(verts, 1, 0), verts), 1)
    points = verts.tolist()
    polys = []
    for i in range(len(line)-1):
        ids = convex_hull_2d(points[i*n:(i+2)*n])
        polys.append(ccw(verts, [int(k)+i*n for k in ids]))
    if len(polys) == 1:
        p = verts[polys[0]]
        return np.stack((np.roll(p, 1, 0), p), 1)
    raw, _, triangles, _, _, sources = delaunay_2d_cdt(points, [], polys, 1, .0003, True)
    border = set()
    for tri, src in zip(triangles, sources):
        if not src:
            continue
        for i, b in enumerate(tri):
            a = tri[i-1]
            edge = (min(a,b), max(a,b))
            if edge in border:
                border.remove(edge)
            else:
                border.add(edge)
    if not border:
        raise ValueError("Уточните траекторию кисти")
    return np.asarray(raw, np.float64)[np.asarray(sorted(border), np.int32)]


def trail(path, radius):
    """A cheap 2D footprint during drag. Picking is deferred to mouse-up."""
    path = np.asarray(path, np.float32)
    if not len(path):
        return None
    if len(path)>1:
        path = path[np.r_[True, (np.diff(path,axis=0)**2).sum(1) > .0001]]
    # Only the outside of each bend needs an arc. Filling a full disc at every
    # pointer sample would obscure the surface at low mouse speed.
    if len(path)==1:
        q = path+disc(radius)
        mid = np.broadcast_to(path,q.shape)
        return np.ascontiguousarray(np.stack((mid,q,np.roll(q,1,axis=0)),1).reshape(-1,2),np.float32)
    d = np.diff(path, axis=0)
    normal = np.column_stack((-d[:, 1],d[:, 0])) * (radius/np.linalg.norm(d,axis=1))[:, None]
    a, b = path[:-1], path[1:]
    band = np.stack((a-normal, b-normal, b+normal, a-normal, b+normal, a+normal), axis=1)
    angle = np.arctan2(d[:,1],d[:,0])
    turn = (np.diff(angle)+math.pi)%math.tau-math.pi
    start = np.r_[angle[0]+math.pi/2, angle[:-1]-np.sign(turn)*math.pi/2, angle[-1]-math.pi/2]
    arc = np.r_[math.pi,turn,math.pi]
    n = np.ceil(np.abs(arc)*len(disc(radius))/math.tau).astype(int)
    ids = np.repeat(np.arange(len(path)),n)
    i = np.arange(len(ids)) - np.repeat(np.cumsum(n)-n,n)
    step = arc[ids]/n[ids]
    u = start[ids]+i*step
    q=path[ids]
    def points(t):
        return q+radius*np.column_stack((np.cos(t),np.sin(t)))
    fan = np.stack((q,points(u),points(u+step)),1).reshape(-1,2)
    return np.ascontiguousarray(np.vstack((band.reshape(-1,2),fan)),np.float32)


def knife_outline(path, size, straight=False, reach=None):
    """Close the stroke far outside the chosen region. The closing edges never cross it."""
    line = simplify(path, .5)
    if len(line) < 2:
        raise ValueError("Проведите линию поперёк сегмента")
    if len(line) >= 4 and np.linalg.norm(line[-1]-line[0]) <= 5. and not straight:
        return line[:-1]
    if straight:
        line = line[[0,-1]]
    delta = line[-1]-line[0]
    dist = np.linalg.norm(delta)
    if dist < 2:
        raise ValueError("Увеличьте длину разреза")
    u = delta / dist
    v = np.array((-u[1],u[0]))
    length = max(float(reach or 0.), 4.*np.linalg.norm(size))
    a, b = line[0]-length*u, line[-1]+length*u
    return np.vstack((a, line, b, b+v*length, a+v*length))
