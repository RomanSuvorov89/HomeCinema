"""Russian subtitle discovery and bounded local cache. No video URLs are fetched."""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlsplit, urljoin, parse_qs
import zipfile
import subprocess
import tempfile

MAX_BYTES = 4 * 1024 * 1024
LOCKS = [threading.Lock() for _ in range(32)]
FILE_LOCKS = [threading.Lock() for _ in range(32)]
FAILURES = {}
SLOTS = threading.BoundedSemaphore(3)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def trusted_file(url):
    p = urlsplit(url)
    return (p.scheme == 'https' and p.hostname in ('subs.strem.io', 'subs5.strem.io', 'dl.opensubtitles.org', 'dl.opensubtitles.com')
            and p.port in (None, 443) and not p.username and not p.password)


def unpack(raw):
    if raw.startswith(b'\x1f\x8b'):
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            raw = stream.read(MAX_BYTES + 1)
    if raw.startswith(b'PK\x03\x04'):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            files = [x for x in archive.infolist() if x.filename.lower().endswith(('.srt', '.vtt')) and not x.is_dir()]
            if len(files) != 1 or files[0].file_size > MAX_BYTES:
                raise ValueError('Ambiguous or oversized subtitle archive')
            raw = archive.read(files[0])
    if len(raw) > MAX_BYTES:
        raise ValueError('Subtitle file is too large')
    return raw


def fetch(url, timeout=8):
    # A total deadline also bounds slow-drip responses. Validate every redirect
    # before requesting it; a subtitle response must never redirect into the LAN.
    deadline = time.monotonic() + timeout
    initial = urlsplit(url)
    with tempfile.TemporaryDirectory(prefix='hc-subtitle-') as temporary:
        target = Path(temporary) / 'body'
        for _ in range(3):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise OSError('Subtitle request timed out')
            proxy = os.environ.get('SUBTITLE_PROXY_URL', '')
            network = ['--noproxy', '*']
            if proxy:
                parsed_proxy = urlsplit(proxy)
                if parsed_proxy.scheme not in ('http', 'https', 'socks5', 'socks5h') or not parsed_proxy.hostname:
                    raise ValueError('Invalid subtitle proxy')
                network = ['--proxy', proxy, '--noproxy', '']
            result = subprocess.run(['curl', '-4'] + network + ['--fail', '--silent', '--show-error',
                '--proto', '=https', '--connect-timeout', '3', '--max-time', str(round(remaining, 2)),
                '--max-filesize', str(MAX_BYTES), '--user-agent', 'HomeCinema/0.3 subtitles',
                '--header', 'Accept-Encoding: gzip', '--output', str(target),
                '--write-out', '%{http_code}\\n%{redirect_url}', url], capture_output=True, timeout=remaining + 1)
            if result.returncode:
                raise OSError('Subtitle download failed (curl ' + str(result.returncode) + ')')
            status, _, redirect = result.stdout.decode().partition('\n')
            if status.startswith('3'):
                next_url = urljoin(url, redirect)
                parsed = urlsplit(next_url)
                if not trusted_file(next_url) and not (parsed.scheme == 'https' and parsed.netloc == initial.netloc):
                    raise ValueError('Subtitle redirect is not trusted')
                url = next_url
                continue
            if status != '200' or target.stat().st_size > MAX_BYTES:
                raise ValueError('Invalid subtitle response')
            return unpack(target.read_bytes())
    raise OSError('Too many subtitle redirects')


def normalize(raw):
    raw = unpack(raw)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('cp1251')
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    # Never serve HTML error pages or executable markup as subtitle files.
    if re.search(r'<\s*(?:html|script|!doctype)', text, re.I):
        raise ValueError('Provider returned an HTML page')
    if text.lstrip().startswith('WEBVTT'):
        cues = []
        for block in re.split(r'\n\s*\n', text):
            match = re.search(r'(?m)^((?:\d{2}:)?\d{2}:\d{2}\.\d{3})\s*-->\s*((?:\d{2}:)?\d{2}:\d{2}\.\d{3})[^\n]*\n(.+)', block, re.S)
            if not match:
                continue
            def stamp(value):
                return (value if value.count(':') == 2 else '00:' + value).replace('.', ',')
            cues.append(str(len(cues)+1) + '\n' + stamp(match[1]) + ' --> ' + stamp(match[2]) + '\n' + match[3].strip())
        text = '\n\n'.join(cues) + '\n'
    if not re.search(r'\d{1,2}:\d{2}:\d{2}[,.]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[,.]\d{3}', text):
        raise ValueError('Unsupported subtitle format')
    text = re.sub(r'<[^>]*>', '', text)
    text = re.sub(r'\{[^}]*\}', '', text)
    if len(re.findall('[А-Яа-яЁё]', text)) < 10:
        raise ValueError('Subtitle does not contain Russian text')
    return text.encode('utf-8')


