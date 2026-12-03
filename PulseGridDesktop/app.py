#!/usr/bin/env python3
"""Pulse Grid Desktop.

A small local host for the Pulse Grid sequencer. It
  * serves the sequencer page on 127.0.0.1 and opens it in an app-style window,
  * scans your VST3 and VST folders (plus any folder or file you add),
  * plays tracks through VST3 *instrument* plugins using Spotify's Pedalboard.

Plugin work (loading, rendering, showing a plugin's own window) always runs on the
main thread, because plugin editors require it. The web server runs in a thread.
"""
import argparse
import base64
import io
import json
import os
import queue
import secrets
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import wave
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

APP = 'PulseGrid'
DEMO = os.environ.get('PULSE_DEMO') == '1'      # adds a built-in test synth (no real plugin needed)
DEMO_PATH = 'builtin:demo-synth'

try:
    import numpy as np
except Exception:                                # pragma: no cover
    np = None

try:
    import pedalboard
    from pedalboard import load_plugin
    ENGINE = 'Pedalboard ' + str(getattr(pedalboard, '__version__', ''))
    ENGINE_ERROR = None
except Exception as exc:                         # not installed yet
    pedalboard = None
    load_plugin = None
    ENGINE = None
    ENGINE_ERROR = str(exc)

try:
    from mido import Message as MidoMessage
except Exception:
    MidoMessage = None


class HostError(Exception):
    """An error with a message that is safe and useful to show in the page."""


# ---------------------------------------------------------------- config

def config_path():
    if os.name == 'nt':
        base = os.environ.get('APPDATA') or os.path.expanduser('~')
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or os.path.join(os.path.expanduser('~'), '.config')
    return os.path.join(base, APP, 'config.json')


def load_config():
    try:
        with open(config_path(), encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    paths = data.get('paths', [])
    pdir = data.get('projectsDir')
    return {'paths': [p for p in paths if isinstance(p, str)],
            'projectsDir': pdir if isinstance(pdir, str) and pdir else None}


def save_config(cfg):
    path = config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=2)


# ---------------------------------------------------------------- scanning

def _env(name):
    return os.environ.get(name)


def default_dirs():
    """The standard Windows folders for VST3 and VST2 plugins."""
    pf, pf86 = _env('ProgramFiles'), _env('ProgramFiles(x86)')
    cpf, cpf86 = _env('CommonProgramFiles'), _env('CommonProgramFiles(x86)')
    local = _env('LOCALAPPDATA')
    dirs = []
    # VST3
    for base in (cpf, cpf86):
        if base:
            dirs.append(os.path.join(base, 'VST3'))
    if local:
        dirs.append(os.path.join(local, 'Programs', 'Common', 'VST3'))
    # VST (VST2 .dll)
    for base in (pf, pf86):
        if base:
            dirs += [os.path.join(base, 'VSTPlugins'),
                     os.path.join(base, 'VstPlugins'),
                     os.path.join(base, 'Steinberg', 'VSTPlugins')]
    for base in (cpf, cpf86):
        if base:
            dirs += [os.path.join(base, 'VST2'), os.path.join(base, 'Steinberg', 'VST2')]
    extra = _env('PULSEGRID_SCAN_DIRS')
    if extra:
        dirs += [d for d in extra.split(os.pathsep) if d]
    seen, out = set(), []
    for d in dirs:
        key = os.path.normcase(os.path.normpath(d))
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def _kind(path):
    ext = os.path.splitext(path)[1].lower()
    return 'vst3' if ext == '.vst3' else ('vst2' if ext == '.dll' else None)


def _entry(path, kind):
    stem = os.path.splitext(os.path.basename(path))[0]
    return {'name': stem, 'path': path, 'kind': kind, 'folder': os.path.dirname(path)}


def scan_folder(root, max_depth=4):
    found = []
    root = os.path.normpath(root)
    if not os.path.isdir(root):
        return found
    base_depth = root.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root):
        depth = dirpath.rstrip(os.sep).count(os.sep) - base_depth
        for d in list(dirnames):
            if d.lower().endswith('.vst3'):            # a VST3 bundle: one plugin, do not look inside
                found.append(_entry(os.path.join(dirpath, d), 'vst3'))
                dirnames.remove(d)
        for f in filenames:
            kind = _kind(f)
            if kind:
                found.append(_entry(os.path.join(dirpath, f), kind))
        if depth >= max_depth:
            dirnames[:] = []
    return found


