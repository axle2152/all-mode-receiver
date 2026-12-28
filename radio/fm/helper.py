"""
radio/fm/helper.py - the FM receiver's heavy arithmetic in processes of its own
===============================================================================
Python runs one thread at a time. The echo canceller and static cut take most of a core between
them; in the receiver's own process they'd wait on the window, the meters and each other, and the
radio would fall behind though the computer has cores to spare. So each runs in a small Python
process (numpy only, no GNU Radio), started when the first samples come, fed through a pipe.

Helper(kind) is the receiver's end. process() hands over samples and returns what came back, or
None while the helper is still starting, or for good if it failed: the caller then passes the
signal on as it was, lined up (delay). A helper leaves when its pipe closes, so none outlives the
receiver.

This file run as a program is the helper: python helper.py echo | static.
"""
import json
import os
import queue
import struct
import subprocess
import sys
import threading
import weakref

import numpy as np

HEAD = struct.Struct('<II')                       # bytes of JSON, bytes of samples
KINDS = {'echo': (np.complex64,), 'static': (np.complex64, np.float32)}    # what each takes
ANSWER_S = 3.0                                    # no answer for this long: it's gone


def _send(pipe, meta, *arrays):
    m = json.dumps(meta).encode()
    data = b''.join(np.ascontiguousarray(a).tobytes() for a in arrays)
    pipe.write(HEAD.pack(len(m), len(data)) + m + data)
    pipe.flush()


def _receive(pipe):
    """(meta, samples as bytes), or None at the end."""
    h = pipe.read(HEAD.size)
    if len(h) < HEAD.size:
        return None
    nm, nd = HEAD.unpack(h)
    m, d = pipe.read(nm), pipe.read(nd)
    return (json.loads(m), d) if len(m) == nm and len(d) == nd else None


def _read_all(pipe, q):
    """The answers, from a thread of its own, so waiting for one can have a limit."""
    try:
        while True:
            a = _receive(pipe)
            q.put(a)
            if a is None:
                return
    except (OSError, ValueError):
        q.put(None)


def _leave(proc):
    """The receiver is done with it: its pipe closes, and it goes."""
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(1.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


class Helper:
    def __init__(self, kind, past):
        """past: samples kept to prime a helper that joins a running signal."""
        self.kind, self.past = kind, past
        self.settings = {}                        # attributes for the helper's core, sent along
        self.restart = False                      # a new station
        self.state = {}                           # what it last said of itself
        self.failed = False
        self._proc = self._last = None
        self._ready = False
        self._close = None

    def _start(self):
        env = dict(os.environ, OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', OMP_NUM_THREADS='1')
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        self._proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), self.kind],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
                                      creationflags=flags)
        self._q = queue.Queue()
        threading.Thread(target=_read_all, args=(self._proc.stdout, self._q), daemon=True).start()
        self._close = weakref.finalize(self, _leave, self._proc)

    def close(self):
        """No more samples: the helper goes."""
        self.failed = True
        if self._close is not None:
            self._close()

    def _fail(self, why):
        print(f"FM {self.kind}: its helper process {why}; the sound goes on without it")
        self.close()

    def _ask(self, arrays, prime):
        _send(self._proc.stdin, dict(set=self.settings, restart=self.restart, prime=prime), *arrays)
        self.restart = False
        a = self._q.get(timeout=ANSWER_S)
        if a is None:
            raise EOFError
        return a

    def process(self, *arrays):
        """Samples in (arrays of one length, a multiple of the core's hop); as many out, as bytes."""
        if self.failed:
            return None
        arrays = [np.asarray(a, t) for a, t in zip(arrays, KINDS[self.kind])]
        try:
            if self._proc is None:
                self._start()
            if not self._ready:
                try:
                    hello = self._q.get_nowait()
                except queue.Empty:
                    self._keep(arrays)
                    return None
                if hello is None:
                    raise EOFError
                if self._last is None or len(self._last[0]) < self.past:
                    self._q.put(hello)            # not enough of the signal yet to join in
                    self._keep(arrays)
                    return None
                self._ask(self._last, True)
                self._ready, self._last = True, None
            self.state, out = self._ask(arrays, False)
            return out
        except queue.Empty:
            self._fail('stopped answering')
        except (OSError, EOFError, ValueError) as e:
            self._fail(f'ended ({type(e).__name__})')
        return None

    def _keep(self, arrays):
        old = self._last or [a[:0] for a in arrays]
        self._last = [np.concatenate([o, a])[-self.past:] for o, a in zip(old, arrays)]


def _serve(kind):
    """The helper: samples in, samples out, until the pipe closes."""
    pipe_in, pipe_out = sys.stdin.buffer, sys.stdout.buffer
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))    # radio/
    from winpower import full_speed
    full_speed()                                  # (no window, no sound: Windows would slow it)
    if kind == 'echo':
        from echo import EchoCanceller
        core = EchoCanceller()
    else:
        from static import StaticRemover
        core = StaticRemover()
    _send(pipe_out, {})
    while True:
        a = _receive(pipe_in)
        if a is None:
            return
        meta, d = a
        if meta['restart']:
            core.forget()
        for k, v in meta['set'].items():
            setattr(core, k, v)
        if kind == 'echo':
            out = core.process(np.frombuffer(d, np.complex64))
        else:                                     # n of IQ (8 bytes), n of composite (4)
            n = len(d) // 12
            out = core.process(np.frombuffer(d, np.complex64, n), np.frombuffer(d, np.float32, n, 8 * n))
        _send(pipe_out, core.report(), out if not meta['prime'] else out[:0])


if __name__ == '__main__':
    try:
        _serve(sys.argv[1])
    except (KeyboardInterrupt, BrokenPipeError):
        pass
