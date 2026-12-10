"""Offline unit and Unicorn tests for RTW3Loader (version.dll + Naval Guns +.dll + ship_graphics.dll) compatibility."""
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "vendor"), str(HERE.parent / "CampaignOverhaul")]

from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
from unicorn.x86_const import (
    UC_X86_REG_EAX, UC_X86_REG_EBP, UC_X86_REG_EBX, UC_X86_REG_ECX, UC_X86_REG_EDI,
    UC_X86_REG_EDX, UC_X86_REG_EFLAGS, UC_X86_REG_ESI, UC_X86_REG_ESP,
)

import battle_ai
import big_guns as guns
import launch
import modern_navy
import modern_railgun
import modern_research as audit
import ship_visual_layers

BLOB = (HERE / "native-designer-inspection.text.bin").read_bytes()
BASE = 0x301000
NEW, ORD, PAGE, MIRROR = 0x1400000, 0x1403000, 0x1700000, 0x1701000
HEAP, BACK, STACK = 0x1600000, 0x1500000, 0x150F000


def _apply_plans(blob, plans):
    data = bytearray(blob)
    for p in plans:
        at = p["address"] - BASE
        old = bytes.fromhex(p["original"])
        assert bytes(data[at:at + len(old)]) == old, hex(p["address"])
        data[at:at + len(old)] = bytes.fromhex(p["replacement"])
    return bytes(data)


def _patch_naval_guns_prologues(blob):
    """Simulate Naval Guns +.dll's exact 5-byte E9 <rel32> prologue detours (byte 5+ untouched, no NOPs)."""
    data = bytearray(blob)
    for site, _ in audit.RTW3LOADER_PROLOGUES:
        at = site - BASE
        # Simulate a jump to a DLL trampoline at 0x67350000 (exact 5 bytes written by dll+0x06530)
        rel = (0x67350000 - (site + 5)) & 0xFFFFFFFF
        data[at:at + 5] = b"\xe9" + struct.pack("<I", rel)
    return bytes(data)


class ModernResearchNormalizeTests(unittest.TestCase):
    def test_standalone_blob_untouched(self):
        self.assertIs(audit.rtw3loader_native_prologues(BLOB), BLOB)

    def test_naval_guns_prologues_pass_all_three_audited_windows(self):
        hooked = _patch_naval_guns_prologues(BLOB)
        self.assertNotEqual(hooked, BLOB)
        normalized = audit.normalize(hooked, BASE)
        self.assertEqual(normalized, BLOB)
        # All three affected modules' audited discovery must pass cleanly:
        self.assertIsInstance(battle_ai.discover(hooked, BASE), dict)
        self.assertIsInstance(modern_railgun.discover(hooked, BASE, normalized), dict)
        self.assertIsInstance(modern_navy.discover(hooked, BASE, normalized), dict)

    def test_tamper_after_prologue_is_still_refused(self):
        for site, old in audit.RTW3LOADER_PROLOGUES:
            tampered = bytearray(_patch_naval_guns_prologues(BLOB))
            # Flip a byte right after the prologue inside the audited window
            tampered[site - BASE + len(old) + 2] ^= 0xFF
            normalized = audit.normalize(bytes(tampered), BASE)
            self.assertNotEqual(normalized, BLOB)
            if site == 0x90AB88:
                with self.assertRaises(ValueError):
                    battle_ai.discover(bytes(tampered), BASE)
                with self.assertRaises(ValueError):
                    modern_railgun.discover(bytes(tampered), BASE, normalized)
            elif site == 0x916F90:
                with self.assertRaises(ValueError):
                    modern_navy.discover(bytes(tampered), BASE, normalized)
            elif site == 0x6D66C8:
                with self.assertRaises(ValueError):
                    modern_railgun.discover(bytes(tampered), BASE, normalized)

    def test_non_detour_or_tampered_byte5_is_refused(self):
        # Non-E9 opcode at prologue start must NOT be restored
        bad_op = bytearray(BLOB)
        bad_op[0x90AB88 - BASE] = 0xCC
        self.assertEqual(audit.normalize(bytes(bad_op), BASE)[0x90AB88 - BASE], 0xCC)
        with self.assertRaises(ValueError):
            battle_ai.discover(bytes(bad_op), BASE)

        # Byte 5 (0xEC at 0x90AB88) stays native in real Naval Guns +.dll detours; tampering it must fail
        bad_byte5 = bytearray(_patch_naval_guns_prologues(BLOB))
        bad_byte5[0x90AB88 - BASE + 5] = 0x90
        with self.assertRaises(ValueError):
            battle_ai.discover(bytes(bad_byte5), BASE)

        # Byte 6 inside gundata_handler_2 must also still be verified
        bad_tail = bytearray(_patch_naval_guns_prologues(BLOB))
        bad_tail[0x6D66C8 - BASE + 6] = 0xCC
        normalized = audit.normalize(bytes(bad_tail), BASE)
        with self.assertRaises(ValueError):
            modern_railgun.discover(bytes(bad_tail), BASE, normalized)


