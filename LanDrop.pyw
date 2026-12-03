#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
局域网共享 · 控制台

独立的管理面板，不依赖 8080 服务本身。
- 启停网页服务
- 开关 SMB 共享
- 修改配置（目录 / 标题 / 端口 / 上传上限 / 账号密码）

双击运行（.pyw 不弹黑框）。纯标准库 tkinter。
"""
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

BASE = Path(__file__).resolve().parent
APP_DIR = BASE / "app"
SERVER_PY = APP_DIR / "server.py"
CONFIG_PATH = BASE / "config.json"
ERR_LOG = BASE / "控制台.log"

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

# ---------- 配色 ----------
BG = "#f2f4f7"
CARD = "#ffffff"
LINE = "#e2e6ec"
TEXT = "#1b1f24"
SUB = "#78808c"
ACCENT = "#2f6fed"
ACCENT_D = "#255bc7"
OK = "#22c55e"
BAD = "#ef4444"
MUTE = "#c3c9d2"
FONT = "Microsoft YaHei UI"

NO_WINDOW = 0x08000000
DETACHED = 0x00000008
PUBLIC_DIR = Path(os.environ.get("PUBLIC") or r"C:\Users\Public")
ADMIN_PS1 = PUBLIC_DIR / "lanshare_admin.ps1"
ADMIN_LOG = PUBLIC_DIR / "lanshare_admin.log"

USER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{0,19}$")


# ============================================================
#  基础工具
# ============================================================
def log_err():
    try:
        with open(ERR_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] "))
            traceback.print_exc(file=f)
            f.write("\n")
    except Exception:
        pass


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text("utf-8")))
        except Exception:
            log_err()
    return cfg


def save_cfg(cfg):
    CONFIG_PATH.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def root_dir(cfg):
    p = Path(str(cfg.get("root") or "shared"))
    if not p.is_absolute():
        p = BASE / p
    return p.resolve()


_LAN = {"v": None}


def lan_ip():
    if _LAN["v"]:
        return _LAN["v"]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        _LAN["v"] = s.getsockname()[0]
        return _LAN["v"]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def hostname():
    return socket.gethostname().upper()


def run(args, timeout=25):
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout,
                           creationflags=NO_WINDOW)
        return (r.stdout.decode("utf-8", "replace").strip(),
                r.stderr.decode("utf-8", "replace").strip(),
                r.returncode)
    except Exception as e:
        return "", str(e), -1


def run_ps(code, timeout=35):
    return run(["powershell", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-Command", code], timeout)


def run_elevated(code, timeout=240):
    """写 ps1 → 提权执行 → 回读日志。"""
    try:
        ADMIN_PS1.write_text(code, encoding="utf-8-sig")
        if ADMIN_LOG.exists():
            try:
                ADMIN_LOG.unlink()
            except Exception:
                pass
    except Exception as e:
        return "准备脚本失败：%s" % e
    launch = ("Start-Process powershell -Verb RunAs -Wait -ArgumentList "
              "'-NoProfile','-ExecutionPolicy','Bypass','-File','%s'" % ADMIN_PS1)
    out, err, rc = run(["powershell", "-NoProfile", "-NonInteractive",
                        "-ExecutionPolicy", "Bypass", "-Command", launch],
                       timeout=timeout)
    text = ""
    for _ in range(40):
        if ADMIN_LOG.exists():
            try:
                text = ADMIN_LOG.read_text("utf-8", "replace")
            except Exception:
                text = ""
            if "DONE-OK" in text or "ERROR" in text:
                break
        time.sleep(0.2)
    if not text:
        text = "(没有任何输出) " + (err or out or "UAC 可能没点")
    try:
        if ADMIN_PS1.exists():
            ADMIN_PS1.unlink()
    except Exception:
        pass
    return text


# ============================================================
#  服务检测与控制
# ============================================================
def web_alive(port):
    """先探端口再验身份：端口关着时立刻返回，不白等超时。"""
    import urllib.request
    port = int(port)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.15)
    try:
        if s.connect_ex(("127.0.0.1", port)) != 0:
            return False
    finally:
        s.close()
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/api/config" % port, timeout=0.6) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        return d.get("ok") is True and "title" in d
    except Exception:
        return False


def start_web(cfg):
    exe = sys.executable or "pythonw.exe"
    low = exe.lower()
    if low.endswith("python.exe") or low.endswith("python"):
        cand = Path(exe).with_name("pythonw.exe")
        if cand.exists():
            exe = str(cand)
    if not SERVER_PY.exists():
        raise RuntimeError("找不到 app\\server.py")
    subprocess.Popen(
        [exe, "-X", "utf8", "server.py"],
        cwd=str(APP_DIR), creationflags=NO_WINDOW | DETACHED,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def probe_status():
    """一次问完所有状态。全程用 cmd / 注册表，几十毫秒，别用 PowerShell。"""
    cfg = load_cfg()
    try:
        port = int(cfg.get("port", 8080))
    except Exception:
        port = 8080
    share = str(cfg.get("smb_share") or "LanDrop")
    user = str(cfg.get("smb_user") or "lan")
    return {
        "web": web_alive(port),
        "port": port,
        "smb": smb_exists(share),
        "share": share,
        "user": user,
        "z": z_drive_target(),
        "ip": lan_ip(),
        "host": hostname(),
    }


def web_pids(port):
    """netstat 找监听进程，比 Get-NetTCPConnection 快得多。"""
    out, _, _ = run(["netstat", "-ano", "-p", "TCP"], 10)
    key = ":%d" % int(port)
    pids = []
    for line in (out or "").splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].upper() == "TCP" \
                and parts[1].endswith(key) and parts[3].upper() == "LISTENING":
            if parts[4].isdigit() and parts[4] != "0":
                pids.append(parts[4])
    return sorted(set(pids))


def stop_web(port):
    pids = web_pids(port)
    for pid in pids:
        run(["taskkill", "/PID", pid, "/F"], 15)
    return pids


def smb_exists(share):
    """读共享注册表，0.1 毫秒。别用 net share 的退出码——它会因为权限告警返回 2。"""
    try:
        import winreg
        with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Services\LanmanServer\Shares") as k:
            i = 0
            while True:
                try:
                    name, _, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                if name.lower() == share.lower():
                    return True
                i += 1
            return False
    except Exception:
        pass
    out, err, rc = run(["net", "share", share], 8)
    txt = out or ""
    if rc == 0:
        return True
    return "共享名" in txt or "Share name" in txt


def account_state(user):
    """'1' 启用 / '0' 禁用 / '-' 不存在。"""
    out, err, rc = run(["net", "user", user], 8)
    txt = out or ""
    if rc != 0 and not ("用户" in txt or "User name" in txt):
        return "-"
    if not txt:
        return "-"
    for ln in txt.splitlines():
        low = ln.lower()
        if "启用" in ln or "active" in low:
            if "no" in low or "否" in ln:
                return "0"
            if "yes" in low or "是" in ln:
                return "1"
    return "1"


def z_drive_target():
    """读持久映射的注册表，毫秒级；读不到再看盘符在不在。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Network\Z") as k:
            path, _ = winreg.QueryValueEx(k, "RemotePath")
        if path:
            return str(path)
    except Exception:
        pass
    return "Z: (会话映射)" if os.path.isdir("Z:\\") else ""


