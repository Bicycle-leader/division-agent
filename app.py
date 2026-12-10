"""Browser application and source lookup for the local land-movement library."""
import argparse
import hashlib
import json
import os
import re
import sys
import threading
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from landqa import ANCESTOR_DOC, DOCUMENTS, ROOT, Library, terms_for
from landqa_http import ORIGINAL_PATH, JsonHandler, answer_question

DEFAULT_SOURCE_DIR = Path(r"D:\수수료 사례 캡처")
ANCESTOR_INDEX = ROOT / ".local-data" / "ancestor.json"
ANCESTOR_API = "/api/manual/ancestor"
HASHES = {
    "cases": "b0f103b78ae9228497fe43ffcb55f228bb429c2b295b94f96e0d6a075f90e299",
    "handbook": "52955d214516a072befd1e88ae0d13afc5e6f7b202f6ac33d7376fe36c9f2e36",
}
ASSETS = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
          "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}


def source_files(folder):
    verified = {}
    candidates = [(key, folder / (title + ".pdf"), HASHES[key]) for key, (title, _) in DOCUMENTS.items()]
    for key, path, expected in candidates:
        try:
            digest = hashlib.sha256()
            with path.open("rb") as source:
                for block in iter(lambda: source.read(256 * 1024), b""):
                    digest.update(block)
        except OSError:
            continue
        if digest.hexdigest() == expected:
            verified[key] = path
    return verified


def make_handler(library, originals):
    class Handler(JsonHandler):
        def same_host(self):
            allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            return self.headers.get("Host", "").lower() in allowed

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self.same_host():
                return self.send_json({"error": "로컬 주소를 사용해 주세요."}, 403)
            target = urlsplit(self.path)
            path = target.path
            if path in ASSETS:
                name, mime = ASSETS[path]
                return self.send_data(200, (ROOT / "web" / name).read_bytes(), mime)
            if path == ORIGINAL_PATH:
                return self.send_decision_original()
            if path == "/api/status":
                state = library.status()
                for doc in state["documents"]:
                    if doc["id"] == ANCESTOR_DOC:
                        doc.update(available=True, url="/#manual")
                    else:
                        doc["available"] = doc["id"] in originals
                return self.send_json(state)
            if path == ANCESTOR_API:
                try:
                    query = parse_qs(target.query, max_num_fields=32).get("q", [""])[0].strip()
                except ValueError:
                    return self.send_json({"error": "검색어를 확인해 주세요."}, 400)
                if len(query) > 200:
                    return self.send_json({"error": "검색어는 200자까지 입력해 주세요."}, 400)
                catalog = library.ancestor_catalog(query)
                if catalog is None:
                    return self.send_json({"error": "조상땅찾기 업무 매뉴얼이 등록되어 있지 않습니다."}, 404)
                return self.send_json(catalog)
            if path.startswith(ANCESTOR_API + "/"):
                record = library.ancestor_record(unquote(path[len(ANCESTOR_API) + 1:]))
                if record is None:
                    return self.send_json({"error": "해당 매뉴얼 항목을 찾을 수 없습니다."}, 404)
                return self.send_json(record)
            if path.startswith("/pdf/") and path[5:] in DOCUMENTS:
                pdf = originals.get(path[5:])
                if pdf is None or not pdf.is_file():
                    return self.send_data(404, "원본 PDF를 찾지 못했거나 검색 자료와 판본이 다릅니다. 원본 파일 위치를 확인하고 프로그램을 다시 실행해 주세요.".encode(), "text/plain")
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
            self.send_answer(library, originals)

    return Handler


def main():
    parser = argparse.ArgumentParser(description="토지이동과 지적 민원 실무 질의")
    commands = parser.add_subparsers(dest="action")
    serve = commands.add_parser("serve", help="로컬 질의 화면 열기")
    serve.add_argument("--port", type=int, default=0, help="0이면 사용 가능한 포트를 자동 선택")
    serve.add_argument("--no-browser", action="store_true")
    serve.add_argument("--source-dir", type=Path, help="두 원본 PDF가 있는 폴더")
    for cmd, help_text in [("ask", "질문과 근거 답변"), ("search", "원문 검색"), ("show", "항목 전문")]:
        sub = commands.add_parser(cmd, help=help_text)
        sub.add_argument("query", help="질문 또는 항목 ID")
        if cmd == "ask":
            sub.add_argument("--jurisdiction", default="", help="소재 시·군·구 (예: 전북특별자치도 부안군)")
        elif cmd == "search":
            sub.add_argument("--limit", type=int, default=6)
    commands.add_parser("status", help="수록 자료 및 항목 수")
    args = parser.parse_args()
    library = Library(ancestor_index=ANCESTOR_INDEX)
    action = args.action or "serve"
    if action == "serve":
        folder = getattr(args, "source_dir", None) or Path(os.environ.get("LANDQA_SOURCE_DIR", DEFAULT_SOURCE_DIR))
        originals = source_files(folder)
        if any(key not in originals for key in DOCUMENTS):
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
        result = answer_question(library, args.query, jurisdiction=args.jurisdiction)
    elif action == "search":
        result = [library.source(e, terms_for(args.query)) for _, _, e in
                  library.search(args.query, limit=max(1, min(30, args.limit)))]
    elif action == "show":
        e = library.by_id.get(args.query)
        if e is None:
            parser.exit(1, "해당 ID의 항목이 없습니다.\n")
        result = dict(e.data, document=library.documents[e.doc][0])
    else:
        result = library.status()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"파일이나 실행 환경을 확인해 주세요. {exc}")
