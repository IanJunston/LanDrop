#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LAN Share V0 —— 局域网网页文件共享（只读浏览 + 下载 + 目录打包）
纯标准库，零第三方依赖（二维码依赖 qrcode，可选）。
"""
import io
import json
import mimetypes
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import urllib.parse
import webbrowser
import zipfile
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

BASE = Path(__file__).resolve().parent          # ...\app
PROJ = BASE.parent                               # ...项目根目录
CONFIG_PATH = PROJ / "config.json"
STATIC = BASE / "static"
LOG_PATH = PROJ / "server.log"

# pythonw 等无控制台环境下 stdout/stderr 为 None，print 会直接抛异常
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

DEFAULT_CFG = {
    "port": 8080,
    "root": "shared",
    "mode": "B",
    "title": "LanDrop",
    "password": "",
    "max_upload_mb": 0,
    "auto_open": True,
    "smb_user": "lan",
    "smb_share": "LanDrop",
}


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text("utf-8")))
        except Exception as e:
            print("[warn] config.json parse failed, using defaults:", e)
    return cfg


CFG = load_cfg()
PORT = int(CFG.get("port", 8080))
ROOT_DIR = (PROJ / str(CFG.get("root", "shared"))).resolve()
TITLE = str(CFG.get("title", "LanDrop"))
ROOT_DIR.mkdir(parents=True, exist_ok=True)


def lan_ip() -> str:
    """取默认路由所在网卡的局域网 IP。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def safe_path(rel: str):
    """把相对路径解析到 ROOT_DIR 之内，越界返回 None。"""
    rel = (rel or "").replace("\\", "/").strip("/")
    try:
        target = (ROOT_DIR / rel).resolve() if rel else ROOT_DIR
    except Exception:
        return None
    if target == ROOT_DIR or ROOT_DIR in target.parents:
        return target
    return None


BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_name(name: str) -> str:
    """只保留文件名部分，去掉路径分隔符与 Windows 非法字符。"""
    name = str(name or "").replace("\\", "/").split("/")[-1]
    name = BAD_CHARS.sub("_", name).strip().strip(".")
    if not name or name in (".", ".."):
        name = "upload.bin"
    if len(name) > 180:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:170] + "." + ext[:9]) if dot else name[:180]
    return name


def unique_path(directory: Path, name: str) -> Path:
    """同名文件自动加 (1)(2)..."""
    dest = directory / name
    if not dest.exists():
        return dest
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    i = 1
    while True:
        candidate = directory / (f"{stem}({i}).{ext}" if ext else f"{stem}({i})")
        if not candidate.exists():
            return candidate
        i += 1