# ---------- 提权脚本 ----------
PS_HEAD = r"""$ErrorActionPreference = 'Stop'
$log = 'C:\Users\Public\lanshare_admin.log'
function W($m) { Add-Content -Path $log -Value $m -Encoding UTF8 }
Set-Content -Path $log -Value '' -Encoding UTF8
"""


def _fill(tpl, **kw):
    for k, v in kw.items():
        # PowerShell 单引号字符串里，单引号要写成两个
        tpl = tpl.replace("__%s__" % k.upper(), str(v).replace("'", "''"))
    return tpl


def ps_smb_on(share, root, user):
    return PS_HEAD + _fill(r"""
try {
    if (-not (Test-Path -LiteralPath '__ROOT__')) {
        W ('ERROR 共享目录不存在：__ROOT__')
        exit
    }
    if (-not (Get-LocalUser -Name '__USER__' -EA SilentlyContinue)) {
        W ('ERROR 账号 __USER__ 还没建，先在「访问密码」右侧点「改」把它建出来')
        exit
    }
    if (-not (Get-SmbShare -Name '__SHARE__' -EA SilentlyContinue)) {
        New-SmbShare -Name '__SHARE__' -Path '__ROOT__' -ChangeAccess '__USER__' -Description 'LAN Share' | Out-Null
        W 'share: created'
    } else {
        W 'share: exists'
    }
    Grant-SmbShareAccess -Name '__SHARE__' -AccountName '__USER__' -AccessRight Change -Force -Confirm:$false | Out-Null
    W 'grant: ok'
    & icacls '__ROOT__' /grant '__USER__:(OI)(CI)M' | Out-Null
    W 'icacls: ok'
    Get-NetFirewallRule -EA SilentlyContinue | Where-Object { $_.Name -like '*SMB*' } | Enable-NetFirewallRule -EA SilentlyContinue
    W 'firewall: ok'
    W 'DONE-OK'
} catch { W "ERROR $($_.Exception.Message)" }
""", share=share, root=str(root), user=user)


