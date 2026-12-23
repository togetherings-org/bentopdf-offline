"""Serves a build with nginx, as a box would: our nginx/bentopdf.conf inside a server section like Internet-in-a-Box's.

    python3 tests/serve.py dist/bentopdf-offline-box-0.1.0 --port 8088
"""
import argparse
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

# From Internet-in-a-Box's nginx.conf and its server.conf: it calls files of types it doesn't know web pages.
NGINX = """
worker_processes 2;
daemon off;
pid {work}/nginx.pid;
error_log {work}/error.log;
events {{ worker_connections 768; }}
http {{
    include /etc/nginx/mime.types;
    default_type text/html;
    access_log {work}/access.log;
    client_body_temp_path {work}/body;
    proxy_temp_path {work}/proxy;
    fastcgi_temp_path {work}/fastcgi;
    uwsgi_temp_path {work}/uwsgi;
    scgi_temp_path {work}/scgi;
    server {{
        listen 127.0.0.1:{port};
        root /nowhere;
        include {work}/bentopdf.conf;
    }}
}}
"""


class Server:
    def __init__(self, build, port):
        self.build, self.port = Path(build).resolve(), port

    def __enter__(self):
        self.folder = tempfile.TemporaryDirectory()
        work = Path(self.folder.name)
        work.chmod(0o755)
        config = (self.build / "nginx.conf").read_text(encoding="utf-8")
        config, changed = re.subn(r"root /library/www/html;", f"root {self.build};", config)
        assert changed == 1
        (work / "bentopdf.conf").write_text(config, encoding="utf-8")
        user = "user root;" if subprocess.run(["id", "-u"], capture_output=True, text=True).stdout.strip() == "0" else ""
        (work / "nginx.conf").write_text(user + NGINX.format(work=work, port=self.port), encoding="utf-8")
        self.process = subprocess.Popen(["nginx", "-p", str(work), "-e", f"{work}/error.log", "-c", f"{work}/nginx.conf"])
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/bentopdf/", timeout=1)
                return self
            except OSError:
                time.sleep(0.1)
        sys.exit("nginx didn't start: " + (work / "error.log").read_text())

    def __exit__(self, *_):
        self.process.terminate()
        self.process.wait()
        self.folder.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("build")
    parser.add_argument("--port", type=int, default=8088)
    options = parser.parse_args()
    with Server(options.build, options.port) as server:
        print(f"http://127.0.0.1:{server.port}/bentopdf/ (Ctrl+C to stop)")
        try:
            server.process.wait()
        except KeyboardInterrupt:
            pass
