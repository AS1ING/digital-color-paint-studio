# SPDX-License-Identifier: GPL-3.0-or-later
"""Read 3MF geometry and slicer facet assignments, without sampling or clustering colors.

Triangle painting codec follows the public TriangleSelector format (PrusaSlicer /
OrcaSlicer). Read nibbles from right to left; split children are in reverse order.
https://sources.debian.org/src/slic3r-prusa/2.9.2%2Bdfsg-1/src/libslic3r/TriangleSelector.cpp
"""
from array import array
import os
import posixpath
import zipfile
import xml.etree.ElementTree as ET
import numpy as np
from . import archive_guard as guard

_UNITS = {'micron': .001, 'millimeter': 1., 'centimeter': 10.,
          'inch': 25.4, 'foot': 304.8, 'meter': 1000.}
_LEAF = {'0': 0, '4': 1, '8': 2, '0C': 3, '1C': 4}
_MAX_FACES = 12000000
_MAX_DEPTH = 24


def _tag(e):
    return e.tag.rsplit('}', 1)[-1]


def _attr(e, key, default=None):
    if key in e.attrib:
        return e.attrib[key]
    return next((v for k, v in e.attrib.items() if k.rsplit('}', 1)[-1] == key), default)


def _path(base, target):
    if not target:
        return base
    target = target.replace('\\', '/')
    return posixpath.normpath(target.lstrip('/') if target.startswith('/')
                              else posixpath.join(posixpath.dirname(base), target))


def _matrix(s):
    if not s:
        return np.eye(4)
    a = np.array([float(x) for x in s.split()], dtype=np.float64)
    if a.size != 12 or not np.isfinite(a).all():
        raise ValueError('Некорректная матрица 3MF')
    m = np.eye(4)
    m[:, :3] = a.reshape(4, 3)
    if abs(np.linalg.det(m[:3, :3])) < 1.e-15:
        raise ValueError('Вырожденная матрица объекта 3MF')
    return m


def _hex(c):
    return str(c).strip().upper().lstrip('#')[:6]


def _metadata(node):
    return {e.get('key'): e.get('value', e.text or '') for e in node if _tag(e) == 'metadata'}


def _state(n):
    if not 0 <= n <= 4:
        raise ValueError(f'В проекте используется филамент T{n}; U1 поддерживает T1–T4')
    return n


class _Subdivision:
    def __init__(self, vertices):
        self.v = array('d', vertices)
        self.mid = {}

    def midpoint(self, a, b):
        key = (min(a,b), max(a,b))
        if key not in self.mid:
            idx = len(self.v)//3
            if idx>=guard.MAX_VERTICES:raise ValueError("3MF: too many subdivided vertices")
            self.mid[key] = idx
            self.v.extend((self.v[3*a+i]+self.v[3*b+i])*.5 for i in range(3))
        return self.mid[key]

    def leaves(self, face, encoded, default):
        try:
            nibbles = iter(int(c, 16) for c in reversed(encoded))
            def decode(tri, depth):
                if depth > _MAX_DEPTH:
                    raise ValueError('Слишком глубокое подразделение окраски 3MF')
                x = next(nibbles)
                split, side = x & 3, x >> 2
                if not split:
                    state = side
                    if state == 3:
                        k = next(nibbles)
                        state += k
                        while k == 15:
                            k = next(nibbles)
                            state += k
                    yield tri, _state(state) or default
                    return
                if side == 3 or (split == 3 and side != 0):
                    raise ValueError('Недопустимый код подразделения 3MF')
                a,b,c = tri[side:]+tri[:side]
                if split == 1:
                    bc = self.midpoint(b,c)
                    children = ((a,b,bc), (bc,c,a))
                elif split == 2:
                    ab,ca = self.midpoint(a,b),self.midpoint(c,a)
                    children = ((a,ab,ca),(ab,b,ca),(b,c,ca))
                else:
                    ab,bc,ca = self.midpoint(a,b),self.midpoint(b,c),self.midpoint(c,a)
                    children = ((a,ab,ca),(ab,b,bc),(bc,c,ca),(ab,bc,ca))
                for child in reversed(children):
                    yield from decode(child, depth+1)
            yield from decode(tuple(face), 0)
            if next(nibbles, None) is not None:
                raise ValueError('Лишние данные в коде окраски 3MF')
        except StopIteration:
            raise ValueError('Оборванный код окраски 3MF') from None
        except RuntimeError as err:
            if isinstance(err.__cause__, StopIteration):
                raise ValueError('Оборванный код окраски 3MF') from None
            raise

    def conform(self, tri, depth=0):
        # A neighbour can split an edge which this leaf did not split. Recursively
        # consume the existing midpoint tree, preserving winding and the leaf color.
        if depth > 3*_MAX_DEPTH:
            raise ValueError('Слишком сложная граница окраски 3MF')
        for i in range(3):
            a,b,c = tri[i:]+tri[:i]
            mid = self.mid.get((min(a,b),max(a,b)))
            if mid is not None:
                yield from self.conform((a,mid,c),depth+1)
                yield from self.conform((mid,b,c),depth+1)
                return
        yield tri