def ps_smb_off(share):
    return PS_HEAD + _fill(r"""
try {
    if (Get-SmbShare -Name '__SHARE__' -EA SilentlyContinue) {
        Remove-SmbShare -Name '__SHARE__' -Force
        W 'share: removed'
    } else {
        W 'share: not exists'
    }
    W 'DONE-OK'
} catch { W "ERROR $($_.Exception.Message)" }
""", share=share)


def ps_account(old, new, pwd, root, share):
    return PS_HEAD + _fill(r"""
try {
    if (-not (Test-Path -LiteralPath '__ROOT__')) {
        W ('ERROR 共享目录不存在：__ROOT__')
        exit
    }
    $secure = ConvertTo-SecureString '__PWD__' -AsPlainText -Force

    # 不管 old 是否等于 new，都要保证新账号真的能用：不存在就建，存在就重置密码
    if (Get-LocalUser -Name '__NEW__' -EA SilentlyContinue) {
        Set-LocalUser -Name '__NEW__' -Password $secure
        W 'user: existed, password reset'
    } else {
        New-LocalUser -Name '__NEW__' -Password $secure -PasswordNeverExpires -Description 'LAN Share' | Out-Null
        W 'user: created'
    }
    Enable-LocalUser -Name '__NEW__'
    W 'user: enabled'
    & icacls '__ROOT__' /grant '__NEW__:(OI)(CI)M' | Out-Null
    W 'icacls: ok'

    # 共享可能不存在（被关过），先补上再授权
    if (-not (Get-SmbShare -Name '__SHARE__' -EA SilentlyContinue)) {
        New-SmbShare -Name '__SHARE__' -Path '__ROOT__' -Description 'LAN Share' | Out-Null
        W 'share: created'
    }
    Grant-SmbShareAccess -Name '__SHARE__' -AccountName '__NEW__' -AccessRight Change -Force -Confirm:$false | Out-Null
    W 'share: granted'

    if ('__OLD__' -and ('__OLD__' -ne '__NEW__')) {
        try {
            Revoke-SmbShareAccess -Name '__SHARE__' -AccountName '__OLD__' -Force -Confirm:$false | Out-Null
            W 'old: share access revoked'
        } catch { W 'old: revoke skipped' }
        try {
            Disable-LocalUser -Name '__OLD__'
            W 'old: user disabled'
        } catch { W 'old: disable skipped' }
    }
    W 'DONE-OK'
} catch { W "ERROR $($_.Exception.Message)" }
""", old=old, new=new, pwd=pwd, root=str(root), share=share)


