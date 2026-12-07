"""Python 3.8-3.13: ask the target to run memwhy's probe, using ptrace directly.

We pause the target's main thread (the others keep running), make it call two
C functions, mmap (a page to hold our code) and Py_AddPendingCall, then put
every register back. Python then runs the probe on the main thread, holding
the GIL, between two bytecodes: the mechanism it uses for signal handlers.

Why not gdb: gdb writes the vector registers back with a buffer size it takes
from CPUID. On some CPUs the kernel wants a different size and refuses
(EFAULT), which leaves the target half-restored, and it crashes (Errno 514).
Here each register set goes back with the exact bytes and size the kernel
gave us. No malloc is called either, so a thread paused inside the allocator
cannot deadlock us.
"""
import ctypes
import mmap
import os
import platform
import signal
import struct
from functools import lru_cache

PTRACE_CONT, PTRACE_DETACH = 7, 17
PTRACE_GETREGSET, PTRACE_SETREGSET, PTRACE_SEIZE, PTRACE_INTERRUPT = 0x4204, 0x4205, 0x4206, 0x4207
PTRACE_EVENT_STOP = 128
NT_PRSTATUS = 1
# Everything the called code could change. Order matters on arm64: the plain
# FP set (2) must go back before SVE (0x405), or it would wipe the SVE state.
REGSETS = (NT_PRSTATUS, 2, 0x202, 0x405)
MASK = 2 ** 64 - 1
NAMES = (b"mmap", b"Py_AddPendingCall", b"PyRun_SimpleString")
# Word index in NT_PRSTATUS of: pc, sp, return value, the 6 argument registers.
ARCH = {
    "x86_64": (16, 19, 10, (14, 13, 12, 11, 9, 8)),
    "aarch64": (32, 31, 0, (0, 1, 2, 3, 4, 5)),
}
MACHINE = platform.machine()

_libc = ctypes.CDLL(None, use_errno=True)
_libc.ptrace.restype = ctypes.c_long
_libc.ptrace.argtypes = (ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)
_pages = {}  # pid -> the page in the target that holds our code, reused every reading


class _Iovec(ctypes.Structure):
    _fields_ = [("base", ctypes.c_void_p), ("len", ctypes.c_size_t)]


def _ptrace(request, pid, addr=None, data=None):
    if _libc.ptrace(request, pid, addr, data) == -1:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))


def _getregset(pid, note):
    buf = ctypes.create_string_buffer(1 << 16)
    iov = _Iovec(ctypes.addressof(buf), len(buf))
    _ptrace(PTRACE_GETREGSET, pid, note, ctypes.byref(iov))
    return buf.raw[:iov.len]  # the kernel trims len to the set's real size


def _setregset(pid, note, data):
    buf = ctypes.create_string_buffer(data, len(data))
    _ptrace(PTRACE_SETREGSET, pid, note, ctypes.byref(_Iovec(ctypes.addressof(buf), len(data))))


def _wait(pid):
    _, status = os.waitpid(pid, 0x40000000)  # __WALL: the target is not our child
    if not os.WIFSTOPPED(status):
        raise RuntimeError(f"process {pid} exited while memwhy was attached")
    return status


def _elf_symbols(path):
    """Addresses of NAMES in one ELF file, relative to where its first page loads."""
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        if m[:6] != b"\x7fELF\x02\x01":  # 64-bit little-endian only
            return {}
        phoff, shoff = struct.unpack_from("<QQ", m, 0x20)
        phsize, phnum, shsize, shnum = struct.unpack_from("<HHHH", m, 0x36)
        low = min(struct.unpack_from("<I12xQ", m, phoff + i * phsize)[1]
                  for i in range(phnum)
                  if struct.unpack_from("<I", m, phoff + i * phsize)[0] == 1) & ~0xFFF
        sections = [struct.unpack_from("<4xI16xQQI", m, shoff + i * shsize) for i in range(shnum)]
        found = {}
        for kind, off, size, link in sections:
            if kind != 11:  # SHT_DYNSYM: exported symbols, kept even in stripped files
                continue
            strtab = sections[link][1]
            for o in range(off, off + size, 24):
                name, shndx, value = struct.unpack_from("<I2xHQ", m, o)
                start = strtab + name
                if shndx and value and m[start:m.find(b"\0", start)] in NAMES:
                    found[m[start:m.find(b"\0", start)]] = value - low
        return found