def _mesh_arrays(record, default):
    f = np.frombuffer(record['f'], np.int32).reshape(-1,3)
    t = np.frombuffer(record['t'], np.int32).copy()
    v = np.frombuffer(record['v'], np.float64).reshape(-1,3)
    if not len(f) or not len(v) or f.min()<0 or f.max()>=len(v) or not np.isfinite(v).all():
        raise ValueError('Повреждённая или пустая сетка 3MF')
    # Negative sentinel: no per-triangle assignment. Explicit paint 0 uses part default.
    t[t == 0] = default
    if not record['split']:
        return v, f, t
    sub = _Subdivision(record['v'])
    expanded, tools = array('i'), array('i')
    for i, face in enumerate(f):
        code = record['split'].get(i)
        if code:
            for leaf, color in sub.leaves(tuple(map(int,face)), code, default):
                expanded.extend(leaf); tools.append(color)
        else:
            expanded.extend(face); tools.append(int(t[i]))
        if len(tools)>_MAX_FACES:
            raise ValueError('Слишком много граней после раскрытия окраски 3MF')
    fixed, colors = array('i'), array('i')
    for i, color in enumerate(tools):
        tri = tuple(expanded[3*i:3*i+3])
        for leaf in sub.conform(tri):
            fixed.extend(leaf); colors.append(color)
        if len(colors)>_MAX_FACES:
            raise ValueError('Слишком много граней после согласования границ 3MF')
    return (np.frombuffer(sub.v, np.float64).reshape(-1,3),
            np.frombuffer(fixed, np.int32).reshape(-1,3), np.frombuffer(colors,np.int32))


