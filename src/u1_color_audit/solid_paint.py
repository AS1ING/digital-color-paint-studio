# SPDX-License-Identifier: GPL-3.0-or-later
"""Physical material partition with Blender Exact Boolean and sampled inward SDF.

All calculations use millimetres in a common translated world frame. The source
surface is never remeshed: only the interior offset interface is sampled.
"""
import math
import uuid
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from . import mesh_engine as m, lasso_paint as l, quick_paint as q
from .export_3mf_u1 import _closed_edge_pairs, body_arrays, body_groups, BODY_ID, BODY_HEAD

GROUP='u1cs_solid_group'
HEAD='u1cs_solid_head'
BACKUP='u1cs_volume_backup'
LIMIT_GRID=2_000_000

def signed_volume(x,t):
    a=x[t].astype(np.float64)
    return float(np.einsum('ij,ij->i',a[:,0],np.cross(a[:,1],a[:,2])).sum()/6.)

def validate(x,t,name,empty=False):
    if not len(t):
        if empty:return 0.
        raise ValueError(f"{name}: пустой объём")
    if not np.isfinite(x).all() or not _closed_edge_pairs(t):
        raise ValueError(f"{name}: сетка не замкнута или содержит несогласованные рёбра. Исправьте геометрию")
    a=x[t]
    if np.any(np.linalg.norm(np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0]),axis=1)<1.e-13):
        raise ValueError(f"{name}: вырожденная грань. Слегка сдвиньте маску или исправьте сетку")
    v=signed_volume(x,t)
    if v<=1.e-10:raise ValueError(f"{name}: нулевой объём или обратные нормали")
    return v

def compact(x,t):
    used,inv=np.unique(t.ravel(),return_inverse=True)
    return x[used],inv.reshape(-1,3).astype(np.int32)

def weld(x,t):
    x,t=compact(x,t)
    x,inv=np.unique(x,axis=0,return_inverse=True)
    return x,inv.reshape(-1)[t].astype(np.int32)

# Cube vertex indexing: bits 0,1,2 correspond to z,y,x. Same diagonal on
# shared faces of neighbouring cubes; each tetra is a linear interpolation
# cell, vertices are keyed by endpoints of its global grid edge.
_CORNERS=np.array([(i>>2,(i>>1)&1,i&1) for i in range(8)],np.int32)
_TETS=((0,1,3,7),(0,3,2,7),(0,2,6,7),(0,6,4,7),(0,4,5,7),(0,5,1,7))

def marching(field,origin,h):
    shape=np.array(field.shape,np.int64)
    positive=field>0
    views=[positive[a:a+shape[0]-1,b:b+shape[1]-1,c:c+shape[2]-1] for a,b,c in _CORNERS]
    any_in=np.logical_or.reduce(views);all_in=np.logical_and.reduce(views)
    cells=np.argwhere(any_in & ~all_in)
    if not len(cells):return np.empty((0,3)),np.empty((0,3),np.int32)
    ids=np.ravel_multi_index((cells[:,None,:]+_CORNERS[None,:,:]).reshape(-1,3).T,shape).reshape(-1,8)
    f=field.ravel()
    chunks=[];directions=[]
    for tet in _TETS:
        v=ids[:,tet]
        bits=(f[v]>0).astype(np.int32)@np.array([1,2,4,8],np.int32)
        for code in range(1,15):
            rows=v[bits==code]
            if not len(rows):continue
            ins=[i for i in range(4) if code&(1<<i)]
            outs=[i for i in range(4) if not code&(1<<i)]
            if len(ins)==1:E=[(ins[0],j) for j in outs]; faces=[(0,1,2)]
            elif len(outs)==1:E=[(i,outs[0]) for i in ins];faces=[(0,1,2)]
            else:
                E=[(ins[0],outs[0]),(ins[0],outs[1]),(ins[1],outs[1]),(ins[1],outs[0])]
                faces=[(0,1,2),(0,2,3)]
            edges=np.sort(rows[:,np.array(E)],axis=-1)
            direction=_CORNERS[np.array(tet)[outs]].mean(0)-_CORNERS[np.array(tet)[ins]].mean(0)
            for face in faces:
                chunks.append(edges[:,face,:])
                directions.append(np.broadcast_to(direction,(len(rows),3)))
    edges=np.concatenate(chunks);direction=np.concatenate(directions)
    uni,inv=np.unique(edges.reshape(-1,2),axis=0,return_inverse=True)
    a,b=uni.T
    t=f[a]/(f[a]-f[b])
    pa=np.stack(np.unravel_index(a,shape),1);pb=np.stack(np.unravel_index(b,shape),1)
    x=origin+(pa+(pb-pa)*t[:,None])*h
    tri=inv.reshape(-1,3).astype(np.int32)
    r=x[tri]
    flip=np.einsum('ij,ij->i',np.cross(r[:,1]-r[:,0],r[:,2]-r[:,0]),direction)<0
    tri[flip]=tri[flip][:,[0,2,1]]
    return x,tri