@lru_cache(maxsize=None)
def _symbols(pid):
    found, seen = {}, set()
    with open(f"/proc/{pid}/maps") as f:
        for line in f:
            parts = line.split(None, 5)
            path = parts[5].strip() if len(parts) == 6 else ""
            if not path.startswith("/") or path in seen or int(parts[2], 16) != 0:
                continue
            seen.add(path)
            base = int(parts[0].split("-")[0], 16)
            try:  # through /proc/<pid>/root so a target in a container works too
                syms = _elf_symbols(f"/proc/{pid}/root{path}")
            except (OSError, ValueError, struct.error):
                continue
            for name, addr in syms.items():
                found.setdefault(name, base + addr)
            if len(found) == len(NAMES):
                return found
    missing = b", ".join(n for n in NAMES if n not in found).decode()
    raise RuntimeError(f"could not find {missing} in process {pid}. Is it Python?")


def _call(pid, mem, saved, fn, *args):
    """Run fn(*args) on the paused main thread; return its result. Registers stay changed."""
    pc, sp, ret, argregs = ARCH[MACHINE]
    regs = list(struct.unpack(f"<{len(saved[NT_PRSTATUS]) // 8}Q", saved[NT_PRSTATUS]))
    stack = (regs[sp] - 256) & ~15  # skip x86's 128-byte red zone; keep 16-byte alignment
    for r, value in zip(argregs, args):
        regs[r] = value & MASK
    if MACHINE == "x86_64":
        stack -= 8
        mem.seek(stack)
        mem.write(bytes(8))  # return address 0: the return faults and hands control back
        regs[ret] = 0        # rax: no vector arguments
        regs[15] = MASK      # orig_rax = -1: don't restart the syscall it was paused in
    else:  # arm64 rewinds an interrupted syscall before any ptrace stop: nothing to undo
        regs[30] = 0         # lr: return address 0
    regs[sp], regs[pc] = stack, fn
    _setregset(pid, NT_PRSTATUS, struct.pack(f"<{len(regs)}Q", *regs))
    sig = 0
    # shortcut: no timeout. If the main thread was paused while holding the
    # pending-call lock itself (a few instructions wide), this waits forever;
    # abandoning the call is unsafe on 3.12+, which parks waiters on its stack.
    while True:
        _ptrace(PTRACE_CONT, pid, None, sig)
        status = _wait(pid)
        sig = os.WSTOPSIG(status) if status >> 16 == 0 else 0  # 0 for ptrace's own stops
        if sig == signal.SIGSEGV:
            now = struct.unpack(f"<{len(regs)}Q", _getregset(pid, NT_PRSTATUS))
            if now[pc] == 0:
                return now[ret]
        # Any other signal is delivered as usual: its handler runs and returns
        # into our call, as it would into any other C function.


def run_script(pid, script_path):
    if MACHINE not in ARCH:
        raise RuntimeError(f"attaching to Python < 3.14 is not supported on {MACHINE}")
    # It must never raise: an error escaping a pending call would surface in the target's code.
    code = ("try:\n    exec(compile(open(%r).read(), %r, 'exec'))\nexcept BaseException:\n    pass\n"
            % (script_path, script_path)).encode() + b"\0"
    fns = _symbols(pid)
    # Leaving mid-call would let the target return to address 0 and crash, so
    # Ctrl-C and SIGTERM wait until its registers are back.
    blocked = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
    try:
        _ptrace(PTRACE_SEIZE, pid)  # unlike PTRACE_ATTACH, sends no SIGSTOP that could stop the whole process
        _ptrace(PTRACE_INTERRUPT, pid)
        status = _wait(pid)
        while status >> 16 != PTRACE_EVENT_STOP:  # a signal arrived first: let it through
            _ptrace(PTRACE_CONT, pid, None, os.WSTOPSIG(status))
            status = _wait(pid)
        saved = {}
        for note in REGSETS:
            try:
                saved[note] = _getregset(pid, note)
            except OSError:
                pass  # this CPU or kernel has no such set
        try:
            with open(f"/proc/{pid}/mem", "r+b", buffering=0) as mem:
                if pid not in _pages:
                    page = _call(pid, mem, saved, fns[b"mmap"], 0, 4096, 3, 0x22, -1, 0)
                    if page > MASK - 4096:  # MAP_FAILED or -errno
                        raise RuntimeError(f"mmap failed inside process {pid}")
                    _pages[pid] = page
                mem.seek(_pages[pid])
                mem.write(code)
                rc = _call(pid, mem, saved, fns[b"Py_AddPendingCall"],
                           fns[b"PyRun_SimpleString"], _pages[pid])
        finally:
            for note, data in saved.items():
                _setregset(pid, note, data)
    finally:
        try:
            _ptrace(PTRACE_DETACH, pid)
        except OSError:
            pass  # not attached, or already gone; the error that got us here says why
        signal.pthread_sigmask(signal.SIG_SETMASK, blocked)
    if rc & 0xFFFFFFFF:
        raise RuntimeError("Py_AddPendingCall refused (its queue is full); try again")
