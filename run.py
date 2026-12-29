"""Serve the app directory on this computer. There is no upload endpoint."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import webbrowser

APP = Path(__file__).resolve().parent / "app"
HOST = "127.0.0.1"
PORT = 8660


class AppFiles(SimpleHTTPRequestHandler):
    # Windows may map JS modules to a text type that browsers reject.
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".bcmap": "application/octet-stream",
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".svg": "image/svg+xml",
        ".webp": "image/webp",
        ".woff": "font/woff",
    }

    def end_headers(self):
        path = self.path.split("?", 1)[0].lower()
        if path.endswith((".webp", ".woff", ".svg", ".bcmap", ".ttf", ".pfb")):
            self.send_header("Cache-Control", "public, max-age=86400")
        else:
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404, "Not Found")
        return None


def main():
    handler = partial(AppFiles, directory=str(APP))
    url = f"http://{HOST}:{PORT}/"
    try:
        server = ThreadingHTTPServer((HOST, PORT), handler)
    except OSError as error:
        raise SystemExit(f"Could not start Indexleaf at {url}\n{error}") from error
    with server:
        print(f"Open {url} in your browser. Press Ctrl+C here to stop.", flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Stopped.")


if __name__ == "__main__":
    main()