def tokens(value):
    return set(re.findall(r'[a-zа-яё0-9]{2,}', value.lower())) - {'mkv', 'mp4', 'srt', 'web', '1080p', '720p', '2160p'}


def candidates(rows, season, episode, filename):
    result, seen = [], set()
    wanted = tokens(filename)
    for row in rows:
        if not isinstance(row, dict) or row.get('lang') not in ('rus', 'ru') or not trusted_file(str(row.get('url', ''))):
            continue
        release = str(row.get('movieReleaseName') or row.get('subtitleFileName') or 'OpenSubtitles')[:240]
        name = str(row.get('subtitleFileName') or '')[:240]
        if row.get('foreign_parts_only') or re.search(r'forced|форс|надписи|signs.only', release + ' ' + name, re.I):
            continue
        if season is not None:
            if row.get('season') is not None and str(row['season']) != str(season):
                continue
            if row.get('episode') is not None and str(row['episode']) != str(episode):
                continue
            part = re.search(r's(\d{1,3})[ ._-]*e(\d{1,3})', name, re.I)
            if part and (int(part[1]), int(part[2])) != (season, episode):
                continue
        ticket = digest(row['url'])
        if ticket in seen:
            continue
        seen.add(ticket)
        score = len(wanted & tokens(release + ' ' + name)) / max(1, len(wanted))
        result.append({'id': ticket, 'source_url': row['url'], 'release': release, 'score': score})
    return sorted(result, key=lambda x: -x['score'])[:5]


