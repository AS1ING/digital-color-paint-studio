# SPDX-License-Identifier: GPL-3.0-or-later
import os
import tempfile
import zipfile
from contextlib import contextmanager

@contextmanager
def output_file(path, suffix="", check=None, zip_check=False):
    path=os.path.abspath(path)
    if os.path.exists(path):
        raise FileExistsError("Destination exists; select a new filename: "+path)
    fd,tmp=tempfile.mkstemp(prefix=".dcps-",suffix=suffix,dir=os.path.dirname(path))
    os.close(fd)
    try:
        yield tmp
        if zip_check:
            with zipfile.ZipFile(tmp) as z:
                if z.testzip() is not None:raise ValueError("Export ZIP integrity check failed")
                if not {"[Content_Types].xml","_rels/.rels","3D/3dmodel.model"}.issubset(z.namelist()):
                    raise ValueError("Export missing required 3MF entries")
        if check:check()
        # Atomic publication with no replacement where the file system
        # supports hard links. Fail safely on unsupported volumes.
        try:
            os.link(tmp,path)
        except FileExistsError:
            raise FileExistsError("Destination exists; select a new filename: "+path) from None
        except OSError as exc:
            # Fallback for filesystems without links (e.g. exFAT): reserve
            # a new destination exclusively; never replace an existing file.
            try:
                fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            except OSError:
                raise
            os.close(fd)
            try:os.replace(tmp,path)
            except BaseException:
                os.unlink(path)
                raise
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