class ShipVisualLayersExternalCompatTests(unittest.TestCase):
    def test_prepatched_100_sites_succeed_as_external_noop(self):
        native_res = ship_visual_layers.discover(BLOB, BASE)
        prepatched = bytearray(BLOB)
        for site in native_res["sites"]:
            at = site["address"] - BASE
            prepatched[at:at + len(site["original"]) // 2] = bytes.fromhex(site["replacement"])
        res = ship_visual_layers.discover(bytes(prepatched), BASE)
        self.assertEqual(res["sites"], [])
        self.assertEqual(res["already_applied_by"], "external")
        self.assertEqual(len(res["external_sites"]), 5)
        self.assertEqual((res["native_limit"], res["visual_limit"]), (25, 100))

    def test_partial_prepatch_is_refused(self):
        native_res = ship_visual_layers.discover(BLOB, BASE)
        partial = bytearray(BLOB)
        # Only patch 4 of the 5 sites to 0x64 -> must fail
        for site in native_res["sites"][:4]:
            at = site["address"] - BASE
            partial[at:at + len(site["original"]) // 2] = bytes.fromhex(site["replacement"])
        with self.assertRaises(ValueError):
            ship_visual_layers.discover(bytes(partial), BASE)


class BigGunsNativeMirrorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mirror_code, cls.mirror_plans = guns.mirror_code_and_plans(BLOB, BASE, MIRROR)
        cls.all_plans = (
            guns.plans(BLOB, BASE, NEW)
            + guns.ordnance_plans(BLOB, BASE, ORD)
            + guns.nation_plans(BLOB, BASE, PAGE + guns.CODE["allocator"], mirror_native=True)
            + cls.mirror_plans
            + guns.hook_plans(BLOB, BASE, PAGE)
        )
        cls.patched_blob = _apply_plans(BLOB, cls.all_plans)

    def _vm(self, stubs=()):
        vm = Uc(UC_ARCH_X86, UC_MODE_32)
        for at, size in ((0x300000, 0x800000), (NEW - 0x1000, 0x8000), (BACK, 0x10000), (HEAP, 0x10000), (PAGE, 0x2000)):
            vm.mem_map(at, size)
        vm.mem_write(0x301000, self.patched_blob)
        for name, body in guns.code(PAGE, BASE).items():
            vm.mem_write(PAGE + guns.CODE[name], body)
        vm.mem_write(MIRROR, self.mirror_code)
        for at, body in stubs:
            vm.mem_write(at, body)
        vm.mem_write(STACK, struct.pack("<I", BACK))
        vm.reg_write(UC_X86_REG_ESP, STACK)
        return vm

    def test_mirror_plans_non_overlapping_and_native_bytes_restores_all(self):
        self.assertEqual(len(self.mirror_plans), 51)
        spans = sorted((p["address"], p["address"] + len(p["original"]) // 2) for p in self.all_plans)
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])))
        # big_guns.native_bytes() must read back every mirror jump + limit + hook as exact native bytes
        restored = guns.native_bytes(self.patched_blob)
        for p in self.mirror_plans:
            at = p["address"] - BASE
            old = bytes.fromhex(p["original"])
            self.assertEqual(restored[at:at + len(old)], old, hex(p["address"]))

    def test_loadme_mirrors_calibres_2_to_20_only(self):
        count = 0x1500F00
        read = b"\xa1" + struct.pack("<I", count) + b"\xff\x05" + struct.pack("<I", count) + b"\xc2\x04\x00"
        vm = self._vm(((0x328C80, b"\xc3"), (0x30C694, b"\xc3"), (0x586FC8, read)))
        vm.mem_write(HEAP, b"\x55" * 0x10000)
        vm.mem_write(count, struct.pack("<i", 1000))
        for reg, val in ((UC_X86_REG_EBX, HEAP), (UC_X86_REG_EBP, 0x150E000), (UC_X86_REG_ESI, 0), (UC_X86_REG_EDI, 0)):
            vm.reg_write(reg, val)
        vm.emu_start(0x7208DD, 0x720924, count=20000)
        reloc_levels = struct.unpack("<39i", vm.mem_read(HEAP + guns.GUNS + 8, 39 * 4))
        native_levels = struct.unpack("<19i", vm.mem_read(HEAP + 0x125, 19 * 4))
        self.assertEqual(reloc_levels, tuple(range(1000, 1039)))
        self.assertEqual(native_levels, tuple(range(1000, 1019)))
        # Sentinel bytes immediately before +0x125 and after +0x170 must remain untouched
        self.assertEqual(bytes(vm.mem_read(HEAP + 0x11D, 8)), b"\x55" * 8)
        self.assertEqual(bytes(vm.mem_read(HEAP + 0x171, 16)), b"\x55" * 16)

    def test_custom_battle_fixed_writes_mirror_to_native(self):
        vm = self._vm()
        vm.mem_write(0x9F7328, struct.pack("<I", 0xA231E0))
        vm.mem_write(0xA231E0, struct.pack("<i", 1936))
        vm.mem_write(HEAP, b"\0" * 0x10000)
        vm.mem_write(HEAP + 0x1E9, b"\x01")
        vm.mem_write(HEAP + guns.GUNS + 8, struct.pack("<i", 7) * 19)
        vm.mem_write(HEAP + 0x125, struct.pack("<i", 7) * 19)
        vm.reg_write(UC_X86_REG_EDX, HEAP)
        vm.emu_start(0x6A9828, BACK, count=500)
        expected = dict.fromkeys(range(2, 21), 7)
        expected.update(dict.fromkeys((8, 9, 10, 11, 12, 13, 14, 15, 16, 18), 0))
        expected[6] = 1
        reloc = struct.unpack("<19i", vm.mem_read(HEAP + guns.GUNS + 8, 19 * 4))
        native = struct.unpack("<19i", vm.mem_read(HEAP + 0x125, 19 * 4))
        self.assertEqual(dict(zip(range(2, 21), reloc)), expected)
        self.assertEqual(dict(zip(range(2, 21), native)), expected)

    def test_indexed_mirror_bounds_and_eflags_preservation(self):
        # Test site 0x79CBAD: mov dword ptr [esi + ebx*4 + 0x11d], eax (7B)
        for cal, should_mirror in ((1, False), (2, True), (16, True), (20, True), (21, False), (40, False)):
            vm = self._vm()
            vm.mem_write(HEAP, b"\xAA" * 0x10000)
            vm.reg_write(UC_X86_REG_ESI, HEAP)
            vm.reg_write(UC_X86_REG_EBX, cal)
            vm.reg_write(UC_X86_REG_EAX, 0x12345678)
            eflags_before = 0x246   # ZF + PF + IF
            vm.reg_write(UC_X86_REG_EFLAGS, eflags_before)
            vm.emu_start(0x79CBAD, 0x79CBAD + 7, count=20)
            self.assertEqual(vm.reg_read(UC_X86_REG_EFLAGS), eflags_before, cal)
            self.assertEqual(struct.unpack("<I", vm.mem_read(HEAP + guns.GUNS + 4 * cal, 4))[0], 0x12345678, cal)
            native_val = struct.unpack("<I", vm.mem_read(HEAP + 0x11D + 4 * cal, 4))[0]
            self.assertEqual(native_val, 0x12345678 if should_mirror else 0xAAAAAAAA, cal)


