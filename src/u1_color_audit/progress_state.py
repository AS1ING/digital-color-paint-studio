# -*- coding: utf-8 -*-
"""Потокобезопасное состояние прогресс-бара для длительных операций Snapmaker U1 Color Studio v2.0."""

import time
import threading

_local = threading.local()
_current = None
_workers = set()
_lock = threading.RLock()

class JobToken:
    def __init__(self):
        self.cancel = threading.Event()

def bind(token):
    _local.token = token

def unbind():
    _local.token = None

def track(thread):
    with _lock: _workers.add(thread)

def untrack(thread):
    with _lock: _workers.discard(thread)

def current(token):
    return token is not None and _current is token

def join_workers(timeout=2.0):
    deadline=time.monotonic()+timeout
    with _lock: workers=list(_workers)
    for t in workers:
        if t.is_alive():t.join(max(0,deadline-time.monotonic()))
    return not any(t.is_alive() for t in workers)


PROGRESS = {
    "busy": False,
    "title": "",
    "stage": "",
    "frac": 0.0,
    "shown": 0.0,
    "t0": 0.0,
    "cancel": False,
}


def start_progress(title, stage="Подготовка..."):
    global _current
    with _lock:
        if _current is not None:_current.cancel.set()
        _current=JobToken()
        PROGRESS["busy"] = True
        PROGRESS["title"] = str(title)
        PROGRESS["stage"] = str(stage)
        PROGRESS["frac"] = 0.02
        PROGRESS["shown"] = 0.02
        PROGRESS["t0"] = time.time()
        PROGRESS["cancel"] = False
        return _current


def update_progress(frac, stage=None):
    with _lock:
        token=getattr(_local,"token",None)
        if token is not None and (not current(token) or token.cancel.is_set()):return
        f = max(0.0, min(1.0, float(frac)))
        if f > PROGRESS["frac"] or f <= 0.05:
            PROGRESS["frac"] = f
        if stage is not None:
            PROGRESS["stage"] = str(stage)


def ease_progress(ending=False):
    target = 1.0 if ending else PROGRESS["frac"]
    cur = PROGRESS["shown"]
    if ending:
        cur = min(1.0, cur + max(0.08, (1.0 - cur) * 0.45))
        PROGRESS["shown"] = cur
        return cur >= 0.995
    if target > cur:
        PROGRESS["shown"] = cur + (target - cur) * 0.35
    else:
        cap = min(0.95, target + 0.06)
        if cur < cap:
            PROGRESS["shown"] = min(cap, cur + 0.004)
    return False


def request_cancel(token=None):
    with _lock:
        token=token or _current
        if token is not None:token.cancel.set()
        if PROGRESS["busy"] and current(token):
            PROGRESS["cancel"] = True
            PROGRESS["stage"] = "Отмена операции..."


def is_cancelled(token=None):
    token=token or getattr(_local,"token",None) or _current
    return bool(token and token.cancel.is_set())


def stop_progress(token=None):
    global _current
    with _lock:
        if token is not None and not current(token):
            token.cancel.set()
            return False
        if _current is not None:_current.cancel.set()
        _current=None
        PROGRESS["busy"] = False
        PROGRESS["cancel"] = False
        PROGRESS["shown"] = 0.0
        PROGRESS["frac"] = 0.0
        PROGRESS["stage"] = ""
        PROGRESS["title"] = ""
        return True


def format_status_text():
    pct = int(round(PROGRESS["shown"] * 100.0))
    sec = max(0.0, time.time() - PROGRESS["t0"])
    return f"Snapmaker U1 · {PROGRESS['title']}: {PROGRESS['stage']} ({pct}% · {sec:.1f}с)   Esc — стоп"