class Project:
    def __init__(self, z, slots):
        guard.validate(z)
        self.z = z
        self.vertices=0;self.faces=0;self.components=0;self.object_count=0
        self.output_vertices=0;self.output_faces=0;self.walks=0
        self.names = {n.lower(): n for n in z.namelist()}
        self.slot_colors = {s['idx']:_hex(s['hex']) for s in slots if s['enabled']}
        self.palette = {c:i for i,c in reversed(list(self.slot_colors.items()))}
        self.active = {s['idx'] for s in slots if s['enabled']}
        self.models = {}
        self.config = {}
        cn = self.names.get('metadata/model_settings.config')
        if cn:
            root = ET.fromstring(guard.read(z,cn,xml=True))
            for obj in root:
                if _tag(obj) != 'object': continue
                self.config[obj.get('id')] = (_metadata(obj),
                    {p.get('id'):(_metadata(p),p.get('subtype','normal_part'))
                     for p in obj if _tag(p) == 'part'})

    def _model(self, path):
        if path in self.models:
            return self.models[path]
        real = self.names.get(path.lower())
        if not real:
            raise ValueError(f'В 3MF отсутствует часть {path}')
        objects, groups, items = {}, {}, []
        current, group, unit = None, None, 1.
        stack = []
        def core(pid, pindex):
            if pid is None or pindex is None:
                return 0
            colors = groups.get(pid)
            i = int(pindex)
            if colors is None or not 0 <= i < len(colors) or not colors[i]:
                raise ValueError('Неподдерживаемые цветовые свойства 3MF')
            col = _hex(colors[i])
            if col not in self.palette:
                raise ValueError(f'Цвет #{col} отсутствует в палитре T1–T4 проекта')
            return i+1 if self.slot_colors.get(i+1)==col else self.palette[col]
        with self.z.open(real) as stream:
            for event, elem in ET.iterparse(guard.XMLStream(stream),events=('start','end')):
                tag = _tag(elem)
                if event == 'start':
                    stack.append(elem)
                    if len(stack)>64:raise ValueError('3MF XML nesting exceeds 64 levels')
                    if tag == 'model':
                        unit = _UNITS.get(elem.get('unit','millimeter'))
                        if unit is None: raise ValueError('Неизвестная единица 3MF')
                    elif tag == 'object':
                        self.object_count+=1
                        if self.object_count>guard.MAX_COMPONENTS:raise ValueError('3MF: too many objects')
                        current = dict(oid=elem.get('id'), name=elem.get('name',''),
                                       pid=elem.get('pid'), pindex=elem.get('pindex'),
                                       v=array('d'),f=array('i'),t=array('i'),split={},parts=[])
                    elif tag in ('basematerials','colorgroup'):
                        group = groups.setdefault(elem.get('id'),[])
                    continue
                if tag in ('base','color') and group is not None:
                    group.append(elem.get('displaycolor') or elem.get('color'))
                    if len(group)>4096:raise ValueError('3MF: too many colors in material group')
                elif tag in ('basematerials','colorgroup'):
                    group = None
                elif current is not None:
                    if tag=='vertex':
                        self.vertices+=1
                        if self.vertices>guard.MAX_VERTICES:raise ValueError('3MF: too many vertices')
                        current['v'].extend(float(elem.get(k)) for k in ('x','y','z'))
                    elif tag=='triangle':
                        self.faces+=1
                        if self.faces>guard.MAX_FACES:raise ValueError('3MF: too many faces')
                        current['f'].extend(int(elem.get(k)) for k in ('v1','v2','v3'))
                        code = (_attr(elem,'paint_color') or _attr(elem,'mmu_segmentation') or '').upper()
                        if len(code)>1048576:raise ValueError('3MF: paint code too long')
                        if code:
                            if code in _LEAF:
                                color = _LEAF[code]
                            else:
                                color = 0
                                current['split'][len(current['t'])] = code
                        elif elem.get('p1') is not None:
                            p1 = elem.get('p1')
                            if any(elem.get(k,p1)!=p1 for k in ('p2','p3')):
                                raise ValueError('Градиент внутри грани: требуется дискретная окраска T1–T4')
                            color = core(elem.get('pid',current['pid']),p1)
                        else:
                            color = 0
                        current['t'].append(color)
                        if len(current['t'])>_MAX_FACES:
                            raise ValueError('Сетка 3MF превышает безопасный предел 12 млн граней')
                    elif tag=='component':
                        self.components+=1
                        if self.components>guard.MAX_COMPONENTS:raise ValueError('3MF: too many components')
                        current['parts'].append((_path(path,_attr(elem,'path')),elem.get('objectid'),
                                                 _matrix(elem.get('transform'))))
                    elif tag=='object':
                        if current['oid'] in objects:
                            raise ValueError('Повторяющийся ID в 3MF')
                        # Object-level core property is consulted only if no slicer default exists.
                        current['core'] = (current['pid'], current['pindex'])
                        objects[current['oid']] = current
                        current = None
                elif tag=='item':
                    self.components+=1
                    if self.components>guard.MAX_COMPONENTS:raise ValueError('3MF: too many build items')
                    items.append((_path(path,_attr(elem,'path')),elem.get('objectid'),_matrix(elem.get('transform'))))
                stack.pop()
                if stack: stack[-1].remove(elem)
                elem.clear()
        out = dict(objects=objects, items=items, unit=unit, groups=groups)
        self.models[path] = out
        return out

    def _walk(self,path,oid,transform,part_cfg,base,unit,trail):
        self.walks+=1
        if self.walks>guard.MAX_COMPONENTS:raise ValueError("3MF: expanded assembly too large")
        key = path,oid
        if key in trail or len(trail)>=32:
            raise ValueError('Циклическая сборка 3MF')
        model = self._model(path)
        if model['unit'] != unit:
            raise ValueError('Разные единицы измерения в частях сборки 3MF')
        rec = model['objects'].get(oid)
        if rec is None:
            raise ValueError(f'Объект {oid} отсутствует в 3MF')
        meta,subtype = part_cfg.get(oid,({},'normal_part'))
        if subtype not in ('normal_part','model_part',''):
            raise ValueError(f'В проекте есть модификатор ({subtype}). Сохраните обычную модель без модификаторов.')
        default = int(meta.get('extruder','0') or 0) or base
        if rec['parts']:
            for pp,oo,mm in rec['parts']:
                yield from self._walk(pp,oo,mm@transform,part_cfg,default,unit,trail+(key,))
            return
        if not default:
            pid,pindex = rec['core']
            if pid is not None and pindex is not None:
                colors = model['groups'].get(pid,[])
                i = int(pindex)
                if not 0<=i<len(colors) or _hex(colors[i]) not in self.palette:
                    raise ValueError('Не удалось определить основной материал 3MF')
                col = _hex(colors[i])
                default = i+1 if self.slot_colors.get(i+1)==col else self.palette[col]
        v,f,t = _mesh_arrays(rec,_state(default or 1))
        self.output_vertices+=len(v);self.output_faces+=len(f)
        if self.output_vertices>guard.MAX_VERTICES or self.output_faces>guard.MAX_FACES:
            raise ValueError("3MF: expanded geometry exceeds 12 million vertices/faces")
        used = set(map(int,np.unique(t)))
        if not used.issubset(self.active):
            raise ValueError('Назначение филамента отсутствует в палитре проекта: '+str(sorted(used-self.active)))
        v = (v @ transform[:3,:3] + transform[3,:3])*unit
        if np.linalg.det(transform[:3,:3])<0:
            f = f[:,[0,2,1]]
        yield v,f,t,(_state(default or 1) if meta.get('u1cs_solid_body')=='1' else 0)

    def read(self):
        path = '3D/3dmodel.model'
        if '_rels/.rels' in self.names:
            rel = ET.fromstring(guard.read(self.z,self.names['_rels/.rels'],xml=True))
            for r in rel:
                if r.get('Type','').endswith('/3dmodel'):
                    path = r.get('Target',path).lstrip('/')
                    break
        root = self._model(path)
        if not root['items']:
            raise ValueError('В 3MF нет объектов на столе (build)')
        records = []
        for i,(pp,oid,mat) in enumerate(root['items']):
            meta,parts = self.config.get(oid,({},{}))
            name = meta.get('name') or self._model(pp)['objects'].get(oid,{}).get('name') or f'3MF_{i+1}'
            chunks = list(self._walk(pp,oid,mat,parts,int(meta.get('extruder','0') or 0),root['unit'],()))
            vs,fs,ts=[],[],[]
            offset=0
            if any(c[3] for c in chunks):
                # Our physical-body markers survive a direct roundtrip.
                # Preserve the individual closed meshes and their base
                # extruders, rather than flattening internal interfaces.
                import uuid
                group=uuid.uuid4().hex
                for j,(v,f,t,head) in enumerate(chunks):
                    rec=dict(name=f"{name}_Part{j+1}",verts=v,faces=f,tools=t)
                    if head:rec.update(solid_group=group,solid_head=head)
                    records.append(rec)
            else:
                for v,f,t,_ in chunks:
                    vs.append(v); fs.append(f+offset); ts.append(t); offset+=len(v)
                records.append(dict(name=name,verts=np.concatenate(vs),faces=np.concatenate(fs),tools=np.concatenate(ts)))
        if sum(len(r['faces']) for r in records)>_MAX_FACES:
            raise ValueError('Проект превышает безопасный предел 12 млн граней')
        return records


