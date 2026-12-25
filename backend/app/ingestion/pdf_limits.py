"""Memory and CPU limits a PDF worker puts on itself before it touches a file.

Standard library only: this runs before the PDF library is imported.
"""

import sys

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _PROCESS_TIME = 0x2
    _ACTIVE_PROCESS = 0x8
    _PROCESS_MEMORY = 0x100
    _EXTENDED_LIMIT_CLASS = 9
    _COMPLETION_PORT_CLASS = 7
    _PROCESS_MEMORY_MESSAGE = 9
    _INVALID_HANDLE = wintypes.HANDLE(-1)
    _TICKS_PER_SECOND = 10_000_000  # job times are counted in 100 ns units

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _CompletionPort(ctypes.Structure):
        _fields_ = [("CompletionKey", ctypes.c_void_p), ("CompletionPort", wintypes.HANDLE)]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.GetCurrentProcess.argtypes = []
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.QueryInformationJobObject.restype = wintypes.BOOL
    _kernel32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    _kernel32.CreateIoCompletionPort.restype = wintypes.HANDLE
    _kernel32.CreateIoCompletionPort.argtypes = [
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.c_size_t,
        wintypes.DWORD,
    ]
    _kernel32.GetQueuedCompletionStatus.restype = wintypes.BOOL
    _kernel32.GetQueuedCompletionStatus.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.DWORD,
    ]
    _job: int | None = None
    _port: int | None = None
    _memory_limit_hit = False

    def _report_to_new_port(job: int) -> int:
        """A port on which the job announces refused allocations."""
        port = _kernel32.CreateIoCompletionPort(_INVALID_HANDLE, None, 0, 1)
        if not port:
            raise ctypes.WinError(ctypes.get_last_error())
        link = _CompletionPort(None, port)
        size = ctypes.sizeof(link)
        if not _kernel32.SetInformationJobObject(job, _COMPLETION_PORT_CLASS, ctypes.byref(link), size):
            raise ctypes.WinError(ctypes.get_last_error())
        return port

    def apply_limits(memory_bytes: int, cpu_seconds: int) -> None:
        """Caps this process for the rest of its life; raises OSError when it cannot."""
        global _job, _port
        if memory_bytes <= 0 or cpu_seconds <= 0:
            raise ValueError("limits must be positive")
        job = _kernel32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _ExtendedLimits()
        basic = limits.BasicLimitInformation
        basic.LimitFlags = _PROCESS_MEMORY | _ACTIVE_PROCESS | _PROCESS_TIME
        basic.ActiveProcessLimit = 1
        basic.PerProcessUserTimeLimit = cpu_seconds * _TICKS_PER_SECOND
        limits.ProcessMemoryLimit = memory_bytes
        size = ctypes.sizeof(limits)
        if not _kernel32.SetInformationJobObject(job, _EXTENDED_LIMIT_CLASS, ctypes.byref(limits), size):
            raise ctypes.WinError(ctypes.get_last_error())
        port = _report_to_new_port(job)  # before assigning, so that no event is missed
        if not _kernel32.AssignProcessToJobObject(job, _kernel32.GetCurrentProcess()):
            raise ctypes.WinError(ctypes.get_last_error())
        _job, _port = job, port

    def peak_memory_bytes() -> int:
        """The most memory committed so far, as the job limit counts it."""
        if _job is None:
            raise OSError("no limits have been applied")
        limits = _ExtendedLimits()
        size = ctypes.sizeof(limits)
        if not _kernel32.QueryInformationJobObject(
            _job, _EXTENDED_LIMIT_CLASS, ctypes.byref(limits), size, None
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return limits.PeakProcessMemoryUsed

    def memory_limit_was_hit() -> bool:
        """Whether an allocation was ever refused; a single large one leaves the peak low.

        Windows announces only the first refusal of a process, so the answer is remembered.
        Windows does not guarantee that the message is delivered (it is queued before the refused
        call returns in practice), so this adds to the other memory checks and replaces none.
        """
        global _memory_limit_hit
        if _port is None:
            raise OSError("no limits have been applied")
        message, key, detail = wintypes.DWORD(), ctypes.c_size_t(), ctypes.c_void_p()
        while _kernel32.GetQueuedCompletionStatus(
            _port, ctypes.byref(message), ctypes.byref(key), ctypes.byref(detail), 0
        ):
            if message.value == _PROCESS_MEMORY_MESSAGE:
                _memory_limit_hit = True
        return _memory_limit_hit

else:
    import resource

    def _cap(kind: int, value: int) -> None:
        hard = resource.getrlimit(kind)[1]
        if hard != resource.RLIM_INFINITY:
            value = min(value, hard)
        resource.setrlimit(kind, (value, value))

    def apply_limits(memory_bytes: int, cpu_seconds: int) -> None:
        """Caps this process for the rest of its life; raises when it cannot."""
        if memory_bytes <= 0 or cpu_seconds <= 0:
            raise ValueError("limits must be positive")
        try:
            _cap(resource.RLIMIT_AS, memory_bytes)
        except (OSError, ValueError):
            if sys.platform != "darwin":  # macOS refuses an address space limit
                raise
        _cap(resource.RLIMIT_CPU, cpu_seconds)
        _cap(resource.RLIMIT_FSIZE, 0)
        _cap(resource.RLIMIT_CORE, 0)

    def memory_limit_was_hit() -> bool:
        """POSIX gives no sign that an allocation was refused."""
        return False

    def peak_memory_bytes() -> int:
        """The most memory used so far: address space on Linux, which is what RLIMIT_AS counts."""
        if sys.platform.startswith("linux"):
            with open("/proc/self/status", encoding="ascii") as status:
                for line in status:
                    if line.startswith("VmPeak:"):
                        return int(line.split()[1]) * 1024
            raise OSError("VmPeak is missing")
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024