def human_size(n: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    f = float(n)
    for u in units:
        if f < 1024 or u == units[-1]:
            return f"{f:.0f} {u}" if u == "B" else f"{f:.1f} {u}"
        f /= 1024
    return f"{n} B"


INLINE_TYPES = ("image/", "video/", "audio/", "application/pdf", "text/plain")


class Handler(BaseHTTPRequestHandler):
    server_version = "LANShare/0.1"
    protocol_version = "HTTP/1.1"

    # ---------- 基础 ----------
    def log_message(self, fmt, *args):
        try:
            msg = "[%s] %s - %s" % (datetime.now().strftime("%H:%M:%S"),
                                    self.address_string(), fmt % args)
        except Exception:
            msg = "[log]"
        try:
            sys.stdout.write(msg + "\n")
            sys.stdout.flush()
        except Exception:
            pass
        try:
            if LOG_PATH.exists() and LOG_PATH.stat().st_size > 5 * 1024 * 1024:
                LOG_PATH.write_text("", encoding="utf-8")
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(msg + "\n")
        except Exception:
            pass

    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _err(self, code, msg):
        self._json({"ok": False, "error": msg}, code)

    def is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _send_bytes(self, data: bytes, ctype: str, code=200, extra_headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    # ---------- 路由 ----------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        route = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        arg = lambda k, d="": (qs.get(k) or [d])[0]

        try:
            if route in ("/", "/index.html"):
                return self.page_index()
            if route == "/api/config":
                return self._json({"ok": True, "title": TITLE, "mode": CFG.get("mode", "B"),
                                   "need_pwd": bool(CFG.get("password")), "root": ROOT_DIR.name,
                                   "can_manage": self.is_local()})
            if route == "/api/list":
                return self.api_list(arg("path"))
            if route == "/api/qr":
                return self.api_qr()
            if route == "/api/raw":
                return self.api_raw(arg("path"))
            if route == "/api/zip":
                return self.api_zip(arg("path"))
            if route == "/favicon.ico":
                return self._send_bytes(b"", "image/x-icon", 204)
            return self._err(404, "not found")
        except ConnectionAbortedError:
            return
        except BrokenPipeError:
            return
        except Exception as e:
            self.log_message("ERROR %s: %s", route, e)
            try:
                return self._err(500, str(e))
            except Exception:
                return

    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/upload":
            try:
                return self.api_upload(parsed.query)
            except (ConnectionAbortedError, BrokenPipeError):
                return
            except Exception as e:
                self.log_message("UPLOAD ERROR %s", e)
                try:
                    return self._err(500, str(e))
                except Exception:
                    return
        return self._err(404, "not found")

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        route = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if route == "/api/item":
                return self.api_delete((qs.get("path") or [""])[0])
            if route == "/api/clear_inbox":
                return self.api_clear_inbox()
            return self._err(404, "not found")
        except Exception as e:
            self.log_message("DELETE ERROR %s", e)
            try:
                return self._err(500, str(e))
            except Exception:
                return


    def api_delete(self, rel):
        if not self.is_local():
            return self._err(403, "只允许本机删除")
        p = safe_path(rel)
        if p is None or not p.exists():
            return self._err(404, "not found")
        inbox = (ROOT_DIR / "_inbox").resolve()
        if not (p == inbox or inbox in p.parents):
            return self._err(403, "只能删除收件箱里的内容")
        try:
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
        except OSError as e:
            return self._err(500, "delete failed: %s" % e)
        self.log_message("delete %s", rel)
        return self._json({"ok": True, "deleted": rel})

    def api_clear_inbox(self):
        if not self.is_local():
            return self._err(403, "只允许本机清空")
        inbox = ROOT_DIR / "_inbox"
        n = 0
        if inbox.exists():
            for x in list(inbox.iterdir()):
                try:
                    if x.is_dir():
                        shutil.rmtree(x)
                    else:
                        x.unlink()
                    n += 1
                except OSError:
                    pass
        self.log_message("clear inbox: %d items", n)
        return self._json({"ok": True, "removed": n})

    def page_index(self):
        f = STATIC / "index.html"
        if not f.exists():
            return self._err(500, "static/index.html missing")
        data = f.read_bytes()
        self._send_bytes(data, "text/html; charset=utf-8", extra_headers={"Cache-Control": "no-store"})

    # ---------- API ----------
    def api_list(self, rel):
        target = safe_path(rel)
        if target is None:
            return self._err(400, "bad path")
        if not target.exists():
            return self._err(404, "path not exists")
        if not target.is_dir():
            return self._err(400, "not a directory")

        items = []
        try:
            for entry in target.iterdir():
                if entry.name.startswith(".") or entry.name.endswith(".part"):
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                is_dir = entry.is_dir()
                item = {
                    "name": entry.name,
                    "is_dir": is_dir,
                    "size": 0 if is_dir else st.st_size,
                    "size_h": "" if is_dir else human_size(st.st_size),
                    "mtime": int(st.st_mtime),
                }
                if is_dir and entry.name == "_inbox":
                    try:
                        item["count"] = sum(1 for x in entry.iterdir()
                                            if not x.name.startswith(".") and not x.name.endswith(".part"))
                    except OSError:
                        item["count"] = 0
                items.append(item)
        except PermissionError:
            return self._err(403, "permission denied")

        items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
        # 面包屑
        rel_norm = "" if target == ROOT_DIR else str(target.relative_to(ROOT_DIR)).replace("\\", "/")
        crumbs = []
        if rel_norm:
            acc = []
            for part in rel_norm.split("/"):
                acc.append(part)
                crumbs.append({"name": part, "path": "/".join(acc)})

        self._json({"ok": True, "path": rel_norm, "parent": rel_norm.rsplit("/", 1)[0] if "/" in rel_norm else "",
                    "crumbs": crumbs, "items": items, "total": len(items)})

    def api_qr(self):
        url = "http://%s:%d/" % (lan_ip(), PORT)
        try:
            import qrcode
            img = qrcode.make(url)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return self._send_bytes(buf.getvalue(), "image/png")
        except Exception as e:
            return self._err(500, "qrcode unavailable: %s" % e)

    def api_raw(self, rel):
        p = safe_path(rel)
        if p is None or not p.exists() or p.is_dir():
            return self._err(404, "file not found")
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        inline = any(ctype.startswith(t) for t in INLINE_TYPES)
        disp = "inline" if inline else "attachment"
        return self.send_file(p, ctype, disp)

    def api_zip(self, rel):
        p = safe_path(rel)
        if p is None or not p.exists() or not p.is_dir():
            return self._err(404, "dir not found")
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
        tmp.close()
        try:
            with zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_DEFLATED) as zf:
                for root, dirs, files in os.walk(p):
                    dirs[:] = [d for d in dirs if not d.startswith(".")]
                    for fn in files:
                        if fn.startswith("."):
                            continue
                        full = Path(root) / fn
                        zf.write(full, full.relative_to(p.parent))
            name = (p.name or "shared") + ".zip"
            return self.send_file(Path(tmp.name), "application/zip", "attachment", download_name=name)
        finally:
            try:
                os.unlink(tmp.name)
            except Exception:
                pass

    def api_upload(self, query):
        qs = urllib.parse.parse_qs(query)
        raw_name = (qs.get("name") or ["upload.bin"])[0]
        name = sanitize_name(raw_name)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return self._err(400, "empty body")

        max_mb = int(CFG.get("max_upload_mb", 0) or 0)
        if max_mb and length > max_mb * 1024 * 1024:
            return self._err(413, "file too large (max %d MB)" % max_mb)

        inbox = ROOT_DIR / "_inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        dest = unique_path(inbox, name)
        tmp = dest.with_name(dest.name + ".part")
        received = 0
        try:
            with open(tmp, "wb") as f:
                while received < length:
                    chunk = self.rfile.read(min(262144, length - received))
                    if not chunk:
                        break
                    f.write(chunk)
                    received += len(chunk)
            if received != length:
                raise IOError("incomplete %d/%d bytes" % (received, length))
            os.replace(tmp, dest)
        except Exception as e:
            try:
                os.unlink(tmp)
            except Exception:
                pass
            return self._err(500, "upload failed: %s" % e)

        self.log_message("upload %s (%d bytes)", dest.name, received)
        self._json({"ok": True, "name": dest.name, "size": received,
                    "rel": "_inbox/" + dest.name})

    def send_file(self, p: Path, ctype: str, disp: str, download_name=None):
        size = p.stat().st_size
        name = download_name or p.name
        quoted = urllib.parse.quote(name)
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        partial = False
        if rng and rng.startswith("bytes="):
            spec = rng[len("bytes="):].split(",")[0].strip()
            a, _, b = spec.partition("-")
            try:
                if a:
                    start = int(a)
                    end = int(b) if b else size - 1
                else:
                    start = max(0, size - int(b))
                    end = size - 1
                start = max(0, min(start, size - 1))
                end = max(start, min(end, size - 1))
                partial = True
            except Exception:
                start, end, partial = 0, size - 1, False

        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Disposition", "%s; filename*=UTF-8''%s" % (disp, quoted))
        if partial:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()

        with open(p, "rb") as f:
            f.seek(start)
            remain = length
            while remain > 0:
                chunk = f.read(min(256 * 1024, remain))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remain -= len(chunk)

    def do_HEAD(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            f = STATIC / "index.html"
            if f.exists():
                size = f.stat().st_size
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(size))
                self.end_headers()
                return
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()


def print_banner(url):
    print("=" * 58)
    print("  LAN Share V0 已启动")
    print("  本机访问 : " + url)
    print("  局域网   : 同一 WiFi 下，手机浏览器打开上面的地址或扫码")
    print("  共享目录 : " + str(ROOT_DIR))
    print("=" * 58)
    try:
        import qrcode
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.make()
        qr.print_ascii(invert=True)
    except Exception:
        print("(未安装 qrcode，跳过终端二维码；浏览器访问 /api/qr 可看图)")
    print()


def main():
    ip = lan_ip()
    url = "http://%s:%d/" % (ip, PORT)
    try:
        httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
        httpd.daemon_threads = True
    except OSError as e:
        print("[ERROR] 端口 %d 启动失败: %s" % (PORT, e))
        print("可能被占用，请改 config.json 里的 port")
        sys.exit(1)
    print_banner(url)
    if CFG.get("auto_open", True):
        threading.Timer(1.2, lambda: webbrowser.open("http://127.0.0.1:%d/" % PORT)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
