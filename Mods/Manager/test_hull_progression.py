"""Offline Unicorn emulation tests for era- and tech-progressive hull limits & TPS rules.

Exercises every class boundary (CL, CV, CVL, DD, CA, KE), CheckDDSize 0x343 fallthrough fix,
vls_cells [0x72A607] compatibility, modern DD 6" DP gate, classification_thunk class-identity
enforcement, and restored TPS/tech/year gates against native-designer-inspection.text.bin.
"""
from pathlib import Path
import struct
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "vendor"), str(HERE.parent / "CampaignOverhaul")]
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import (
    UC_X86_REG_EAX, UC_X86_REG_EBP, UC_X86_REG_EBX, UC_X86_REG_ECX,
    UC_X86_REG_EDI, UC_X86_REG_EDX, UC_X86_REG_EIP, UC_X86_REG_ESI, UC_X86_REG_ESP,
)
import hull_rules as hr
import weekly_runtime as rt

BLOB = (HERE / "native-designer-inspection.text.bin").read_bytes()
BASE, ALLOCATION = 0x301000, 0x10000000
DATA, STACK = 0x20000000, 0x30000000
SHIP, FORM, NATION, MAIN, YEAR_SLOT = DATA + 0x1000, DATA + 0x2000, DATA + 0x3000, DATA + 0x4000, DATA + 0x5000
SENTINEL = 0x300400  # mapped return sentinel


class HullProgressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.refs = hr._discover_runtime_refs(BLOB, BASE)
        cls.plans, cls.strings = hr.class_patches(BLOB, BASE, ALLOCATION)
        cls.suggest_plan, cls.suggest_code = hr.classification_patch(BLOB, BASE, ALLOCATION)
        cls.has_research = cls.refs["has_research"]
        cls.get_nation = cls.refs["get_nation"]
        cls.get_max_cv = cls.refs["get_max_cv"]
        cls.year_ptr = cls.refs["year_ptr"]
        cls.main_ptr = cls.refs["main_ptr"]
        cls.count_area = 0x71E0E8
        cls.has_torpedoes = 0x9471E4
        cls.has_guns = 0x9471F8
        cls.count_missiles = 0x94F890
        cls.ustr_asg = 0x30BD14
        cls.suggest_native = rt.method_address(BLOB, BASE, "SuggestShipType")
        cls.check_dd = rt.method_address(BLOB, BASE, "CheckDDSize")

    def make_vm(self, year=1950, techs=(), area18=14, torpedoes=True, patched=True):
        vm = Uc(UC_ARCH_X86, UC_MODE_32)
        vm.mem_map(0x300000, 0x800000)
        vm.mem_write(BASE, BLOB)
        vm.mem_map(ALLOCATION, 0x10000)
        vm.mem_write(ALLOCATION + hr.SUGGESTION_OFFSET, self.suggest_code)
        vm.mem_write(ALLOCATION + 0x8000, self.strings)
        vm.mem_map(DATA, 0x10000)
        vm.mem_map(STACK, 0x10000)
        if patched:
            for plan in self.plans + [self.suggest_plan]:
                vm.mem_write(plan["address"], bytes.fromhex(plan["replacement"]))
        vm.mem_write(self.year_ptr, struct.pack("<I", YEAR_SLOT))
        vm.mem_write(YEAR_SLOT, struct.pack("<I", year))
        vm.mem_write(self.main_ptr, struct.pack("<I", MAIN))
        vm.mem_write(MAIN, struct.pack("<I", MAIN + 0x100))
        vm.mem_write(FORM + 0xC63, struct.pack("<I", NATION))
        tech_set = set(techs)

        def stub_hook(uc, addr, size, _):
            if addr == self.has_research:
                tid = uc.reg_read(UC_X86_REG_EDX)
                ret_val = 1 if tid in tech_set else 0
            elif addr == self.get_nation:
                ret_val = NATION
            elif addr == self.count_area:
                ret_val = area18
            elif addr == self.has_torpedoes:
                ret_val = int(torpedoes)
            elif addr == self.has_guns:
                ret_val = 0
            elif addr == self.count_missiles:
                ret_val = 0
            elif addr == self.ustr_asg:
                ret_val = 0
            else:
                return
            sp = uc.reg_read(UC_X86_REG_ESP)
            ret_ip = struct.unpack("<I", uc.mem_read(sp, 4))[0]
            uc.reg_write(UC_X86_REG_EAX, ret_val)
            uc.reg_write(UC_X86_REG_ESP, sp + 4)
            uc.reg_write(UC_X86_REG_EIP, ret_ip)

        vm.hook_add(UC_HOOK_CODE, stub_hook)
        return vm

    def call_helper(self, vm, offset, eax=0):
        sp = STACK + 0x8000
        vm.mem_write(sp, struct.pack("<I", SENTINEL))
        vm.reg_write(UC_X86_REG_ESP, sp)
        vm.reg_write(UC_X86_REG_EBP, STACK + 0x9000)
        vm.reg_write(UC_X86_REG_EAX, eax)
        vm.emu_start(ALLOCATION + offset, SENTINEL, count=5000)
        self.assertEqual(vm.reg_read(UC_X86_REG_EIP), SENTINEL)
        return vm.reg_read(UC_X86_REG_EAX), vm.reg_read(UC_X86_REG_EDX)

    def run_check_dd_size(self, tons, year, techs):
        vm = self.make_vm(year=year, techs=techs)
        dd_ref = hr.message_ref(BLOB, BASE, "You cannot build destroyers of that displacement")
        verdict = BASE + dd_ref - 7  # 0x72aa5d: test bl, bl
        sp = STACK + 0x8000
        vm.mem_write(sp, struct.pack("<I", SENTINEL))
        vm.reg_write(UC_X86_REG_ESP, sp)
        vm.reg_write(UC_X86_REG_EBP, STACK + 0x9000)
        vm.reg_write(UC_X86_REG_EAX, NATION)
        vm.reg_write(UC_X86_REG_EDX, tons)
        vm.reg_write(UC_X86_REG_ECX, DATA + 0x7000)
        vm.emu_start(self.check_dd, verdict, count=5000)
        self.assertEqual(vm.reg_read(UC_X86_REG_EIP), verdict)
        return bool(vm.reg_read(UC_X86_REG_EBX) & 0xFF)

    def run_check_class(self, kind, tons, year, techs=(), area18=18, speed=30, aircraft=0, torpedoes=True,
                        protected=False):
        vm = self.make_vm(year=year, techs=techs, area18=area18, torpedoes=torpedoes)
        vm.mem_write(SHIP, bytes(0xA40))
        vm.mem_write(SHIP + 0x2C, struct.pack("<I", tons))
        vm.mem_write(SHIP + 0xA20, struct.pack("<I", speed))
        vm.mem_write(SHIP + 0x9E0, struct.pack("<I", aircraft))
        vm.mem_write(SHIP + 0x99F, bytes([0 if protected else 1]))
        vm.mem_write(SHIP + 0x9D3, bytes([kind]))
        vm.mem_write(SHIP + 0x40, struct.pack("<I", 6))
        vm.mem_write(SHIP + 0x6D, struct.pack("<I", 6))
        entries = {9: 0x5E2E00, 4: 0x5E2E35, 10: 0x5E2FF8, 6: 0x5E3053}
        vm.reg_write(UC_X86_REG_ESI, SHIP)
        vm.reg_write(UC_X86_REG_EAX, FORM)
        vm.reg_write(UC_X86_REG_EBX, 1)
        vm.reg_write(UC_X86_REG_EBP, STACK + 0x9000)
        vm.reg_write(UC_X86_REG_ESP, STACK + 0x8000)
        vm.emu_start(entries[kind], 0x5E3084, count=5000)
        self.assertEqual(vm.reg_read(UC_X86_REG_EIP), 0x5E3084)
        return bool(vm.reg_read(UC_X86_REG_EBX) & 0xFF)

    def run_suggest(self, kind, tons, year, techs=(), area18=18, cal=5, belt=0, aircraft=0,
                    flight_deck=0, protected=False):
        vm = self.make_vm(year=year, techs=techs, area18=area18)
        # Replace native SuggestShipType with a sentinel returning 0x11 so we see whether our thunk fell back.
        vm.mem_write(self.suggest_native, b"\xb8\x11\x00\x00\x00\xc3")
        vm.mem_write(SHIP, bytes(0xA40))
        vm.mem_write(SHIP + 0x2C, struct.pack("<I", tons))
        vm.mem_write(SHIP + 0x9D3, bytes([kind]))
        vm.mem_write(SHIP + 0x6D, struct.pack("<I", cal))
        vm.mem_write(SHIP + 0x40, struct.pack("<I", belt))
        vm.mem_write(SHIP + 0x9E0, struct.pack("<I", aircraft))
        vm.mem_write(SHIP + 0x9D9, bytes([flight_deck]))
        vm.mem_write(SHIP + 0x99F, bytes([0 if protected else 1]))
        sp = STACK + 0x8000
        vm.mem_write(sp, struct.pack("<I", SENTINEL))
        vm.reg_write(UC_X86_REG_ESP, sp)
        vm.reg_write(UC_X86_REG_EBP, STACK + 0x9000)
        vm.reg_write(UC_X86_REG_EAX, SHIP)
        vm.reg_write(UC_X86_REG_ECX, 0xCAFE)
        vm.reg_write(UC_X86_REG_EDX, 0xBEEF)
        vm.emu_start(ALLOCATION + hr.SUGGESTION_OFFSET, SENTINEL, count=5000)
        self.assertEqual(vm.reg_read(UC_X86_REG_EIP), SENTINEL)
        self.assertEqual((vm.reg_read(UC_X86_REG_ECX), vm.reg_read(UC_X86_REG_EDX)), (0xCAFE, 0xBEEF))
        return vm.reg_read(UC_X86_REG_EAX)

    def test_cl_era_progression_fixes_1910_inversion_and_enforces_identity(self):
        # Protected CL stays native 11,000t.
        self.assertTrue(self.run_check_class(4, 11000, 1910, protected=True))
        self.assertFalse(self.run_check_class(4, 11100, 1910, protected=True))
        # Pre-1928: 8,000t native.
        self.assertTrue(self.run_check_class(4, 8000, 1910))
        self.assertFalse(self.run_check_class(4, 9000, 1910))
        self.assertFalse(self.run_check_class(4, 14000, 1910))
        # 1910 inversion fixed: 12,100..25,000t CL in 1910 falls back to native SuggestShipType (0x11).
        self.assertEqual(self.run_suggest(4, 12500, 1910, cal=6, belt=4), 0x11)
        self.assertEqual(self.run_suggest(4, 25000, 1910, cal=6, belt=4), 0x11)
        # 1928-1939: 10,000t native; 1940-1944: 12,000t native.
        self.assertTrue(self.run_check_class(4, 10000, 1930))
        self.assertFalse(self.run_check_class(4, 10100, 1930))
        self.assertTrue(self.run_check_class(4, 12000, 1942))
        self.assertFalse(self.run_check_class(4, 12100, 1942))
        # 1945+: 15,000t (Worcester 14,700t passes, 15,100t fails).
        self.assertTrue(self.run_check_class(4, 14700, 1945))
        self.assertFalse(self.run_check_class(4, 15100, 1945))
        # 1956+ with missile tech (0x27e): 18,000t; without missile tech stays 15,000t.
        self.assertFalse(self.run_check_class(4, 17500, 1960, techs=()))
        self.assertTrue(self.run_check_class(4, 18000, 1960, techs=(hr.TECH_MISSILE_CL,)))
        self.assertFalse(self.run_check_class(4, 18100, 1960, techs=(hr.TECH_MISSILE_CL,)))
        # 1980+: LIMITS["CL"] (25,000t).
        self.assertTrue(self.run_check_class(4, 25000, 1980))
        self.assertFalse(self.run_check_class(4, 25100, 1980))
        # Class-identity enforcement in SuggestShipType hook: cal <= 6", belt <= 4" (8 half-in), no flight deck.
        self.assertEqual(self.run_suggest(4, 14700, 1945, cal=6, belt=8), 4)
        self.assertEqual(self.run_suggest(4, 14700, 1945, cal=7, belt=8), 0x11)
        self.assertEqual(self.run_suggest(4, 14700, 1945, cal=6, belt=9), 0x11)
        self.assertEqual(self.run_suggest(4, 25000, 1985, cal=16, belt=28), 0x11)
        self.assertEqual(self.run_suggest(4, 14700, 1945, cal=6, belt=4, flight_deck=1), 0x11)

    def test_cv_progression_stays_native_until_supercarriers_then_scales_with_modern_techs(self):
        # Before Supercarriers (0xdf): 100% native GetMaxCarrierDisplacement (4000 + 2400*lvl - penalty above 14).
        vm = self.make_vm(year=1944, techs=(), area18=14)
        cap_native, _ = self.call_helper(vm, hr.HELPER_CV_CAP, eax=NATION)
        self.assertEqual(cap_native, 4000 + 2400 * 14)  # 37,600t
        # With Supercarriers (0xdf) at area18=21 (1950): native (59,400) + 20,000 = 79,400t.
        vm = self.make_vm(year=1950, techs=(hr.TECH_SUPERCARRIERS,), area18=21)
        cap_sc, _ = self.call_helper(vm, hr.HELPER_CV_CAP, eax=NATION)
        self.assertEqual(cap_sc, (4000 + 2400 * 21 + 5000) + 20000)  # 79,400t
        # Each modern Area 18 tech 1840..1844 adds +10,000t up to LIMITS["CV"] (150,000t).
        vm = self.make_vm(year=2005, techs=(hr.TECH_SUPERCARRIERS, 1840, 1841, 1842), area18=28)
        cap_mid, _ = self.call_helper(vm, hr.HELPER_CV_CAP, eax=NATION)
        self.assertEqual(cap_mid, (4000 + 2400 * 28 + 5000) + 20000 + 30000)  # 126,200t
        vm = self.make_vm(year=2030, techs=(hr.TECH_SUPERCARRIERS, *hr.MODERN_CV_TECHS), area18=30)
        cap_max, _ = self.call_helper(vm, hr.HELPER_CV_CAP, eax=NATION)
        self.assertEqual(cap_max, hr.LIMITS["CV"])  # clamped to 150,000t

    def test_cvl_progression_and_cv_max_cap(self):
        # Without Large aircraft carrier (0x711): native 16,000t / 34 aircraft even in 1945.
        self.assertTrue(self.run_check_class(6, 16000, 1945, techs=(), area18=14, aircraft=34))
        self.assertFalse(self.run_check_class(6, 16100, 1945, techs=(), area18=14, aircraft=34))
        self.assertFalse(self.run_check_class(6, 14500, 1945, techs=(), area18=14, aircraft=35))
        # With 0x711 in 1942+: 20,000t / 55 aircraft (Saipan 14,500t / 50 a/c passes).
        self.assertTrue(self.run_check_class(6, 14500, 1945, techs=(hr.TECH_LARGE_CV,), area18=14, aircraft=50))
        self.assertTrue(self.run_check_class(6, 20000, 1945, techs=(hr.TECH_LARGE_CV,), area18=14, aircraft=55))
        self.assertFalse(self.run_check_class(6, 20100, 1945, techs=(hr.TECH_LARGE_CV,), area18=14, aircraft=55))
        self.assertFalse(self.run_check_class(6, 20000, 1945, techs=(hr.TECH_LARGE_CV,), area18=14, aircraft=56))
        # 1958+ without Helipad (0x721) stays 20,000t / 55; with Helipad -> 30,000t / 65.
        self.assertFalse(self.run_check_class(6, 25000, 1960, techs=(hr.TECH_LARGE_CV,), area18=20, aircraft=60))
        self.assertTrue(self.run_check_class(6, 30000, 1960, techs=(hr.TECH_LARGE_CV, hr.TECH_HELIPAD), area18=20, aircraft=65))
        self.assertFalse(self.run_check_class(6, 30100, 1960, techs=(hr.TECH_LARGE_CV, hr.TECH_HELIPAD), area18=20, aircraft=65))
        # 1975+ with Helipad: 45,000t / 80 aircraft (LHA).
        self.assertTrue(self.run_check_class(6, 45000, 1975, techs=(hr.TECH_LARGE_CV, hr.TECH_HELIPAD), area18=22, aircraft=80))
        self.assertFalse(self.run_check_class(6, 45100, 1975, techs=(hr.TECH_LARGE_CV, hr.TECH_HELIPAD), area18=22, aircraft=80))
        # Always capped by designer CV max (e.g. low Area 18 -> 11,200t CV max caps CVL to 11,200t).
        vm = self.make_vm(year=1945, techs=(hr.TECH_LARGE_CV,), area18=3)
        cvl_tons, cvl_ac = self.call_helper(vm, hr.HELPER_CVL_CAPS, eax=NATION)
        self.assertEqual((cvl_tons, cvl_ac), (4000 + 2400 * 3, 55))
        # SuggestShipType requires flight deck on CVL.
        self.assertEqual(self.run_suggest(6, 20000, 1945, techs=(hr.TECH_LARGE_CV,), aircraft=50, flight_deck=1), 6)
        self.assertEqual(self.run_suggest(6, 20000, 1945, techs=(hr.TECH_LARGE_CV,), aircraft=50, flight_deck=0), 0x11)

    def test_dd_checkddsize_fallthrough_fix_era_tiers_vls_compat_and_6in_dp(self):
        # vls_cells.py:140 compatibility: 0x72a605 must remain `81 fe <limits["DD"]>`.
        dd_hard = next(p for p in self.plans if p["label"] == "DD research hard maximum")
        self.assertEqual(dd_hard["address"], 0x72A605)
        self.assertEqual(bytes.fromhex(dd_hard["replacement"]), b"\x81\xfe" + struct.pack("<I", hr.LIMITS["DD"]))
        # Fallthrough fix: 0x33c (1952 3500t) alone MUST NOT allow >3500t!
        self.assertTrue(self.run_check_dd_size(3500, 1952, techs=(0x33C,)))
        self.assertFalse(self.run_check_dd_size(3600, 1952, techs=(0x33C,)))
        self.assertFalse(self.run_check_dd_size(5000, 1965, techs=(0x33C,)))
        # With 0x343 (1960 3800t), era tiers apply: <1960 3.8k, 1960+ 5k, 1970+ 8k, 1985+ 10.5k, 2005+ 16k.
        for year, ok_tons, bad_tons in ((1959, 3800, 3900), (1960, 5000, 5100), (1970, 8000, 8100),
                                        (1985, 10500, 10600), (2005, 16000, 16100)):
            self.assertTrue(self.run_check_dd_size(ok_tons, year, techs=(hr.TECH_DD_3800,)), (year, ok_tons))
            self.assertFalse(self.run_check_dd_size(bad_tons, year, techs=(hr.TECH_DD_3800,)), (year, bad_tons))
            self.assertTrue(self.run_check_class(9, ok_tons, year), (year, ok_tons))
            self.assertFalse(self.run_check_class(9, bad_tons, year), (year, bad_tons))
        # DD identity in SuggestShipType: cal <= 6", belt == 0, no flight deck.
        self.assertEqual(self.run_suggest(9, 5000, 1965, cal=6, belt=0), 9)
        self.assertEqual(self.run_suggest(9, 5000, 1965, cal=7, belt=0), 0x11)
        self.assertEqual(self.run_suggest(9, 5000, 1965, cal=5, belt=1), 0x11)
        self.assertEqual(self.run_suggest(9, 5000, 1965, cal=5, belt=0, flight_deck=1), 0x11)
        # Modern DD 6" DP report check (0x5d53be..0x5d53f5): blocked <1960 or without 0x343, allowed >=1960 w/ 0x343.
        for year, techs, cal, expect_allowed in (
                (1959, (hr.TECH_DD_3800,), 6, False),
                (1960, (), 6, False),
                (1960, (hr.TECH_DD_3800,), 6, True),
                (1960, (hr.TECH_DD_3800,), 7, False)):
            vm = self.make_vm(year=year, techs=techs)
            vm.mem_write(SHIP, bytes(0xA40))
            vm.mem_write(SHIP + 0x9D3, bytes([9]))  # DD
            vm.mem_write(SHIP + 0x85, bytes([1]))   # DP main guns
            vm.mem_write(SHIP + 0x6D, struct.pack("<I", cal))
            frame = STACK + 0x8000
            vm.mem_write(frame - 6, b"\x01")
            vm.mem_write(frame - 0xC, struct.pack("<I", DATA + 0x8000))
            vm.mem_write(DATA + 0x8000, struct.pack("<I", DATA + 0x8100))
            vm.mem_write(DATA + 0x8100 + 0x3C, struct.pack("<I", SENTINEL))  # TStrings.Add -> stop if error emitted
            vm.reg_write(UC_X86_REG_EBX, SHIP)
            vm.reg_write(UC_X86_REG_ESI, FORM)
            vm.reg_write(UC_X86_REG_EBP, frame)
            vm.reg_write(UC_X86_REG_ESP, frame - 0x400)
            vm.emu_start(0x5D53BE, 0x5D53F5, count=500)
            reached_skip = vm.reg_read(UC_X86_REG_EIP) == 0x5D53F5
            self.assertEqual(reached_skip, expect_allowed, (year, techs, cal))

    def test_ca_era_gate_and_identity(self):
        # Before 1938: CA cap is native 26,000t and SuggestShipType falls back to native.
        vm = self.make_vm(year=1937)
        self.assertEqual(self.call_helper(vm, hr.HELPER_CA_CAP)[0], 26000)
        self.assertEqual(self.run_suggest(3, 30000, 1937, cal=12, belt=18), 0x11)
        # From 1938+: CA cap is LIMITS["CA"] (35,000t), cal <= 12", belt <= 10" (20 half-in), no flight deck.
        vm = self.make_vm(year=1938)
        self.assertEqual(self.call_helper(vm, hr.HELPER_CA_CAP)[0], hr.LIMITS["CA"])
        self.assertEqual(self.run_suggest(3, 35000, 1938, cal=12, belt=20), 3)
        self.assertEqual(self.run_suggest(3, 35100, 1938, cal=12, belt=20), 0x11)
        self.assertEqual(self.run_suggest(3, 30000, 1938, cal=13, belt=18), 0x11)
        self.assertEqual(self.run_suggest(3, 30000, 1938, cal=12, belt=21), 0x11)
        self.assertEqual(self.run_suggest(3, 30000, 1938, cal=12, belt=18, flight_deck=1), 0x11)

    def test_ke_era_progression_and_identity(self):
        # <1950: 2500t, no torpedoes; 1950+: 3500t, torpedoes ok; 1970+: 4500t.
        self.assertTrue(self.run_check_class(10, 2500, 1949, torpedoes=False))
        self.assertFalse(self.run_check_class(10, 2501, 1949, torpedoes=False))
        self.assertFalse(self.run_check_class(10, 1500, 1949, torpedoes=True))
        self.assertTrue(self.run_check_class(10, 3500, 1950, torpedoes=True))
        self.assertFalse(self.run_check_class(10, 3501, 1950, torpedoes=False))
        self.assertTrue(self.run_check_class(10, 4500, 1970, torpedoes=True))
        self.assertFalse(self.run_check_class(10, 4501, 1970, torpedoes=False))
        # Identity: cal <= 6", belt <= 1" (2 half-in), no flight deck.
        self.assertEqual(self.run_suggest(10, 3500, 1955, cal=6, belt=2), 10)
        self.assertEqual(self.run_suggest(10, 3500, 1955, cal=7, belt=0), 0x11)
        self.assertEqual(self.run_suggest(10, 3500, 1955, cal=5, belt=4), 0x11)
        self.assertEqual(self.run_suggest(10, 3500, 1955, cal=5, belt=0, flight_deck=1), 0x11)


if __name__ == "__main__":
    unittest.main()
