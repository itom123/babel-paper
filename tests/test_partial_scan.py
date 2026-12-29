import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from notes import NoteIndex, scan
from test_vectors import sample


class PartialScan(unittest.TestCase):
    def test_part_scan_preserves_pages_omitted_from_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);source=base/'source';source.mkdir();doc=str(uuid4());pages=[str(uuid4()),str(uuid4())];(source/(doc+'.metadata')).write_text(json.dumps({'type':'DocumentType','visibleName':'x','parent':''}));(source/(doc+'.content')).write_text(json.dumps({'fileType':'notebook','pages':pages}));(source/doc).mkdir();
            for page in pages:(source/doc/(page+'.rm')).write_bytes(sample())
            index=NoteIndex(base/'index',write=True);scan(index,source,'7');original=index.pages(doc,owner='7');
            second=base/'part';second.mkdir();(second/(doc+'.metadata')).write_bytes((source/(doc+'.metadata')).read_bytes());(second/(doc+'.content')).write_text(json.dumps({'fileType':'notebook','pages':pages[:1]}));(second/doc).mkdir();(second/doc/(pages[0]+'.rm')).write_bytes(sample());scan(index,second,'7',part=True);self.assertEqual(len(index.pages(doc,owner='7')),len(original));index.close()
