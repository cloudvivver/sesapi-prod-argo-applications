"""Offline rehearsal fixture. Only run inside a dedicated network namespace."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import time


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        print(time.monotonic_ns(), self.path in ('/login', '/health'), flush=True)
        if self.path not in ('/login','/health'):
            self.send_error(404)
            return
        case = self.server.case
        if case == 'disconnect':
            self.close_connection = True
            return
        if case == 'timeout':
            time.sleep(35)
        status = {'redirect':302,'error':503}.get(case,200)
        body = (b'<form><input type="password"></form>' if self.path == '/login'
                else b'{"status":"ok","checks":{"database":"ok","migrations":"ok"}}')
        if case == 'invalid':
            body = b'bad'
        self.send_response(status)
        if case == 'redirect':
            self.send_header('Location','/forbidden')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('case',choices=['valid','invalid','disconnect','timeout','redirect','error'])
    server = ThreadingHTTPServer(('127.0.0.1',3000), Handler)
    server.case = parser.parse_args().case
    server.serve_forever()