def eroded_core(x,tri,mx,thickness):
    """Sample signed distance only near the mask; cap remote artificial
    boundaries outside its AABB. Max grid step is thickness/4, capped at .25 mm.
    Linear reconstruction is approximate; the original outer skin stays exact.
    """
    h=min(thickness/4.,.25)
    lo=np.maximum(x.min(0),mx.min(0))-h*np.array([3.173,3.319,3.467])
    hi=np.minimum(x.max(0),mx.max(0))+3*h
    if np.any(hi<=lo):return None,h
    shape=np.ceil((hi-lo)/h).astype(int)+1
    count=math.prod(int(i) for i in shape)
    if count>LIMIT_GRID:
        raise ValueError(f"Периметр: требуется {count:,} узлов (лимит {LIMIT_GRID:,}). Увеличьте толщину или используйте меньшую маску")
    bvh=BVHTree.FromPolygons(x.tolist(),tri.tolist(),all_triangles=True,epsilon=0.)
    field=np.full(tuple(shape),-h,dtype=np.float32)
    axes=[lo[i]+np.arange(shape[i])*h for i in range(3)]
    # Scan along longest grid axis. Each ray finds all crossings of the closed
    # source, at a tiny off-grid jitter to avoid a ray exactly on a mesh edge.
    axis=int(np.argmax(shape));other=[i for i in range(3) if i!=axis]
    direction=Vector(tuple(float(i==axis) for i in range(3)))
    start=float(x[:,axis].min()-max(h,1.));end=float(x[:,axis].max()+max(h,1.))
    xs=axes[axis]
    eps=max(2.e-5,h*1.e-4)
    for j in range(1,shape[other[0]]-1):
        for k in range(1,shape[other[1]]-1):
            p=np.zeros(3);p[axis]=start
            p[other[0]]=axes[other[0]][j]+eps*.317
            p[other[1]]=axes[other[1]][k]+eps*.619
            hits=[]
            for _ in range(4096):
                loc,no,idx,dist=bvh.ray_cast(Vector(p),direction,end-p[axis])
                if idx is None:break
                loc_axis=float(loc[axis]);hits.append(loc_axis)
                p[axis]=loc_axis+eps
                if p[axis]>=end:break
            else:raise ValueError("Слишком много пересечений в сетке для периметра")
            if len(hits)%2:
                # A tangent ray may be ambiguous: determine each point by
                # nearest oriented triangle instead of assuming parity.
                ranges=[(1,shape[axis]-1)]
                ambiguous=True
            else:
                ranges=[(max(1,int(np.searchsorted(xs,a,side='right'))),
                         min(shape[axis]-1,int(np.searchsorted(xs,b,side='left'))))
                        for a,b in zip(hits[::2],hits[1::2])]
                ambiguous=False
            for i0,i1 in ranges:
                for i in range(i0,i1):
                    v=np.zeros(3);v[axis]=xs[i];v[other[0]]=axes[other[0]][j];v[other[1]]=axes[other[1]][k]
                    loc,no,idx,dist=bvh.find_nearest(Vector(v))
                    if idx is None:continue
                    sign=-1. if ambiguous and (Vector(v)-loc).dot(no)>0 else 1.
                    pos=[0,0,0];pos[axis]=i;pos[other[0]]=j;pos[other[1]]=k
                    field[tuple(pos)]=sign*dist-thickness
    # Avoid exactly zero grid vertices / collapsed tetrahedra.
    field[np.abs(field)<h*1.e-5]=-h*1.e-5
    if not np.any(field>0):return None,h
    a,b=marching(field,lo,h)
    validate(a,b,"Внутренняя граница периметра")
    return (a,b),h