class LaunchWaitRTW3LoaderTests(unittest.TestCase):
    def test_absent_when_version_dll_or_mods_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(launch.wait_rtw3loader(root, 1234, timeout=0.2, poll=0.01), "absent")
            (root / "version.dll").write_bytes(b"MZ")
            self.assertEqual(launch.wait_rtw3loader(root, 1234, timeout=0.2, poll=0.01), "absent")

    def test_ready_when_current_pid_logs_mods_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "version.dll").write_bytes(b"MZ")
            (root / "RTW3Loader" / "mods").mkdir(parents=True)
            log = root / "RTW3Loader" / "RTW3Loader.log"
            # Older session's Mods done must NOT satisfy PID 5678
            log.write_text("[10:00:00.000] RTW3Loader 0.2.1 starting (process 1111)\nMods done: 1 loaded, 0 failed\n",
                           encoding="utf-8")

            def writer():
                time.sleep(0.05)
                log.write_text(
                    log.read_text(encoding="utf-8")
                    + "[10:01:00.000] RTW3Loader 0.2.1 starting (process 5678)\n"
                    + "[10:01:01.000] Mods done: 1 loaded, 0 failed\n",
                    encoding="utf-8",
                )

            t = threading.Thread(target=writer)
            t.start()
            try:
                self.assertEqual(launch.wait_rtw3loader(root, 5678, timeout=2.0, poll=0.01), "ready")
            finally:
                t.join()

    def test_timeout_when_log_never_completes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "version.dll").write_bytes(b"MZ")
            (root / "RTW3Loader" / "mods").mkdir(parents=True)
            self.assertEqual(launch.wait_rtw3loader(root, 9999, timeout=0.05, poll=0.01), "timeout")


