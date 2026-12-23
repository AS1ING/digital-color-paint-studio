"""Native Snapmaker Orca project package, with streamed mesh parts."""
import os
import json
import uuid
import zipfile
from .atomic_io import output_file
from xml.sax.saxutils import escape
from xml.etree import ElementTree as ET

CORE="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PROD="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
REL="http://schemas.openxmlformats.org/package/2006/relationships"
TYPE="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
IDENT="1 0 0 0 1 0 0 0 1 0 0 0"
MATRIX="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"
LEAF="3D/Objects/Assembly_1.model"
ROOT="3D/3dmodel.model"
HEADER=f'<?xml version="1.0" encoding="UTF-8"?>\n<model xmlns="{CORE}" xmlns:p="{PROD}" xmlns:Snapmaker_Orca="http://schemas.snapmaker.com/package/2026" unit="millimeter" xml:lang="en-US" requiredextensions="p">\n'
def uid(): return str(uuid.uuid4())

def _meta(parent,key,val):
    return ET.SubElement(parent,'metadata',key=key,value=str(val))

def _xml(el):return ET.tostring(el,encoding='utf-8',xml_declaration=True)

def write_project(path, title, parts, config, cancel=None, target="SNAPMAKER", extra_presets=None, palette=None):
    """parts: name, head, solid, write_mesh(stream). Mesh callback writes vertices
    and triangles inside <mesh>. Native assembly has one part ID per volume."""
    if not parts: raise ValueError("Нет частей модели")
    def check():
        if cancel:cancel()
    aid=len(parts)+1
    base=int(parts[0]['head'])
    upstream=target=="ORCA254"
    header=HEADER.replace('xmlns:Snapmaker_Orca="http://schemas.snapmaker.com/package/2026"','xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"') if upstream else HEADER
    appmeta=(' <metadata name="Application">BambuStudio-02.08.01.55</metadata>\n'
            ' <metadata name="OrcaSlicer">2.5.4</metadata>\n'
            ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n') if upstream else (
            ' <metadata name="Application">Snapmaker_Orca-2.4.2</metadata>\n'
            ' <metadata name="Snapmaker_Orca:3mfVersion">1</metadata>\n')
    root=(header+appmeta+
          ' <metadata name="slic3rpe:MmPaintingVersion">1</metadata>\n'
          f' <metadata name="Title">{escape(title)}</metadata>\n'
          ' <metadata name="Description">Prepared by Digital Color Paint Studio 2.3.5</metadata>\n'
          f' <resources><object id="{aid}" p:UUID="{uid()}" type="model"><components>\n')
    ids=[uid() for _ in parts]
    for i,part in enumerate(parts,1):
        root+=f' <component p:path="/{LEAF}" objectid="{i}" p:UUID="{uid()}" transform="{IDENT}"/>\n'
    root+=f' </components></object></resources><build p:UUID="{uid()}"><item objectid="{aid}" p:UUID="{uid()}" transform="{IDENT}" printable="1"/></build></model>\n'
    ms=ET.Element('config')
    obj=ET.SubElement(ms,'object',id=str(aid))
    if upstream:obj.set('auto_drop','1')
    _meta(obj,'name',title)
    _meta(obj,'extruder',base)
    for i,part in enumerate(parts,1):
        sub=ET.SubElement(obj,'part',id=str(i),subtype='normal_part')
        _meta(sub,'name',part['name'])
        _meta(sub,'matrix',MATRIX)
        _meta(sub,'extruder',part['head'])
        if part.get('solid'): _meta(sub,'u1cs_solid_body',1)
        ET.SubElement(sub,'mesh_stat',edges_fixed='0',degenerate_facets='0',facets_removed='0',facets_reversed='0',backwards_edges='0')
    pl=ET.SubElement(ms,'plate')
    for k,v in [('plater_id','1'),('plater_name','Snapmaker U1'),('locked','false'),('filament_map_mode','Manual'),('filament_maps','1 2 3 4')]:_meta(pl,k,v)
    if upstream:
        _meta(pl,'filament_volume_maps','0 0 0 0')
        _meta(pl,'gcode_file','')
    inst=ET.SubElement(pl,'model_instance')
    for k,v in [('object_id',aid),('instance_id',0),('identify_id',1)]:_meta(inst,k,v)
    ass=ET.SubElement(ms,'assemble')
    if not upstream: ET.SubElement(ass,'assemble_item',object_id=str(aid),instance_id='0',transform=IDENT,offset='0 0 0')
    ct='<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/><Default Extension="config" ContentType="text/plain"/></Types>'
    def rel(target):return f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{REL}"><Relationship Target="/{target}" Id="rel-1" Type="{TYPE}"/></Relationships>'
    os.makedirs(os.path.dirname(os.path.abspath(path)),exist_ok=True)
    with output_file(path,".3mf",check,zip_check=True) as tmp:
        # ZIP64 supports very dense meshes; verified by Snapmaker Orca.
        with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=5,allowZip64=True) as z:
            z.writestr('[Content_Types].xml',ct)
            z.writestr('_rels/.rels',rel(ROOT))
            z.writestr('3D/_rels/3dmodel.model.rels',rel(LEAF))
            z.writestr(ROOT,root)
            z.writestr('Metadata/model_settings.config',_xml(ms))
            if upstream:
                z.writestr('Metadata/slice_info.config','<?xml version="1.0" encoding="UTF-8"?><config><header><header_item key="X-BBL-Client-Type" value="slicer"/><header_item key="X-BBL-Client-Version" value="02.08.01.55"/><header_item key="OrcaSlicer-Version" value="2.5.4"/></header></config>')
                z.writestr('Metadata/filament_sequence.json',json.dumps({"plate_1":{"nozzle_sequence":[],"optimal_assignment":[],"sequence":[]}}))
            else:
                z.writestr('Metadata/slice_info.config','<?xml version="1.0" encoding="UTF-8"?><config><header><header_item key="X-SM-Client-Type" value="slicer"/><header_item key="X-SM-Client-Version" value=""/></header></config>')
            if palette is not None:z.writestr('Metadata/dcps_palette.json',json.dumps(palette,ensure_ascii=False,indent=2,allow_nan=False))
            if config is not None:z.writestr('Metadata/project_settings.config',json.dumps(config,ensure_ascii=False,indent=2,allow_nan=False))
            for name,d in (extra_presets or {}).items():
                z.writestr(name,json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False))
            with z.open(LEAF,'w',force_zip64=True) as f:
                brand="BambuStudio" if upstream else "Snapmaker_Orca"
                f.write((header+f' <metadata name="{brand}:3mfVersion">1</metadata>\n <resources>\n').encode())
                for i,part in enumerate(parts,1):
                    check()
                    f.write(f' <object id="{i}" p:UUID="{ids[i-1]}" type="model"><mesh>\n'.encode())
                    part['write_mesh'](f)
                    f.write(b' </mesh></object>\n')
                f.write(b' </resources></model>\n')
            check()
