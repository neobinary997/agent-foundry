import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Inventory(BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(0.8 if self.path == "/delayed" else 0.005)
        self.send_response(204)
        self.end_headers()


ThreadingHTTPServer(("", 8080), Inventory).serve_forever()
