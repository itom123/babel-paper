from pathlib import Path
from struct import pack,unpack
import subprocess
import io


def batch(rows, binary=None):
    wire = io.BytesIO()
    for row in rows:
        wire.write(pack('<i',len(row['strokes'])))
        for line in row['strokes']:
            wire.write(pack('<i',len(line)))
            for x,y in line:
                wire.write(pack('<ii',x,y))
        languages = ','.join(row['languages']).encode('ascii')
        if not 0<len(languages)<128:
            raise ValueError('Unknown language set')
        wire.write(bytes([len(languages)])+languages)
    proc = subprocess.run([str(Path(binary).resolve() if binary is not None else Path(__file__).with_name('LocalInk.exe'))],input=wire.getvalue(),capture_output=True,timeout=130,creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if proc.returncode:
        raise RuntimeError('Local ink engine exit '+str(proc.returncode))
    answers = io.BytesIO(proc.stdout)
    result=[]
    for row in rows:
        reply={}
        for lang in row['languages']:
            word=answers.read(4)
            if len(word)!=4:
                raise RuntimeError('Missing row')
            size=unpack('<i',word)[0]
            if size==-1:
                continue
            if not 0<=size<=1024*1024:
                raise RuntimeError('Invalid row size')
            data=answers.read(size)
            if len(data)!=size:
                raise RuntimeError('Incomplete row')
            reply[lang]=data.decode('utf8')
        result.append(reply)
    if answers.read(1):
        raise RuntimeError('Unexpected trailing rows')
    return result