def _mesh(name,x,t,tools=None,materials=()):
    me=bpy.data.meshes.new(name)
    try:
        # Contiguous arrays avoid building millions of Python vertex tuples.
        me.vertices.add(len(x))
        me.vertices.foreach_set('co',np.ascontiguousarray(x,np.float32).ravel())
        me.loops.add(t.size);me.polygons.add(len(t))
        me.loops.foreach_set('vertex_index',np.ascontiguousarray(t,np.int32).ravel())
        me.polygons.foreach_set('loop_start',np.arange(0,t.size,3,dtype=np.int32))
        me.update(calc_edges=True)
        for mat in materials:me.materials.append(mat)
        if tools is not None:me.polygons.foreach_set('material_index',np.asarray(tools,np.int32)-1)
        return me
    except Exception:
        bpy.data.meshes.remove(me);raise

def _clean_boolean(x,t,tools):
    """Exact Boolean can tessellate an n-gon with three collinear vertices.
    Replace each zero-area triangle and its neighbour across the longest
    edge by two triangles splitting the neighbour at the middle vertex.
    No surface position or nonzero-area material assignment is changed."""
    x,t=weld(x,t)
    good=np.all(t!=np.roll(t,1,axis=1),axis=1)
    t=t[good];tools=tools[good]
    for _ in range(8):
        r=x[t]
        area=np.linalg.norm(np.cross(r[:,1]-r[:,0],r[:,2]-r[:,0]),axis=1)
        bad=np.flatnonzero(area<1.e-13)
        if not len(bad):break
        if len(bad)>2000:break
        # Find neighbours via a vectorized sorted edge table once per pass.
        edges=np.concatenate((t[:,[0,1]],t[:,[1,2]],t[:,[2,0]]))
        n=len(t);size=len(x)+1
        keys=edges.min(1).astype(np.int64)*size+edges.max(1)
        order=np.argsort(keys);sk=keys[order]
        changed=set()
        for fi in bad:
            if int(fi) in changed:continue
            u=t[fi];r=x[u]
            j=int(np.argmax(np.sum((r-np.roll(r,-1,axis=0))**2,axis=1)))
            a,b,c=int(u[j]),int(u[(j+1)%3]),int(u[(j+2)%3])
            key=min(a,b)*size+max(a,b)
            ids=order[np.searchsorted(sk,key,'left'):np.searchsorted(sk,key,'right')]%n
            other=next((int(k) for k in ids if k!=fi),None)
            if other is None or other in changed or area[other]<1.e-13:continue
            v=t[other]
            if not any(v[k]==b and v[(k+1)%3]==a for k in range(3)):continue
            d=next(int(k) for k in v if k not in (a,b))
            if d==c:continue
            t[fi]=(b,c,d);t[other]=(c,a,d);tools[fi]=tools[other]
            changed.update((int(fi),other))
        if not changed:break
    x,t=compact(x,t)
    return x,t,tools

def _boolean(ctx, a, b, operation, materials, tools=None, cut_head=1):
    """Temporary evaluated Exact Boolean. Return triangle arrays and face tools.
    All transient datablocks are removed before the modal preview starts."""
    meshes=[];objects=[]
    try:
        for i,(x,t) in enumerate((a,b)):
            col=tools if i==0 and tools is not None else np.full(len(t),cut_head,np.int32)
            me=_mesh("_U1_bool_tmp",x,t,col,materials);meshes.append(me)
            ob=bpy.data.objects.new("_U1_bool_tmp",me);objects.append(ob)
            ctx.scene.collection.objects.link(ob)
            ob.hide_render=True
        mod=objects[0].modifiers.new("U1 Exact", 'BOOLEAN')
        mod.operation=operation;mod.solver='EXACT';mod.object=objects[1]
        if hasattr(mod,'material_mode'):mod.material_mode='INDEX'
        ctx.view_layer.update()
        ev=objects[0].evaluated_get(ctx.evaluated_depsgraph_get());me=ev.to_mesh()
        try:
            if not len(me.polygons):return np.empty((0,3)),np.empty((0,3),np.int32),np.empty(0,np.int32)
            me.calc_loop_triangles()
            x,t,owner=l._tri_geometry(me)
            mi=np.empty(len(me.polygons),np.int32);me.polygons.foreach_get('material_index',mi)
            result=mi+1 if owner is None else mi[owner]+1
            return _clean_boolean(x.astype(np.float64),t,result)
        finally:ev.to_mesh_clear()
    finally:
        for ob in objects:bpy.data.objects.remove(ob,do_unlink=True)
        for me in meshes:
            if not me.users:bpy.data.meshes.remove(me)

