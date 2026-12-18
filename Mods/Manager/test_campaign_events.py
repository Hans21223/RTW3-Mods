"""CI validation and Unicorn runtime tests for campaign-events and event_readouts."""
import contextlib
import ctypes
from ctypes import wintypes as w
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch


MANAGER = Path(__file__).resolve().parent
OVERHAUL = MANAGER.parent / "CampaignOverhaul"
sys.path[:0] = [str(MANAGER), str(MANAGER / "vendor"), str(OVERHAUL)]

from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import (
    UC_X86_REG_EAX, UC_X86_REG_EBX, UC_X86_REG_ECX, UC_X86_REG_EDX,
    UC_X86_REG_ESI, UC_X86_REG_EDI, UC_X86_REG_EBP, UC_X86_REG_ESP, UC_X86_REG_EIP,
)
import campaign_mod
import event_readouts
import mod_loader
import runtime_registry


TEXT_BIN = MANAGER / "native-designer-inspection.text.bin"
REF_BASE = 0x301000


class CampaignEventDecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.output, cls.changed, cls.total = campaign_mod.render_events()
        cls.groups = campaign_mod.parse_events(cls.output)
        cls.baseline = campaign_mod.parse_events(campaign_mod.EVENT_BASE.read_bytes())
        cls.outcomes = json.loads(campaign_mod.EVENT_OUTCOMES.read_text(encoding="utf-8"))

    # --- CI Check 1: Zero Illegal nation index! Index = 0 crashes & no literal A_nat 1..8 ---
    def test_ci1_zero_illegal_nation_index_and_no_literal_nation_targets(self):
        self.assertEqual((self.changed, self.total), (100, 100))
        for slot, group in enumerate(self.groups):
            qnat = int(group[0][1]) if group[0][1].strip() else 0
            for idx, row in enumerate(group[1:], 1):
                with self.subTest(slot=slot, choice=idx):
                    tension = int(row[3])
                    anat = int(row[4])
                    self.assertFalse(1 <= anat <= 8, f"Slot {slot}#{idx} uses literal nation index A_nat={anat}")
                    if tension != 0:
                        resolved = qnat if anat == 99 else anat
                        self.assertNotIn(resolved, (0, 99),
                                         f"Slot {slot}#{idx} triggers Illegal nation index! (Q_nat={qnat}, A_nat={anat})")
        # Specifically verify 88#3 targets Most Tense (11), not literal nation 7
        self.assertEqual(self.groups[88][3][4], "11")

    # --- CI Check 2: Zero empty/malformed columns and zero unhandled/raw condition strings ---
    def test_ci2_zero_empty_columns_and_zero_raw_conditions(self):
        for slot, group in enumerate(self.groups):
            self.assertEqual(len(group[1:]), 3)
            self.assertNotIn(" Effects: ", group[0][0], f"Slot {slot} still has verbose inline Effects:")
            for idx, row in enumerate(group[1:], 1):
                with self.subTest(slot=slot, choice=idx):
                    self.assertTrue(row[0].strip())
                    self.assertNotIn(" [", row[0])
                    for col in range(1, 6):
                        self.assertTrue(row[col].strip(), f"Empty numeric col {col} in slot {slot}#{idx}")
                        int(row[col])
                    hint = campaign_mod.event_effect_hint(row, group)
                    self.assertNotIn("native condition", hint)
                    cond = int(row[5])
                    if cond:
                        self.assertIn(cond, campaign_mod.EVENT_CONSEQUENCES)
                        self.assertIn(cond, event_readouts.CONDITION_LABELS)
        self.assertEqual(self.groups[42][1][2], "0")

    # --- CI Check 3: 100% engine-rule readout accuracy ---
    def test_ci3_engine_rule_readout_accuracy(self):
        # Abs(Budget) > 10 -> Base Resources (and global boom/recession on 50, 51, 52)
        for slot in (29, 36):
            for row in self.groups[slot][1:]:
                if abs(int(row[1])) > 10:
                    hint = campaign_mod.event_effect_hint(row, self.groups[slot])
                    self.assertIn("Base Resources", hint)
                    self.assertNotIn("Budget", hint)
        for slot, tag in ((50, "global boom"), (51, "global boom"), (52, "global recession")):
            for row in self.groups[slot][1:]:
                hint = campaign_mod.event_effect_hint(row, self.groups[slot])
                self.assertIn("Base Resources", hint)
                self.assertIn(tag, hint)
        # Cond 14 includes Funds -500
        self.assertIn("Funds -500", campaign_mod.EVENT_CONSEQUENCES[14])
        self.assertIn("Funds -500", event_readouts.CONDITION_LABELS[14])
        # Cond 1 is 36-month
        self.assertIn("36", campaign_mod.EVENT_CONSEQUENCES[1])
        self.assertIn("36", event_readouts.CONDITION_LABELS[1])
        # Cond 26/27, 73/74, 54, 3/5/7 vs 4/6/8
        self.assertIn("rebel", campaign_mod.EVENT_CONSEQUENCES[26].lower())
        self.assertIn("rebel", campaign_mod.EVENT_CONSEQUENCES[27].lower())
        self.assertEqual(campaign_mod.EVENT_CONSEQUENCES[73], "Corruption +5")
        self.assertEqual(campaign_mod.EVENT_CONSEQUENCES[74], "Corruption -5")
        self.assertIn("defeat", campaign_mod.EVENT_CONSEQUENCES[54].lower())
        for large, small in ((3, 4), (5, 6), (7, 8)):
            self.assertNotEqual(campaign_mod.EVENT_CONSEQUENCES[large], campaign_mod.EVENT_CONSEQUENCES[small])
            self.assertNotEqual(event_readouts.CONDITION_LABELS[large], event_readouts.CONDITION_LABELS[small])
        # Slot 35 distinguishes (1) all powers vs (3) selected nation (Q_nat=15)
        h1 = campaign_mod.event_effect_hint(self.groups[35][1], self.groups[35])
        h3 = campaign_mod.event_effect_hint(self.groups[35][3], self.groups[35])
        self.assertNotEqual(h1, h3)
        self.assertIn("all powers", h1)
        self.assertIn("selected nation", h3)
        # Operational Cold War/modern crises no longer use build-quota conditions 4/6/8
        for slot, choice in ((82, 2), (87, 1), (94, 1), (96, 1), (97, 1), (98, 1)):
            cond = int(self.groups[slot][choice][5])
            self.assertNotIn(cond, (4, 6, 8), f"Slot {slot}#{choice} still has build-quota cond {cond}")
        self.assertEqual(int(self.groups[98][1][5]), 14)

    # --- CI Check 4: Slot 16 trailing-concatenation safety ---
    def test_ci4_slot_16_trailing_concatenation_safe(self):
        self.assertTrue(self.groups[16][0][0].endswith("in the X2 possession of "),
                        f"Slot 16 corrupted: {self.groups[16][0][0]!r}")

    # --- CI Check 5: GDI pixel-fit check at 100% DPI under worst-case nation names ---
    def test_ci5_gdi_pixel_fit_zero_clipped_buttons(self):
        gdi32 = ctypes.windll.gdi32
        user32 = ctypes.windll.user32
        hdc = user32.GetDC(0)
        hfont = gdi32.CreateFontW(-13, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, "MS Sans Serif")
        old = gdi32.SelectObject(hdc, hfont)
        sz = w.SIZE()
        try:
            widths = (737, 849, 737)
            for slot, group in enumerate(self.groups):
                for i, row in enumerate(group[1:]):
                    expanded = (row[0]
                                .replace("XX", "People's Republic of China")
                                .replace("YY", "Prime Minister")
                                .replace("X2", "Chinese"))
                    gdi32.GetTextExtentPoint32W(hdc, expanded, len(expanded), ctypes.byref(sz))
                    px = sz.cx + 20
                    self.assertLessEqual(px, widths[i],
                                         f"Slot {slot}#{i + 1} clips at 100% DPI: {px}px > {widths[i]}px ({expanded})")
        finally:
            gdi32.SelectObject(hdc, old)
            gdi32.DeleteObject(hfont)
            user32.ReleaseDC(0, hdc)

    # --- CI Check 6: Declared changes, Pareto-dominance & contradiction linter, package sync ---
    def test_ci6_declared_changes_balance_and_package_sync(self):
        # Only declared mechanical changes against event_mechanics_base.dat
        additions = {
            (int(slot), response["answer"])
            for slot, response in self.outcomes["add_responses"].items()
        }
        overrides = {
            (int(slot), int(answer))
            for slot, values in self.outcomes["overrides"].items()
            for answer in values
        }
        disabled = set(self.outcomes["disabled_questions"])
        for slot, (rendered, baseline) in enumerate(zip(self.groups, self.baseline)):
            expected = baseline[0][1:]
            if slot in disabled:
                expected[5:7] = ["9999", "9999"]
            self.assertEqual(rendered[0][1:], expected, slot)
            for answer, (after, before) in enumerate(zip(rendered[1:], baseline[1:])):
                if (slot, answer) in additions:
                    self.assertEqual(before, ["", "", "", "", "", "0"])
                elif (slot, answer) not in overrides:
                    self.assertEqual(after[1:], before[1:], (slot, answer))

        # Verify all 14 rebalanced choices are non-dominated / non-contradictory
        # Specifically verify no added choice is pure-downside (0B, 0P, 0T with pure negative cond 12/13/15/25/60/65)
        for slot, answer in additions:
            row = self.groups[slot][answer + 1]
            b, p, t, anat, cond = [int(x) for x in row[1:6]]
            if cond in (12, 13, 15, 25, 60, 65):
                self.assertTrue(b > 0 or p > 0 or t < 0, f"Added choice {slot}#{answer + 1} is a pure-downside trap")
            # No all-zero added choice that claims to gain influence/funds/prestige
            if (b, p, t, cond) == (0, 0, 0, 0):
                low = row[0].lower()
                for word in ("gaining", "gain ", "earning", "boost"):
                    self.assertNotIn(word, low, f"All-zero choice {slot}#{answer + 1} contradicts caption: {row[0]}")

        # Verify no strict dominance among the rebalanced slots (same cond, >= B, >= P, <= T with strict > on one)
        rebalanced_slots = (12, 20, 25, 26, 29, 32, 42, 60, 61, 67, 72, 79, 84, 95)
        for slot in rebalanced_slots:
            opts = [[int(x) for x in r[1:6]] for r in self.groups[slot][1:]]
            for i in range(3):
                for j in range(3):
                    if i == j:
                        continue
                    bi, pi, ti, _, ci = opts[i]
                    bj, pj, tj, _, cj = opts[j]
                    if ci == cj and bi >= bj and pi >= pj and ti <= tj and (bi, pi, -ti) > (bj, pj, -tj):
                        self.fail(f"Slot {slot}: choice #{i + 1} {opts[i]} strictly dominates #{j + 1} {opts[j]}")

        # Packaged Events.dat == render_events()
        packaged = (mod_loader.LIBRARY / "campaign-events" / "Files" / "Data" / "Events.dat").read_bytes()
        self.assertEqual(packaged, self.output)

    def test_mod_manager_installs_and_restores_the_event_package(self):
        original_events = b"original event table\r\n"
        original_tips = b"original tips\r\n"
        with tempfile.TemporaryDirectory(prefix="campaign-event-install-", dir=MANAGER) as temp:
            root = Path(temp)
            game = root / "game"
            manager = game / "Mods" / "Manager"
            library = game / "Mods" / "Library"
            data = game / "Data"
            manager.mkdir(parents=True)
            data.mkdir(parents=True)
            (game / "RTW3.exe").write_bytes(b"test executable")
            (data / "Events.dat").write_bytes(original_events)
            (data / "Tips.txt").write_bytes(original_tips)
            shutil.copytree(mod_loader.LIBRARY / "campaign-events", library / "campaign-events")
            with contextlib.ExitStack() as patcher:
                patcher.enter_context(patch.object(mod_loader, "GAME", game))
                patcher.enter_context(patch.object(mod_loader, "HERE", manager))
                patcher.enter_context(patch.object(mod_loader, "LIBRARY", library))
                patcher.enter_context(patch.object(mod_loader, "STATE", manager / "state.json"))
                patcher.enter_context(patch.object(mod_loader, "running_games", return_value=[]))
                mod_loader.write_json(mod_loader.STATE, {
                    "schema": 1, "enabled": [], "applied": {}, "originals": {},
                    "history": [], "game_sha256": mod_loader.sha(game / "RTW3.exe"),
                    "build": "test",
                })
                mod_loader.apply(["campaign-events"])
                self.assertEqual((data / "Events.dat").read_bytes(), self.output)
                installed_tips = (library / "campaign-events" / "Files" / "Data" / "Tips.txt").read_bytes()
                self.assertEqual((data / "Tips.txt").read_bytes(), installed_tips)
                mod_loader.apply([])
                self.assertEqual((data / "Events.dat").read_bytes(), original_events)
                self.assertEqual((data / "Tips.txt").read_bytes(), original_tips)