class SubtitleService:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def write(self, path, raw):
        temporary = path.with_suffix(path.suffix + '.tmp-' + str(threading.get_ident()))
        temporary.write_bytes(raw)
        temporary.replace(path)

    def imdb(self, query, connection_factory):
        imdb = query.get('imdb', '')
        if re.fullmatch(r'tt\d{5,12}', imdb):
            return imdb
        connection = connection_factory()
        try:
            kp, tmdb = query.get('kp_id', ''), query.get('tmdb_id', '')
            row = None
            if re.fullmatch(r'[1-9]\d{0,9}', kp):
                row = connection.execute('SELECT imdb_id FROM media WHERE kp_id=?', (int(kp),)).fetchone()
            if not row and re.fullmatch(r'[1-9]\d{0,9}', tmdb):
                kind = 'tv' if query.get('type') == 'series' else 'movie'
                row = connection.execute('SELECT imdb_id FROM media WHERE tmdb_id=? AND media_type=?', (int(tmdb), kind)).fetchone()
            if row and re.fullmatch(r'tt\d{5,12}', str(row[0] or '')):
                return row[0]
        finally:
            connection.close()
        raise ValueError('Не удалось определить IMDb ID. Поиск по одному названию отключён, чтобы не подставить чужие субтитры.')

    def search(self, query, connection_factory):
        imdb = self.imdb(query, connection_factory)
        kind = query.get('type', 'movie')
        if kind not in ('movie', 'series'):
            raise ValueError('Invalid media type')
        season = episode = None
        identity = imdb
        if kind == 'series':
            if not re.fullmatch(r'\d{1,3}', query.get('season', '')) or not re.fullmatch(r'[1-9]\d{0,3}', query.get('episode', '')):
                raise ValueError('Для субтитров нужны точные сезон и серия')
            season, episode = int(query['season']), int(query['episode'])
            identity += ':' + str(season) + ':' + str(episode)
        filename = query.get('filename', '')[:300]
        # Cache the complete upstream list independently of the release ranking.
        key = digest(kind + '/' + identity)
        cache = self.root / (key + '.search.json')
        with LOCKS[int(key[:8], 16) % len(LOCKS)]:
            rows = None
            if cache.exists():
                saved = json.loads(cache.read_bytes())
                if saved['expires'] > time.time():
                    rows = saved['rows']
            if rows is None:
                if not SLOTS.acquire(timeout=.1):
                    raise OSError('Subtitle provider is busy')
                try:
                    base = os.environ.get('SUBTITLE_ADDON_URL', 'https://opensubtitles-v3.strem.io').rstrip('/')
                    if urlsplit(base).scheme != 'https':
                        raise ValueError('Subtitle addon must use HTTPS')
                    payload = json.loads(fetch(base + '/subtitles/' + kind + '/' + identity + '.json'))
                    rows = payload.get('subtitles')
                    if not isinstance(rows, list):
                        raise ValueError('Invalid subtitle provider response')
                    self.write(cache, json.dumps({'expires': time.time() + (21600 if rows else 600), 'rows': rows}).encode())
                finally:
                    SLOTS.release()
            choices = candidates(rows, season, episode, filename)
            for item in choices:
                self.write(self.root / (item['id'] + '.ticket.json'), json.dumps(item).encode())
            # Download best candidate automatically. Alternatives download only when selected.
            ready = []
            for item in choices[:2]:
                try:
                    self.file(item['id'])
                    ready.append(item)
                    break
                except (OSError, ValueError):
                    continue
            if not ready and choices:
                raise OSError('Subtitle files are temporarily unavailable')
            selected = ready[0] if ready else None
            ordered = ([selected] if selected else []) + [x for x in choices if x is not selected]
            return {'items': [{'id': x['id'], 'url': '/subtitles/file/' + x['id'] + '.srt', 'language': 'ru',
                               'label': 'Русские - ' + x['release'], 'release': x['release'], 'source': 'OpenSubtitles'} for x in ordered],
                    'imdb_id': imdb, 'season': season, 'episode': episode}

    def file(self, ticket):
        if not re.fullmatch(r'[a-f0-9]{64}', ticket):
            raise ValueError('Invalid subtitle ID')
        with FILE_LOCKS[int(ticket[:8], 16) % len(FILE_LOCKS)]:
            return self._file(ticket)

    def _file(self, ticket):
        target = self.root / (ticket + '.srt')
        if target.exists():
            return target.read_bytes()
        descriptor = self.root / (ticket + '.ticket.json')
        if not descriptor.is_file():
            raise FileNotFoundError('Unknown subtitle ID')
        source = json.loads(descriptor.read_bytes())['source_url']
        if not trusted_file(source) or digest(source) != ticket:
            raise ValueError('Invalid subtitle source')
        if FAILURES.get(ticket, 0) > time.monotonic():
            raise OSError('Subtitle download retry is cooling down')
        if not SLOTS.acquire(timeout=.1):
            raise OSError('Subtitle provider is busy')
        try:
            raw = normalize(fetch(source))
        except Exception:
            FAILURES[ticket] = time.monotonic() + 60
            raise
        finally:
            SLOTS.release()
        self.write(target, raw)
        return raw


def handle(handler, root, connection_factory):
    parsed = urlsplit(handler.path)
    if not parsed.path.startswith('/subtitles/'):
        return False
    service = SubtitleService(root)
    try:
        if parsed.path == '/subtitles/search.json':
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            handler.review_response(200, service.search(query, connection_factory))
        elif re.fullmatch(r'/subtitles/file/[a-f0-9]{64}\.srt', parsed.path):
            raw = service.file(parsed.path.rsplit('/', 1)[1][:-4])
            handler.send_response(200)
            handler.send_header('Content-Type', 'application/x-subrip; charset=utf-8')
            handler.send_header('Access-Control-Allow-Origin', '*')
            handler.send_header('Cache-Control', 'public, max-age=604800, immutable')
            handler.send_header('Content-Length', str(len(raw)))
            handler.end_headers()
            handler.wfile.write(raw)
        else:
            handler.review_response(404, {'error': 'Unknown subtitle endpoint', 'items': []})
    except ValueError as error:
        handler.review_response(400, {'error': str(error), 'items': []})
    except FileNotFoundError:
        handler.review_response(404, {'error': 'Субтитры не найдены', 'items': []})
    except Exception:
        handler.review_response(503, {'error': 'Источник субтитров временно недоступен', 'items': []})
    return True
