# SPDX-License-Identifier: GPL-3.0-or-later
"""Bound untrusted 3MF ZIP/XML input before parsing."""
import zipfile
import os

MAX_ENTRIES = 4096
MAX_TOTAL = 1536 * 1024**2
MAX_MODEL = 768 * 1024**2
MAX_CONFIG = 16 * 1024**2
MAX_VERTICES = 12000000
MAX_FACES = 12000000
MAX_COMPONENTS = 100000

def validate_file(path):
    if os.path.getsize(path)>MAX_TOTAL:raise ValueError("3MF compressed file exceeds 1.5 GiB")

def validate(z):
    infos=z.infolist()
    if len(infos)>MAX_ENTRIES:raise ValueError("3MF: too many ZIP entries")
    if sum(i.file_size for i in infos)>MAX_TOTAL:raise ValueError("3MF: uncompressed size exceeds 1.5 GiB")
    seen=set()
    for i in infos:
        n=i.filename
        if n.startswith(("/", "\\")) or ".." in n.replace("\\","/").split("/") or "\\" in n or ":" in n:
            raise ValueError("3MF: invalid package path")
        if n.casefold() in seen:raise ValueError("3MF: duplicate ZIP path")
        seen.add(n.casefold())
        if i.flag_bits & 1:raise ValueError("3MF: encrypted entries unsupported")
        if i.file_size>MAX_MODEL:raise ValueError("3MF: single entry exceeds 768 MiB")
        if n.lower().endswith((".config",".json",".rels",".xml")) and i.file_size>MAX_CONFIG:
            raise ValueError("3MF: metadata exceeds 16 MiB")
def read(z,name,limit=MAX_CONFIG,xml=False):
    if z.getinfo(name).file_size>limit:raise ValueError("3MF: entry too large")
    with z.open(name) as f:
        data=f.read(limit+1)
    if len(data)>limit:raise ValueError("3MF: entry exceeds size limit")
    if xml and (b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper() or b"\x00" in data):
        raise ValueError("3MF: DTD/entities or non-UTF-8 XML not supported")
    return data

class XMLStream:
    """Reject DTD/entity declarations even across read boundaries."""
    def __init__(self,stream):
        self.stream=stream;self.tail=b"";self.count=0
    def read(self,n=16384):
        if n<0 or n>65536:n=65536
        data=self.stream.read(n);self.count+=len(data)
        if self.count>MAX_MODEL:raise ValueError("3MF: model XML exceeds size limit")
        block=(self.tail+data).upper()
        if b"<!DOCTYPE" in block or b"<!ENTITY" in block or b"\x00" in data:
            raise ValueError("3MF: DTD/entities or non-UTF-8 XML not supported")
        self.tail=block[-16:]
        return data