# --- Unicorn runtime tests for Mods/CampaignOverhaul/event_readouts.py ---
CODE = 0x100000
STATE = CODE + 0x1000
STRINGS = CODE + 0x1100
STUBS = 0x200000
HEAP = 0x300000
STACK = 0x400000
BACK = STUBS + 0x800

STUB_USTR_CLR = STUBS + 0x00
STUB_USTR_ASG = STUBS + 0x10
STUB_USTR_CAT = STUBS + 0x20
STUB_SET_WIDTH = STUBS + 0x30
STUB_SET_TEXT = STUBS + 0x40
STUB_LABEL_CREATE = STUBS + 0x50
STUB_SET_PARENT = STUBS + 0x60
STUB_SET_AUTO_SIZE = STUBS + 0x70
STUB_SET_BOUNDS = STUBS + 0x80
STUB_GET_CHECKED = STUBS + 0x90
STUB_SET_TOP = STUBS + 0xA0
STUB_SET_HEIGHT = STUBS + 0xB0
STUB_SET_SHOW_HINT = STUBS + 0xC0


class EventReadoutsUnicornTests(unittest.TestCase):
    def setUp(self):
        self.vm = Uc(UC_ARCH_X86, UC_MODE_32)
        for addr in (CODE, STUBS, HEAP, STACK):
            self.vm.mem_map(addr, 0x10000)
        self.info = {
            "ustr_clr": STUB_USTR_CLR,
            "ustr_asg": STUB_USTR_ASG,
            "ustr_cat": STUB_USTR_CAT,
            "set_width": STUB_SET_WIDTH,
            "set_top": STUB_SET_TOP,
            "set_height": STUB_SET_HEIGHT,
            "set_show_hint": STUB_SET_SHOW_HINT,
            "set_text": STUB_SET_TEXT,
        }
        self.str_ptrs, str_blob = event_readouts.build_strings(STRINGS)
        code, self.entries = event_readouts.build_code(CODE, STATE, self.str_ptrs, self.info)
        self.vm.mem_write(CODE, code)
        self.vm.mem_write(STATE, bytes(0x100))
        self.vm.mem_write(STRINGS, str_blob)
        self.heap_next = HEAP + 0x2000
        self.created_label = HEAP + 0x1000
        self.checked_radio = 0
        self.calls = []
        self.vm.hook_add(UC_HOOK_CODE, self._stub, begin=STUBS, end=STUBS + 0x100)

    def put(self, addr, val, size=4):
        self.vm.mem_write(addr, (val & ((1 << (8 * size)) - 1)).to_bytes(size, "little"))

    def get(self, addr):
        return struct.unpack("<i", self.vm.mem_read(addr, 4))[0]

    def read_ustr(self, ptr):
        if ptr == 0:
            return ""
        length = self.get(ptr - 4)
        return self.vm.mem_read(ptr, length * 2).decode("utf-16-le")

    def alloc_ustr(self, text):
        if not text:
            return 0
        raw = struct.pack("<HHiI", 1200, 2, 1, len(text)) + text.encode("utf-16-le") + b"\x00\x00"
        ptr = self.heap_next + 12
        self.vm.mem_write(self.heap_next, raw)
        self.heap_next = (self.heap_next + len(raw) + 3) & ~3
        return ptr

    def _stub(self, vm, addr, size, data):
        eax = vm.reg_read(UC_X86_REG_EAX)
        edx = vm.reg_read(UC_X86_REG_EDX)
        ecx = vm.reg_read(UC_X86_REG_ECX)
        esp = vm.reg_read(UC_X86_REG_ESP)
        pop = 4
        if addr == STUB_USTR_CLR:
            self.put(eax, 0)
        elif addr == STUB_USTR_ASG:
            self.put(eax, self.alloc_ustr(self.read_ustr(edx)))
        elif addr == STUB_USTR_CAT:
            cur = self.read_ustr(self.get(eax))
            add = self.read_ustr(edx)
            self.put(eax, self.alloc_ustr(cur + add))
        elif addr == STUB_SET_WIDTH:
            self.calls.append(("SetWidth", eax, edx))
        elif addr == STUB_SET_TEXT:
            self.calls.append(("SetText", eax, self.read_ustr(edx)))
        elif addr == STUB_LABEL_CREATE:
            self.calls.append(("TLabel.Create", eax, edx & 0xFF, ecx))
            # Point new label's VMT to same TLabel VMT (eax)
            self.put(self.created_label, eax)
            vm.reg_write(UC_X86_REG_EAX, self.created_label)
        elif addr == STUB_SET_PARENT:
            self.calls.append(("SetParent", eax, edx))
        elif addr == STUB_SET_AUTO_SIZE:
            self.calls.append(("SetAutoSize", eax, edx & 0xFF))
        elif addr == STUB_SET_BOUNDS:
            height = self.get(esp + 4)
            width = self.get(esp + 8)
            self.calls.append(("SetBounds", eax, edx, ecx, width, height))
            pop = 12
        elif addr == STUB_GET_CHECKED:
            vm.reg_write(UC_X86_REG_EAX, 1 if eax == self.checked_radio else 0)
        elif addr == STUB_SET_TOP:
            self.put(eax + event_readouts.OFF_TOP, edx)
            self.calls.append(("SetTop", eax, edx))
        elif addr == STUB_SET_HEIGHT:
            self.put(eax + event_readouts.OFF_HEIGHT, edx)
            self.calls.append(("SetHeight", eax, edx))
        elif addr == STUB_SET_SHOW_HINT:
            self.calls.append(("SetShowHint", eax, edx & 0xFF))
        else:
            return
        vm.reg_write(UC_X86_REG_EIP, self.get(esp))
        vm.reg_write(UC_X86_REG_ESP, esp + pop)

    def run_build_hint(self, choice_idx, choices, qnat=0):
        parent_ebp = HEAP + 0x500
        self.vm.mem_write(parent_ebp - 0x70, bytes(0x70))
        self.put(parent_ebp - 0x04, qnat)
        for i, (b, p, t, anat, cond) in enumerate(choices):
            base_i = parent_ebp + 24 * i
            self.put(base_i - 0x5C, b)
            self.put(base_i - 0x58, p)
            self.put(base_i - 0x54, t)
            self.put(base_i - 0x50, anat)
            self.put(base_i - 0x4C, cond)
        result_slot = HEAP + 0x600
        self.put(result_slot, 0)
        sp = STACK + 0x8000
        self.put(sp, BACK)
        self.put(sp + 4, parent_ebp)
        self.vm.reg_write(UC_X86_REG_ESP, sp)
        self.vm.reg_write(UC_X86_REG_EAX, choice_idx)
        self.vm.reg_write(UC_X86_REG_EDX, result_slot)
        self.vm.emu_start(self.entries["build_hint"], BACK)
        return self.read_ustr(self.get(result_slot))

    def test_discover_against_native_binary_and_registry_plan(self):
        self.assertTrue(TEXT_BIN.is_file())
        info = event_readouts.discover(TEXT_BIN.read_bytes(), REF_BASE)
        self.assertEqual(info["build_hint"], 0x6DD524)
        self.assertEqual(info["form_show"], 0x6E1DBC)
        self.assertEqual(info["set_width"], 0x450F5C)
        self.assertEqual(info["set_text"], 0x451CA0)
        # Verify runtime_registry.plan works cleanly with event-readouts entry
        test_reg = dict(runtime_registry.REGISTRY)
        test_reg["event-readouts"] = runtime_registry.Adapter("event-readouts", "event_readouts")
        planned = runtime_registry.plan(["event-readouts"], registry=test_reg)
        self.assertEqual(planned[0]["adapter"], "event-readouts")
        self.assertEqual(planned[0]["module"], "event_readouts")

    def test_build_hint_all_mechanics_and_bug_fixes(self):
        # 1. Small Budget + Prestige + Tension (all powers)
        s = self.run_build_hint(0, [(2, -1, 3, 10, 0), (0, 0, 0, 99, 0), (0, 0, 0, 99, 0)])
        self.assertEqual(s, "Budget +2, Prestige -1, Tension +3 (all powers)")
        # 2. Native bug fix: selected nation (A_nat=15) AND negative tension with zero prestige
        s = self.run_build_hint(0, [(0, 0, -2, 15, 0), (0, 0, 0, 99, 0), (0, 0, 0, 99, 0)])
        self.assertEqual(s, "Tension -2 (selected nation)")
        # 3. Most tense nation (A_nat=11) + target nation (A_nat=99, Q_nat=3)
        s = self.run_build_hint(0, [(0, 1, 2, 11, 0), (0, 0, -1, 99, 0), (0, 0, 0, 99, 0)], qnat=3)
        self.assertEqual(s, "Prestige +1, Tension +2 (most tense)")
        s = self.run_build_hint(1, [(0, 1, 2, 11, 0), (0, 0, -1, 99, 0), (0, 0, 0, 99, 0)], qnat=3)
        self.assertEqual(s, "Tension -1 (target nation)")
        # 4. Base Resources + global boom / global recession vs non-global Base Resources
        s = self.run_build_hint(1, [(100, 1, 1, 10, 0), (200, 0, 0, 99, 0), (100, -1, 0, 99, 11)])
        self.assertEqual(s, "Base Resources +200 (global boom)")
        s = self.run_build_hint(0, [(-100, 1, 1, 10, 12), (-200, 0, 0, 99, 15), (-200, -1, 0, 99, 11)])
        self.assertEqual(s, "Base Resources -100 (global recession), Prestige +1, Tension +1 (all powers), Unrest +")
        s = self.run_build_hint(0, [(300, 0, 0, 99, 13), (0, 0, 0, 99, 0), (100, 0, 1, 10, 0)])
        self.assertEqual(s, "Base Resources +300, Tech leak risk")
        # 5. Conditions 1, 3/4, 5/6, 7/8, 14, 26/27, 54, 73/74
        for code, expected in event_readouts.CONDITION_LABELS.items():
            s = self.run_build_hint(2, [(0, 0, 0, 99, 0), (0, 0, 0, 99, 0), (0, 0, 0, 99, code)])
            self.assertEqual(s, expected, f"Condition {code}")
        # 6. All-zero fallback -> "No change"
        s = self.run_build_hint(0, [(0, 0, 0, 99, 0), (0, 0, 0, 99, 0), (0, 0, 0, 99, 0)])
        self.assertEqual(s, "No change")

    def test_form_show_dpi_fix_and_unified_readout_bar(self):
        form = HEAP + 0x100
        lb_cap = HEAP + 0x700
        panel1 = HEAP + 0x800
        btn1 = HEAP + 0x900
        btn2 = HEAP + 0x980
        btn3 = HEAP + 0xA00
        rb1, rb2, rb3 = HEAP + 0xB00, HEAP + 0xD00, HEAP + 0xF00
        tlabel_vmt = HEAP + 0x1500
        rb_vmt = HEAP + 0x1700

        self.put(tlabel_vmt + event_readouts.VMT_CREATE, STUB_LABEL_CREATE)
        self.put(tlabel_vmt + event_readouts.VMT_SET_PARENT, STUB_SET_PARENT)
        self.put(tlabel_vmt + event_readouts.VMT_SET_AUTO_SIZE, STUB_SET_AUTO_SIZE)
        self.put(tlabel_vmt + event_readouts.VMT_SET_BOUNDS, STUB_SET_BOUNDS)
        self.put(rb_vmt + event_readouts.VMT_GET_CHECKED, STUB_GET_CHECKED)

        self.put(lb_cap, tlabel_vmt)
        self.put(form + event_readouts.OFF_LB_EVENT_CAPTION, lb_cap)
        self.put(form + event_readouts.OFF_PANEL1, panel1)
        self.put(form + event_readouts.OFF_BUTTON1, btn1)
        self.put(form + event_readouts.OFF_BUTTON2, btn2)
        self.put(form + event_readouts.OFF_BUTTON3, btn3)
        self.put(form + event_readouts.OFF_RADIO1, rb1)
        self.put(form + event_readouts.OFF_RADIO2, rb2)
        self.put(form + event_readouts.OFF_RADIO3, rb3)

        # Simulate 200% DPI scaled TdlgEventAnswer controls (96 DPI: Panel1 8,96,857x137; Btn1 Top=235, H=41; Btn2/3 Top=248)
        self.put(form + event_readouts.OFF_HEIGHT, 620)
        self.put(panel1 + event_readouts.OFF_LEFT, 16)
        self.put(panel1 + event_readouts.OFF_TOP, 192)
        self.put(panel1 + event_readouts.OFF_WIDTH, 1714)
        self.put(panel1 + event_readouts.OFF_HEIGHT, 274)
        self.put(btn2 + event_readouts.OFF_TOP, 496)
        self.put(btn3 + event_readouts.OFF_LEFT, 304)
        self.put(btn3 + event_readouts.OFF_TOP, 496)
        self.put(btn3 + event_readouts.OFF_WIDTH, 242)
        self.put(btn1 + event_readouts.OFF_LEFT, 1536)
        self.put(btn1 + event_readouts.OFF_TOP, 470)
        self.put(btn1 + event_readouts.OFF_HEIGHT, 82)

        for rb in (rb1, rb2, rb3):
            self.put(rb, rb_vmt)
            self.put(rb + event_readouts.OFF_VISIBLE, 1, 1)

        # Case A: ExecuteGeneral / Events.dat event with hints and preselected rb2
        self.put(rb1 + event_readouts.OFF_HINT, self.alloc_ustr("Budget +1, Prestige +1"))
        self.put(rb2 + event_readouts.OFF_HINT, self.alloc_ustr("Tension -1 (all powers)"))
        self.put(rb3 + event_readouts.OFF_HINT, 0)
        self.checked_radio = rb2

        sp = STACK + 0x8000
        self.put(sp, BACK)
        self.vm.reg_write(UC_X86_REG_ESP, sp)
        self.vm.reg_write(UC_X86_REG_EAX, form)
        self.vm.reg_write(UC_X86_REG_EDX, form)
        self.vm.emu_start(self.entries["form_show"], BACK)

        # DPI fix: lbEventCaption.Width set to Panel1.Width (1714), NOT unscaled 729
        self.assertIn(("SetWidth", lb_cap, 1714), self.calls)
        # Readout bar created, parented, word-wrapped, positioned between Button3 and Button1
        self.assertIn(("TLabel.Create", tlabel_vmt, 1, form), self.calls)
        self.assertIn(("SetParent", self.created_label, form), self.calls)
        self.assertIn(("SetAutoSize", self.created_label, 0), self.calls)
        self.assertIn(("SetShowHint", self.created_label, 1), self.calls)
        self.assertEqual(self.vm.mem_read(self.created_label + event_readouts.OFF_WORD_WRAP, 1)[0], 1)
        # Full-width band above button row: band_h = 2*82 = 164, gap = 164//16 = 10, label_top = 192+274+10 = 476
        # needed_btn1_top = 476+164+10 = 650, extra = 650-470 = 180 -> form grows to 800, buttons shift +180
        self.assertIn(("SetBounds", self.created_label, 16, 476, 1714, 164), self.calls)
        self.assertEqual(self.get(form + event_readouts.OFF_HEIGHT), 800)
        self.assertEqual(self.get(btn1 + event_readouts.OFF_TOP), 650)
        self.assertEqual(self.get(btn2 + event_readouts.OFF_TOP), 676)
        self.assertEqual(self.get(btn3 + event_readouts.OFF_TOP), 676)
        # Readout text also mirrored into FHint tooltip fallback
        self.assertEqual(self.calls[-1], ("SetText", self.created_label, "Tension -1 (all powers)"))
        self.assertEqual(self.read_ustr(self.get(self.created_label + event_readouts.OFF_HINT)), "Tension -1 (all powers)")
        # RadioButton OnClick & OnMouseEnter wired to on_option_event
        for rb in (rb1, rb2, rb3):
            self.assertEqual(self.get(rb + event_readouts.OFF_ON_CLICK), self.entries["on_option_event"])
            self.assertEqual(self.get(rb + event_readouts.OFF_ON_MOUSE_ENTER), self.entries["on_option_event"])

        # Case B: Hover/click rb1 -> updates readout bar to rb1's hint
        self.calls.clear()
        self.put(sp, BACK)
        self.vm.reg_write(UC_X86_REG_ESP, sp)
        self.vm.reg_write(UC_X86_REG_EAX, form)
        self.vm.reg_write(UC_X86_REG_EDX, rb1)
        self.vm.emu_start(self.entries["on_option_event"], BACK)
        self.assertEqual(self.calls, [("SetText", self.created_label, "Budget +1, Prestige +1")])

        # Case C: Hover/click rb3 (empty hint on a dialog where others have hints)
        self.calls.clear()
        self.put(sp, BACK)
        self.vm.reg_write(UC_X86_REG_ESP, sp)
        self.vm.reg_write(UC_X86_REG_EAX, form)
        self.vm.reg_write(UC_X86_REG_EDX, rb3)
        self.vm.emu_start(self.entries["on_option_event"], BACK)
        self.assertEqual(self.calls, [("SetText", self.created_label, "No effect listed for this option.")])

        # Case D: Second FormShow on same form instance (reuses label, no duplicate Create!)
        # Simulate hintless hardcoded ExecuteGeneral event -> clears readout bar cleanly
        self.calls.clear()
        for rb in (rb1, rb2, rb3):
            self.put(rb + event_readouts.OFF_HINT, 0)
        self.checked_radio = 0
        self.put(sp, BACK)
        self.vm.reg_write(UC_X86_REG_ESP, sp)
        self.vm.reg_write(UC_X86_REG_EAX, form)
        self.vm.reg_write(UC_X86_REG_EDX, form)
        self.vm.emu_start(self.entries["form_show"], BACK)
        self.assertFalse(any(c[0] == "TLabel.Create" for c in self.calls))
        # Second FormShow must NOT grow form.Height a second time (idempotent!)
        self.assertEqual(self.get(form + event_readouts.OFF_HEIGHT), 800)
        self.assertEqual(self.get(btn1 + event_readouts.OFF_TOP), 650)
        self.assertEqual(self.calls[-1], ("SetText", self.created_label, ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
