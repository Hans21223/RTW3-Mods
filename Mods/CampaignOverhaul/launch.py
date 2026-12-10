"""Launch the updated local RTW3 copy through the installed Steam client."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import winreg

import campaign_mod
import weekly_runtime
import runtime_registry
import runtime_host


def show_error(message):
    ctypes.windll.user32.MessageBoxW(None, message, "RTW3 Campaign Overhaul", 0x10)


def steam_path():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return Path(winreg.QueryValueEx(key, "SteamExe")[0])
    except OSError:
        return Path(r"C:\Program Files (x86)\Steam\steam.exe")


GUNNERY_HOOK_RVA = 0x005DF0
GUNNERY_FLAG_RVA = 0x20033C
GUNNERY_TID_RVA = 0x200348
GUNNERY_IAT_SLEEP = 0x247374
GUNNERY_IAT_POST_THREAD_MSG = 0x2474AC
GUNNERY_IAT_SET_HOOK = 0x2474F8
GUNNERY_IAT_UNHOOK = 0x247508


def build_gunnery_ui_bootstrap_stub(dll_base, ui_tid, max_polls=200):
    """Build a small x86 stdcall thread proc (ret 4) that keeps WH_GETMESSAGE alive until
    Naval Guns +.dll's 0x5df0 callback runs on RTW3's UI thread and sets [dll_base+0x20033c]=1."""
    import struct
    from campaign_security import Code
    c = Code(0)
    c.emit(b"\x53\x56\x57\x55")                                              # push ebx, esi, edi, ebp
    c.emit(b"\xbb"); c.u32(dll_base)                                         # mov ebx, dll_base
    c.emit(b"\xbe"); c.u32(ui_tid)                                           # mov esi, ui_tid
    c.emit(b"\x83\xbb"); c.u32(GUNNERY_FLAG_RVA); c.emit(b"\x00")            # cmp dword ptr [ebx+flag], 0
    c.branch(b"\x0f\x85", "done")                                            # jne done
    c.emit(b"\x56\x53")                                                      # push ui_tid; push dll_base
    c.emit(b"\x8d\x83"); c.u32(GUNNERY_HOOK_RVA); c.emit(b"\x50")            # lea eax, [ebx+hook]; push eax
    c.emit(b"\x6a\x03")                                                      # push WH_GETMESSAGE (3)
    c.emit(b"\xff\x93"); c.u32(GUNNERY_IAT_SET_HOOK)                         # call [ebx+SetWindowsHookExW]
    c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")                       # test eax, eax; je done
    c.emit(b"\x89\xc7")                                                      # mov edi, eax (hhook)
    c.emit(b"\xbd"); c.u32(max_polls)                                        # mov ebp, max_polls
    c.mark("loop")
    c.emit(b"\x83\xbb"); c.u32(GUNNERY_FLAG_RVA); c.emit(b"\x00")            # cmp dword ptr [ebx+flag], 0
    c.branch(b"\x0f\x85", "unhook")                                          # jne unhook
    c.emit(b"\x6a\x00\x6a\x00\x6a\x00\x56")                                  # push 0, 0, 0, ui_tid
    c.emit(b"\xff\x93"); c.u32(GUNNERY_IAT_POST_THREAD_MSG)                  # call [ebx+PostThreadMessageW]
    c.emit(b"\x6a\x32")                                                      # push 50
    c.emit(b"\xff\x93"); c.u32(GUNNERY_IAT_SLEEP)                            # call [ebx+Sleep]
    c.emit(b"\x4d"); c.branch(b"\x0f\x85", "loop")                           # dec ebp; jne loop
    c.mark("unhook")
    c.emit(b"\x57\xff\x93"); c.u32(GUNNERY_IAT_UNHOOK)                       # push edi; call [ebx+UnhookWindowsHookEx]
    c.mark("done")
    c.emit(b"\x5d\x5f\x5e\x5b\x33\xc0\xc2\x04\x00")                          # pop ebp,edi,esi,ebx; xor eax,eax; ret 4
    return c.finish()


def _find_module_base(pid, name_lower):
    """Return the 32-bit module base address of name_lower inside pid, or None."""
    if sys.platform != "win32":
        return None
    class MODULEENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("th32ModuleID", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32), ("GlblcntUsage", ctypes.c_uint32),
            ("ProccntUsage", ctypes.c_uint32), ("modBaseAddr", ctypes.c_void_p),
            ("modBaseSize", ctypes.c_uint32), ("hModule", ctypes.c_void_p),
            ("szModule", ctypes.c_wchar * 256), ("szExePath", ctypes.c_wchar * 260),
        ]
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    k32.Module32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MODULEENTRY32W)]
    k32.Module32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MODULEENTRY32W)]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    snap = k32.CreateToolhelp32Snapshot(0x18, pid)   # TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        entry = MODULEENTRY32W(dwSize=ctypes.sizeof(MODULEENTRY32W))
        ok = k32.Module32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.szModule.lower() == name_lower:
                return int(entry.modBaseAddr)
            ok = k32.Module32NextW(snap, ctypes.byref(entry))
        return None
    finally:
        k32.CloseHandle(snap)


def ensure_gunnery_ui_started(pid, timeout_ms=5000):
    """Deterministically start Naval Guns +.dll's UI screen-check timer if version.dll's loader thread
    exited before Windows delivered the WH_GETMESSAGE hook (fixes missing Gun designs / Custom guns buttons)."""
    import struct
    if sys.platform != "win32":
        return "unsupported"
    dll_base = _find_module_base(pid, "naval guns +.dll")
    if not dll_base:
        return "absent"
    weekly_runtime.configure_api()
    k32 = weekly_runtime.K
    k32.CreateRemoteThread.restype = ctypes.c_void_p
    k32.CreateRemoteThread.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
    ]
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k32.VirtualFreeEx.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32]
    handle = k32.OpenProcess(0x43A, False, pid)
    if not handle:
        return "open_failed"
    try:
        sig = weekly_runtime.read(handle, dll_base + GUNNERY_HOOK_RVA, 16)
        if (sig[:7] != b"\x57\x56\x53\x83\xec\x60\xa1"
                or struct.unpack_from("<I", sig, 7)[0] != dll_base + GUNNERY_FLAG_RVA
                or sig[11:16] != b"\x85\xc0\x74\x31\x8b"):
            return "signature_mismatch"
        flag = struct.unpack("<I", weekly_runtime.read(handle, dll_base + GUNNERY_FLAG_RVA, 4))[0]
        if flag != 0:
            return "already_running"
        ui_tid = struct.unpack("<I", weekly_runtime.read(handle, dll_base + GUNNERY_TID_RVA, 4))[0]
        if not ui_tid:
            return "no_tid"
        stub = build_gunnery_ui_bootstrap_stub(dll_base, ui_tid)
        page = k32.VirtualAllocEx(handle, None, 0x100, 0x3000, 0x40)
        if not page:
            return "alloc_failed"
        written = ctypes.c_size_t(0)
        if not k32.WriteProcessMemory(handle, page, stub, len(stub), ctypes.byref(written)) or written.value != len(stub):
            k32.VirtualFreeEx(handle, page, 0, 0x8000)
            return "write_failed"
        k32.FlushInstructionCache(handle, page, len(stub))
        thread = k32.CreateRemoteThread(handle, None, 0, page, None, 0, None)
        if not thread:
            k32.VirtualFreeEx(handle, page, 0, 0x8000)
            return "thread_failed"
        try:
            res = k32.WaitForSingleObject(thread, timeout_ms)
        finally:
            k32.CloseHandle(thread)
        if res == 0:
            k32.VirtualFreeEx(handle, page, 0, 0x8000)
        started = struct.unpack("<I", weekly_runtime.read(handle, dll_base + GUNNERY_FLAG_RVA, 4))[0]
        return "started" if started else "timeout"
    except OSError:
        return "error"
    finally:
        k32.CloseHandle(handle)


def _nudge_game_ui(pid):
    """Post a harmless WM_NULL to RTW3's top-level window(s) so Naval Guns +.dll's WH_GETMESSAGE hook
    fires before version.dll's background loader thread exits."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def _cb(hwnd, _lp):
            owner = ctypes.c_uint(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid:
                user32.PostMessageW(hwnd, 0, 0, 0)
            return True
        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except OSError:
        pass


def wait_rtw3loader(game_dir, pid, timeout=15.0, poll=0.1):
    """When RTW3Loader (version.dll + RTW3Loader/mods) is present, wait for it to finish loading DLL mods
    for this PID so runtime_host does not race with version.dll's background loader thread."""
    game_dir = Path(game_dir)
    if not (game_dir / "version.dll").is_file() or not (game_dir / "RTW3Loader" / "mods").is_dir():
        return "absent"
    log_path = game_dir / "RTW3Loader" / "RTW3Loader.log"
    marker = f"starting (process {pid})"
    deadline = time.monotonic() + timeout
    while True:
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        idx = text.rfind(marker)
        if idx != -1 and "Mods done:" in text[idx:]:
            _nudge_game_ui(pid)
            return "ready"
        if idx != -1:
            _nudge_game_ui(pid)
        if time.monotonic() >= deadline:
            return "timeout"
        time.sleep(poll)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for ident, adapter in runtime_registry.REGISTRY.items():
        parser.add_argument(adapter.cli_flag, dest=ident, action="store_true")
    parser.add_argument("--no-dialog", action="store_true", help="For automated launch checks")
    parser.add_argument("--settings", default="{}", help="JSON settings for each runtime adapter, validated by the mod loader")
    args = parser.parse_args()
    try:
        settings = json.loads(args.settings)
        selected = [ident for ident in runtime_registry.REGISTRY if vars(args)[ident]]
        # Validate even direct launcher use before starting Steam or the game.
        runtime_registry.plan(selected, settings)
        weekly = "calendar-days" in selected
        current = campaign_mod.state()
        if current.get("upgrade"):   # the local Steam copy; a release install was checked by mod_loader's verify
            if not current["upgrade"].get("complete"):
                raise ValueError("The Steam-copy update has not completed.")
            if campaign_mod.digest(campaign_mod.GAME / "RTW3.exe") != current["upgrade"]["steam_exe_sha256"]:
                raise ValueError("RTW3.exe differs from the copied Steam executable. Run Verify installation.cmd.")
        weekly_runtime.configure_api()
        running = weekly_runtime.process_candidates()
        if running:
            raise ValueError("RTW3 is already running. Close it before choosing another campaign mode.")
        if weekly and not args.no_dialog:
            choice = ctypes.windll.user32.MessageBoxW(None,
                "Experimental weekly calendar\n\n"
                f"Each campaign turn advances {settings.get('calendar-days', {}).get('days', 7)} days. Budgets, research, construction, AI and some timers still process once per turn. "
                "They are not yet balanced for weekly turns.\n\n"
                "Use a separate test campaign. The patch affects only this running session and resets when the game closes.\n\n"
                "Start the experimental mode?", "RTW3 - Experimental Weekly Calendar", 0x34)
            if choice != 6:
                return 0
        steam = steam_path()
        if steam.is_file():   # a Steam copy needs Steam running; other copies (Matrix) start on their own
            # Normal Steam app environment; the official executable and Steam client
            # still perform their ordinary license checks. No replacement DLLs.
            subprocess.Popen([str(steam), "-silent"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        env = os.environ.copy()
        env.update(SteamAppId="2008100", SteamGameId="2008100")
        visible = subprocess.STARTUPINFO()
        visible.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        visible.wShowWindow = 1
        game = subprocess.Popen([str(campaign_mod.GAME / "RTW3.exe")], cwd=campaign_mod.GAME, env=env, startupinfo=visible,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 60
        while True:
            if game.poll() is not None:
                raise ValueError("The game exited during startup. For the Steam version, check that Steam is signed in.")
            try:
                runtime_host.wait_session(game.pid, timeout=0.5)
                break
            except (OSError, ValueError):
                if time.monotonic() >= deadline:
                    raise
        wait_rtw3loader(campaign_mod.GAME, game.pid)
        ensure_gunnery_ui_started(game.pid)
        result = runtime_host.run(selected, settings, game.pid)
        if not result["ok"]:
            raise ValueError("Runtime startup stopped: " + result.get("error", "See diagnostics.") +
                             " Close RTW3 when safe and retry before loading a campaign. Details: Mods/CampaignOverhaul/runtime_host_report.json")
        print(json.dumps({"framework_api": runtime_registry.API_VERSION, "pid": game.pid,
                          "runtime_ms": result["elapsed_ms"], "hooks_verified": result["hooks_verified"],
                          "adapters": result["adapters"]}))
        if "live-cheats" in selected:
            subprocess.Popen([str(campaign_mod.GAME / "RTW3 Mod Manager.exe"), "--game-tools", "--pid", str(game.pid)],
                             cwd=campaign_mod.GAME, startupinfo=visible,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return 0
    except (OSError, ValueError) as error:
        print(f"Launch stopped: {error}", file=sys.stderr)
        if not args.no_dialog:
            show_error(str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
