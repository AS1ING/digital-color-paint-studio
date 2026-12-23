# SPDX-License-Identifier: GPL-3.0-or-later
"""Straight lasso paths. All coordinates are in pixels of the invoking region."""
from math import hypot, copysign

SHAPES = (
    ('FREE', 'От руки', 'Зажмите ЛКМ и обведите область. Короткий клик начинает прямой контур по точкам.'),
    ('POLY', 'Кривые', 'Клик — узел, ЛКМ с протяжкой — касательная Безье. Enter замыкает, второй Enter красит.'),
    ('BOX', 'Рамка', 'Протяните рамку между противоположными углами или задайте их двумя кликами.'),
    ('STRIP', 'Полоса', 'Два клика задают край под любым углом, третий определяет сторону и ширину полосы.'),
)
NAMES = {code: name for code, name, _ in SHAPES}
HINTS = {
    'FREE': 'ЛКМ обвести. Shift+1–4 ограничивает исходный цвет. Enter применяет.',
    'POLY': 'Клик — угол, протяжка ЛКМ — плавная кривая Безье. Enter замыкает, второй Enter красит.',
    'BOX': 'Протяните рамку по диагонали или укажите два противоположных угла. Enter применяет цвет.',
    'STRIP': 'Первый и второй клики задают край. Третий задаёт сторону и ширину полосы. Enter применяет цвет.',
}
PENS = {'FREE': 'free', 'POLY': 'bezier', 'BOX': 'box', 'STRIP': 'strip'}


def distance(a, b):
    return hypot(b[0]-a[0], b[1]-a[1])


def constrain(a, cursor, axis='', snap=False):
    """Project onto the closest of four undirected lines, without angle roundoff."""
    x0, y0 = a
    x, y = cursor
    if axis == 'X':
        return x, y0
    if axis == 'Y':
        return x0, y
    if not snap:
        return cursor
    dx, dy = x-x0, y-y0
    u, v = abs(dx), abs(dy)
    if v <= .4142135623730951*u:  # tan(pi/8)
        return x, y0
    if u <= .4142135623730951*v:
        return x0, y
    d = .5*(u+v)
    return x0+copysign(d, dx), y0+copysign(d, dy)


def rectangle(a, c):
    return [a, (c[0], a[1]), c, (a[0], c[1])]


def strip(a, b, point):
    """The third click lies on the parallel edge. Its along-edge position is irrelevant."""
    dx, dy = b[0]-a[0], b[1]-a[1]
    d2 = dx*dx+dy*dy
    if d2 == 0:
        return []
    t = ((point[1]-a[1])*dx-(point[0]-a[0])*dy)/d2
    ex, ey = -dy*t, dx*t
    return [a, b, (b[0]+ex, b[1]+ey), (a[0]+ex, a[1]+ey)]


def has_area(path):
    if len(path) < 3:
        return False
    x0, y0 = path[0]
    x1, y1 = max(path, key=lambda p: (p[0]-x0)**2 + (p[1]-y0)**2)
    dx, dy = x1-x0, y1-y0
    return any(abs(dx*(y-y0)-dy*(x-x0)) > 1e-6 for x, y in path)


def dashes(a, b, scale):
    n = max(1, int(distance(a, b)/(9.*scale)))
    dx, dy = (b[0]-a[0])/n, (b[1]-a[1])/n
    return [(a[0]+dx*(i+j), a[1]+dy*(i+j)) for i in range(n) for j in (0., .52)]

def bezier_path(nodes, handles, closed=True, tolerance=.35):
    """Cubic Bezier segments with mirrored incoming/outgoing control handles.
    Adaptive de Casteljau subdivision uses a pixel flatness bound; clicking without
    dragging gives a corner. Returned contour does not repeat the closing vertex.
    """
    if not nodes:
        return []
    def mid(a,b):
        return ((a[0]+b[0])*.5,(a[1]+b[1])*.5)
    def flat(a,b,c,d):
        # Distance to the endpoint segment (not only the supporting infinite line).
        dx,dy=d[0]-a[0],d[1]-a[1]
        l2=dx*dx+dy*dy
        def dist(p):
            t=max(0.,min(1.,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/l2)) if l2>1.e-20 else 0.
            return hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)
        return max(dist(b),dist(c))<=tolerance
    pts=[nodes[0]]
    def curve(a,b,c,d,depth=0):
        if depth>=11 or flat(a,b,c,d):
            if distance(pts[-1],d)>1.e-7:
                pts.append(d)
            return
        ab,bc,cd=mid(a,b),mid(b,c),mid(c,d)
        abc,bcd=mid(ab,bc),mid(bc,cd)
        q=mid(abc,bcd)
        curve(a,ab,abc,q,depth+1)
        curve(q,bcd,cd,d,depth+1)
    n=len(nodes)
    for i in range(n if closed and n>1 else n-1):
        j=(i+1)%n
        a,d=nodes[i],nodes[j]
        u,v=handles[i],handles[j]
        curve(a,(a[0]+u[0],a[1]+u[1]),(d[0]-v[0],d[1]-v[1]),d)
    if closed and len(pts)>1 and distance(pts[-1],pts[0])<1.e-7:
        pts.pop()
    return pts
