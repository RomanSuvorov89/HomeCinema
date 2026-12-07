"""Persistent, hash-verified fallback for magnet metadata, independent of peers."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit, parse_qs

LOCKS = [threading.Lock() for _ in range(32)]
SLOTS = threading.BoundedSemaphore(2)
FAILURES = {}
LIMIT = 4 * 1024 * 1024


def verify(raw, expected):
    if not raw or len(raw) > LIMIT:
        raise ValueError('Invalid torrent size')
    info = None
    def parse(pos, depth=0):
        nonlocal info
        if depth > 48 or pos >= len(raw):
            raise ValueError('Invalid torrent structure')
        token = raw[pos:pos+1]
        if token == b'i':
            end = raw.index(b'e', pos)
            return int(raw[pos+1:end]), end+1
        if token in (b'l', b'd'):
            pos += 1
            result = [] if token == b'l' else {}
            while raw[pos:pos+1] != b'e':
                key, pos = parse(pos, depth+1)
                if token == b'l':
                    result.append(key)
                else:
                    if not isinstance(key, bytes) or key in result:
                        raise ValueError('Invalid dictionary key')
                    start = pos
                    value, pos = parse(pos, depth+1)
                    result[key] = value
                    if depth == 0 and key == b'info':
                        info = raw[start:pos]
            return result, pos+1
        colon = raw.index(b':', pos)
        size = int(raw[pos:colon])
        end = colon+1+size
        if size < 0 or end > len(raw):
            raise ValueError('Truncated torrent')
        return raw[colon+1:end], end
    value, end = parse(0)
    if end != len(raw) or not isinstance(value, dict) or info is None:
        raise ValueError('Invalid torrent')
    if hashlib.sha1(info).hexdigest() != expected:
        raise ValueError('Torrent hash mismatch')
    details = value[b'info']
    if not isinstance(details, dict) or not details.get(b'name') or not (details.get(b'files') or b'length' in details):
        raise ValueError('Missing torrent file list')
    return len(details.get(b'files', [])) or 1


def download(hash):
    with tempfile.TemporaryDirectory(prefix='hc-torrent-') as folder:
        output = Path(folder)/'metadata'
        result = subprocess.run(['curl','-4','--noproxy','*','--proto','=https','--fail','--silent',
            '--connect-timeout','2','--max-time','5','--max-filesize',str(LIMIT),'-o',str(output),
            'https://itorrents.net/torrent/'+hash.upper()+'.torrent'], capture_output=True, timeout=6)
        if result.returncode:
            raise OSError('Metadata cache unavailable')
        return output.read_bytes()


def prepare(root, hash):
    if not re.fullmatch(r'[a-f0-9]{40}', hash):
        raise ValueError('Invalid torrent hash')
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    target = root/(hash+'.torrent')
    with LOCKS[int(hash[:8],16) % len(LOCKS)]:
        if target.is_file():
            try:
                count = verify(target.read_bytes(),hash)
                return target, count
            except ValueError:
                target.unlink()
        if FAILURES.get(hash,0) > time.monotonic() or not SLOTS.acquire(timeout=.1):
            raise OSError('Metadata fallback cooling down or busy')
        try:
            raw = download(hash)
            count = verify(raw,hash)
            temporary = target.with_suffix('.tmp')
            temporary.write_bytes(raw)
            temporary.replace(target)
            return target, count
        except Exception:
            FAILURES[hash] = time.monotonic()+120
            raise
        finally:
            SLOTS.release()


def handle(handler, root):
    parsed = urlsplit(handler.path)
    if not parsed.path.startswith('/torrent-metadata/'):
        return False
    try:
        if parsed.path == '/torrent-metadata/prepare.json':
            hash = parse_qs(parsed.query).get('hash',[''])[0].lower()
            path, count = prepare(root,hash)
            handler.review_response(200,{'hash':hash,'files':count,'url':'/torrent-metadata/file/'+path.name})
        else:
            match = re.fullmatch(r'/torrent-metadata/file/([a-f0-9]{40})\.torrent',parsed.path)
            if not match:
                raise ValueError('Invalid metadata path')
            path = Path(root)/(match[1]+'.torrent')
            raw = path.read_bytes()
            verify(raw,match[1])
            handler.send_response(200)
            handler.send_header('Content-Type','application/x-bittorrent')
            handler.send_header('Access-Control-Allow-Origin','*')
            handler.send_header('Content-Length',str(len(raw)))
            handler.send_header('Cache-Control','public, max-age=604800, immutable')
            handler.end_headers()
            handler.wfile.write(raw)
    except (ValueError, IndexError, KeyError):
        handler.review_response(400,{'error':'Invalid torrent metadata'})
    except Exception:
        handler.review_response(503,{'error':'Metadata fallback unavailable; use original magnet'})
    return True