def _source_parts(ctx, obj, separate):
    """Treat a legacy assembly as one badge when unified output is requested."""
    sources=[obj]
    if obj.get(GROUP) and not separate:
        sources.extend(o for o in ctx.scene.objects if o!=obj and o.type=='MESH'
                       and o.get(GROUP)==obj.get(GROUP) and not m.is_service_obj(o))
    if any(not q.is_workable(o) or o.name not in ctx.view_layer.objects for o in sources):
        raise ValueError("Все части значка должны быть редактируемыми без модификаторов")
    return sources

def plan(ctx,obj,mask,target,mode,thickness,mask_geometry):
    p=ctx.scene.u1cs_props
    separate=bool(p.volume_separate_meshes)
    sources=_source_parts(ctx,obj,separate)
    mm=1000.*ctx.scene.unit_settings.scale_length
    if mm<=0:raise ValueError("Неверный масштаб сцены")
    mat=np.array(obj.matrix_world,np.float64)
    if abs(np.linalg.det(mat[:3,:3]))<1.e-15:raise ValueError("Нулевой масштаб модели")
    snapshots=[]
    enabled={s['idx'] for s in p.get_active_slots(False)}
    for ob in sources:
        ob.data.calc_loop_triangles()
        xyz,tri,owner=l._tri_geometry(ob.data)
        om=np.array(ob.matrix_world,np.float64)
        det=np.linalg.det(om[:3,:3])
        if abs(det)<1.e-15:raise ValueError("Нулевой масштаб части")
        world=(xyz.astype(np.float64)@om[:3,:3].T+om[:3,3])*mm
        tools=m.read_mesh_toolheads(ob)
        tools=tools if owner is None else tools[owner]
        if det<0:tri=tri[:,[0,2,1]].copy()
        data=body_arrays(ob.data)
        if data is not None:
            ids,heads=data
            if owner is not None:ids,heads=ids[owner],heads[owner]
            for _,head,ix in body_groups(ids,heads):
                x,t=compact(world,tri[ix])
                snapshots.append((x,t,tools[ix],head))
        else:
            aa=world[tri]
            areas=np.linalg.norm(np.cross(aa[:,1]-aa[:,0],aa[:,2]-aa[:,0]),axis=1)
            dominant=int(np.bincount(tools,weights=areas,minlength=5)[1:].argmax()+1)
            base=int(ob.get(HEAD,dominant)) if p.volume_base_head=="AUTO" or (ob.get(GROUP) and not separate) else int(p.volume_base_head)
            snapshots.append((world,tri,tools,base))
    origin=(np.min([x.min(0) for x,_,_,_ in snapshots],0)+np.max([x.max(0) for x,_,_,_ in snapshots],0))*.5
    parts=[]
    for world,tri,tools,base in snapshots:
        if base not in enabled or not set(np.unique(tools)).issubset(enabled):
            raise ValueError("Назначения модели содержат отключённые головы")
        a,t=weld(world-origin,tri)
        parts.append((a,t,tools,base,validate(a,t,"Модель")))
    mx,mt=mask_geometry(ctx,mask)
    mx=mx*mm-origin
    if signed_volume(mx,mt)<0:mt=mt[:,[0,2,1]]
    validate(mx,mt,"Маска")
    if all(np.any(mx.max(0)<=a.min(0)) or np.any(mx.min(0)>=a.max(0)) for a,_,_,_,_ in parts):
        raise ValueError("Маска не пересекает объём модели")
    materials=[]
    for i in range(1,5):
        ma=bpy.data.materials.new(f"_U1_bool_slot_{i}");materials.append(ma)
    try:
        cutter=(mx,mt);step=None
        va=sum(v for _,_,_,_,v in parts)
        if mode=='PERIMETER':
            # Use the union of all existing material bodies ONLY for calculating
            # distance from the badge's outer shell, not as the print mesh.
            outer=(parts[0][0],parts[0][1])
            for a,t,_,_,_ in parts[1:]:
                ox,ot,_=_boolean(ctx,outer,(a,t),'UNION',materials)
                validate(ox,ot,"Наружная оболочка")
                outer=(ox,ot)
            ov=validate(*outer,"Наружная оболочка")
            if abs(ov-va)>max(1.e-5,va*3.e-5):
                raise ValueError("Объёмы частей пересекаются; невозможно определить наружный периметр")
            core,step=eroded_core(*outer,mx,thickness)
            if core is not None:
                cx,ct,_=_boolean(ctx,cutter,core,'DIFFERENCE',materials)
                if not len(ct):raise ValueError("Маска полностью лежит глубже выбранного периметра")
                validate(cx,ct,"Маска оболочки")
                cutter=(cx,ct)
        lo,hi=cutter[0].min(0),cutter[0].max(0)
        inv=np.linalg.inv(mat)
        def local(v,t):
            vv=(v+origin)/mm
            vv=vv@inv[:3,:3].T+inv[:3,3]
            if np.linalg.det(mat[:3,:3])<0:t=t[:,[0,2,1]]
            vv=vv.astype(np.float32)
            physical=(vv.astype(np.float64)@mat[:3,:3].T+mat[:3,3])*mm-origin
            validate(physical,t if np.linalg.det(mat[:3,:3])>0 else t[:,[0,2,1]],"Печатное тело")
            return vv,t
        retained=[];painted=[];vb=0.
        for a,t,tools,base,v in parts:
            if base==target and np.all(tools==target):
                retained.append((*local(a,t),tools,base,v));continue
            if np.any(hi<=a.min(0)) or np.any(lo>=a.max(0)):
                retained.append((*local(a,t),tools,base,v));continue
            bx,bt,bc=_boolean(ctx,(a,t),cutter,'INTERSECT',materials,tools,base)
            if not len(bt):
                retained.append((*local(a,t),tools,base,v));continue
            from .model_workflow import guard_change
            guard_change(p,bc,target)
            guard_change(p,np.array([base]),target)
            bv=validate(bx,bt,"Окрашенный объём")
            ax,at,ac=_boolean(ctx,(a,t),cutter,'DIFFERENCE',materials,tools,base)
            dv=validate(ax,at,"Оставшийся объём",True)
            if abs(v-bv-dv)>max(1.e-5,v*3.e-5):
                raise ValueError("Объёмы не совпали с исходной моделью. Разделение отменено; проверьте сетку")
            if len(at):
                if np.any((ac<1)|(ac>4)):
                    raise ValueError("Не удалось перенести назначения исходных цветов")
                retained.append((*local(ax,at),ac,base,dv))
            painted.append((*local(bx,bt),np.full(len(bt),target,np.int32),target,bv))
            vb+=bv
        if not painted:raise ValueError("Нет нового окрашиваемого объёма: проверьте пересечение и выбранный цвет")
        bodies=retained+painted
        stride=max(1,int(math.ceil(sum(len(t) for _,t,_,_,_ in painted)/250000)))
        positions=np.concatenate([x[t[::stride]].reshape(-1,3) for x,t,_,_,_ in painted]).astype(np.float32)
        return dict(solid=True,mode=mode,target=target,positions=positions,bodies=bodies,
                    sources=sources,separate=separate,volume_mm3=vb,total_mm3=va,
                    thickness=thickness,step=step,base_head=parts[0][3],
                    painted_faces=sum(len(t) for _,t,_,_,_ in painted))
    finally:
        for ma in materials:
            if not ma.users:bpy.data.materials.remove(ma)

