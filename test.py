"""로컬 파일 서버에서 잘못된 경로와 정상 경로를 비교한다."""
import http.server, threading, urllib.request, urllib.error, os
from pathlib import Path
os.chdir(Path(__file__).parent/'web')
with http.server.ThreadingHTTPServer(('127.0.0.1',0),http.server.SimpleHTTPRequestHandler) as s:
    threading.Thread(target=s.serve_forever,daemon=True).start()
    url='http://127.0.0.1:'+str(s.server_port)
    for path, expected in [('/',200),('/heath',404),('/health',200)]:
        try:
            r=urllib.request.urlopen(url+path)
        except urllib.error.HTTPError as e:
            r=e
        print('GET',path,r.code)
        assert r.code==expected
        if path=='/health': assert r.read().strip()==b'OK'
    s.shutdown()
