"""Independent localhost mjai service. SPDX-License-Identifier: AGPL-3.0-or-later"""
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = Path(__file__).resolve().parent
_dll = os.add_dll_directory(str(APP / 'native')) if os.name == 'nt' else None
sys.path.insert(0, str(APP / 'vendor'))

class Service:
    def __init__(self, device='cpu'):
        import torch
        self.torch = torch
        torch.set_num_threads(4)
        if device != 'cpu':
            index = int(device.split(':')[1])
            if not torch.cuda.is_available() or index >= torch.cuda.device_count():
                raise ValueError('選択されたGPUを利用できません')
        self.device = device
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.models = {}
        self.sessions = {}
        self.manifest = json.loads((APP/'models/manifest.json').read_text(encoding='utf-8'))

    def engine(self, name):
        if name not in self.manifest:
            raise ValueError('unknown model')
        if name not in self.models:
            from model import Brain, DQN
            from engine import MortalEngine
            entry = self.manifest[name]
            path = APP/'models'/entry['file']
            if hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
                raise ValueError('モデルのハッシュが一致しません')
            state = self.torch.load(path, weights_only=True, map_location='cpu')
            config = state['config']
            brain = Brain(version=4, **config['resnet'])
            dqn = DQN(version=4)
            brain.load_state_dict(state['mortal'], strict=True)
            dqn.load_state_dict(state['current_dqn'], strict=True)
            self.models[name] = MortalEngine(brain, dqn, False, 4,
                device=self.torch.device(self.device), enable_amp=self.device != 'cpu', enable_quick_eval=False,
                enable_rule_based_agari_guard=True, name=name)
        return self.models[name]

    def dispatch(self, method, path, data):
        from libriichi.mjai import Bot
        with self.lock:
            now=time.monotonic()
            for key in list(self.sessions):
                if now-self.sessions[key]['touched'] > 3600:
                    del self.sessions[key]
            if method=='GET' and path=='/v1/status':
                return {'device':self.device,'models':list(self.manifest),
                        'loaded_models':list(self.models),'sessions':len(self.sessions)}
            if method=='POST' and path in ('/v1/analyze','/v1/decide'):
                seat=data.get('seat')
                events=data.get('events')
                if type(seat) is not int or seat not in range(4):
                    raise ValueError('seat must be 0..3')
                if not isinstance(events,list) or not 3<=len(events)<=512 or not all(isinstance(e,dict) for e in events):
                    raise ValueError('expected current-hand mjai history (3..512 events)')
                if events[0].get('type')!='start_game' or events[1].get('type')!='start_kyoku':
                    raise ValueError('history must begin with start_game and start_kyoku')
                if any(e.get('type') in ('start_game','start_kyoku','end_game','end_kyoku') for e in events[2:]):
                    raise ValueError('provide a single current hand')
                bot=Bot(self.engine(data.get('model')),seat)
                reaction=None
                for i,event in enumerate(events):
                    event=dict(event)
                    event['can_act']=i==len(events)-1
                    reaction=bot.react(json.dumps(event))
                result=json.loads(reaction or '{"type":"none"}')
                preferred=result.get('type','none')
                if preferred=='reach':
                    result=json.loads(bot.react(json.dumps({'type':'reach','actor':seat})) or '{"type":"none"}')
                if path=='/v1/decide':
                    # A declaration and its discard are one atomic decision for the client.
                    action={key:value for key,value in result.items() if key!='meta'}
                    return {'model':data['model'],'riichi':preferred=='reach','action':action}
                meta=result.get('meta',{})
                mask=meta.get('mask_bits',0)
                values=iter(meta.get('q_values',[]))
                tiles=[str(n)+s for s in 'mps' for n in range(1,10)]+list('ESWNPFC')+['5mr','5pr','5sr']
                candidates=[]
                for action in range(46):
                    if mask & (1<<action):
                        value=next(values)
                        if action<37: candidates.append({'pai':tiles[action],'value':value})
                candidates.sort(key=lambda row:row['value'],reverse=True)
                return {'model':data['model'],'preferred_action':preferred,'candidates':candidates}
            if method=='POST' and path=='/v1/sessions':
                seat=data.get('seat')
                if type(seat) is not int or seat not in range(4):
                    raise ValueError('seat must be 0..3')
                if len(self.sessions)>=32:
                    raise ValueError('session limit reached; close an existing session')
                name=data.get('model')
                engine=self.engine(name)
                key=secrets.token_urlsafe(18)
                self.sessions[key]={'bot':Bot(engine,seat),'seq':0,'touched':now,
                    'last_digest':None,'last_response':None,'started':False,'ended':False}
                return {'session_id':key,'next_sequence':0,'model':name,'seat':seat}
            parts=path.strip('/').split('/')
            if len(parts) not in (3,4) or parts[:2]!=['v1','sessions']:
                raise KeyError('unknown endpoint')
            key=parts[2]
            if key not in self.sessions:
                raise KeyError('unknown or expired session')
            session=self.sessions[key]
            if method=='DELETE' and len(parts)==3:
                del self.sessions[key]
                return {'closed':True}
            if method!='POST' or len(parts)!=4 or parts[3]!='events':
                raise KeyError('unknown endpoint')
            seq=data.get('sequence')
            if type(seq) is not int:
                raise ValueError('sequence must be an integer')
            digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
            if seq==session['seq']-1 and digest==session['last_digest']:
                return session['last_response']
            if seq!=session['seq']:
                raise ValueError('sequence mismatch; do not replay events')
            events=data.get('events')
            if not isinstance(events,list) or not 1<=len(events)<=256:
                raise ValueError('events must contain 1..256 mjai event objects')
            if not all(isinstance(e,dict) and isinstance(e.get('type'),str) for e in events):
                raise ValueError('invalid event object')
            if session['ended'] or (not session['started'] and events[0]['type']!='start_game'):
                raise ValueError('new sessions must begin with start_game')
            if any(e['type']=='start_game' for e in events[(0 if session['started'] else 1):]):
                raise ValueError('start_game may only occur once')
            if any(e['type']=='end_game' for e in events[:-1]):
                raise ValueError('end_game must be the final event')
            started=time.perf_counter()
            try:
                reactions=[json.loads(session['bot'].react(json.dumps(event)) or '{"type":"none"}') for event in events]
            except Exception as exc:
                # Rust may have updated part of the history. Never reuse that state.
                del self.sessions[key]
                raise ValueError('invalid mjai history; session closed, create a new session') from exc
            response={'reactions':reactions,'next_sequence':seq+1,
                      'elapsed_ms':round((time.perf_counter()-started)*1000,3)}
            session.update(seq=seq+1,touched=now,last_digest=digest,last_response=response,
                           started=True,ended=events[-1]['type']=='end_game')
            return response