def scan_all(cfg):
    found = {}

    def add(p):
        found[os.path.normcase(p['path'])] = p

    for d in default_dirs():
        for p in scan_folder(d):
            add(p)
    for path in cfg['paths']:
        if os.path.isdir(path) and not path.lower().endswith('.vst3'):
            for p in scan_folder(path):
                add(p)
        elif os.path.exists(path) and _kind(path):
            add(_entry(path, _kind(path)))
    if DEMO:
        add({'name': 'Demo synth (test)', 'path': DEMO_PATH, 'kind': 'demo', 'folder': 'built in'})
    return sorted(found.values(), key=lambda p: (p['kind'] == 'vst2', p['name'].lower()))


def plugins_payload():
    cfg = load_config()
    return {
        'plugins': scan_all(cfg),
        'folders': {'defaults': default_dirs(), 'custom': cfg['paths']},
        'host': host_info(),
    }


def host_info():
    return {'engine': ENGINE, 'error': ENGINE_ERROR, 'demo': DEMO, 'midi': MidoMessage is not None,
            'platform': sys.platform}


# ---------------------------------------------------------------- projects
# A project is a folder containing project.json. Audio exports (.wav / .mp3) are saved in the same folder.

RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {'COM%d' % i for i in range(1, 10)} | {'LPT%d' % i for i in range(1, 10)}
BAD_CHARS = '<>:"/\\|?*'


def documents_dir():
    if os.name == 'nt':
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:   # 5 = My Documents
                return buf.value
        except Exception:
            pass
    d = os.path.join(os.path.expanduser('~'), 'Documents')
    return d if os.path.isdir(d) else os.path.expanduser('~')


def projects_root():
    cfg = load_config()
    root = cfg.get('projectsDir') or os.environ.get('PULSEGRID_PROJECTS_DIR') or os.path.join(documents_dir(), APP, 'Projects')
    try:
        os.makedirs(root, exist_ok=True)
    except OSError as exc:
        raise HostError('Cannot use the projects folder %s: %s' % (root, exc))
    return root


def safe_name(name):
    # drop path characters, control characters and invisible format characters (such as right-to-left overrides)
    n = ''.join(c for c in str(name or '')
                if c not in BAD_CHARS and unicodedata.category(c) not in ('Cc', 'Cf', 'Cs', 'Co', 'Zl', 'Zp')).strip()
    n = n[:60].strip().rstrip('. ')
    # Windows treats NUL.txt like NUL, so the part before the first dot is what counts
    if not n or n.split('.')[0].strip().upper() in RESERVED:
        n = 'Untitled song'
    return n


def unique_folder(root, base):
    name, i = base, 2
    while os.path.exists(os.path.join(root, name)):
        name = '%s (%d)' % (base, i)
        i += 1
    return name


def project_dir(folder):
    root = projects_root()
    if not folder or folder in ('.', '..') or folder != os.path.basename(folder) or any(c in BAD_CHARS for c in folder):
        raise HostError('That is not a valid project name.')
    path = os.path.join(root, folder)
    if os.path.normcase(os.path.dirname(os.path.abspath(path))) != os.path.normcase(os.path.abspath(root)):
        raise HostError('That is not a valid project name.')
    return path


def projects_payload():
    root = projects_root()
    items = []
    for entry in os.scandir(root):
        if not entry.is_dir():
            continue
        pj = os.path.join(entry.path, 'project.json')
        if not os.path.isfile(pj):
            continue
        try:
            with open(pj, encoding='utf-8') as f:
                d = json.load(f)
        except Exception:
            continue
        s = d.get('S') if isinstance(d.get('S'), dict) else {}
        items.append({'folder': entry.name, 'name': entry.name, 'modified': os.path.getmtime(pj),
                      'tracks': len(d.get('tracks') or []), 'bars': s.get('songBars'), 'tempo': d.get('tempo')})
    items.sort(key=lambda p: p['modified'], reverse=True)
    return {'root': root, 'projects': items}


def read_project(folder):
    path = project_dir(folder)
    pj = os.path.join(path, 'project.json')
    if not os.path.isfile(pj):
        raise HostError('That project could not be found.')
    with open(pj, encoding='utf-8') as f:
        return {'data': json.load(f), 'path': path}


