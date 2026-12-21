#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ruleling host HTTP server for the T113 voice box.

Stdlib-only (board Python is 3.7).  Three client types share the same JSON
API and poll it periodically: browser dashboard, phone app and the 4.3-inch
display terminal.

Endpoints:

    GET  /                     embedded dashboard (polls the same API)
    GET  /api/v1/overview      devices + controllers + events + asr in one shot
    GET  /api/v1/asr?limit=N   recent ASR/injected text records
    GET  /api/v1/actions?limit=N  recent rule-engine action/audit records
    POST /api/v1/text          inject text into the rule engine {"text": "..."}

A background aggregator thread polls downstream DOP controllers so API reads
are served from cache instead of hitting every device per request.  The same
cache is the future trigger source for sensor-based persistent rules.

Security note: development build is plain HTTP on the LAN.  If HOST_API_TOKEN
is set, POST /api/v1/text requires a matching X-Token header.  TLS and proper
authentication are vendor hardening, same boundary as the panel firmware.
"""
from __future__ import print_function

import json
import os
import sys
import threading
import time

try:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlparse
except ImportError:  # pragma: no cover
    raise

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PORT = int(os.environ.get('HOST_SERVER_PORT', '80'))
REGISTRY_PATH = os.environ.get('DEVICE_REGISTRY', '/opt/device_registry.json')
ASR_RESULTS = os.environ.get('ASR_RESULTS_FILE', '/tmp/asr-results.jsonl')
ACTIONS_FILE = os.environ.get('HOME_VOICE_EVENTS', '/tmp/home-actions.jsonl')
STATUS_LOG = '/tmp/vad-asr-status.log'
API_TOKEN = os.environ.get('HOST_API_TOKEN', '')
POLL_INTERVAL = float(os.environ.get('HOST_POLL_INTERVAL', '2.0'))
EVENTS_CACHE_MAX = 200

log_lock = threading.Lock()


def log(message):
    with log_lock:
        print('%.3f %s' % (time.time(), message), flush=True)


def read_jsonl_tail(path, limit):
    rows = []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    except Exception:
        pass
    return rows[-limit:]


class StateAggregator(threading.Thread):
    """Polls downstream DOP controllers and caches device state/events."""

    def __init__(self, registry_path):
        threading.Thread.__init__(self)
        self.daemon = True
        self.registry_path = registry_path
        self.adapter = None
        self.lock = threading.Lock()
        self.devices = {}
        self.controllers = {}
        self.events = []
        self.last_seq = {}
        self.last_poll_ok = 0
        self.poll_count = 0
        self.errors = []

    def _load_adapter(self):
        try:
            import device_adapter_dop
            self.adapter = device_adapter_dop.DopHttpDeviceAdapter(registry_path=self.registry_path)
            return True
        except Exception as exc:
            self._record_error('adapter-init: %s' % exc)
            return False

    def _record_error(self, message):
        with self.lock:
            self.errors.append({'ts': int(time.time()), 'message': message})
            self.errors = self.errors[-20:]

    def run(self):
        while not self._load_adapter():
            time.sleep(3)
        log('aggregator: adapter ready, polling every %.1fs' % POLL_INTERVAL)
        while True:
            started = time.time()
            try:
                self._poll_once()
            except Exception as exc:
                self._record_error('poll: %s' % exc)
            elapsed = time.time() - started
            time.sleep(max(0.5, POLL_INTERVAL - elapsed))

    def _poll_once(self):
        self.adapter.reload()
        registry_devices = self.adapter.devices()
        new_devices = {}
        failures = 0
        for device_id in sorted(registry_devices):
            info = self.adapter.state(device_id)
            if info.get('protocol_status') or info.get('error'):
                failures += 1
                with self.lock:
                    cached = self.devices.get(device_id) or {}
                merged = dict(cached)
                merged['device_id'] = device_id
                merged['unreachable'] = True
                merged['detail'] = info.get('detail') or info.get('error') or 'unreachable'
                new_devices[device_id] = merged
                continue
            entry = {
                'device_id': device_id,
                'controller_id': info.get('controller_id'),
                'status': info.get('status'),
                'properties': info.get('properties') or {},
                'updated_at': info.get('updated_at'),
                'unreachable': False,
            }
            reg = registry_devices.get(device_id) or {}
            entry['device_type'] = reg.get('device_type') or 'unknown'
            entry['zone_id'] = reg.get('zone_id') or ''
            entry['display_name'] = reg.get('display_name') or device_id
            new_devices[device_id] = entry

        new_controllers = {}
        for controller_id in sorted(self.adapter.controllers()):
            ctrl = self.adapter.get_controller(controller_id)
            healthy = bool(ctrl.get('controller_id'))
            new_controllers[controller_id] = {
                'controller_id': controller_id,
                'healthy': healthy,
                'fw_version': ctrl.get('fw_version') or '',
                'protocol': ctrl.get('protocol') or '',
                'device_count': len(ctrl.get('devices') or []),
                'detail': '' if healthy else (ctrl.get('detail') or ctrl.get('error') or 'unreachable'),
            }
            events_info = self.adapter.events(controller_id, self.last_seq.get(controller_id, 0))
            for item in events_info.get('events') or []:
                seq = item.get('seq') or 0
                item = dict(item)
                item['controller_id'] = controller_id
                with self.lock:
                    self.events.append(item)
                    self.events = self.events[-EVENTS_CACHE_MAX:]
                if seq > self.last_seq.get(controller_id, 0):
                    self.last_seq[controller_id] = seq

        with self.lock:
            self.devices = new_devices
            self.controllers = new_controllers
            if failures == 0:
                self.last_poll_ok = int(time.time())
            self.poll_count += 1

    def snapshot(self):
        with self.lock:
            return {
                'devices': [dict(v) for v in sorted(self.devices.values(), key=lambda x: x.get('device_id', ''))],
                'controllers': [dict(v) for v in sorted(self.controllers.values(), key=lambda x: x.get('controller_id', ''))],
                'events_tail': [dict(e) for e in self.events[-20:]],
                'last_poll_ok': self.last_poll_ok,
                'poll_count': self.poll_count,
                'errors': list(self.errors[-5:]),
            }


class RuleEngineProxy(object):
    """Lazy in-process rule engine shared by text injection."""

    def __init__(self):
        self.engine = None
        self.failed = None
        self.lock = threading.Lock()

    def process(self, text):
        with self.lock:
            if self.engine is None and self.failed is None:
                try:
                    import home_voice_rules
                    self.engine = home_voice_rules.HomeVoiceRuleEngine()
                except Exception as exc:
                    self.failed = str(exc)
            if self.engine is None:
                return {'error': 'rule_engine_unavailable', 'detail': self.failed}
            try:
                return self.engine.process(text)
            except Exception as exc:
                return {'error': 'rule_engine_error', 'detail': str(exc)}


AGGREGATOR = StateAggregator(REGISTRY_PATH)
RULES = RuleEngineProxy()


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ruleling Host</title>
<style>
body{background:#102027;color:#eceff1;font-family:sans-serif;margin:0;padding:12px}
h1{font-size:18px;margin:4px 0 12px}
h2{font-size:14px;color:#80cbc4;margin:14px 0 6px}
.grid{display:flex;flex-wrap:wrap;gap:8px}
.card{background:#1c313a;border-radius:8px;padding:10px 12px;min-width:130px}
.card .name{font-size:13px;color:#b0bec5}
.card .state{font-size:20px;font-weight:bold;margin-top:4px}
.card .detail{font-size:11px;color:#90a4ae;margin-top:4px}
.on{color:#a5d6a7}.off{color:#ef9a9a}.open{color:#a5d6a7}.closed{color:#ef9a9a}
.stale{opacity:.45}
.list{font-size:12px;line-height:1.7;max-height:180px;overflow-y:auto;background:#0a161b;padding:8px;border-radius:6px}
.ctrl{font-size:12px;color:#b0bec5}
.bad{color:#ef9a9a}
input,button{font-size:15px;padding:7px;border-radius:6px;border:1px solid #37474f;background:#1c313a;color:#eceff1}
button{background:#00695c;cursor:pointer}
#answer{color:#ffcc80;font-size:13px;margin-top:6px}
</style>
</head>
<body>
<h1>Ruleling Host <span class="ctrl" id="meta"></span></h1>
<div>
<input id="cmd" size="28" placeholder="输入文本命令，如：打开客厅灯">
<button onclick="sendCmd()">执行</button>
<div id="answer"></div>
</div>
<h2>设备</h2>
<div class="grid" id="devices"></div>
<h2>控制器</h2>
<div class="ctrl" id="controllers"></div>
<h2>最近事件</h2>
<div class="list" id="events"></div>
<h2>最近识别</h2>
<div class="list" id="asr"></div>
<script>
function esc(s){return String(s==null?'':s).replace(/[&<>]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;'}[c]})}
function fmtProps(p){
  var parts=[];
  if(p.state)parts.push(p.state);
  if(p.speed!=null&&p.speed>0)parts.push('speed '+p.speed);
  if(p.illuminance!=null)parts.push(p.illuminance+' lx'+(p.dark?' dark':''));
  if(p.temperature!=null)parts.push(Number(p.temperature).toFixed(1)+'°C '+p.humidity+'%');
  return parts.join(' · ');
}
function refresh(){
  fetch('/api/v1/overview').then(function(r){return r.json()}).then(function(d){
    document.getElementById('meta').textContent='polls '+d.aggregator.poll_count+(d.server_time?'':'');
    var dev=d.devices.map(function(x){
      var st=(x.properties&&x.properties.state)||'';
      var cls=x.unreachable?'stale':st;
      var detail=x.unreachable?esc(x.detail||'unreachable'):esc(fmtProps(x.properties||{}));
      return '<div class="card '+cls+'"><div class="name">'+esc(x.display_name||x.device_id)+'</div>'+
        '<div class="state '+cls+'">'+esc(st||(x.unreachable?'离线':'-'))+'</div>'+
        '<div class="detail">'+detail+'</div></div>';
    }).join('');
    document.getElementById('devices').innerHTML=dev||'<span class="ctrl">暂无设备</span>';
    document.getElementById('controllers').innerHTML=d.controllers.map(function(c){
      return '<div class="'+(c.healthy?'':'bad')+'">'+esc(c.controller_id)+' '+(c.healthy?'在线':'离线 '+esc(c.detail))+
        ' '+esc(c.fw_version)+' devices:'+c.device_count+'</div>';
    }).join('');
    document.getElementById('events').innerHTML=d.events_tail.slice().reverse().map(function(e){
      return '<div>#'+e.seq+' '+esc(e.device_id)+' '+esc(e.event)+' '+esc(JSON.stringify(e.data))+'</div>';
    }).join('')||'<div class="ctrl">空</div>';
    document.getElementById('asr').innerHTML=d.asr_tail.slice().reverse().map(function(r){
      var rr=r.rule_result||{};
      return '<div>'+esc(r.text)+' → '+esc(rr.intent||rr.result||'')+'</div>';
    }).join('')||'<div class="ctrl">空</div>';
  }).catch(function(){});
}
function sendCmd(){
  var t=document.getElementById('cmd').value;
  if(!t)return;
  fetch('/api/v1/text',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:t})})
    .then(function(r){return r.json()}).then(function(d){
      document.getElementById('answer').textContent=d.response_text||d.intent||d.result||JSON.stringify(d).slice(0,160);
      refresh();
    });
  document.getElementById('cmd').value='';
}
document.getElementById('cmd').addEventListener('keydown',function(e){if(e.key==='Enter')sendCmd()});
refresh();setInterval(refresh,2000);
</script>
</body>
</html>
"""