class ModLoaderDllPackageTests(unittest.TestCase):
    def test_local_dll_loader_apply_restore_and_import_blocked(self):
        import contextlib
        import zipfile
        from unittest.mock import patch as mock_patch
        import mod_loader as loader

        with tempfile.TemporaryDirectory(prefix="rtw-dll-test-", dir=HERE) as tmp:
            root = Path(tmp)
            game = root / "game"
            manager = game / "Mods" / "Manager"
            library = game / "Mods" / "Library"
            manager.mkdir(parents=True)
            library.mkdir(parents=True)
            (game / "Data").mkdir()
            (game / "RTW3.exe").write_bytes(b"test-exe")

            pkg = library / "naval-gunnery-mod"
            (pkg / "Files" / "RTW3Loader" / "mods").mkdir(parents=True)
            (pkg / "Files" / "version.dll").write_bytes(b"MZ-loader")
            (pkg / "Files" / "RTW3Loader" / "mods" / "Naval Guns +.dll").write_bytes(b"MZ-gunnery")
            manifest = {
                "schema": 1, "id": "naval-gunnery-mod", "name": "Naval Gunnery Mod",
                "version": "0.37.71", "description": "Local DLL loader test",
                "kind": "data", "dll_loader": True, "experimental": True,
                "requires": [], "conflicts": [],
                "files": [
                    {"source": "Files/version.dll", "target": "version.dll"},
                    {"source": "Files/RTW3Loader/mods/Naval Guns +.dll", "target": "RTW3Loader/mods/Naval Guns +.dll"},
                ],
            }
            loader.write_json(pkg / "mod.json", manifest)

            with contextlib.ExitStack() as stack:
                stack.enter_context(mock_patch.object(loader, "GAME", game))
                stack.enter_context(mock_patch.object(loader, "HERE", manager))
                stack.enter_context(mock_patch.object(loader, "LIBRARY", library))
                stack.enter_context(mock_patch.object(loader, "STATE", manager / "state.json"))
                stack.enter_context(mock_patch.object(loader, "running_games", return_value=[]))
                loader.write_json(loader.STATE, {"schema": 1, "enabled": [], "applied": {}, "originals": {},
                                                 "history": [], "game_sha256": loader.sha(game / "RTW3.exe"), "build": "test"})

                # Local reviewed package applies and restores cleanly
                loader.apply(["naval-gunnery-mod"])
                self.assertEqual((game / "version.dll").read_bytes(), b"MZ-loader")
                self.assertEqual((game / "RTW3Loader" / "mods" / "Naval Guns +.dll").read_bytes(), b"MZ-gunnery")
                loader.apply([])
                self.assertFalse((game / "version.dll").exists())
                self.assertFalse((game / "RTW3Loader" / "mods" / "Naval Guns +.dll").exists())

                # Untrusted ZIP import must still reject DLL targets even with dll_loader=true
                bad_zip = root / "untrusted.zip"
                with zipfile.ZipFile(bad_zip, "w") as zf:
                    zf.writestr("mod.json", (pkg / "mod.json").read_text(encoding="utf-8").replace("naval-gunnery-mod", "untrusted-dll"))
                    zf.writestr("Files/version.dll", b"MZ")
                    zf.writestr("Files/RTW3Loader/mods/Naval Guns +.dll", b"MZ")
                with self.assertRaises(ValueError):
                    loader.import_package(bad_zip)
                with self.assertRaises(ValueError):
                    loader.add_package(bad_zip)

                # Arbitrary Data/*.dll is still blocked even with allow_dll_loader=True
                with self.assertRaisesRegex(ValueError, "Unsupported content"):
                    loader.target_path("Data/plugin.dll", allow_dll_loader=True)


