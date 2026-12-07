# Runs INSIDE gdb (gdb's own Python), not in the target and not in memwhy.
# Used for targets older than Python 3.14, which have no sys.remote_exec.
#
# gdb has already attached to the target and paused all its threads. We ask
# the target's Python to run our probe "at the next safe moment" with
# Py_AddPendingCall: the same mechanism Python uses to run signal handlers.
# The probe then runs on the main thread, holding the GIL, between two
# bytecodes, which is as safe as running normal Python code.
#
# Safety rule: to do that, gdb must briefly call malloc() inside the target.
# If any thread is paused in the middle of malloc/free, it may hold an
# allocator lock, and our call could wait forever on it. So we check every
# thread first and, if one is inside the allocator, let the target run and
# try again a moment later (memwhy retries when it sees MEMWHY_BUSY).
import os

import gdb

ALLOCATOR_WORDS = ("malloc", "free", "realloc", "calloc", "memalign",
                   "arena", "tcache", "sysmalloc", "_int_", "mmap", "munmap")


def in_allocator():
    for thread in gdb.selected_inferior().threads():
        thread.switch()
        frame = gdb.newest_frame()
        depth = 0
        while frame is not None and depth < 12:
            name = (frame.name() or "").lower()
            if any(w in name for w in ALLOCATOR_WORDS):
                return True
            frame = frame.older()
            depth += 1
    return False


def main():
    script = os.environ["MEMWHY_SCRIPT"]
    # If a signal hits the target while gdb runs a function in it, gdb's
    # default leaves it stuck in that call and the target dies on detach.
    # With this on, gdb cancels the call and the target carries on unharmed.
    # shortcut: that signal is dropped, not delivered; the window is ~1 ms.
    gdb.execute("set unwindonsignal on")
    if in_allocator():
        print("MEMWHY_BUSY")
        return
    gdb.execute("thread 1", to_string=True)
    # The code the target will run. It must never raise: an error escaping a
    # pending call would surface as an exception in the target's own code.
    code = ("try:\\n"
            "    exec(compile(open('%s').read(), '%s', 'exec'))\\n"
            "except BaseException:\\n"
            "    pass\\n") % (script, script)
    ptr = gdb.parse_and_eval('(char *) strdup("%s")' % code)
    rc = int(gdb.parse_and_eval(
        "(int) Py_AddPendingCall((int (*)(void *)) PyRun_SimpleString, (void *) %d)" % int(ptr)))
    print("MEMWHY_OK" if rc == 0 else "MEMWHY_ERR Py_AddPendingCall returned %d" % rc)


try:
    main()
except Exception as e:  # report, never leave the target paused
    if "signal" in str(e):  # call was cancelled safely (see above): retry
        print("MEMWHY_BUSY")
    else:
        print("MEMWHY_ERR %s" % e)