def save_project(folder, name, data):
    if not isinstance(data, dict) or not isinstance(data.get('tracks'), list):
        raise HostError('There is nothing to save.')
    root = projects_root()
    if folder:
        path = project_dir(folder)
        os.makedirs(path, exist_ok=True)
    else:
        folder = unique_folder(root, safe_name(name))
        path = os.path.join(root, folder)
        os.makedirs(path)
    data['name'] = folder
    target = os.path.join(path, 'project.json')
    tmp = target + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f)
    if os.path.exists(target):
        try:
            shutil.copyfile(target, os.path.join(path, 'project.backup.json'))
        except OSError:
            pass
    os.replace(tmp, target)
    return {'folder': folder, 'name': folder, 'path': path}


def set_projects_root(raw):
    p = _clean_path(raw)
    if not p:
        raise HostError('Enter a folder path.')
    try:
        os.makedirs(p, exist_ok=True)
    except OSError as exc:
        raise HostError('Cannot use that folder: %s' % exc)
    cfg = load_config()
    cfg['projectsDir'] = p
    save_config(cfg)
    return projects_payload()


def reveal(folder):
    path = project_dir(folder) if folder else projects_root()
    try:
        if os.name == 'nt':
            os.startfile(path)                      # noqa: S606 - opens the folder in Explorer
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', path])
        else:
            subprocess.Popen(['xdg-open', path])
    except Exception as exc:
        raise HostError('Could not open the folder: %s' % exc)
    return {'ok': True, 'path': path}