def server_for(service, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def respond(self,status,data):
            content=json.dumps(data,ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(content)))
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            self.wfile.write(content)
        def handle_request(self):
            if self.headers.get('Origin'):
                self.respond(403,{'error':'browser origins are not allowed'}); return
            expected='Bearer '+service.token
            if not hmac.compare_digest(self.headers.get('Authorization',''),expected):
                self.respond(401,{'error':'invalid API token'}); return
            try:
                length=int(self.headers.get('Content-Length','0'))
                if length<0 or length>1048576:
                    self.respond(413,{'error':'request too large'}); return
                self.connection.settimeout(10)
                data=json.loads(self.rfile.read(length)) if length else {}
                if not isinstance(data,dict):
                    raise ValueError('JSON object required')
                result=service.dispatch(self.command,self.path,data)
                self.respond(200,result)
            except KeyError as exc: self.respond(404,{'error':str(exc)})
            except (ValueError,TypeError,TimeoutError) as exc: self.respond(400,{'error':str(exc)})
            except Exception: self.respond(500,{'error':'internal error; restart service if it persists'})
        do_GET=handle_request
        do_POST=handle_request
        do_DELETE=handle_request
    class Server(ThreadingHTTPServer):
        daemon_threads=True
    return Server(('127.0.0.1',port),Handler)
