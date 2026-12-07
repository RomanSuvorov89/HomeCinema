import hashlib,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import torrent_metadata as m
INFO=b'd6:lengthi12e4:name5:teste6:pieces20:12345678901234567890e'
# Use a simple valid single-file info dictionary.
INFO=b'd6:lengthi12e4:name4:test12:piece lengthi16384e6:pieces20:12345678901234567890e'
RAW=b'd4:info'+INFO+b'e';HASH=hashlib.sha1(INFO).hexdigest()
class MetadataTests(unittest.TestCase):
 def test_exact_hash_and_complete_file(self):
  self.assertEqual(m.verify(RAW,HASH),1)
  for raw,h in ((RAW,'a'*40),(RAW[:-1],HASH),(b'<html>error</html>',HASH),(RAW+b'junk',HASH)):
   with self.subTest(raw=raw[:12]),self.assertRaises((ValueError,IndexError)):m.verify(raw,h)
 def test_persistent_cache_and_failed_download(self):
  with tempfile.TemporaryDirectory() as root:
   with patch.object(m,'download',return_value=RAW) as fetch:
    self.assertEqual(m.prepare(root,HASH)[1],1);m.prepare(root,HASH);self.assertEqual(fetch.call_count,1)
   with patch.object(m,'download',side_effect=AssertionError('no network')):m.prepare(root,HASH)
  with tempfile.TemporaryDirectory() as root:
   with patch.object(m,'download',return_value=RAW[:-1]),self.assertRaises((ValueError,IndexError)):m.prepare(root,HASH)
   self.assertEqual(list(Path(root).glob('*.torrent')),[])
if __name__=='__main__':unittest.main()