def encode_mp3(pcm, sample_rate, channels):
    try:
        import lameenc
    except ImportError:
        lameenc = None
    if lameenc is not None:
        enc = lameenc.Encoder()
        enc.set_bit_rate(192)
        enc.set_in_sample_rate(sample_rate)
        enc.set_channels(channels)
        enc.set_quality(2)
        return bytes(enc.encode(pcm)) + bytes(enc.flush())
    ff = shutil.which('ffmpeg')
    if ff:
        proc = subprocess.run([ff, '-hide_banner', '-loglevel', 'error', '-f', 's16le', '-ar', str(sample_rate),
                               '-ac', str(channels), '-i', '-', '-b:a', '192k', '-f', 'mp3', '-'],
                              input=pcm, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout
        raise HostError('ffmpeg could not encode the MP3: %s' % proc.stderr.decode('utf-8', 'replace')[:200])
    raise HostError('MP3 export needs the LAME encoder. Run: pip install lameenc')


def export_midi(folder, raw):
    path = project_dir(folder)
    if not os.path.isdir(path):
        raise HostError('Save the project first.')
    if len(raw) < 22 or raw[:4] != b'MThd' or len(raw) > 5 * 1024 * 1024:
        raise HostError('The MIDI data was not valid.')
    fname = folder + '.mid'
    target = os.path.join(path, fname)
    with open(target + '.tmp', 'wb') as f:
        f.write(raw)
    os.replace(target + '.tmp', target)
    return {'file': fname, 'folder': path, 'path': target}


def export_audio(folder, fmt, raw):
    if fmt == 'mid':
        return export_midi(folder, raw)
    if fmt not in ('wav', 'mp3'):
        raise HostError('Unknown audio format.')
    path = project_dir(folder)
    if not os.path.isdir(path):
        raise HostError('Save the project first.')
    try:
        with wave.open(io.BytesIO(raw), 'rb') as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            pcm = w.readframes(frames)
    except Exception:
        raise HostError('The rendered audio was not a valid WAV file.')
    if width != 2 or channels not in (1, 2):
        raise HostError('Unexpected audio format.')
    fname = folder + '.' + fmt
    data = raw if fmt == 'wav' else encode_mp3(pcm, rate, channels)
    target = os.path.join(path, fname)
    with open(target + '.tmp', 'wb') as f:
        f.write(data)
    os.replace(target + '.tmp', target)
    return {'file': fname, 'folder': path, 'path': target, 'seconds': round(frames / float(rate), 2)}


# ---------------------------------------------------------------- audio host (main thread only)

_jobs = queue.Queue()
_stop = threading.Event()


def run_on_main(fn, timeout=600):
    done = threading.Event()
    box = {}

    def job():
        try:
            box['value'] = fn()
        except BaseException as exc:             # noqa: BLE001 - forwarded to the caller
            box['error'] = exc
        finally:
            done.set()

    _jobs.put(job)
    if not done.wait(timeout):
        raise HostError('The plugin host is busy. Close any open plugin window and try again.')
    if 'error' in box:
        raise box['error']
    return box['value']


class _Msg:
    """Minimal MIDI message, only used by the demo synth when mido is not installed."""

    def __init__(self, type_, note, velocity, time_):
        self.type, self.note, self.velocity, self.time = type_, note, velocity, time_


class DemoSynth:
    """Tiny built-in instrument so the whole pipeline can be tried without a real plugin."""
    is_instrument = True

    def __call__(self, messages, duration, sample_rate, num_channels=2, **_kw):
        n = int(duration * sample_rate)
        out = np.zeros((2, n), dtype=np.float32)
        ons = []
        for m in sorted(messages, key=lambda m: m.time):
            if m.type == 'note_on' and m.velocity > 0:
                ons.append([m.note, m.time, None])
            else:
                for o in reversed(ons):
                    if o[0] == m.note and o[2] is None:
                        o[2] = m.time
                        break
        for note, t0, t1 in ons:
            t1 = duration if t1 is None else t1
            i0 = int(t0 * sample_rate)
            i1 = min(n, int(t1 * sample_rate) + int(0.2 * sample_rate))
            if i1 <= i0:
                continue
            tt = np.arange(i1 - i0, dtype=np.float32) / sample_rate
            f = 440.0 * 2 ** ((note - 69) / 12)
            env = np.minimum(1.0, tt / 0.005) * np.exp(-np.maximum(0.0, tt - (t1 - t0)) * 18.0)
            tone = np.sin(2 * np.pi * f * tt) + 0.3 * np.sin(4 * np.pi * f * tt)
            out[:, i0:i1] += (0.22 * tone * env).astype(np.float32)
        return out


_plugins = {}       # (track id, path) -> {'p': plugin, 'state': last applied state}


def get_plugin(track_id, path, state_b64):
    key = (str(track_id), path)
    entry = _plugins.get(key)
    if entry is None:
        if path == DEMO_PATH:
            if np is None:
                raise HostError('numpy is not installed. Run: pip install numpy')
            plugin = DemoSynth()
        else:
            if load_plugin is None:
                raise HostError('The audio engine is not installed. Run: pip install pedalboard mido numpy')
            try:
                plugin = load_plugin(path)
            except Exception as exc:
                raise HostError('Could not load this plugin: %s' % exc)
        entry = _plugins[key] = {'p': plugin, 'state': None}
    if state_b64 and entry['state'] != state_b64:
        try:
            entry['p'].raw_state = base64.b64decode(state_b64)
        except Exception:
            pass                                  # older Pedalboard builds have no raw_state
        entry['state'] = state_b64
    return entry


def build_messages(notes, duration):
    msgs = []
    for n in notes:
        note = int(n['n'])
        start = max(0.0, float(n['t']))
        end = min(float(duration), start + max(0.01, float(n['d'])))
        vel = max(1, min(127, int(n.get('v', 100))))
        if not 0 <= note <= 127 or start >= duration:
            continue
        if MidoMessage is not None:
            msgs.append(MidoMessage('note_on', note=note, velocity=vel, time=start))
            msgs.append(MidoMessage('note_off', note=note, velocity=0, time=end))
        else:
            msgs.append(_Msg('note_on', note, vel, start))
            msgs.append(_Msg('note_off', note, 0, end))
    msgs.sort(key=lambda m: m.time)
    return msgs


def to_wav(audio, sample_rate):
    a = np.nan_to_num(np.asarray(audio, dtype=np.float32))
    if a.ndim == 1:
        a = a[None, :]
    if a.shape[0] == 1:
        a = np.vstack([a, a])
    a = a[:2]
    pcm = np.ascontiguousarray((np.clip(a, -1.0, 1.0).T * 32767.0).astype('<i2'))
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(int(sample_rate))
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def do_render(req):
    duration = float(req['duration'])
    sample_rate = int(req['sampleRate'])
    if not 0.05 <= duration <= 3600 or not 8000 <= sample_rate <= 192000:
        raise HostError('That render request is out of range.')
    notes = req.get('notes') or []
    if len(notes) > 50000:
        raise HostError('Too many notes to render at once.')
    entry = get_plugin(req['trackId'], req['path'], req.get('state'))
    plugin = entry['p']
    if getattr(plugin, 'is_instrument', True) is False:
        raise HostError('This plugin is an effect, not an instrument. Only instruments can play a track for now.')
    if MidoMessage is None and req['path'] != DEMO_PATH:
        raise HostError('mido is not installed. Run: pip install mido')
    msgs = build_messages(notes, duration)
    audio = plugin(msgs, duration=duration, sample_rate=sample_rate, num_channels=2, reset=True)
    return to_wav(audio, sample_rate)


def do_editor(req):
    if req['path'] == DEMO_PATH:
        raise HostError('The demo synth has no window.')
    entry = get_plugin(req['trackId'], req['path'], req.get('state'))
    plugin = entry['p']
    if not hasattr(plugin, 'show_editor'):
        raise HostError('This version of Pedalboard cannot show plugin windows. Update it: pip install -U pedalboard')
    plugin.show_editor()                          # blocks until the plugin window is closed
    raw = getattr(plugin, 'raw_state', None)
    if raw:
        state = base64.b64encode(bytes(raw)).decode('ascii')
        entry['state'] = state
        return {'state': state}
    return {'state': None}


# ---------------------------------------------------------------- web server

TOKEN = ''
PORT = 0
_last_ping = {'t': 0.0, 'seen': False}
_index_cache = {}


def resource_path(rel):
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def index_html():
    if 'b' not in _index_cache:
        with open(resource_path(os.path.join('static', 'index.html')), 'rb') as f:
            _index_cache['b'] = f.read().replace(b'@@PG_TOKEN_VALUE@@', TOKEN.encode('ascii'))
    return _index_cache['b']


def _clean_path(raw):
    p = (raw or '').strip().strip('"').strip("'").strip()
    return os.path.normpath(os.path.expandvars(os.path.expanduser(p))) if p else ''


class Handler(BaseHTTPRequestHandler):
    server_version = 'PulseGrid'
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype='application/json'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj).encode('utf-8'))

    def _guard(self, api):
        host = (self.headers.get('Host') or '').rsplit(':', 1)[0]
        if host not in ('127.0.0.1', 'localhost'):
            self._json(403, {'error': 'Bad host'})
            return False
        origin = self.headers.get('Origin')
        if origin and origin not in ('http://127.0.0.1:%d' % PORT, 'http://localhost:%d' % PORT):
            self._json(403, {'error': 'Bad origin'})
            return False
        if api and self.headers.get('X-Token') != TOKEN:
            self._json(403, {'error': 'Bad token'})
            return False
        return True

    def _body(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            raise HostError('Bad request.')
        if n < 0 or n > 16 * 1024 * 1024:
            raise HostError('Request too large.')
        try:
            body = json.loads(self.rfile.read(n) or b'{}')
        except ValueError:
            raise HostError('The request body is not valid JSON.')
        if not isinstance(body, dict):
            raise HostError('The request body must be a JSON object.')
        return body

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if not self._guard(path.startswith('/api/')):
            return
        if path == '/':
            self._send(200, index_html(), 'text/html; charset=utf-8')
        elif path == '/favicon.ico':
            self._send(204, b'')
        elif path == '/api/ping':
            _last_ping['t'] = time.time()
            _last_ping['seen'] = True
            self._json(200, {'ok': True, 'engine': ENGINE, 'error': ENGINE_ERROR, 'demo': DEMO})
        elif path == '/api/plugins':
            self._json(200, plugins_payload())
        elif path == '/api/projects':
            self._safe(projects_payload)
        elif path == '/api/project':
            q = parse_qs(urlsplit(self.path).query)
            self._safe(lambda: read_project((q.get('folder') or [''])[0]))
        else:
            self._json(404, {'error': 'Not found'})

    def _safe(self, fn):
        try:
            self._json(200, fn())
        except HostError as exc:
            self._json(400, {'error': str(exc)})
        except Exception as exc:                  # noqa: BLE001
            self._json(500, {'error': '%s: %s' % (type(exc).__name__, exc)})

    def _raw(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > 300 * 1024 * 1024:
            raise HostError('That upload is the wrong size.')
        return self.rfile.read(n)

    def do_POST(self):
        path = self.path.split('?', 1)[0]
        if not self._guard(True):
            return
        try:
            if path == '/api/export':
                q = parse_qs(urlsplit(self.path).query)
                raw = self._raw()
                self._json(200, export_audio((q.get('folder') or [''])[0], (q.get('fmt') or [''])[0], raw))
                return
            req = self._body()
            if path == '/api/folders':
                self._json(200, self._folders(req))
            elif path == '/api/project/save':
                self._json(200, save_project(req.get('folder'), req.get('name'), req.get('data')))
            elif path == '/api/projects/root':
                self._json(200, set_projects_root(req.get('path')))
            elif path == '/api/reveal':
                self._json(200, reveal(req.get('folder')))
            elif path in ('/api/render', '/api/editor'):
                self._plugin_call(path, req)
            else:
                self._json(404, {'error': 'Not found'})
        except HostError as exc:
            self._json(400, {'error': str(exc)})
        except Exception as exc:                  # noqa: BLE001
            self._json(500, {'error': '%s: %s' % (type(exc).__name__, exc)})

    def _folders(self, req):
        cfg = load_config()
        if req.get('add'):
            p = _clean_path(req['add'])
            if not p or not os.path.exists(p):
                raise HostError('That path does not exist: %s' % (p or req['add']))
            if os.path.isfile(p) and not _kind(p):
                raise HostError('Only .vst3 and .dll files can be added.')
            if p not in cfg['paths']:
                cfg['paths'].append(p)
        if req.get('remove') in cfg['paths']:
            cfg['paths'].remove(req['remove'])
        save_config(cfg)
        return plugins_payload()

    def _plugin_call(self, path, req):
        known = {p['path']: p for p in scan_all(load_config())}
        target = known.get(req.get('path'))
        if target is None:
            raise HostError('That plugin was not found in your plugin folders.')
        if target['kind'] == 'vst2':
            raise HostError('VST2 (.dll) plugins cannot be played yet. Use the VST3 version of this plugin if it has one.')
        if path == '/api/render':
            wav = run_on_main(lambda: do_render(req))
            self._send(200, wav, 'audio/wav')
        else:
            result = run_on_main(lambda: do_editor(req), timeout=6 * 3600)
            self._json(200, result)


# ---------------------------------------------------------------- window and main loop

def open_window(url):
    candidates = [
        r'%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe',
        r'%ProgramFiles%\Microsoft\Edge\Application\msedge.exe',
        r'%ProgramFiles%\Google\Chrome\Application\chrome.exe',
        r'%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe',
        r'%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe',
    ]
    for c in candidates:
        exe = os.path.expandvars(c)
        if os.path.exists(exe):
            try:
                subprocess.Popen([exe, '--app=' + url, '--window-size=1400,900'])
                return
            except Exception:
                pass
    webbrowser.open(url)


def watchdog(started):
    """Quit when the app window has been closed (the page pings every 5 seconds)."""
    while not _stop.is_set():
        time.sleep(2)
        now = time.time()
        if _last_ping['seen'] and now - _last_ping['t'] > 20:
            _stop.set()
        elif not _last_ping['seen'] and now - started > 120:
            _stop.set()


def main():
    global TOKEN, PORT
    ap = argparse.ArgumentParser(description='Pulse Grid Desktop')
    ap.add_argument('--port', type=int, default=47615,
                    help='port to listen on (default 47615; a free port is used if it is taken). '
                         'Keep it fixed: your saved song is stored per address, so a changing port would hide it.')
    ap.add_argument('--no-window', action='store_true', help='do not open a window, just serve')
    args = ap.parse_args()

    TOKEN = os.environ.get('PULSE_TOKEN') or secrets.token_urlsafe(24)
    try:
        httpd = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    except OSError:
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    httpd.daemon_threads = True
    PORT = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:%d/' % PORT
    print('Pulse Grid is running at', url)
    print('Audio engine:', ENGINE or ('not installed (%s)' % ENGINE_ERROR))
    if not args.no_window:
        open_window(url)
        threading.Thread(target=watchdog, args=(time.time(),), daemon=True).start()
    try:
        while not _stop.is_set():
            try:
                job = _jobs.get(timeout=0.25)
            except queue.Empty:
                continue
            job()
    except KeyboardInterrupt:
        pass
    httpd.shutdown()


if __name__ == '__main__':
    main()
