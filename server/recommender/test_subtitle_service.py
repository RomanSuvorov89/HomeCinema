import gzip
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import subtitle_service as sub

SRT = '1\n00:00:01,000 --> 00:00:03,000\nПривет, мир! Это полные русские субтитры.\n'.encode()
URL = 'https://subs5.strem.io/en/download/src-api/file/42'


def item(**extra):
    return dict({'id': '42', 'url': URL, 'lang': 'rus', 'season': 1, 'episode': 2,
                 'subtitleFileName': 'Show.S01E02.srt', 'movieReleaseName': 'Show.S01E02.WEB.Group'}, **extra)


class SubtitlesTest(unittest.TestCase):
    def test_exact_episode_language_forced_and_release_ranking(self):
        rows = [item(), item(episode=3), item(season=2), item(lang='eng'), item(url='http://127.0.0.1/secret'),
                item(url='https://evil.example/x'), item(movieReleaseName='Russian Forced'), item()]
        self.assertEqual(len(sub.candidates(rows, 1, 2, 'Show.S01E02.WEB.Group')), 1)
        self.assertEqual(sub.candidates([item(subtitleFileName='S01E03.srt')], 1, 2, ''), [])
        rows = [item(url=URL+'a', movieReleaseName='Other.BluRay'), item()]
        self.assertEqual(sub.candidates(rows, 1, 2, 'Show.S01E02.WEB.Group.mkv')[0]['source_url'], URL)

    def test_utf8_cp1251_gzip_and_single_zip(self):
        for raw in (SRT, SRT.decode().encode('cp1251'), gzip.compress(SRT)):
            self.assertEqual(sub.normalize(raw), SRT)
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as archive:
            archive.writestr('../../unsafe/path.srt', SRT)
        self.assertEqual(sub.normalize(stream.getvalue()), SRT)  # Reads memory, never extracts paths.
        self.assertNotIn(b'<i>', sub.normalize(SRT.replace('Привет'.encode(), '<i>Привет</i>'.encode())))

    def test_incomplete_bad_files_and_decompression_limit(self):
        for raw in (b'<html>provider error</html>', b'not a subtitle', SRT.replace('Привет, мир! Это полные русские субтитры.'.encode(), b'English only'), gzip.compress(b'x'*(sub.MAX_BYTES+1))):
            with self.subTest(prefix=raw[:12]), self.assertRaises((ValueError, UnicodeError)):
                sub.normalize(raw)

    def test_webvtt_converts_short_timestamps_and_cue_settings(self):
        raw='WEBVTT\n\ncue-id\n00:01.000 --> 00:03.000 align:start\nПривет, мир! Это полные русские субтитры.\n'.encode()
        self.assertEqual(sub.normalize(raw), SRT)

    def test_disk_cache_survives_restart_without_network_and_keeps_episode_separate(self):
        with tempfile.TemporaryDirectory() as root:
            service = sub.SubtitleService(root)
            def upstream(url):
                return json.dumps({'subtitles': [item()]}).encode() if '/subtitles/' in url else SRT
            query = {'imdb':'tt1234567','type':'series','season':'1','episode':'2','filename':'Show.S01E02.WEB.Group'}
            with patch.object(sub, 'fetch', side_effect=upstream) as fetch:
                data = service.search(query, None)
                self.assertEqual(fetch.call_count, 2)
            with patch.object(sub, 'fetch', side_effect=AssertionError('cache must not fetch')):
                again = sub.SubtitleService(root).search(query, None)
                self.assertEqual(data, again)
                self.assertEqual(service.file(data['items'][0]['id']), SRT)
            with patch.object(sub, 'fetch', return_value=json.dumps({'subtitles':[item()]}).encode()):
                self.assertEqual(service.search(dict(query, episode='3'), None)['items'], [])

    def test_wrong_and_missing_identity_never_falls_back_to_title(self):
        with tempfile.TemporaryDirectory() as root:
            service = sub.SubtitleService(root)
            with self.assertRaises(ValueError):
                service.search({'imdb':'tt1234567','type':'series','episode':'2'}, None)
            with self.assertRaises(ValueError):
                service.file('../private-file')
            with self.assertRaises(FileNotFoundError):
                service.file('a'*64)
            p=Path(root)/'db'
            with sqlite3.connect(p) as c:
                c.execute('CREATE TABLE media(kp_id,imdb_id,tmdb_id,media_type)')
                c.execute("INSERT INTO media VALUES(7,'tt1234567',11,'tv')")
            factory=lambda:sqlite3.connect(p)
            self.assertEqual(service.imdb({'kp_id':'7'},factory),'tt1234567')
            self.assertEqual(service.imdb({'tmdb_id':'11','type':'series'},factory),'tt1234567')
            with self.assertRaises(ValueError):service.imdb({'tmdb_id':'11','type':'movie'},factory)

    def test_failed_download_is_never_cached_as_success(self):
        with tempfile.TemporaryDirectory() as root:
            def upstream(url):
                if '/subtitles/' in url:return json.dumps({'subtitles':[item()]}).encode()
                raise TimeoutError('partial transfer')
            with patch.object(sub,'fetch',side_effect=upstream), self.assertRaises(OSError):
                sub.SubtitleService(root).search({'imdb':'tt1234567','type':'series','season':'1','episode':'2'},None)
            self.assertEqual(list(Path(root).glob('*.srt')), [])

    def test_download_redirect_is_validated_before_request(self):
        with patch.object(sub.subprocess,'run') as run:
            run.return_value.returncode=0
            run.return_value.stdout=b'302\nhttp://127.0.0.1/private'
            with self.assertRaises(ValueError):sub.fetch(URL)
            self.assertEqual(run.call_count,1)

if __name__ == '__main__':unittest.main()
