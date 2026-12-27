"""GitHub, stood in for on this computer, for packaged_run.py: one release, served over HTTP on the loopback address.

The product has no switch that sends its updates elsewhere. So the copy under test is changed (pointed_at), as
packaged_run.py changes the copy that is to hang: its two addresses, and the one line that takes HTTPS alone. Apart from
packaged_run.py, which installs the guard as it is read, so that tests/test_update.py can try this part."""
import hashlib, http.server, json, re, threading

def pointed_at(code, base):
    """guard_update.py's code, asking `base` in GitHub's place. ValueError when a line it changes is not there once."""
    for old, new in (("LATEST = f'https://api.github.com/", f"LATEST = f'{base}/"), ("FILES = f'https://github.com/", f"FILES = f'{base}/"),
                     ("if not url.startswith('https://'):", f"if not url.startswith(('https://', '{base}/')):")):
        if code.count(old) != 1: raise ValueError(f'guard_update.py does not have this once: {old}')
        code = code.replace(old, new)
    return code

class Release:
    """Serves one release: `data`, the zip of version `version`. base: the address to point the copy at. asked: the paths that
    were asked for, in order. close() ends it."""
    def __init__(self):
        release = self
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                release.asked.append(self.path)
                answer = release.answers.get(self.path)
                if answer is None: self.send_error(404); return
                self.send_response(200); self.send_header('Content-Length', str(len(answer))); self.end_headers(); self.wfile.write(answer)
            def log_message(self, *args): pass
        self.asked, self.answers = [], {}
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def publish(self, code, version, data):
        """code: the pointed_at guard_update.py, for the repository it names. Returns the two paths a download takes."""
        repository = re.search(r"^REPOSITORY = '([^']+)'", code, re.M).group(1)
        name = f'BambuFilamentGuard-{version}.zip'
        latest, zipped = f'/repos/{repository}/releases/latest', f'/{repository}/releases/download/v{version}/{name}'
        asset = {'name': name, 'digest': 'sha256:' + hashlib.sha256(data).hexdigest(), 'browser_download_url': self.base + zipped}
        self.answers = {latest: json.dumps({'tag_name': 'v' + version, 'draft': False, 'prerelease': False, 'assets': [asset]}).encode(), zipped: data}
        return [latest, zipped]

    def close(self):
        self.server.shutdown(); self.server.server_close()