def json_response(handler, status, obj):
    body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
    handler.send_response(status)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class HostHandler(BaseHTTPRequestHandler):
    server_version = 'RulelingHost/0.1'

    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == '/' or path == '/index.html':
            body = DASHBOARD_HTML.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == '/api/v1/overview':
            snap = AGGREGATOR.snapshot()
            json_response(self, 200, {
                'server_time': int(time.time()),
                'devices': snap['devices'],
                'controllers': snap['controllers'],
                'events_tail': snap['events_tail'],
                'asr_tail': read_jsonl_tail(ASR_RESULTS, 8),
                'aggregator': {
                    'last_poll_ok': snap['last_poll_ok'],
                    'poll_count': snap['poll_count'],
                    'errors': snap['errors'],
                },
            })
            return
        if path == '/api/v1/asr':
            query = parse_qs(parsed.query)
            limit = int((query.get('limit') or ['20'])[0])
            json_response(self, 200, {'records': read_jsonl_tail(ASR_RESULTS, min(limit, 100))})
            return
        if path == '/api/v1/actions':
            query = parse_qs(parsed.query)
            limit = int((query.get('limit') or ['20'])[0])
            json_response(self, 200, {'records': read_jsonl_tail(ACTIONS_FILE, min(limit, 100))})
            return
        json_response(self, 404, {'error': 'not_found', 'path': path})

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != '/api/v1/text':
            json_response(self, 404, {'error': 'not_found', 'path': parsed.path})
            return
        if API_TOKEN and self.headers.get('X-Token') != API_TOKEN:
            json_response(self, 403, {'error': 'invalid_token'})
            return
        try:
            length = int(self.headers.get('Content-Length') or '0')
        except ValueError:
            length = 0
        if length <= 0 or length > 4096:
            json_response(self, 400, {'error': 'bad_length'})
            return
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode('utf-8'))
        except Exception:
            json_response(self, 400, {'error': 'bad_json'})
            return
        text = (payload.get('text') or '').strip()
        if not text:
            json_response(self, 400, {'error': 'empty_text'})
            return
        result = RULES.process(text)
        record = {
            'ts': time.time(),
            'text': text,
            'source': payload.get('source') or 'text_inject',
            'rule_result': result,
        }
        try:
            with open(ASR_RESULTS, 'a', encoding='utf-8') as f:
                f.write(json.dumps(record, ensure_ascii=False) + '\n')
        except Exception as exc:
            log('inject-record-error: %s' % exc)
        log('injected text: %s -> %s' % (text, result.get('intent') or result.get('result') or 'result'))
        json_response(self, 200, result)


def main():
    AGGREGATOR.start()
    server = ThreadingHTTPServer(('0.0.0.0', PORT), HostHandler)
    log('ruleling host server listening on port %d' % PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
