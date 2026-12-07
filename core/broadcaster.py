# -*- coding: utf-8 -*-
"""播报客户端：推送重要物品、拉取在线数与同图统计。

设计约束
--------
- 默认完全不联网。只有用户点「推送」才发一个 POST。
- 上报内容不含任何身份信息：没有角色名、没有账号、没有路径。
- 所有网络失败都静默降级：面板显示「—」，绝不影响刷图主流程。
"""
import json
import time
import uuid

from PySide6.QtCore import QObject, QUrl, QTimer
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply

PULL_INTERVAL_MS = 30_000     # 拉在线数/统计的间隔
PUSH_TIMEOUT_S = 5
PULL_TIMEOUT_S = 5


class Broadcaster(QObject):
    def __init__(self, base_url, token="", client_id=None, parent=None):
        super().__init__(parent)
        self.base_url = (base_url or "").rstrip("/")
        self.token = token or ""
        self.client_id = client_id or uuid.uuid4().hex[:16]
        self._nam = QNetworkAccessManager(self)
        self._last_push = 0.0
        self._act_provider = None  # callable -> 当前场景名

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._pull_tick)  # ★ 原来是 self.pull
        self._timer.start(PULL_INTERVAL_MS)
        QTimer.singleShot(0, self._pull_tick)  # ★ 启动即拉一次

    def set_act_provider(self, fn):
        """MainWindow 注入"当前在刷哪张图"的取值函数。"""
        self._act_provider = fn

    def _pull_tick(self):
        act = ""
        if self._act_provider is not None:
            try:
                act = self._act_provider()
            except Exception:
                act = ""
        # 双保险：即便上游漏了规范化，这里也不会把非 str 送进 URL
        if not isinstance(act, str):
            if act is None:
                act = ""
            elif isinstance(act, (list, tuple)):
                act = str(act[0]) if act else ""
            else:
                print(f"[board] act 类型异常: {type(act).__name__} = {act!r}",
                      flush=True)
                act = str(act)
        self.pull(act.strip()[:24])

    def pull(self, act=""):
        if not self.enabled:
            return
        from urllib.parse import urlencode
        params = {"client_id": self.client_id}
        if act:
            params["act"] = act
        u = f"{self.base_url}/api/snapshot?{urlencode(params)}"
        req = QNetworkRequest(QUrl(u))
        self._set_headers(req)          # 上一轮加的 token 头，确认在
        reply = self._nam.get(req)
        reply.finished.connect(lambda: self._on_snapshot(reply))

    # ---------- 配置 ----------
    @property
    def enabled(self):
        return bool(self.base_url)

    def _set_headers(self, req):
        if self.token:
            req.setRawHeader(b"X-D2D-Token", self.token.encode("utf-8"))

    # ---------- 推送 ----------
    def push(self, act, item, rarity, run_sec, char_name="", char_cls="", char_lv=""):
        """向播报服务器发送一条掉落记录（异步，结果走 _on_push_finished）。"""
        if not self.enabled:
            return False, "未配置播报服务器"

        now = time.time()
        wait = 10.0 - (now - self._last_push)
        if wait > 0:
            return False, f"推送太频繁，请等 {int(wait) + 1} 秒"
        self._last_push = now

        data = {
            "client_id": self.client_id,
            "act": act or "",
            "item": item or "",
            "rarity": int(rarity or 0),
            "run_sec": int(run_sec or 0),
            "char_name": char_name or "",
            "char_cls": char_cls or "",
            "char_lv": str(char_lv or ""),
            "ts": int(now),
            "v": 1,
        }

        req = QNetworkRequest(QUrl(f"{self.base_url}/api/push"))
        req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader,
                      "application/json")
        self._set_headers(req)          # 与 pull 用同一套 token 头
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")

        reply = self._nam.post(req, body)
        reply.finished.connect(lambda: self._on_push_finished(reply))
        return True, "推送中"

    def _on_push_finished(self, reply):
        try:
            body = bytes(reply.readAll()).decode("utf-8", "replace")
            data = json.loads(body or "{}")
        except Exception:
            data = {}
        ok = self._reply_ok(reply) and bool(data.get("ok"))
        msg = data.get("msg") or ("已播报" if ok else "服务端拒绝")
        p = self.parent()
        if p is not None and hasattr(p, "on_push_result"):
            p.on_push_result(ok, msg)
        reply.deleteLater()
        if ok:
            QTimer.singleShot(200, self._pull_tick)  # ★ 自己推的立刻出现在轮播里

    def _reply_ok(self, reply):
        # NoError 是类枚举（QNetworkReply.NetworkError.NoError），实例上没有
        return reply.error() == QNetworkReply.NetworkError.NoError

    def _on_snapshot(self, reply):
        if not self._reply_ok(reply):
            reply.deleteLater()
            p = self.parent()
            print(f"[board] on_snapshot parent={type(p).__name__} has={hasattr(p, 'on_snapshot')}", flush=True)
            if p is not None and hasattr(p, "on_snapshot"):
                p.on_snapshot(None)  # 约定：None = 连不上
            return

        try:
            data = json.loads(bytes(reply.readAll()).decode("utf-8", "replace"))
        except Exception:
            data = {}
        p = self.parent()  # ★ 先取一次，别在 hasattr 里再调 self.parent()
        if p is not None and hasattr(p, "on_snapshot"):
            p.on_snapshot(data)
        reply.deleteLater()