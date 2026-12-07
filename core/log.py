# -*- coding: utf-8 -*-
"""全局日志：一个类解决。install() 之后直接顶替 print，自动带 文件:行号。"""

import builtins
import os
import sys
import time

_ORIG_PRINT = builtins.print            # 留一份原始的，避免递归

# 项目根目录（core 的上一级），用于判断某次输出是不是我们自己代码发的

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 项目根
ROOT = os.path.normcase(ROOT_DIR) + os.sep                             # 仅用于判断是否自家文件

_D = {10: "D", 20: "I", 30: "W", 40: "E"}
_local_cache = {}


def _is_local(path):
    """第三方库（numpy / rapidocr / PIL）的 print 保持原样，不污染。"""
    v = _local_cache.get(path)
    if v is None:
        v = os.path.normcase(os.path.abspath(path)).startswith(ROOT)
        _local_cache[path] = v
    return v


class Log:
    """用法：log("x")  log.debug("x")  log.warn("x")"""

    level = 20          # 10=DEBUG 20=INFO 30=WARN 40=ERROR
    show_time = True
    show_pid = False    # 双开若共用同一个控制台，可设 True 区分进程
    out = sys.stdout
    abs_path = False

    # ---------- 对外入口 ----------
    def __call__(self, *args, **kw):
        """info 级，可当 print 用"""
        self._emit(20, args, kw, 2)

    def debug(self, *args, **kw):
        self._emit(10, args, kw, 2)

    def info(self, *args, **kw):
        self._emit(20, args, kw, 2)

    def warn(self, *args, **kw):
        self._emit(30, args, kw, 2)

    warning = warn

    def error(self, *args, **kw):
        self._emit(40, args, kw, 2)

    # ---------- 关键：顶替 print ----------
    def install(self, level=None):
        if level is not None:
            self.level = level
        builtins.print = self
        return self

    # ---------- 内部 ----------
    def _emit(self, lvl, args, kw, depth):
        if lvl < self.level:
            return

        frame = sys._getframe(depth)          # depth=2 → 真正的调用方
        path = frame.f_code.co_filename

        if not _is_local(path):               # 第三方库：原样输出
            _ORIG_PRINT(*args, **kw)
            return

        sep = kw.pop("sep", " ")
        end = kw.pop("end", "\n")
        kw.pop("flush", None)
        fobj = kw.pop("file", None) or self.out
        msg = sep.join(str(a) for a in args)

        parts = []
        if self.show_time:
            parts.append(time.strftime("%H:%M:%S"))
        parts.append(_D.get(lvl, "?"))
        if self.show_pid:
            parts.append(str(os.getpid()))
        parts.append(self._fmt_loc(path, frame.f_lineno))

        self._write(fobj," ".join(parts) + " | " + msg + end)
        try:
            fobj.flush()
        except Exception:
            pass

    @staticmethod
    def _write(fobj, text):
        """任何编码问题都不能让日志把业务代码崩掉。"""
        try:
            fobj.write(text)
        except UnicodeEncodeError:
            enc = getattr(fobj, "encoding", None) or "utf-8"
            fobj.write(text.encode(enc, "replace").decode(enc, "replace"))
        except Exception:
            pass
        try:
            fobj.flush()
        except Exception:
            pass

    def _fmt_loc(self, path, lineno):
        p = os.path.abspath(path)
        if not self.abs_path:
            try:
                rel = os.path.relpath(p, ROOT_DIR)
                if not rel.startswith(".."):
                    p = rel
            except ValueError:
                pass
        return '"%s:%d"' % (p.replace("\\", "/"), lineno)

log = Log()


def install(level=20):
    log.level = level
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors="replace")     # 只改 errors，不动 encoding
        except Exception:
            pass
    builtins.print = log
    return log