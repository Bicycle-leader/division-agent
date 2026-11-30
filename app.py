"""Browser application and source lookup for the local land-movement library."""
import argparse
import hashlib
import json
import os
import re
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from landqa import DOCUMENTS, ROOT, Library, terms_for

DEFAULT_SOURCE_DIR = Path(r"D:\수수료 사례 캡처")
HASHES = {
    "cases": "b0f103b78ae9228497fe43ffcb55f228bb429c2b295b94f96e0d6a075f90e299",
    "handbook": "52955d214516a072befd1e88ae0d13afc5e6f7b202f6ac33d7376fe36c9f2e36",
}
ASSETS = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
          "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}


def source_files(folder):
    verified = {}
    for key, (title, _) in DOCUMENTS.items():
        path = folder / (title + ".pdf")
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
        if digest == HASHES[key]:
            verified[key] = path
    return verified


def make_handler(library, originals):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            # Queries and cadastral details stay in the current browser session.
            pass

        def send_data(self, status, content, mime):
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(content)

        def send_json(self, obj, status=200):
            self.send_data(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

        def same_host(self):
            allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            return self.headers.get("Host", "").lower() in allowed

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self.same_host():
                return self.send_json({"error": "로컬 주소를 사용해 주세요."}, 403)
            path = urlsplit(self.path).path
            if path in ASSETS:
                name, mime = ASSETS[path]
                return self.send_data(200, (ROOT / "web" / name).read_bytes(), mime)
            if path == "/api/status":
                state = library.status()
                for doc in state["documents"]:
                    doc["available"] = doc["id"] in originals
                return self.send_json(state)
            if path.startswith("/pdf/") and path[5:] in DOCUMENTS:
                pdf = originals.get(path[5:])
                if pdf is None or not pdf.is_file():
                    return self.send_data(404, "원본 PDF를 찾지 못했거나 검색 자료와 판본이 다릅니다. 2022년 원본 두 권의 위치를 확인하고 프로그램을 다시 실행해 주세요.".encode(), "text/plain")
                return self.send_pdf(pdf)
            self.send_json({"error": "요청한 경로가 없습니다."}, 404)

        def send_pdf(self, path):
            # Byte ranges let the PDF viewer jump to a cited page without
            # downloading the whole volume. Only the two verified files are served.
            with path.open("rb") as stream:
                size = os.fstat(stream.fileno()).st_size
                start, end = 0, size - 1
                request_range = self.headers.get("Range")
                if request_range:
                    match = re.fullmatch(r"bytes=(\d{0,16})-(\d{0,16})", request_range)
                    if match and any(match.groups()):
                        start = int(match[1]) if match[1] else max(0, size - int(match[2]))
                        end = min(end, int(match[2])) if match[1] and match[2] else end
                    else:
                        start = size
                    if start > end:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.end_headers()
                        return
                self.send_response(206 if request_range else 200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", "inline")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(end - start + 1))
                if request_range:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                if self.command == "HEAD":
                    return
                stream.seek(start)
                remaining = end - start + 1
                try:
                    while remaining:
                        block = stream.read(min(65536, remaining))
                        if not block:
                            break
                        self.wfile.write(block)
                        remaining -= len(block)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

        def do_POST(self):
            if not self.same_host() or (self.headers.get("Origin") and
                    self.headers["Origin"] != "http://" + self.headers["Host"]):
                return self.send_json({"error": "로컬 페이지에서 질문해 주세요."}, 403)
            if urlsplit(self.path).path != "/api/ask":
                return self.send_json({"error": "요청한 경로가 없습니다."}, 404)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 120_000 or self.headers.get_content_type() != "application/json":
                    raise ValueError
                obj = json.loads(self.rfile.read(length))
                if not isinstance(obj, dict) or not isinstance(obj.get("question"), str):
                    raise ValueError
                question = obj["question"].strip()
                history = obj.get("history", [])
                if not 0 < len(question) <= 2000 or not isinstance(history, list) or len(history) > 6:
                    raise ValueError
                if any(not isinstance(h, dict) or not isinstance(h.get("question"), str)
                       or len(h["question"]) > 2000 for h in history):
                    raise ValueError
            except (ValueError, UnicodeError, RecursionError):
                return self.send_json({"error": "질문은 1~2,000자로 입력해 주세요."}, 400)
            answer = library.ask(question, history)
            for source in answer["sources"]:
                if source["doc"] not in originals:
                    source["url"] = ""
            self.send_json(answer)

    return Handler


def main():
    parser = argparse.ArgumentParser(description="토지이동 실무 질의 · 2022년 자료")
    commands = parser.add_subparsers(dest="action")
    serve = commands.add_parser("serve", help="로컬 질의 화면 열기")
    serve.add_argument("--port", type=int, default=0, help="0이면 사용 가능한 포트를 자동 선택")
    serve.add_argument("--no-browser", action="store_true")
    serve.add_argument("--source-dir", type=Path, help="두 원본 PDF가 있는 폴더")
    for cmd, help_text in [("ask", "질문과 근거 답변"), ("search", "원문 검색"), ("show", "항목 전문")]:
        sub = commands.add_parser(cmd, help=help_text)
        sub.add_argument("query", help="질문 또는 항목 ID")
        if cmd == "search":
            sub.add_argument("--limit", type=int, default=6)
    commands.add_parser("status", help="수록 자료 및 항목 수")
    args = parser.parse_args()
    library = Library()
    action = args.action or "serve"
    if action == "serve":
        folder = getattr(args, "source_dir", None) or Path(os.environ.get("LANDQA_SOURCE_DIR", DEFAULT_SOURCE_DIR))
        originals = source_files(folder)
        if len(originals) != len(DOCUMENTS):
            print(f"원본 PDF 위치를 확인하세요 · {folder}\n색인에서 질문과 근거 발췌를 조회할 수 있습니다.", flush=True)
        handler = make_handler(library, originals)
        with ThreadingHTTPServer(("127.0.0.1", getattr(args, "port", 0)), handler) as server:
            url = f"http://127.0.0.1:{server.server_port}/"
            print(f"토지이동 실무 질의 · {url}\n이 창을 닫거나 Ctrl+C를 누르면 종료합니다.", flush=True)
            if not getattr(args, "no_browser", False):
                threading.Timer(.3, webbrowser.open, args=(url,)).start()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
        return
    if action == "ask":
        result = library.ask(args.query)
    elif action == "search":
        result = [library.source(e, terms_for(args.query)) for _, _, e in
                  library.search(args.query, limit=max(1, min(30, args.limit)))]
    elif action == "show":
        e = library.by_id.get(args.query)
        if e is None:
            parser.exit(1, "해당 ID의 항목이 없습니다.\n")
        result = dict(e.data, document=DOCUMENTS[e.doc][0])
    else:
        result = library.status()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"파일이나 실행 환경을 확인해 주세요. {exc}")