def _joined_bodies(bodies):
    # Concatenate without welding shared interface vertices: the independent
    # closed shells must still be individually exportable.
    offset=0;xx=[];tt=[];colors=[];ids=[];heads=[]
    for i,(x,t,tools,base,vol) in enumerate(bodies,1):
        xx.append(x);tt.append(t+offset);offset+=len(x)
        colors.append(tools);ids.append(np.full(len(t),i,np.int32))
        heads.append(np.full(len(t),base,np.int32))
    return np.concatenate(xx),np.concatenate(tt),np.concatenate(colors),np.concatenate(ids),np.concatenate(heads)

def apply(ctx,obj,data):
    p=ctx.scene.u1cs_props
    group=str(obj.get(GROUP) or uuid.uuid4().hex)
    created=[];meshes=[];selected=list(ctx.selected_objects)
    sources=data.get('sources',[obj])
    old_states=[(o,o.hide_get(),o.hide_render,o.get(BACKUP)) for o in sources]
    old_active=ctx.view_layer.objects.active
    old_mode=p.edit_view_mode;old_export=p.export_mode
    stats=[p.get_slot(i) for i in range(1,5)]
    separate=data.get('separate',bool(p.volume_separate_meshes))
    bodies=data['bodies']
    if separate:
        outputs=[(x,t,tools,base,vol,None,None) for x,t,tools,base,vol in bodies]
    else:
        x,t,tools,ids,heads=_joined_bodies(bodies)
        outputs=[(x,t,tools,0,sum(v for _,_,_,_,v in bodies),ids,heads)]
    try:
        for i,(x,t,tools,base,vol,ids,heads) in enumerate(outputs):
            suffix=(f"_T{base}_{i+1}" if separate else "_Объём")
            me=_mesh(obj.name[:32]+suffix,x,t);meshes.append(me)
            work=bpy.data.objects.new(obj.name[:32]+suffix,me);created.append(work)
            for coll in obj.users_collection:coll.objects.link(work)
            if not work.users_collection:ctx.scene.collection.objects.link(work)
            work.matrix_world=obj.matrix_world.copy()
            work[GROUP]=group
            from .model_workflow import source_of
            work["u1cs_paint_source_ref"]=source_of(obj) or obj
            if separate:work[HEAD]=base
            else:
                me["u1_solid_joined"]=True
                for name,arr in ((BODY_ID,ids),(BODY_HEAD,heads)):
                    me.attributes.new(name,"INT","FACE").data.foreach_set("value",arr)
            work["u1cs_solid_mode"]=data['mode']
            work["u1cs_solid_volume_mm3"]=vol
            work["u1cs_solid_thickness_mm"]=data["thickness"] if data["mode"]=="PERIMETER" else 0.
            work["u1cs_root_name"]=m.get_clean_root_name(obj)
            a,b,ea,eb,_=m._uv_links(me,False)
            labels=m._face_components(tools,a,b,len(tools))
            _,dense=np.unique(labels,return_inverse=True)
            flags=np.zeros(len(me.edges),bool)
            different=dense[a]!=dense[b];flags[ea[different]]=flags[eb[different]]=True
            for name,arr in ((m.SEG_ID_ATTR,dense),("u1_tool_id",tools),("u1_fixed_tool",tools)):
                me.attributes.new(name,"INT","FACE").data.foreach_set("value",arr.astype(np.int32))
            me["u1_region_count"]=int(dense.max()+1)
            me["u1_join_uv"]=False
            me["u1_cut_copy"]=True
            l._set_seams(me,flags)
            m.ensure_u1_materials_on_object(work,p)
            me.polygons.foreach_set("material_index",tools-1);me.update()
        for ob in selected:ob.select_set(False)
        for ob in sources:
            ob[BACKUP]=True;ob.hide_set(True);ob.hide_render=True
        for work in created:work.select_set(True)
        ctx.view_layer.objects.active=created[-1]
        p.edit_view_mode="TOOLHEADS"
        p.export_mode="SNAPMAKER_PAINT"
        l._stats(created[-1],outputs[-1][2],p)
        m._SEAM_CACHE['key']=None;m.set_viewport_shading(ctx)
        return data.get('painted_faces',len(bodies[-1][1]))
    except Exception:
        for ob in created:bpy.data.objects.remove(ob,do_unlink=True)
        for me in meshes:
            if not me.users:bpy.data.meshes.remove(me)
        for ob,hidden,render,backup in old_states:
            if backup is None:
                if BACKUP in ob:del ob[BACKUP]
            else:ob[BACKUP]=backup
            ob.hide_set(hidden);ob.hide_render=render
        for ob in selected:ob.select_set(True)
        ctx.view_layer.objects.active=old_active;p.edit_view_mode=old_mode;p.export_mode=old_export
        for slot in stats:p.set_slot(slot['idx'],pct=slot['pct'],faces=slot['faces'])
        raise