def sync_client(user, password, share):
    """同步凭据 / Z 盘 / 连共享.bat。"""
    host = hostname()
    notes = []
    run(["cmdkey", "/delete:" + host], 10)
    run(["cmdkey", "/add:" + host, "/user:%s\\%s" % (host, user),
         "/pass:" + password], 10)
    notes.append("凭据")
    run(["net", "use", "Z:", "/delete", "/y"], 10)
    _, _, rc = run(["net", "use", "Z:", "\\\\%s\\%s" % (host, share),
                    "/user:%s\\%s" % (host, user), password, "/persistent:yes"], 20)
    notes.append("Z 盘" if rc == 0 else "Z 盘(失败)")
    try:
        bat = BASE / "连共享.bat"
        if bat.exists():
            txt = bat.read_text("utf-8", "replace")
            txt = re.sub(r"(?m)^net use \\\\\S+ /user:\S+ \S+",
                         "net use \\\\%s\\%s /user:%s\\%s %s"
                         % (host, share, host, user, password), txt)
            bat.write_text(txt, encoding="utf-8")
            notes.append("bat")
    except Exception:
        notes.append("bat(失败)")
    return notes


# ============================================================
#  GUI
# ============================================================
class Console(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        self._busy = False
        self._refreshing = False
        self._web_on = False
        self._smb_on = False
        self.title("局域网共享 · 控制台")
        self.geometry("620x820")
        self.minsize(560, 640)
        self.configure(bg=BG)
        self._style()
        self._build()
        self.after(120, self.refresh)

    # ---------- 样式 ----------
    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("TEntry", fieldbackground="#fbfcfd", background="#fbfcfd",
                     bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                     padding=6, relief="flat")
        st.map("TEntry", bordercolor=[("focus", ACCENT)],
               lightcolor=[("focus", ACCENT)], darkcolor=[("focus", ACCENT)])
        st.configure("TCombobox", padding=5)

    def card(self, parent, title=None, sub=None):
        f = tk.Frame(parent or self.body, bg=CARD, highlightbackground=LINE,
                     highlightthickness=1, bd=0)
        f.pack(fill="x", padx=16, pady=(0, 11))
        inner = tk.Frame(f, bg=CARD)
        inner.pack(fill="x", padx=14, pady=12)
        if title:
            tk.Label(inner, text=title, bg=CARD, fg=TEXT,
                     font=(FONT, 10, "bold")).pack(anchor="w")
        if sub:
            tk.Label(inner, text=sub, bg=CARD, fg=SUB,
                     font=(FONT, 8)).pack(anchor="w", pady=(1, 8))
        return inner

    def button(self, parent, text, cmd, kind="primary", width=8):
        colors = {
            "primary": (ACCENT, "#ffffff", ACCENT_D),
            "ghost": ("#eef1f5", "#3b4553", "#e2e7ee"),
            "danger": ("#fdeef0", "#dc2626", "#fbdde0"),
            "ok": ("#e9faef", "#16a34a", "#d8f5e3"),
        }
        bg, fg, abg = colors.get(kind, colors["primary"])
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg,
                      activebackground=abg, activeforeground=fg,
                      relief="flat", bd=0, padx=10, pady=6,
                      font=(FONT, 9), cursor="hand2", width=width,
                      highlightthickness=0)
        return b

    def lamp(self, parent, color=MUTE):
        c = tk.Canvas(parent, width=10, height=10, bg=CARD,
                      highlightthickness=0, bd=0)
        c.create_oval(1, 1, 9, 9, fill=color, outline="", tags="dot")
        return c

    def set_lamp(self, canvas, on):
        canvas.itemconfig("dot", fill=OK if on else BAD)

    # ---------- 布局 ----------
    def _on_wheel(self, e):
        """滚轮只在主体区生效，鼠标停在日志上时不抢。"""
        try:
            w = self.winfo_containing(e.x_root, e.y_root)
            if w is not None and str(w).startswith(str(self.log)):
                return
            self.cv.yview_scroll(int(-e.delta / 120), "units")
        except Exception:
            pass

    def _build(self):
        # ---- 底部固定日志：先 pack 占住底部，滚动时不动 ----
        lf = tk.Frame(self, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        lf.pack(side="bottom", fill="x", padx=16, pady=(0, 14))
        self.log = tk.Text(lf, height=5, bg=CARD, fg="#4a5260", bd=0,
                           font=("Consolas", 8), wrap="word", padx=10, pady=8,
                           state="disabled", highlightthickness=0)
        self.log.pack(fill="both", expand=True)

        # ---- 可滚动主体 ----
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True)
        self.cv = tk.Canvas(outer, bg=BG, highlightthickness=0, bd=0)
        vs = ttk.Scrollbar(outer, orient="vertical", command=self.cv.yview)
        self.cv.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)

        body = tk.Frame(self.cv, bg=BG)
        self.body = body
        wid = self.cv.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>",
                  lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>",
                     lambda e: self.cv.itemconfig(wid, width=e.width))
        self.bind_all("<MouseWheel>", self._on_wheel)

        # 顶部
        head = tk.Frame(body, bg=BG)
        head.pack(fill="x", padx=18, pady=(16, 12))
        tk.Label(head, text="局域网共享", bg=BG, fg=TEXT,
                 font=(FONT, 15, "bold")).pack(anchor="w")
        tk.Label(head, text="控制台 · 独立运行，不依赖网页服务",
                 bg=BG, fg=SUB, font=(FONT, 8)).pack(anchor="w", pady=(1, 0))

        # ---- 网页服务 ----
        w = self.card(None, "网页服务", "手机 / 别人电脑用浏览器打开就能传文件")
        row = tk.Frame(w, bg=CARD)
        row.pack(fill="x")
        self.lamp_web = self.lamp(row)
        self.lamp_web.pack(side="left", padx=(0, 7))
        self.lbl_web = tk.Label(row, text="检测中…", bg=CARD, fg=TEXT,
                                font=(FONT, 9, "bold"))
        self.lbl_web.pack(side="left")
        self.btn_web = self.button(row, "启动", self.toggle_web, "primary", 7)
        self.btn_web.pack(side="right")
        self.lbl_web_url = tk.Label(w, text="", bg=CARD, fg=SUB, font=(FONT, 8))
        self.lbl_web_url.pack(anchor="w", pady=(6, 0))

        # ---- SMB 共享 ----
        s = self.card(None, "SMB 共享", "资源管理器地址栏直接输入就能进")
        row2 = tk.Frame(s, bg=CARD)
        row2.pack(fill="x")
        self.lamp_smb = self.lamp(row2)
        self.lamp_smb.pack(side="left", padx=(0, 7))
        self.lbl_smb = tk.Label(row2, text="检测中…", bg=CARD, fg=TEXT,
                                font=(FONT, 9, "bold"))
        self.lbl_smb.pack(side="left")
        self.btn_smb = self.button(row2, "开启", self.toggle_smb, "ghost", 7)
        self.btn_smb.pack(side="right")
        self.lbl_smb_url = tk.Label(s, text="", bg=CARD, fg=SUB, font=(FONT, 8))
        self.lbl_smb_url.pack(anchor="w", pady=(6, 0))

        # ---- 配置 ----
        c = self.card(None, "配置", "")
        self.vars = {}
        fields = [
            ("root", "共享目录", "dir"),
            ("title", "站点标题", "text"),
            ("port", "端口", "text"),
            ("max_upload_mb", "上传上限(MB)", "text"),
            ("smb_user", "访问账号", "text"),
            ("smb_pwd", "访问密码", "pwd"),
        ]
        grid = tk.Frame(c, bg=CARD)
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        for i, (key, label, kind) in enumerate(fields):
            tk.Label(grid, text=label, bg=CARD, fg="#4a5260",
                     font=(FONT, 9)).grid(row=i, column=0, sticky="w",
                                          pady=4, padx=(0, 10))
            v = tk.StringVar()
            self.vars[key] = v
            e = ttk.Entry(grid, textvariable=v,
                          show="*" if kind == "pwd" else "")
            e.grid(row=i, column=1, sticky="ew", pady=4)
            if kind == "dir":
                b = self.button(grid, "…", self.pick_dir, "ghost", 3)
                b.grid(row=i, column=2, padx=(6, 0))
            elif kind == "pwd":
                self.btn_pwd = self.button(grid, "改", self.change_account,
                                           "ghost", 3)
                self.btn_pwd.grid(row=i, column=2, padx=(6, 0))

        self.btn_save = self.button(c, "保存配置", self.save_all, "primary", 12)
        self.btn_save.pack(fill="x", pady=(11, 0))

        # ---- 底部按钮 ----
        foot = tk.Frame(body, bg=BG)
        foot.pack(fill="x", padx=16, pady=(0, 4))
        self.button(foot, "打开共享文件夹", self.open_folder, "ghost", 13).pack(side="left")
        self.button(foot, "打开网页", self.open_web, "ghost", 11).pack(side="left", padx=8)

        self._load_form()

    # ---------- 数据 <-> 表单 ----------
    def _load_form(self):
        self.cfg = load_cfg()
        v = self.vars
        v["root"].set(str(root_dir(self.cfg)))
        v["title"].set(str(self.cfg.get("title", "")))
        v["port"].set(str(self.cfg.get("port", 8080)))
        v["max_upload_mb"].set(str(self.cfg.get("max_upload_mb", 0)))
        v["smb_user"].set(str(self.cfg.get("smb_user", "lan")))
        v["smb_pwd"].set("")

    def msg(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", time.strftime("%H:%M:%S  ") + text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    # ---------- 刷新状态 ----------
    def refresh(self):
        self.refresh_now()
        self.after(5000, self.refresh)

    def refresh_now(self):
        """探测全放后台线程，主线程只负责画。"""
        if self._refreshing:
            return
        self._refreshing = True
        self.run_async(probe_status, self._apply)

    def _apply(self, st):
        self._refreshing = False
        try:
            if not isinstance(st, dict):
                return
            alive = bool(st.get("web"))
            self._web_on = alive
            port = st.get("port") or 8080
            self.set_lamp(self.lamp_web, alive)
            self.lbl_web.config(text="运行中" if alive else "已停止",
                                fg=TEXT if alive else SUB)
            self.btn_web.config(text="停止" if alive else "启动",
                                bg="#fdeef0" if alive else ACCENT,
                                fg="#dc2626" if alive else "#ffffff")
            self.lbl_web_url.config(
                text="http://127.0.0.1:%d/   ·   http://%s:%d/"
                     % (port, st.get("ip") or "127.0.0.1", port))

            smb = bool(st.get("smb"))
            self._smb_on = smb
            self.set_lamp(self.lamp_smb, smb)
            self.lbl_smb.config(text="已开启" if smb else "未开启",
                                fg=TEXT if smb else SUB)
            self.btn_smb.config(text="关闭" if smb else "开启")
            self.lbl_smb_url.config(
                text="\\\\%s\\%s   ·   账号 %s"
                     % (st.get("host") or "?", st.get("share") or "LanDrop",
                        st.get("user") or "?"))
        except Exception:
            log_err()

    def run_async(self, work, done):
        """后台跑耗时操作，避免界面假死。"""
        def worker():
            try:
                result = work()
            except Exception as e:
                log_err()
                result = "ERROR %s" % e
            try:
                self.after(0, lambda: done(result))
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    # ---------- 操作 ----------
    def toggle_web(self):
        if self._busy:
            return
        try:
            port = int(self.cfg.get("port", 8080))
        except ValueError:
            messagebox.showerror("端口无效", "配置里的端口不是数字")
            return

        if self._web_on:
            if not messagebox.askyesno("停止网页服务",
                                       "停掉后手机和别人的浏览器就打不开了。\n确定停止？"):
                return
            self._busy = True
            self.msg("正在停止网页服务…")

            def work():
                pids = stop_web(port)
                time.sleep(0.5)
                return "网页服务已停止" + ("（PID %s）" % ",".join(pids) if pids else "")

            def done(text):
                self._busy = False
                self.msg(text)
                self.refresh_now()

            self.run_async(work, done)
            return

        self._busy = True
        self.msg("正在启动网页服务…")

        def work2():
            start_web(self.cfg)
            for _ in range(14):
                time.sleep(0.35)
                if web_alive(port):
                    return "网页服务已启动 :%d" % port
            return "启动命令已发出，但没检测到响应，请查看 server.log"

        def done2(text):
            self._busy = False
            self.msg(text)
            self.refresh_now()

        self.run_async(work2, done2)

    def toggle_smb(self):
        if self._busy:
            return
        share = str(self.cfg.get("smb_share", "LanDrop"))
        user = str(self.cfg.get("smb_user", "lan"))
        root = root_dir(self.cfg)
        on = self._smb_on
        if on:
            if not messagebox.askyesno("关闭 SMB 共享",
                                       "关闭后别人在资源管理器里就连不进来了。\n确定关闭？"):
                return
            self.msg("正在关闭 SMB 共享，请在弹出的 UAC 窗口点「是」…")
            ps = ps_smb_off(share)
        else:
            if not root.exists():
                messagebox.showerror("目录不存在", "共享目录不存在：\n%s" % root)
                return
            self.msg("正在开启 SMB 共享，请在弹出的 UAC 窗口点「是」…")
            ps = ps_smb_on(share, root, user)

        self._busy = True

        def done(text):
            self._busy = False
            self.msg(self._tail(text))
            self.refresh_now()

        self.run_async(lambda: run_elevated(ps, 240), done)

    def change_account(self):
        if self._busy:
            return
        new = self.vars["smb_user"].get().strip()
        pwd = self.vars["smb_pwd"].get()
        old = str(self.cfg.get("smb_user", "lan"))
        share = str(self.cfg.get("smb_share", "LanDrop"))
        root = root_dir(self.cfg)
        if not USER_RE.match(new):
            messagebox.showerror("账号名不合法",
                                 "以字母开头，只能是字母、数字、. _ -，最长 20 位")
            return
        if len(pwd) < 4:
            messagebox.showerror("密码太短", "密码至少 4 位")
            return
        if not messagebox.askyesno(
                "修改访问账号",
                "账号：%s\n密码：%s\n\n保存后会弹出 UAC 窗口，点「是」才生效。"
                % (new, "•" * len(pwd))):
            return
        self._busy = True
        self.msg("正在修改账号，请在 UAC 窗口点「是」…")
        ps = ps_account(old, new, pwd, root, share)

        def work():
            text = run_elevated(ps, 240)
            if "DONE-OK" in text:
                self.cfg["smb_user"] = new
                save_cfg(self.cfg)
                text += "\n已同步：" + "、".join(sync_client(new, pwd, share))
            return text

        def done(text):
            self._busy = False
            self.msg(self._tail(text))
            if "DONE-OK" in text:
                self.vars["smb_pwd"].set("")
                self.msg("账号已改为 " + new)
            else:
                messagebox.showerror("修改失败", self._tail(text))
            self.refresh_now()

        self.run_async(work, done)

    def save_all(self):
        v = self.vars
        try:
            port = int(v["port"].get().strip())
        except ValueError:
            messagebox.showerror("端口无效", "端口必须是数字")
            return
        if not (1024 <= port <= 65535):
            messagebox.showerror("端口无效", "端口需在 1024–65535 之间")
            return
        try:
            mx = int(v["max_upload_mb"].get().strip() or "0")
        except ValueError:
            messagebox.showerror("上传上限无效", "请填数字，0 表示不限")
            return
        title = v["title"].get().strip()
        if not title:
            messagebox.showerror("标题为空", "站点标题不能为空")
            return
        root = Path(v["root"].get().strip())
        if not root.is_absolute():
            messagebox.showerror("路径无效", "共享目录要填绝对路径")
            return
        if root.parent == root:
            messagebox.showerror("路径无效", "不能把整个磁盘作为共享目录")
            return
        try:
            root.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            messagebox.showerror("目录不可用", str(e))
            return

        # 先把旧值取出来，等会儿 self.cfg 就被覆盖了
        old_port = int(self.cfg.get("port", 8080))
        old_root = str(self.cfg.get("root") or "")
        old_title = str(self.cfg.get("title") or "")
        old_mx = int(self.cfg.get("max_upload_mb", 0) or 0)

        changed = []
        if port != old_port:
            changed.append("端口")
        if title != old_title:
            changed.append("标题")
        if str(root) != old_root:
            changed.append("共享目录")
        if mx != old_mx:
            changed.append("上传上限")

        new_cfg = dict(self.cfg)
        new_cfg.update({
            "port": port,
            "title": title,
            "root": str(root),
            "max_upload_mb": mx,
        })
        save_cfg(new_cfg)
        self.cfg = new_cfg
        share = str(new_cfg.get("smb_share") or "LanDrop")
        self.msg("配置已保存" + ("，改动：" + "、".join(changed) if changed else "，没有变化"))

        # 服务端只在启动时读一次 config，所以任何一项改动都要重启才生效
        running = self._web_on or web_alive(old_port)
        if changed and running:
            self._busy = True
            self.msg("正在按新配置重启网页服务…")

            def work():
                stop_web(old_port)
                time.sleep(0.7)
                start_web(new_cfg)
                up = False
                for _ in range(16):
                    time.sleep(0.35)
                    if web_alive(port):
                        up = True
                        break
                if up:
                    note = "服务已重启，新地址 http://%s:%d" % (lan_ip(), port)
                else:
                    note = "配置已保存，但服务没起来，点卡片上的「启动」再试一次"
                if "共享目录" in changed:
                    try:
                        if smb_exists(share):
                            note += ("\n注意：SMB 共享还挂在旧目录，"
                                     "要点「关闭」再「开启」才会换过去")
                    except Exception:
                        pass
                return note

            def done(text):
                self._busy = False
                self.msg(text)
                self.refresh_now()

            self.run_async(work, done)
        elif changed:
            self.msg("配置已保存。网页服务没在跑，下次「启动」时生效")
        self.refresh_now()

    def pick_dir(self):
        p = filedialog.askdirectory(initialdir=str(root_dir(self.cfg)),
                                    title="选择共享目录")
        if p:
            self.vars["root"].set(p.replace("/", "\\"))

    def open_folder(self):
        p = root_dir(self.cfg)
        try:
            p.mkdir(parents=True, exist_ok=True)
            os.startfile(str(p))
        except Exception as e:
            messagebox.showerror("打不开", str(e))

    def open_web(self):
        port = int(self.cfg.get("port", 8080))
        if not self._web_on:
            messagebox.showinfo("服务没开", "网页服务还没启动，先点上面的「启动」")
            return
        os.startfile("http://127.0.0.1:%d/" % port)

    @staticmethod
    def _tail(text, n=320):
        text = (text or "").strip()
        return text[-n:] if len(text) > n else text


def main():
    try:
        app = Console()
    except Exception:
        log_err()
        raise
    app.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log_err()
        try:
            messagebox.showerror("控制台出错", "详情见 控制台.log")
        except Exception:
            pass