def read_geometry(filepath, slots):
    guard.validate_file(filepath)
    with zipfile.ZipFile(filepath) as z:
        return Project(z,slots).read()


def make_objects(records, context, filename):
    """Build new Blender blocks; do not mutate the active model or select/link yet."""
    import bpy
    from . import saved_model
    created = []
    scale = 1000.*context.scene.unit_settings.scale_length
    try:
        for record in records:
            v,f,t = record['verts'],record['faces'],record['tools']
            center = (v.min(0)+v.max(0))*.5
            xyz = np.ascontiguousarray((v-center)/scale,dtype=np.float32)
            f = np.ascontiguousarray(f,dtype=np.int32)
            mesh = bpy.data.meshes.new(record['name']+'_3MF')
            obj = bpy.data.objects.new(record['name']+'_U1',mesh)
            created.append(obj)
            obj.location = center/scale
            mesh.vertices.add(len(xyz))
            mesh.vertices.foreach_set('co',xyz.ravel())
            mesh.loops.add(f.size)
            mesh.polygons.add(len(f))
            mesh.loops.foreach_set('vertex_index',f.ravel())
            mesh.polygons.foreach_set('loop_start',np.arange(0,f.size,3,dtype=np.int32))
            mesh.update(calc_edges=True)
            attr = mesh.attributes.new('u1_tool_id','INT','FACE')
            attr.data.foreach_set('value',np.ascontiguousarray(t,np.int32))
            # Connected components of equal saved assignment, not a new color analysis.
            data = saved_model.read(obj)
            saved_model.repair(obj,data)
            mesh['u1_import_precision'] = True
            obj['u1cs_import_3mf'] = os.path.basename(filename)
            obj['u1cs_root_name'] = record['name']
            if record.get('solid_head'):
                obj['u1cs_solid_group']=record['solid_group']
                obj['u1cs_solid_head']=record['solid_head']
                mesh['u1_cut_copy']=True
        return created
    except Exception:
        discard(created)
        raise


def discard(objects):
    import bpy
    for obj in objects:
        mesh = obj.data
        bpy.data.objects.remove(obj,do_unlink=True)
        if mesh.users==0:
            bpy.data.meshes.remove(mesh)
