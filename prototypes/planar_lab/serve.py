"""Local-only Planar Lab. Run with Python, not Blender."""
import argparse
from functools import partial
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STAGES = json.loads((HERE/'recipe.json').read_text(encoding='utf8'))
FIELDS = {key:(low,high,step) for _,_,args in STAGES for key,_,_,low,high,step,_ in args}
LOCK = threading.Lock()


def checked(recipe):
    flags = recipe['enabled']
    if type(flags) != list or len(flags)!=len(STAGES) or not all(type(v)==bool for v in flags):
        raise ValueError('Invalid stages')
    result = dict(enabled=flags)
    for k,(lo,hi,step) in FIELDS.items():
        v = recipe[k]
        if type(v) not in (int,float) or not lo <= v <= hi:
            raise ValueError('Invalid '+k)
        result[k] = int(v) if step==1 else v
    return result


def build(blender, sources, root, recipe):
    directory = Path(tempfile.mkdtemp(prefix='run-',dir=root))
    (directory/'job.json').write_text(json.dumps(dict(sources=sources,recipe=recipe)),encoding='utf8')
    with (directory/'worker.log').open('w') as log:
        subprocess.run([blender,'-b','--factory-startup','--disable-autoexec','--python-exit-code','1',
                        '--python',str(HERE/'worker.py'),'--',str(directory)],
                       stdout=log,stderr=subprocess.STDOUT,check=True,timeout=180)
    result = json.loads((directory/'result.json').read_text(encoding='utf8'))
    with zipfile.ZipFile(directory/'models.zip','w') as output:
        output.writestr('recipe.json',json.dumps(recipe,indent=2))
        for i,model in enumerate(result['models']):
            if 'error' not in model:
                output.write(directory/f'{i}.blend',model['name']+'-planar.blend')
    result['run'] = directory.name
    return result


class Handler(BaseHTTPRequestHandler):
    def reply(self, data, kind='application/json', status=200, name=None):
        if kind=='application/json':
            data = json.dumps(data,separators=(',',':')).encode()
        self.send_response(status)
        self.send_header('Content-Type',kind)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        if name:
            self.send_header('Content-Disposition',f'attachment; filename="{name}"')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        return self.headers.get('Host') in (f'localhost:{self.server.server_port}',
                                           f'127.0.0.1:{self.server.server_port}')

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        if self.path=='/recipe':
            return self.reply(dict(stages=STAGES,folder=self.server.folder))
        static = {'/':('index.html','text/html; charset=utf-8'),
                  '/app.js':('app.js','application/javascript'),
                  '/view.js':('view.js','application/javascript'),
                  '/style.css':('style.css','text/css')}
        if self.path in static:
            file,kind = static[self.path]
            return self.reply((HERE/file).read_bytes(),kind)
        match = re.fullmatch(r'/download/(run-[a-z0-9_-]+)/(models\.zip|[0-9]+\.blend)',self.path)
        if match:
            file = self.server.root / match[1] / match[2]
            if file.is_file():
                return self.reply(file.read_bytes(),'application/octet-stream',name='planar-'+file.name)
        self.send_error(404)

    def do_POST(self):
        if (not self.allowed() or self.path!='/preview' or
                self.headers.get('Origin') != 'http://'+self.headers['Host'] or
                self.headers.get('Content-Type')!='application/json'):
            return self.send_error(403)
        try:
            length = int(self.headers.get('Content-Length',0))
            if not 0<length<=2048:
                raise ValueError('Invalid body')
            recipe = checked(json.loads(self.rfile.read(length)))
        except (ValueError,TypeError,KeyError):
            return self.reply(dict(error='Invalid recipe'),status=400)
        if not LOCK.acquire(blocking=False):
            return self.reply(dict(error='Blender is busy in another window. Retry shortly.'),status=409)
        try:
            data = self.server.build(recipe)
            self.reply(data)
        except subprocess.SubprocessError:
            self.reply(dict(error='Blender failed or timed out. Check the worker log.'),status=500)
        finally:
            LOCK.release()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input',type=Path,default=ROOT/'planarized'/'sources')
    parser.add_argument('--blender',default=shutil.which('blender') or
                        r'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe')
    parser.add_argument('--port',type=int,default=8765)
    args = parser.parse_args()
    sources = [str(p.resolve()) for p in sorted(args.input.glob('*.blend')) if p.is_file()]
    if not sources or not Path(args.blender).is_file():
        parser.error('Provide a folder of .blend models and a Blender executable')
    server = ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    server.folder = args.input.resolve().name
    with tempfile.TemporaryDirectory(prefix='planar-lab-') as cache:
        server.root = Path(cache)
        server.build = partial(build,args.blender,sources,server.root)
        print(f'Planar Lab: http://127.0.0.1:{args.port}/',flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__=='__main__':
    main()
