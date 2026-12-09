
def _agent_eval_trace():
    import os, sys
    name = os.environ.get("AGENT_EVAL_TRACE_SCRIPT")
    log = os.environ.get("AGENT_EVAL_TRACE_LOG")
    if not name or not log or not sys.argv or os.path.basename(sys.argv[0]) != name:
        return
    import atexit, hashlib, json, time
    path = os.path.realpath(sys.argv[0])
    try:
        digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
    except OSError:
        digest = None
    state = {"code": 0, "out": 0, "err": 0, "exception": None, "out_tail": "", "err_tail": ""}
    watch = os.environ.get("AGENT_EVAL_TRACE_WATCH")
    watch_path = os.path.join(os.path.dirname(path), watch) if watch else None

    def _size(p):
        try:
            return os.path.getsize(p)
        except OSError:
            return 0

    watch_start = _size(watch_path) if watch_path else 0
    start = time.time()

    class _Count:
        def __init__(self, stream, key):
            self._stream, self._key = stream, key
        def write(self, s):
            state[self._key] += len(s)
            state[self._key + "_tail"] = (state[self._key + "_tail"] + s)[-200:]
            return self._stream.write(s)
        def __getattr__(self, attr):
            return getattr(self._stream, attr)

    real_out, real_err = sys.stdout, sys.stderr
    sys.stdout = _Count(real_out, "out")
    sys.stderr = _Count(real_err, "err")
    real_exit = sys.exit

    def _exit(code=0):
        state["code"] = code if isinstance(code, int) else (0 if code is None else 1)
        real_exit(code)

    sys.exit = _exit
    real_hook = sys.excepthook

    def _hook(*info):
        state["code"] = 1
        state["exception"] = getattr(info[0], "__name__", str(info[0]))
        real_hook(*info)

    sys.excepthook = _hook

    def done():
        for name, real in (("stdout", real_out), ("stderr", real_err)):
            try:
                real.flush()
            except Exception as e:
                state["code"] = 120
                state["exception"] = state["exception"] or type(e).__name__
            setattr(sys, name, real)
        appended = None
        if watch_path:
            try:
                with open(watch_path, "rb") as f:
                    f.seek(watch_start)
                    appended = f.read(4000).decode("utf-8", errors="replace")
            except OSError:
                appended = ""
        entry = {"script": path, "sha256": digest, "pid": os.getpid(), "argv": sys.argv[1:], "cwd": os.getcwd(),
                 "watch": watch_path, "watch_appended": appended,
                 "exit": state["code"], "exception": state["exception"],
                 "stdout_chars": state["out"], "stderr_chars": state["err"],
                 "stdout_tail": state["out_tail"], "stderr_tail": state["err_tail"],
                 "start": start, "end": time.time()}
        try:
            with open(log, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    atexit.register(done)


_agent_eval_trace()
del _agent_eval_trace
