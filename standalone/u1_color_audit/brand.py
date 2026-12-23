# SPDX-License-Identifier: GPL-3.0-or-later
"""Geometric АСЪ Orbit mark; vector strokes in the GPU card."""
import math
import blf
import gpu
from gpu_extras.batch import batch_for_shader
from .i18n import language

SPECTRUM = ((.96,.14,.12,1), (1,.45,.10,1), (1,.82,.16,1), (.29,.83,.34,1),
            (.15,.81,.82,1), (.22,.44,1,1), (.64,.24,.93,1))

def _segment(vertices, colors, a, b, weight, color):
    dx,dy=b[0]-a[0],b[1]-a[1]
    d=math.hypot(dx,dy)
    if d < 1e-8: return
    nx,ny=-dy/d*weight/2,dx/d*weight/2
    p=(a[0]+nx,a[1]+ny); q=(a[0]-nx,a[1]-ny)
    r=(b[0]+nx,b[1]+ny); s=(b[0]-nx,b[1]-ny)
    vertices.extend((p,q,r,r,q,s))
    colors.extend([color]*6)

def _path(vertices,colors,points,weight,color):
    for a,b in zip(points,points[1:]):
        _segment(vertices,colors,a,b,weight,color)

def draw(shader,rect,scale,color):
    vertices,colors=[],[]
    x,y,w,h=(v*scale for v in rect)
    m=(h-6*scale)/100
    mx=x+w-153*m-4*scale; my=y+h-3*scale
    def p(a,b): return mx+a*m,my-b*m
    def stroke(points,col): _path(vertices,colors,[p(a,b) for a,b in points],5.572809*m,col)
    # Right-aligned bilingual wordmark, baseline on either side of spectrum.
    rows=('ЦИФРОВАЯ','СТУДИЯ ЦВЕТА') if language()=='RU' else ('DIGITAL COLOR PAINT','STUDIO')
    right=mx-8*scale
    size=15*scale
    avail=right-x-4*scale
    blf.size(0,size)
    width=max(blf.dimensions(0,s)[0] for s in rows)
    if width>avail:
        size*=avail/max(1,width)
        blf.size(0,size)
    widest=max(blf.dimensions(0,s)[0] for s in rows)
    blf.color(0,*color)
    for s,base in zip(rows,(y+h*.61,y+h*.12)):
        blf.position(0,right-blf.dimensions(0,s)[0],base,0); blf.draw(0,s)
    stroke([(0,100),(38.19660113,0),(50,100)],color)
    a0=math.atan2(17.73516368-50,150-111.80339887)
    a1=-2*math.pi-a0
    stroke([(111.80339887+50*math.cos(a0+(a1-a0)*i/48),50+50*math.sin(a0+(a1-a0)*i/48)) for i in range(49)],color)
    # Same horizontal stroke across text and monogram; violet becomes hard sign.
    start=right-widest; end=p(124.21422691,50)[0]; cy=p(0,50)[1]
    n=48
    for i in range(n):
        pos=i/(n-1)*(len(SPECTRUM)-1); j=min(int(pos),len(SPECTRUM)-2); t=pos-j
        c=tuple((1-t)*a+t*b for a,b in zip(SPECTRUM[j],SPECTRUM[j+1]))
        _segment(vertices,colors,(start+(end-start)*i/n,cy),(start+(end-start)*(i+1)/n,cy),5.572809*m,c)
    stroke([(124.21422691,50),(104.86553509,64.05764747)],SPECTRUM[-1])
    stroke([(111.80339887+11.80339887*math.cos(2*math.pi*i/32),73.60679775+11.80339887*math.sin(2*math.pi*i/32)) for i in range(33)],SPECTRUM[-1])
    logo_shader = gpu.shader.from_builtin("SMOOTH_COLOR")
    logo_shader.bind()
    batch_for_shader(logo_shader,'TRIS',{'pos':vertices,'color':colors}).draw(logo_shader)
    shader.bind()