class NavalGunnery2030SubmodTests(unittest.TestCase):
    """Validate Mods/Library/naval-gunnery-2030/Files/RTW3Loader/gunnery.ini against DLL caps and ResearchAreas3.dat."""

    def _parse_ini(self, path):
        sections = {}
        cur = None
        for raw in Path(path).read_text(encoding="utf-8").splitlines():
            line = raw.split(";", 1)[0].strip()
            if not line:
                continue
            if line.startswith("[") and line.endswith("]"):
                cur = line[1:-1]
                sections[cur] = {}
            elif "=" in line and cur is not None:
                k, v = line.split("=", 1)
                sections[cur][k.strip()] = v.strip()
        return sections

    def test_manifest_and_ini_respect_dll_caps_and_research_ids(self):
        import json
        pkg = HERE.parent / "Library" / "naval-gunnery-2030"
        manifest = json.loads((pkg / "mod.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], "naval-gunnery-2030")
        self.assertTrue(manifest["dll_loader"])
        self.assertEqual(set(manifest["requires"]), {"naval-gunnery-mod", "timeline-2030"})
        self.assertEqual(manifest["files"], [{"source": "Files/RTW3Loader/gunnery.ini", "target": "RTW3Loader/gunnery.ini"}])

        ini = self._parse_ini(pkg / "Files" / "RTW3Loader" / "gunnery.ini")
        props = ini["Propellants"]
        breeches = ini["Breeches"]
        tech = ini["Tech"]
        model = ini["Model"]

        # Hard DLL array caps verified from Naval Guns +.dll (Propellants: 0x3C0/0x50=12; Breeches: <=16; Steps: <=8)
        self.assertEqual(len(props), 12)
        self.assertLessEqual(len(props), 12)
        self.assertEqual(len(breeches), 8)
        self.assertLessEqual(len(breeches), 16)
        # Naval Guns +.dll reads [Propellants] & [Breeches] via GetPrivateProfileSectionW(..., 0x800)
        # (2048 bytes = 1024 UTF-16 chars, including null terminators). Keep both sections safely under 1024 chars!
        for sec_name in ("Propellants", "Breeches"):
            raw_lines = []
            in_sec = False
            for raw in (pkg / "Files" / "RTW3Loader" / "gunnery.ini").read_text(encoding="utf-8").splitlines():
                s = raw.strip()
                header = raw.split(";", 1)[0].strip()
                if header.startswith("[") and header.endswith("]"):
                    in_sec = (header[1:-1] == sec_name)
                    continue
                if in_sec and s and not s.startswith(";"):
                    raw_lines.append(s)
            buf_chars = sum(len(line) + 1 for line in raw_lines) + 1
            self.assertLess(buf_chars, 1024, f"[{sec_name}] exceeds GetPrivateProfileSectionW 1024-char buffer: {buf_chars}")
        shell_steps = [s.strip() for s in tech["ShellSteps"].split(",") if s.strip()]
        charge_steps = [s.strip() for s in tech["ChargeSteps"].split(",") if s.strip()]
        self.assertEqual(len(shell_steps), 6)
        self.assertLessEqual(len(shell_steps), 8)
        self.assertEqual(len(charge_steps), 8)
        self.assertLessEqual(len(charge_steps), 8)

        # Every propellant has 7 numeric fields; every breech has 2 numeric fields
        for name, val in props.items():
            nums = [float(x) for x in val.split(",")]
            self.assertEqual(len(nums), 7, name)
        for name, val in breeches.items():
            nums = [float(x) for x in val.split(",")]
            self.assertEqual(len(nums), 2, name)

        # 1890-1945 stock entries preserved verbatim
        self.assertEqual(model["StockVelocity"], "2600")
        self.assertEqual(model["VelKnee"], "2800")
        self.assertEqual(model["VelMax"], "4200")
        for stock_p in ("blackpowder", "brown", "poudreb", "ballistite", "cordite", "corditemd", "nitro", "corditesc", "triplebase", "diglycol"):
            self.assertIn(stock_p, props)
        for stock_b in ("muzzle", "screw", "welin", "wedge"):
            self.assertIn(stock_b, breeches)

        # Every positive research ID referenced in [Tech] exists in timeline-2030/Files/Data/ResearchAreas3.dat
        ra_path = HERE.parent / "Library" / "timeline-2030" / "Files" / "Data" / "ResearchAreas3.dat"
        valid_ids = set()
        for line in ra_path.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split(";")
            if len(parts) >= 6 and parts[5].strip().isdigit():
                valid_ids.add(int(parts[5].strip()))

        referenced_ids = set()
        for key in (*props.keys(), *breeches.keys()):
            if key in tech:
                first = int(tech[key].split(",")[0].strip())
                if first > 0:
                    referenced_ids.add(first)
        for step in (*shell_steps, *charge_steps):
            rid = int(step.split(":")[0].strip())
            if rid > 0:
                referenced_ids.add(rid)
        missing = sorted(referenced_ids - valid_ids)
        self.assertEqual(missing, [], f"Missing ResearchAreas3.dat IDs: {missing}")

    def test_gunnery_ui_bootstrap_stub_in_unicorn(self):
        from unicorn import UC_HOOK_CODE
        dll_base = 0x67340000
        stub_addr = 0x1800000
        api_base = 0x1900000
        ui_tid = 0x1234
        fake_hhook = 0xCAFEBABE
        stub = launch.build_gunnery_ui_bootstrap_stub(dll_base, ui_tid, max_polls=10)

        for initial_flag in (0, 1):
            vm = Uc(UC_ARCH_X86, UC_MODE_32)
            vm.mem_map(stub_addr, 0x1000)
            vm.mem_map(api_base, 0x1000)
            vm.mem_map(dll_base + 0x200000, 0x50000)   # covers flag (0x20033c) and IAT (0x247374..0x247508)
            vm.mem_map(BACK, 0x10000)
            vm.mem_write(stub_addr, stub)
            vm.mem_write(dll_base + launch.GUNNERY_FLAG_RVA, struct.pack("<I", initial_flag))

            # Fake stdcall Win32 API entrypoints (ret N)
            fn_set_hook = api_base + 0x00   # stdcall 4 args: ret 16
            fn_post_msg = api_base + 0x10   # stdcall 4 args: ret 16
            fn_sleep    = api_base + 0x20   # stdcall 1 arg:  ret 4
            fn_unhook   = api_base + 0x30   # stdcall 1 arg:  ret 4
            vm.mem_write(fn_set_hook, b"\xb8" + struct.pack("<I", fake_hhook) + b"\xc2\x10\x00")
            vm.mem_write(fn_post_msg, b"\xb8\x01\x00\x00\x00\xc2\x10\x00")
            vm.mem_write(fn_sleep,    b"\xc2\x04\x00")
            vm.mem_write(fn_unhook,   b"\xb8\x01\x00\x00\x00\xc2\x04\x00")

            vm.mem_write(dll_base + launch.GUNNERY_IAT_SET_HOOK, struct.pack("<I", fn_set_hook))
            vm.mem_write(dll_base + launch.GUNNERY_IAT_POST_THREAD_MSG, struct.pack("<I", fn_post_msg))
            vm.mem_write(dll_base + launch.GUNNERY_IAT_SLEEP, struct.pack("<I", fn_sleep))
            vm.mem_write(dll_base + launch.GUNNERY_IAT_UNHOOK, struct.pack("<I", fn_unhook))

            calls = []
            def on_code(uc, addr, size, _):
                esp = uc.reg_read(UC_X86_REG_ESP)
                if addr == fn_set_hook:
                    args = struct.unpack("<4I", uc.mem_read(esp + 4, 16))
                    calls.append(("SetWindowsHookExW", args))
                elif addr == fn_post_msg:
                    args = struct.unpack("<4I", uc.mem_read(esp + 4, 16))
                    calls.append(("PostThreadMessageW", args))
                elif addr == fn_sleep:
                    ms = struct.unpack("<I", uc.mem_read(esp + 4, 4))[0]
                    calls.append(("Sleep", ms))
                    if sum(1 for c in calls if c[0] == "Sleep") == 2:
                        # Simulate UI thread firing 0x5df0 and setting flag=1 on 2nd poll
                        uc.mem_write(dll_base + launch.GUNNERY_FLAG_RVA, struct.pack("<I", 1))
                elif addr == fn_unhook:
                    hh = struct.unpack("<I", uc.mem_read(esp + 4, 4))[0]
                    calls.append(("UnhookWindowsHookEx", hh))

            vm.hook_add(UC_HOOK_CODE, on_code)
            vm.mem_write(STACK, struct.pack("<II", BACK, 0))   # ret addr + 1 stdcall param
            vm.reg_write(UC_X86_REG_ESP, STACK)
            vm.reg_write(UC_X86_REG_EBX, 0x11111111)
            vm.reg_write(UC_X86_REG_ESI, 0x22222222)
            vm.reg_write(UC_X86_REG_EDI, 0x33333333)
            vm.reg_write(UC_X86_REG_EBP, 0x44444444)
            vm.emu_start(stub_addr, BACK, count=500)

            # Callee-saved registers and stdcall stack cleanup (ret 4 -> ESP == STACK + 8)
            self.assertEqual(vm.reg_read(UC_X86_REG_EAX), 0)
            self.assertEqual(vm.reg_read(UC_X86_REG_ESP), STACK + 8)
            self.assertEqual(vm.reg_read(UC_X86_REG_EBX), 0x11111111)
            self.assertEqual(vm.reg_read(UC_X86_REG_ESI), 0x22222222)
            self.assertEqual(vm.reg_read(UC_X86_REG_EDI), 0x33333333)
            self.assertEqual(vm.reg_read(UC_X86_REG_EBP), 0x44444444)

            if initial_flag == 1:
                self.assertEqual(calls, [])
            else:
                self.assertEqual(calls, [
                    ("SetWindowsHookExW", (3, dll_base + launch.GUNNERY_HOOK_RVA, dll_base, ui_tid)),
                    ("PostThreadMessageW", (ui_tid, 0, 0, 0)),
                    ("Sleep", 50),
                    ("PostThreadMessageW", (ui_tid, 0, 0, 0)),
                    ("Sleep", 50),
                    ("UnhookWindowsHookEx", fake_hhook),
                ])


class GunneryBigGuns40InTests(unittest.TestCase):
    """Offline & Unicorn tests for gunnery_big_guns.py extending Naval Guns +.dll from 20 in to 40 in."""

    @classmethod
    def setUpClass(cls):
        import gunnery_big_guns as g40
        cls.g40 = g40
        dll_path = HERE.parent / "Library" / "naval-gunnery-mod" / "Files" / "RTW3Loader" / "mods" / "Naval Guns +.dll"
        raw = dll_path.read_bytes()
        pe = struct.unpack_from("<I", raw, 0x3C)[0]
        nsec = struct.unpack_from("<H", raw, pe + 6)[0]
        optsz = struct.unpack_from("<H", raw, pe + 20)[0]
        sec = pe + 24 + optsz
        for i in range(nsec):
            name, vsz, rva, rsz, rptr = struct.unpack_from("<8sIIII", raw, sec + i * 40)
            if name.rstrip(b"\x00") == b".text":
                cls.dll_text = raw[rptr:rptr + rsz]
                break

    def _relocate_dll_text(self, dll_base):
        buf = bytearray(self.dll_text)
        delta = dll_base - self.g40.REF_DLL_BASE
        if delta:
            for rva, _, addr_off, _, _ in self.g40.BSS_TABLE_REFS:
                off = rva - self.g40.TEXT_RVA + addr_off
                va = struct.unpack_from("<I", buf, off)[0]
                struct.pack_into("<I", buf, off, (va + delta) & 0xFFFFFFFF)
        return bytes(buf)

    def test_plans_at_default_and_aslr_bases_and_tamper_rejected(self):
        for dll_base in (self.g40.REF_DLL_BASE, 0x52100000):
            text = self._relocate_dll_text(dll_base)
            items = self.g40.plans(text, dll_base, 0x00400000, 0x01400000, 0x01403000, 0x01800000)
            self.assertEqual(len(items), 147)
            patched_rvas = {p["address"] - dll_base for p in items}
            # Shell/Charge Weight 0.50..1.50 dropdown loops (0x1c4ce, 0x2ea35) must NOT be touched as calibres
            self.assertNotIn(0x1C4CE, patched_rvas)
            self.assertNotIn(0x2EA35, patched_rvas)
            spans = sorted((p["address"], p["address"] + len(p["original"]) // 2) for p in items)
            self.assertTrue(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])))
            # Mutating any verified byte must fail cleanly
            bad = bytearray(text)
            bad[0x02B67 - self.g40.TEXT_RVA] ^= 0xFF
            with self.assertRaises(ValueError):
                self.g40.plans(bytes(bad), dll_base, 0x00400000, 0x01400000, 0x01403000, 0x01800000)

    def test_calibre_table_reader_ordnance_and_nation_guns_40in_in_unicorn(self):
        dll_base = 0x52100000
        rtw3_base = 0x00400000
        gun_tbl = 0x01400000
        ord_tbl = 0x01404000
        bss_tbl = 0x01800000

        text = bytearray(self._relocate_dll_text(dll_base))
        items = self.g40.plans(bytes(text), dll_base, rtw3_base, gun_tbl, ord_tbl, bss_tbl)
        for p in items:
            off = p["address"] - (dll_base + self.g40.TEXT_RVA)
            text[off:off + len(p["original"]) // 2] = bytes.fromhex(p["replacement"])

        # Stub out 0x025c0 (memory readability check) to return 1 (eax=1; ret)
        text[0x025C0 - self.g40.TEXT_RVA : 0x025C0 - self.g40.TEXT_RVA + 6] = b"\xb8\x01\x00\x00\x00\xc3"

        vm = Uc(UC_ARCH_X86, UC_MODE_32)
        vm.mem_map(dll_base, 0x40000)
        vm.mem_map(gun_tbl, 0x10000)      # covers gun_tbl (0x01400000) & ord_tbl (0x01404000)
        vm.mem_map(bss_tbl, 0x2000)
        vm.mem_map(BACK, 0x10000)
        vm.mem_write(dll_base + self.g40.TEXT_RVA, bytes(text))

        # Populate big_guns 2-40" GunTable and 0-42" OrdnanceTable from real packaged data
        data_dir = HERE.parent / "Library" / "big-guns" / "Files" / "Data"
        native_gun = b"".join(struct.pack("<i", c) * (guns.BLOCK // 4) for c in range(2, 21))
        full_gun = guns.table(native_gun, data_dir, factor=10, divisor=10.0)
        full_ord = guns.ordnance(bytes(21 * guns.RECORD), data_dir / guns.ORDNANCE_FILE)
        vm.mem_write(gun_tbl, full_gun)
        vm.mem_write(ord_tbl, full_ord)

        # 1) Execute calibre table reader (0x02b62..0x02c09) for all calibres 2..40"
        vm.reg_write(UC_X86_REG_EBX, rtw3_base)
        vm.reg_write(UC_X86_REG_ESP, STACK)
        vm.emu_start(dll_base + 0x02B62, dll_base + 0x02C09, count=50000)
        # Verify slot 40 in relocated double[41] tables: table 0=ROF (0.3), table 3=VerPen30p (32.0), table 4=weight (1728.0)
        rof_40 = struct.unpack("<d", vm.mem_read(bss_tbl + 0 * self.g40.TABLE_STRIDE + 40 * 8, 8))[0]
        pen_40 = struct.unpack("<d", vm.mem_read(bss_tbl + 3 * self.g40.TABLE_STRIDE + 40 * 8, 8))[0]
        wgt_40 = struct.unpack("<d", vm.mem_read(bss_tbl + 4 * self.g40.TABLE_STRIDE + 40 * 8, 8))[0]
        self.assertAlmostEqual(rof_40, 0.3, places=5)
        self.assertAlmostEqual(pen_40, 32.0, places=5)
        self.assertAlmostEqual(wgt_40, 1728.0, places=3)

        # 2) Execute OrdnanceTable lookup (0x07006..0x0703a) for cal = 40
        vm.reg_write(UC_X86_REG_EAX, 40)
        vm.reg_write(UC_X86_REG_ECX, rtw3_base)
        vm.reg_write(UC_X86_REG_ESP, STACK)
        vm.emu_start(dll_base + 0x07006, dll_base + 0x0703A, count=50)
        self.assertEqual(vm.reg_read(UC_X86_REG_EBP), ord_tbl + 40 * 0x26)

        # 3) Execute nation Guns[40] address check (0x02ae9..0x02b00): cal=40 -> [nation + 40*4 + 0xBC00]
        vm.reg_write(UC_X86_REG_EAX, 40)
        vm.reg_write(UC_X86_REG_EDX, 38)   # cal - 2 = 38 (0x26)
        vm.reg_write(UC_X86_REG_ECX, HEAP)
        vm.emu_start(dll_base + 0x02AE9, dll_base + 0x02B00, count=20)
        self.assertEqual(vm.reg_read(UC_X86_REG_EBX), HEAP + 40 * 4 + guns.GUNS)

        # 4) Verify unresearched 21-40" guns are NOT defaulted to Q0 at 0x1b697..0x1b6b6 and 0x15aa2..0x15ab5
        vm.mem_map(HEAP, 0x10000)
        vm.mem_write(HEAP + guns.GUNS + 30 * 4, struct.pack("<i", 9))   # 30" unresearched (9)
        vm.mem_write(HEAP + guns.GUNS + 25 * 4, struct.pack("<i", 1))   # 25" researched (Q+1)
        for cal, expected_q in ((30, 9), (25, 1)):
            vm.reg_write(UC_X86_REG_EAX, HEAP)
            vm.reg_write(UC_X86_REG_EDX, cal)
            vm.reg_write(UC_X86_REG_EBP, STACK)
            vm.emu_start(dll_base + 0x1B697, dll_base + 0x1B6B6, count=20)
            self.assertEqual(vm.reg_read(UC_X86_REG_ECX), expected_q, cal)

        # 5) Verify main research gate at 0x15a9f..0x15ab5 blocks unresearched 30" (jumps to 0x15be0) and allows 25"
        for cal, expected_stop in ((30, dll_base + 0x15BE0), (25, dll_base + 0x15AB5)):
            vm.reg_write(UC_X86_REG_EAX, cal)
            vm.reg_write(UC_X86_REG_EDX, HEAP)
            vm.emu_start(dll_base + 0x15A9F, expected_stop, count=20)
            self.assertEqual(vm.reg_read(UC_X86_REG_EAX), cal)

        # 6) Verify Gun Designer 0x7d3 CB_SETITEMDATA loop (0x1c375: 0x13->0x27) marks unresearched 21-40" as -9
        from unicorn import UC_HOOK_CODE
        vm.mem_map(dll_base + 0x40000, 0x200000)   # covers .rdata (0x49530) & .bss (0x200320)
        vm.mem_write(dll_base + 0x49530, struct.pack("<d", 0.5))           # rounding constant
        vm.mem_write(dll_base + 0x200320, struct.pack("<I", HEAP))         # current nation ptr
        # Patch relocated VAs inside 0x1c314..0x1c378 to dll_base (simulating ASLR)
        delta = dll_base - self.g40.REF_DLL_BASE
        for rva in (0x1C316, 0x1C32B):
            orig_va = struct.unpack_from("<I", self.dll_text, rva - self.g40.TEXT_RVA)[0]
            vm.mem_write(dll_base + rva, struct.pack("<I", (orig_va + delta) & 0xFFFFFFFF))
        # Set Guns[2..40]: 2..15 and 25 researched (0/1), all others (including 21..24, 26..40) unresearched (9)
        for c in range(2, 41):
            q = 0 if (c <= 15 or c == 25) else 9
            vm.mem_write(HEAP + guns.GUNS + c * 4, struct.pack("<i", q))
        fake_send = BACK + 0x100
        vm.mem_write(fake_send, b"\xc2\x14\x00")   # stdcall 5 args: SendDlgItemMessageW -> ret 20
        item_data = {}
        def on_send(uc, addr, size, _):
            if addr == fake_send:
                esp = uc.reg_read(UC_X86_REG_ESP)
                _dlg, ctrl, msg, idx, data = struct.unpack("<5I", uc.mem_read(esp + 4, 20))
                if ctrl == 0x7D3 and msg == 0x151:
                    item_data[idx + 2] = struct.unpack("<i", struct.pack("<I", data))[0]
        h = vm.hook_add(UC_HOOK_CODE, on_send)
        try:
            # Execute 0x1c314..0x1c375 for cal 2..40 (edi=0..38)
            for idx in range(39):
                vm.reg_write(UC_X86_REG_EDI, idx)
                vm.reg_write(UC_X86_REG_ECX, 1)
                vm.reg_write(UC_X86_REG_EBX, 0x1234)
                vm.reg_write(UC_X86_REG_ESI, fake_send)
                vm.reg_write(UC_X86_REG_ESP, STACK)
                vm.emu_start(dll_base + 0x1C314, dll_base + 0x1C375, count=50)
            # Also verify the loop bound at 0x1c375 is now 0x27 (39)
            self.assertEqual(bytes(vm.mem_read(dll_base + 0x1C375, 3)), b"\x83\xff\x27")
        finally:
            vm.hook_del(h)
        self.assertEqual(len(item_data), 39)
        self.assertEqual(item_data[15], 0)
        self.assertEqual(item_data[21], -9)
        self.assertEqual(item_data[25], 0)
        self.assertEqual(item_data[30], -9)
        self.assertEqual(item_data[40], -9)


if __name__ == "__main__":
    unittest.main()
