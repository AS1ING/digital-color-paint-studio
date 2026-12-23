# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-destructive, bounded, live viewport feedback for volume painting.

No temporary scene objects or material assignments are made. The draw batch
is rebuilt only after the cutter/target changes; exact final paint is unchanged.
"""
import math
import time
import numpy as np
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from bpy.app.handlers import persistent
from . import mesh_engine as m, quick_paint as q, lasso_paint as l

MAX_CONVEX_TRIS=300_000
MAX_GENERAL_TRIS=22_000
MAX_SHELL_TRIS=120_000
_EMPTY=np.empty((0,3),np.float32)
_state={}
_handle=None
_dirty=True
_last_target={}
_GEOM_DIRTY=set()

def workable(ctx,obj):
    try:
        return bool(q.is_workable(obj) and obj.name in ctx.view_layer.objects and
                    obj.visible_get(view_layer=ctx.view_layer) and not obj.hide_get())
    except (AttributeError,RuntimeError,ReferenceError):return False

def target(ctx):
    """Prefer the active model; never guess between multiple visible models."""
    p=ctx.scene.u1cs_props
    act=ctx.active_object
    if workable(ctx,act):return act
    selected=[o for o in getattr(ctx,"selected_objects",()) if workable(ctx,o)]
    if len(selected)==1:return selected[0]
    if len(selected)>1:return None
    explicit=p.volume_target_object
    if workable(ctx,explicit):return explicit
    last=_last_target.get(ctx.scene.as_pointer())
    if last:
        old=ctx.view_layer.objects.get(last)
        if workable(ctx,old):return old
    visible=[o for o in ctx.view_layer.objects if workable(ctx,o)]
    return visible[0] if len(visible)==1 else None

def remember(ctx,obj):
    if workable(ctx,obj):
        _last_target[ctx.scene.as_pointer()]=obj.name
        return obj
    return None

def color(p,mask):
    """Display RGB from the head, not the selected object / material color."""
    from . import volume_paint,presets
    i=volume_paint.mask_head(mask)
    rgb=tuple(p.get_slot(i)['color']) if 1<=i<=4 else (.8,.4,.1)
    # The built-in screen-space overlay shader expects display RGB. Match the
    # palette chips rather than rendering a dark linear RGB value as sRGB.
    h=presets.rgb_to_hex(rgb,from_linear=True).lstrip('#')
    return tuple(int(h[j:j+2],16)/255. for j in (0,2,4))

def _points(x,mat):
    mat=np.asarray(mat,np.float64)
    return np.asarray(x,np.float64)@mat[:3,:3].T+mat[:3,3]

def _matrix_key(obj):
    return tuple(round(float(x),10) for row in obj.matrix_world for x in row)

def _objkey(obj):
    data=obj.data
    return (obj.as_pointer(),data.as_pointer(),len(data.vertices) if obj.type=='MESH' else 0,
            len(data.polygons) if obj.type=='MESH' else 0)

def _snap_target(obj):
    obj.data.calc_loop_triangles()
    x,t,_=l._tri_geometry(obj.data)
    lo=np.empty((len(t),3),np.float32);hi=np.empty_like(lo)
    for i in range(0,len(t),131072):
        a=x[t[i:i+131072]]
        lo[i:i+len(a)]=a.min(1);hi[i:i+len(a)]=a.max(1)
    return x,t,lo,hi

def _boundary_segments(x,tri,creases=False):
    """Boundary of selected surface, or strong creases of a cutter."""
    if not len(tri):return _EMPTY
    edges=np.vstack((tri[:,[0,1]],tri[:,[1,2]],tri[:,[2,0]]))
    edges=np.sort(edges,axis=1)
    order=np.lexsort((edges[:,1],edges[:,0]))
    e=edges[order]
    start=np.r_[True,np.any(e[1:]!=e[:-1],axis=1)]
    first=np.flatnonzero(start);cnt=np.diff(np.r_[first,len(e)])
    keep=cnt==1
    if creases:
        a=x[tri];n=np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0])
        n/=np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1.e-20)
        pairs=np.flatnonzero(cnt==2)
        i=first[pairs]
        keep[pairs]=np.einsum('ij,ij->i',n[order[i]%len(tri)],n[order[i+1]%len(tri)])<.94
    selected=e[first[keep]]
    return np.ascontiguousarray(x[selected].reshape(-1,3),np.float32)

def _snap_mask(ctx,mask):
    from . import volume_paint
    # Validation/normalization of the exact cutter; cached in its local frame
    # so dragging, rotating or scaling does not rebuild the mask topology.
    world,tri=volume_paint.mask_geometry(ctx,mask)
    local=_points(world,mask.matrix_world.inverted())
    stride=max(1,math.ceil(len(tri)/MAX_SHELL_TRIS))
    shell=np.asarray(local[tri[::stride]].reshape(-1,3),np.float32)
    outline=_boundary_segments(local,tri,True) if len(tri)<=100000 else _EMPTY
    return local,tri,shell,outline

def convex_planes(x,t):
    """Return small convex half-space set or None for complex/nonconvex cutters."""
    if len(t)>256 or len(x)>256:return None
    center=(x.max(0)+x.min(0))*.5
    scale=max(float(np.ptp(x,axis=0).max()),1.e-12)
    z=(x-center)/scale
    a=z[t]
    n=np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0])
    length=np.linalg.norm(n,axis=1)
    if np.any(length<=1.e-12):return None
    n/=length[:,None]
    d=np.einsum('ij,ij->i',n,a[:,0])
    # Consistent orientation can be inside or outside.
    if np.sum(np.einsum('ij,ij->i',a[:,0],np.cross(a[:,1],a[:,2])))<0:
        n=-n;d=-d
    planes=np.unique(np.round(np.column_stack((n,d)),7),axis=0)
    if len(planes)>40 or np.any(z@planes[:,:3].T-planes[:,3]>2.e-6):return None
    return center,scale,planes

def clip_triangles(a,planes):
    """Vectorized Sutherland-Hodgman in triangle form, preserves cut contour."""
    for norm in planes:
        if not len(a):break
        d=a@norm[:3]-norm[3]
        inside=d<=2.e-7
        num=inside.sum(1)
        result=[a[num==3]]
        for k in (1,2):
            pos=np.flatnonzero(num==k)
            if not len(pos):continue
            solo=np.argmax(inside[pos] if k==1 else ~inside[pos],axis=1)
            rot=(solo[:,None]+np.arange(3))%3
            b=a[pos[:,None],rot];v=d[pos[:,None],rot]
            # q0 is the lone inside vertex or the lone outside vertex.
            t1=np.divide(v[:,0],v[:,0]-v[:,1],out=np.zeros(len(v)),where=np.abs(v[:,0]-v[:,1])>1.e-15)
            t2=np.divide(v[:,0],v[:,0]-v[:,2],out=np.zeros(len(v)),where=np.abs(v[:,0]-v[:,2])>1.e-15)
            p=b[:,0]+np.clip(t1,0.,1.)[:,None]*(b[:,1]-b[:,0])
            r=b[:,0]+np.clip(t2,0.,1.)[:,None]*(b[:,2]-b[:,0])
            if k==1:result.append(np.stack((b[:,0],p,r),axis=1))
            else:
                result.extend((np.stack((p,b[:,1],b[:,2]),axis=1),np.stack((p,b[:,2],r),axis=1)))
        a=np.concatenate(result,axis=0)
    return a

def preview_geometry(geo,mx,mt,exact=True):
    """Surface intersection preview. True triangle clipping for small convex
    cutters; sampled centroid estimate for arbitrary shapes. Never used as
    the final paint plan. All positions are in target local coordinates."""
    from .volume_paint import Volume
    x,t,lo,hi=geo
    boxlo=mx.min(0);boxhi=mx.max(0)
    tol=max(float(np.ptp(mx,axis=0).max())*2.e-7,1.e-9)
    ids=np.flatnonzero((lo[:,0]<=boxhi[0]+tol)&(hi[:,0]>=boxlo[0]-tol)&
                       (lo[:,1]<=boxhi[1]+tol)&(hi[:,1]>=boxlo[1]-tol)&
                       (lo[:,2]<=boxhi[2]+tol)&(hi[:,2]>=boxlo[2]-tol))
    if not len(ids):return _EMPTY,_EMPTY,False,0
    convex=convex_planes(mx,mt)
    limit=MAX_CONVEX_TRIS if convex is not None else MAX_GENERAL_TRIS
    sampled=len(ids)>limit
    if sampled:ids=ids[::math.ceil(len(ids)/limit)]
    if convex is None:
        vol=Volume(mx,mt)
        a=x[t[ids]].astype(np.float64)
        hit=vol.contains(vol.coordinates(a.mean(1)))
        out=np.ascontiguousarray(a[hit].reshape(-1,3),np.float32)
        border=_boundary_segments(x,t[ids[hit]]) if not sampled else _EMPTY
        return out,border,True,int(hit.sum())
    center,scale,planes=convex
    if not exact:
        # Whole-face painting mode: show the centroids' assigned triangles.
        a=x[t[ids]].astype(np.float64)
        hit=np.ones(len(a),bool)
        z=(a.mean(1)-center)/scale
        for plane in planes:hit&=z@plane[:3]<=plane[3]+2.e-7
        out=np.ascontiguousarray(a[hit].reshape(-1,3),np.float32)
        border=_boundary_segments(x,t[ids[hit]]) if not sampled else _EMPTY
        return out,border,True,int(hit.sum())
    fills=[];lines=[];hit_count=0
    for start in range(0,len(ids),16384):
        a=(x[t[ids[start:start+16384]]].astype(np.float64)-center)/scale
        a=clip_triangles(a,planes)
        if not len(a):continue
        # Drop zero-area children when a plane lands exactly on an edge.
        area=np.linalg.norm(np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0]),axis=1)
        a=a[area>1.e-14]
        if not len(a):continue
        hit_count+=len(a)
        fills.append(np.asarray((a*scale+center).reshape(-1,3),np.float32))
        for plane in planes:
            on=np.abs(a@plane[:3]-plane[3])<=1.e-6
            # Ignore coplanar target faces, not a cut through those faces.
            coplanar=on.all(1)
            for i,j in ((0,1),(1,2),(2,0)):
                keep=on[:,i]&on[:,j]&~coplanar
                if keep.any():
                    lines.append(np.asarray((a[keep][:,[i,j]]*scale+center).reshape(-1,3),np.float32))
    pos=np.concatenate(fills) if fills else _EMPTY
    edges=np.concatenate(lines) if lines else _EMPTY
    if len(edges)>250000:edges=edges.reshape(-1,2,3)[::math.ceil(len(edges)/250000)].reshape(-1,3)
    return pos,edges,sampled,hit_count

def _redraw():
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type=='VIEW_3D':a.tag_redraw()
    except (AttributeError,ReferenceError):pass

def reset(*_):
    global _dirty
    _state.clear();_GEOM_DIRTY.clear();_last_target.clear();_dirty=True
    _redraw()

@persistent
def _changed(scene,dg):
    # No calculation or GPU operations inside the depsgraph callback.
    for u in dg.updates:
        if not u.is_updated_geometry:continue
        try:
            original=u.id.original
            if isinstance(original,(bpy.types.Object,bpy.types.Mesh,bpy.types.Curve,bpy.types.MetaBall)):
                _GEOM_DIRTY.add(original.as_pointer())
        except (AttributeError,ReferenceError):pass

def _needs_geom(obj,key):
    return key!=_objkey(obj) or obj.as_pointer() in _GEOM_DIRTY or obj.data.as_pointer() in _GEOM_DIRTY

def _tick():
    global _dirty
    from . import volume_paint
    ctx=bpy.context
    try:
        if not ctx.scene or not hasattr(ctx.scene,'u1cs_props') or not ctx.view_layer:return .5
        p=ctx.scene.u1cs_props
        if getattr(ctx,'mode','OBJECT')!='OBJECT':
            if _state:_state.clear();_redraw()
            _GEOM_DIRTY.clear();return .35
        act=ctx.active_object
        if workable(ctx,act):remember(ctx,act)
        mk=volume_paint.active_mask(ctx)
        if not p.volume_live_preview or p.active_tab!='EDIT' or not mk or mk.hide_get() or not mk.visible_get(view_layer=ctx.view_layer):
            if _state:_state.clear();_redraw()
            _GEOM_DIRTY.clear();return .35
        ob=target(ctx)
        if not (act==mk or act==ob):
            if _state:_state.clear();_redraw()
            _GEOM_DIRTY.clear();return .35
        if not q.idle(ctx):return .25
        key=(ctx.scene.as_pointer(),ctx.view_layer.name,mk.as_pointer(),ob.as_pointer() if ob else 0)
        if key!=_state.get('key'):
            _state.clear();_state.update(key=key,status='Расчёт пересечения…');_dirty=True
        mask_changed=_needs_geom(mk,_state.get('mkkey'))
        target_changed=ob is not None and _needs_geom(ob,_state.get('obkey'))
        if mask_changed:
            _state.update(mkkey=_objkey(mk),mkgeo=_snap_mask(ctx,mk),shell_batch=None,shell_lines=None)
            _dirty=True
        if target_changed:
            _state.update(obkey=_objkey(ob),geo=_snap_target(ob))
            _dirty=True
        _GEOM_DIRTY.clear()
        if not ob:
            _state.update(status='Выберите целевую модель',positions=_EMPTY,edges=_EMPTY,region_batch=None,line_batch=None)
            _redraw();return .35
        pose=(_matrix_key(mk),_matrix_key(ob))
        if pose!=_state.get('pose'):
            _state['pose']=pose;_state['changed_at']=time.monotonic();_dirty=True
            _state.update(status='Обновление пересечения…',region_batch=None,line_batch=None,positions=_EMPTY,edges=_EMPTY)
            _redraw()
        exact=p.volume_paint_mode!='SURFACE' or bool(p.edit_exact_edge)
        if _state.get('exact')!=exact:
            _state['exact']=exact;_dirty=True
        if _dirty and time.monotonic()-_state.get('changed_at',0)>.13:
            maskx,mt,_,_=_state['mkgeo']
            mx=_points(maskx,ob.matrix_world.inverted()@mk.matrix_world)
            pos,edges,approx,number=preview_geometry(_state['geo'],mx,mt,exact)
            status=("Приближённый контур" if approx else "Пересечение поверхности") if len(pos) else "Нет видимой зоны пересечения"
            if p.volume_paint_mode!='SURFACE':status+=" · точный объём при проверке"
            _state.update(status=status,positions=pos,edges=edges,approx=approx,region_batch=None,line_batch=None,region_pose=pose)
            _dirty=False;_redraw()
        # RGB and opacity update without recomputing the region.
        tint=(color(p,mk),float(p.volume_preview_opacity),bool(p.volume_preview_xray),p.volume_paint_mode)
        if tint!=_state.get('tint'):
            _state['tint']=tint
            if 'region_pose' in _state and not _dirty:
                msg=('Приближённый контур' if _state.get('approx') else 'Пересечение поверхности') if len(_state.get('positions',_EMPTY)) else 'Нет видимой зоны пересечения'
                _state['status']=msg+(' · точный объём при проверке' if p.volume_paint_mode!='SURFACE' else '')
            _redraw()
        return .18 if _dirty else .26
    except (ValueError,RuntimeError,ReferenceError,MemoryError,AttributeError,np.linalg.LinAlgError) as exc:
        _state.update(status='Предпросмотр недоступен: '+str(exc),positions=_EMPTY,edges=_EMPTY,region_batch=None,line_batch=None)
        _dirty=False;_GEOM_DIRTY.clear();_redraw()
        return .7

def status(ctx):
    try:
        key=_state.get('key')
        return _state.get('status','') if key and key[:2]==(ctx.scene.as_pointer(),ctx.view_layer.name) else ''
    except (ReferenceError,AttributeError):return ''

def _draw():
    from . import volume_paint
    ctx=bpy.context
    try:
        p=ctx.scene.u1cs_props
        if not p.volume_live_preview or p.active_tab!='EDIT' or ctx.mode!='OBJECT':return
        if m.is_modal_tool_active() and m.ACTIVE_MODAL_TOOL['id']!='volume':return
        mk=volume_paint.active_mask(ctx);ob=target(ctx);act=ctx.active_object
        if not mk or mk.hide_get() or not (act==mk or act==ob):return
        if _state.get('key')!=(ctx.scene.as_pointer(),ctx.view_layer.name,mk.as_pointer(),ob.as_pointer() if ob else 0):return
        if 'mkgeo' not in _state:return
        rgb=color(p,mk)
        shader=_state.get('shader')
        if shader is None:
            shader=gpu.shader.from_builtin('UNIFORM_COLOR');_state['shader']=shader
        saved=gpu.state.blend_get(),gpu.state.depth_test_get(),gpu.state.depth_mask_get(),gpu.state.line_width_get()
        try:
            gpu.state.blend_set('ALPHA');gpu.state.depth_mask_set(False)
            def draw_batch(batch,col,obj,depth='LESS_EQUAL',bias=False):
                if batch is None:return
                gpu.state.depth_test_set(depth)
                with gpu.matrix.push_pop(),gpu.matrix.push_pop_projection():
                    gpu.matrix.multiply_matrix(obj.matrix_world)
                    if bias:
                        pr=gpu.matrix.get_projection_matrix().copy();pr[2]=pr[2]-pr[3]*.0000015;gpu.matrix.load_projection_matrix(pr)
                    shader.bind();shader.uniform_float('color',col);batch.draw(shader)
            # Translucent cutter itself: visible even behind the mesh, never
            # assigned as a printable material and never hidden by shading mode.
            if _state.get('shell_batch') is None:
                _state['shell_batch']=batch_for_shader(shader,'TRIS',{'pos':_state['mkgeo'][2]})
            shell=_state['shell_batch'];alpha=float(p.volume_preview_opacity)
            draw_batch(shell,(*rgb,alpha*.42),mk,'NONE' if p.volume_preview_xray else 'LESS_EQUAL')
            draw_batch(shell,(*rgb,alpha*.7),mk,'LESS_EQUAL')
            outline=_state['mkgeo'][3]
            if len(outline):
                if _state.get('shell_lines') is None:_state['shell_lines']=batch_for_shader(shader,'LINES',{'pos':outline})
                depth='NONE' if p.volume_preview_xray else 'LESS_EQUAL'
                lum=.2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2]
                halo=(.02,.02,.02,.78) if lum>.55 else (.97,.97,.97,.75)
                gpu.state.line_width_set(2.6);draw_batch(_state['shell_lines'],halo,mk,depth,True)
                gpu.state.line_width_set(1.3);draw_batch(_state['shell_lines'],(*rgb,.94),mk,depth,True)
            # Avoid displaying stale highlights while the cutter is moving.
            if not ob or _state.get('region_pose')!=(_matrix_key(mk),_matrix_key(ob)) or not q.idle(ctx):return
            pos=_state.get('positions',_EMPTY);edges=_state.get('edges',_EMPTY)
            if len(pos):
                if _state.get('region_batch') is None:_state['region_batch']=batch_for_shader(shader,'TRIS',{'pos':pos})
                batch=_state['region_batch']
                if p.volume_preview_xray:draw_batch(batch,(*rgb,.26),ob,'NONE')
                draw_batch(batch,(*rgb,.82),ob,'LESS_EQUAL',True)
            if len(edges):
                if _state.get('line_batch') is None:_state['line_batch']=batch_for_shader(shader,'LINES',{'pos':edges})
                lum=.2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2]
                # Always readable for white and black filaments. Thin contrast
                # halo then assigned color stroke, including hidden contours.
                contrast=(.04,.04,.05,.97) if lum>.55 else (.98,.98,.98,.97)
                depth='NONE' if p.volume_preview_xray else 'LESS_EQUAL'
                gpu.state.line_width_set(3.0);draw_batch(_state['line_batch'],contrast,ob,depth,True)
                gpu.state.line_width_set(1.3);draw_batch(_state['line_batch'],(*rgb,1.),ob,depth,True)
        finally:
            gpu.state.blend_set(saved[0]);gpu.state.depth_test_set(saved[1]);gpu.state.depth_mask_set(saved[2]);gpu.state.line_width_set(saved[3])
    except (AttributeError,ReferenceError,RuntimeError,ValueError,MemoryError):return

def register():
    global _handle
    if bpy.app.background:return
    if _handle is None:_handle=bpy.types.SpaceView3D.draw_handler_add(_draw,(),'WINDOW','POST_VIEW')
    if not bpy.app.timers.is_registered(_tick):bpy.app.timers.register(_tick,first_interval=.25,persistent=True)
    if _changed not in bpy.app.handlers.depsgraph_update_post:bpy.app.handlers.depsgraph_update_post.append(_changed)

def unregister():
    global _handle
    if _handle is not None:
        try:bpy.types.SpaceView3D.draw_handler_remove(_handle,'WINDOW')
        except (ValueError,ReferenceError):pass
        _handle=None
    if bpy.app.timers.is_registered(_tick):bpy.app.timers.unregister(_tick)
    if _changed in bpy.app.handlers.depsgraph_update_post:bpy.app.handlers.depsgraph_update_post.remove(_changed)
    reset()
