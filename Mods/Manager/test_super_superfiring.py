"""Super-superfiring turrets: Unicorn emulation tests for Add turret tech gate, placement, labels,
superlinear barbette weight, crowding, topside load & capacity, AI adoption/rollback, and native site discovery."""
from pathlib import Path
import struct
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE/"vendor"), str(HERE.parent/"CampaignOverhaul")]
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_EBX, UC_X86_REG_ECX, UC_X86_REG_EDX, UC_X86_REG_ESI,
                               UC_X86_REG_EDI, UC_X86_REG_EBP, UC_X86_REG_ESP, UC_X86_REG_EIP)
import mod_loader
import runtime_registry
import super_superfiring as feature

CODE, STUBS, DATA, STACK = 0x100000, 0x200000, 0x300000, 0x400000
DESIGNER, DESIGN, NATION = DATA+0x100, DATA+0x2000, DATA+0x1800
LIST, ITEMS, TORP_LIST, TORP_ITEMS = DATA+0x3000, DATA+0x3100, DATA+0x3400, DATA+0x3500
ORIG_LIST, ORIG_ITEMS, ORIG_TURRETS_MEM = DATA+0x3800, DATA+0x3900, DATA+0x7800
DIALOG, LISTBOX, STRINGS, VMT = DATA+0x4000, DATA+0x5000, DATA+0x6000, DATA+0x6100
TURRETS, TORPS_MEM, NEW_TURRETS, TEXT = DATA+0x7000, DATA+0x8000, DATA+0x8800, DATA+0x9000
TURRET_CLASS_PTR = DATA+0x90
FRAME, PARENT_FRAME, BACK = STACK+0x9000, STACK+0x9400, STUBS+0x800

INFO = dict(
    add_item=STUBS+0x00,
    name=STUBS+0x10,
    location=STUBS+0x20,
    assign=STUBS+0x30,
    limit=STUBS+0x50,
    ustr_cat=STUBS+0x60,
    has_research=STUBS+0x70,
    pos_ok=STUBS+0x80,
    adjust_ai=STUBS+0x90,
    recompute=STUBS+0xA0,
    topside_load_fn=STUBS+0xB0,
    topside_points_fn=STUBS+0xC0,
    is_nelrich=STUBS+0xD0,
    add_turret=STUBS+0xE0,
    turret_create=STUBS+0xF0,
    list_delete=STUBS+0x100,
    obj_free=STUBS+0x110,
    random=STUBS+0x120,
    is_cl_turret=STUBS+0x130,
    is_cl_torp1=STUBS+0x140,
    is_cl_torp2=STUBS+0x150,
    orig_turret=STUBS+0x160,
    designer=DATA,
    turret_class=TURRET_CLASS_PTR,
)
ITEMS_ADD = STUBS+0x40
SPOTS = {"A": 3000, "B": 2000, "X": 1500, "Y": 2500}
CENTRELINE_CODES = set("ABCQVWXY")


class SuperSuperfiringTests(unittest.TestCase):
    def setUp(self):
        self.vm = vm = Uc(UC_ARCH_X86, UC_MODE_32)
        for address in (CODE, STUBS, DATA, STACK):
            vm.mem_map(address, 0x10000)
        self.texts, data = feature.literals(CODE)
        vm.mem_write(CODE, data)
        self.put(DATA, DATA+0x80); self.put(DATA+0x80, DESIGNER)
        self.put(TURRET_CLASS_PTR, 0x12345678)
        self.put(DESIGNER+feature.DESIGN, DESIGN)
        self.put(DESIGNER+feature.NATION, NATION)
        self.put(DESIGN+feature.TURRETS, LIST)
        self.put(DESIGN+feature.TORPS, TORP_LIST)
        self.put(DESIGN+feature.ORIG_TURRETS, ORIG_LIST)
        self.put(LIST+4, ITEMS); self.put(LIST+8, 0)
        self.put(TORP_LIST+4, TORP_ITEMS); self.put(TORP_LIST+8, 0)
        self.put(ORIG_LIST+4, ORIG_ITEMS); self.put(ORIG_LIST+8, 0)
        self.put(DIALOG+feature.POSITIONS, LISTBOX); self.put(LISTBOX+feature.ITEMS, STRINGS)
        self.put(STRINGS, VMT); self.put(VMT+0x3C, ITEMS_ADD)
        self.calls = []
        self.techs = {feature.TECH_FIVE_CL, feature.TECH_POS_B, feature.TECH_POS_X,
                      feature.TECH_CA_SUPER, feature.TECH_CL_B, feature.TECH_CL_X}
        self.pos_ok_result = 1
        self.nelrich_result = 0
        self.random_result = 0
        self.next_new_turret = 0
        self.recompute_hook = None
        self.topside_load_result = 50
        self.topside_points_result = 100
        self.freed = []
        vm.hook_add(UC_HOOK_CODE, self.stand_in, begin=STUBS, end=STUBS+0x200)

    def put(self, address, value, size=4):
        self.vm.mem_write(address, (value & ((1 << (8*size))-1)).to_bytes(size, "little"))

    def get(self, address):
        return struct.unpack("<i", self.vm.mem_read(address, 4))[0]

    def get_u16(self, address):
        return struct.unpack("<H", self.vm.mem_read(address, 2))[0]

    def reg(self, r):
        return self.vm.reg_read(r)

    def text(self, address):
        length = self.get(address-4)
        return self.vm.mem_read(address, 2*length).decode("utf-16-le")

    def stand_in(self, vm, address, size, data):
        eax, edx, ecx, sp = (self.reg(UC_X86_REG_EAX), self.reg(UC_X86_REG_EDX),
                             self.reg(UC_X86_REG_ECX), self.reg(UC_X86_REG_ESP))
        pop = 4
        if address == INFO["add_item"]:
            self.calls.append(("native line", eax, edx))
        elif address == ITEMS_ADD:
            self.calls.append(("added", self.text(edx)))
        elif address == INFO["name"]:
            self.calls.append(("name", eax & 0xFFFF))
        elif address == INFO["limit"]:
            vm.reg_write(UC_X86_REG_EAX, 7)
        elif address == INFO["assign"]:
            self.calls.append(("assign", eax, self.text(edx)))
        elif address == INFO["location"]:
            out = self.get(sp+4)
            self.put(out, 0); self.put(out+4, SPOTS[chr(edx & 0xFFFF)])
            self.calls.append(("spot", eax, chr(edx & 0xFFFF), ecx)); pop = 12
        elif address == INFO["ustr_cat"]:
            self.calls.append(("ustr_cat", eax, self.text(edx)))
        elif address == INFO["has_research"]:
            vm.reg_write(UC_X86_REG_EAX, 1 if edx in self.techs else 0)
        elif address == INFO["pos_ok"]:
            self.calls.append(("pos_ok", eax, chr(edx & 0xFFFF)))
            vm.reg_write(UC_X86_REG_EAX, self.pos_ok_result)
        elif address == INFO["adjust_ai"]:
            self.calls.append(("adjust_ai", eax, edx, ecx))
        elif address == INFO["is_nelrich"]:
            vm.reg_write(UC_X86_REG_EAX, self.nelrich_result)
        elif address == INFO["random"]:
            vm.reg_write(UC_X86_REG_EAX, self.random_result)
        elif address == INFO["is_cl_turret"]:
            ch = chr(self.get_u16(eax+feature.CODE))
            vm.reg_write(UC_X86_REG_EAX, 1 if ch in CENTRELINE_CODES else 0)
        elif address == INFO["is_cl_torp1"]:
            vm.reg_write(UC_X86_REG_EAX, 1 if self.get_u16(eax+feature.CODE) != 0 else 0)
        elif address == INFO["is_cl_torp2"]:
            vm.reg_write(UC_X86_REG_EAX, 0)
        elif address == INFO["turret_create"]:
            ptr = NEW_TURRETS + 0x40 * self.next_new_turret
            self.next_new_turret += 1
            vm.mem_write(ptr, bytes(0x40))
            vm.reg_write(UC_X86_REG_EAX, ptr)
        elif address == INFO["add_turret"]:
            lst = self.get(eax+feature.TURRETS)
            cnt = self.get(lst+8)
            items = self.get(lst+4)
            self.put(items+4*cnt, edx)
            self.put(lst+8, cnt+1)
            self.calls.append(("add_turret", chr(self.get_u16(edx+feature.CODE)),
                               self.get(edx+feature.GUNS), self.get(edx+feature.DISTANCE)))
        elif address == INFO["recompute"]:
            self.calls.append(("recompute", eax))
            if self.recompute_hook:
                self.recompute_hook(eax)
        elif address == INFO["topside_load_fn"]:
            vm.reg_write(UC_X86_REG_EAX, self.topside_load_result)
        elif address == INFO["topside_points_fn"]:
            vm.reg_write(UC_X86_REG_EAX, self.topside_points_result)
        elif address == INFO["list_delete"]:
            cnt = self.get(eax+8)
            self.assertEqual(edx, cnt-1)
            self.put(eax+8, cnt-1)
            self.calls.append(("list_delete", edx))
        elif address == INFO["obj_free"]:
            self.freed.append(eax)
            self.calls.append(("obj_free", eax))
        elif address == INFO["orig_turret"]:
            self.calls.append(("native_orig_turret", eax, chr(edx & 0xFFFF)))
            lst = self.get(eax+feature.ORIG_TURRETS)
            found = 0
            if lst:
                cnt, items = self.get(lst+8), self.get(lst+4)
                for i in range(cnt):
                    t = self.get(items+4*i)
                    if self.get_u16(t+feature.CODE) == (edx & 0xFFFF):
                        found = t
                        break
            vm.reg_write(UC_X86_REG_EAX, found)
        else:
            return
        for r in (UC_X86_REG_ECX, UC_X86_REG_EDX):
            vm.reg_write(r, 0xDEAD)
        vm.reg_write(UC_X86_REG_EIP, self.get(sp)); vm.reg_write(UC_X86_REG_ESP, sp+pop)

    def turrets(self, *specs):
        """specs: either 'B' or ('B', guns, dist, angle)."""
        out = []
        for i, spec in enumerate(specs):
            if isinstance(spec, str):
                letter, guns, dist, angle = spec, 2, SPOTS.get(spec, 2000), 0
            else:
                letter, guns, dist, angle = spec
            turret = TURRETS+0x40*i; out.append(turret)
            self.vm.mem_write(turret, bytes(0x40))
            self.put(turret+feature.CODE, ord(letter), 2)
            self.put(turret+feature.GUNS, guns)
            self.put(turret+feature.ANGLE, angle)
            self.put(turret+feature.DISTANCE, dist)
            self.put(ITEMS+4*i, turret)
        self.put(LIST+8, len(specs))
        return out

    def torp_mounts(self, count):
        for i in range(count):
            t = TORPS_MEM+0x40*i
            self.vm.mem_write(t, bytes(0x40))
            self.put(t+feature.CODE, ord("C"), 2)
            self.put(TORP_ITEMS+4*i, t)
        self.put(TORP_LIST+8, count)

    def orig_turrets(self, *specs):
        out = []
        for i, spec in enumerate(specs):
            letter, guns = (spec, 2) if isinstance(spec, str) else spec
            turret = ORIG_TURRETS_MEM+0x40*i; out.append(turret)
            self.vm.mem_write(turret, bytes(0x40))
            self.put(turret+feature.CODE, ord(letter), 2)
            self.put(turret+feature.GUNS, guns)
            self.put(ORIG_ITEMS+4*i, turret)
        self.put(ORIG_LIST+8, len(specs))
        return out

    def missile_mounts(self, *specs):
        """specs: either 'B' (uses default SPOTS[letter]) or ('B', dist)."""
        out = []
        for i, spec in enumerate(specs):
            letter, dist = (spec, SPOTS.get(spec, 2000)) if isinstance(spec, str) else spec
            t = TORPS_MEM+0x40*i; out.append(t)
            self.vm.mem_write(t, bytes(0x40))
            self.put(t+feature.CODE, ord(letter), 2)
            self.put(t+feature.MOUNT_DISTANCE, dist)
            self.put(TORP_ITEMS+4*i, t)
        self.put(TORP_LIST+8, len(specs))
        return out

    def missile_label(self, mount):
        sp = STACK+0x8000
        self.put(sp-4, 0x5EB); self.put(sp-8, 0xC0DE)
        self.calls = []
        self.call(feature.missile_label_thunk(CODE+0x2E00, INFO, self.texts), at=CODE+0x2E00,
                  EAX=self.get_u16(mount+feature.CODE), EDX=FRAME-0x14, EBX=mount, ESP=sp-8)
        letter_text = self.get(sp-4)
        return (self.text(letter_text) if letter_text != 0x5EB else None), [c for c in self.calls if c[0] == "assign"]

    def emulate(self, start, stop, **registers):
        regs = dict(EAX=0, EBX=0x1111, ECX=0, EDX=0, ESI=0x2222, EDI=0x3333, EBP=FRAME, ESP=STACK+0x8000)
        regs.update(registers)
        for name, value in regs.items():
            self.vm.reg_write(globals()["UC_X86_REG_"+name], value)
        self.vm.emu_start(start, stop, count=50000)
        self.assertEqual(self.reg(UC_X86_REG_EIP), stop)

    def call(self, code, at=CODE+0x800, **registers):
        self.vm.mem_write(at, code)
        sp = registers.pop("ESP", STACK+0x8000)
        self.put(sp-4, BACK)
        self.emulate(at, BACK, ESP=sp-4, **registers)

    def test_the_list_offers_bb_and_bbb_with_tech_and_pos_gates(self):
        code_b = feature.list_thunk(CODE+0x800, INFO, "B", self.texts)
        for letters, added in (("AY", []), ("ABY", ["BB - Forward super-superfiring"]),
                               ("ABXBY", ["BBB - Forward super-superfiring"]), ("ABBBY", [])):
            self.calls = []; self.turrets(*letters)
            self.call(code_b, at=CODE+0x800, EAX=DIALOG, EDX=0x7777)
            added_calls = [c for c in self.calls if c[0] in ("native line", "added")]
            self.assertEqual(added_calls, [("native line", DIALOG, 0x7777)] + [("added", t) for t in added], letters)
            self.assertEqual([self.reg(r) for r in (UC_X86_REG_EBX, UC_X86_REG_ESI, UC_X86_REG_EDI, UC_X86_REG_EBP)],
                             [0x1111, 0x2222, 0x3333, FRAME])
        # Missing 0x263 (5+ centreline turrets) blocks BB/XX
        self.techs.discard(feature.TECH_FIVE_CL)
        self.calls = []; self.turrets("A", "B", "Y")
        self.call(code_b, at=CODE+0x800, EAX=DIALOG, EDX=0x7777)
        self.assertEqual([c for c in self.calls if c[0] == "added"], [])
        # Restoring 0x263 but failing IsGunPosOKForShip also blocks BB
        self.techs.add(feature.TECH_FIVE_CL); self.pos_ok_result = 0
        self.calls = []; self.turrets("A", "B", "Y")
        self.call(code_b, at=CODE+0x800, EAX=DIALOG, EDX=0x7777)
        self.assertEqual([c for c in self.calls if c[0] == "added"], [])
        # X list with both gates passing
        self.pos_ok_result = 1
        code_x = feature.list_thunk(CODE+0xA00, INFO, "X", self.texts)
        self.calls = []; self.turrets("A", "X", "Y")
        self.call(code_x, at=CODE+0xA00, EAX=DIALOG, EDX=0x7777)
        self.assertEqual([c for c in self.calls if c[0] == "added"], [("added", "XX - Aft super-superfiring")])

    def place(self, line, letter, distance):
        turret = self.turrets(letter)[0]
        self.vm.mem_write(TEXT, line.encode("utf-16-le")+b"\0\0"); self.put(FRAME-0x10, TEXT)
        self.put(FRAME-0x18, 77); self.put(FRAME-0x14, distance)
        self.vm.mem_write(CODE+0xE00, feature.place_thunk(CODE+0xE00, INFO, BACK))
        self.calls = []
        self.emulate(CODE+0xE00, BACK, EBX=turret, ESI=DESIGNER)
        self.assertEqual((self.get(turret+0xA), self.reg(UC_X86_REG_ESP)), (77, STACK+0x8000))
        return self.get(turret+feature.DISTANCE)

    def test_a_copy_lands_one_or_two_spacings_towards_midships(self):
        self.assertEqual(self.place("B - Forward superimposed", "B", 2000), 2000)
        self.assertEqual(self.place("BB - Forward super-superfiring", "B", 2000), 1000)
        self.assertEqual(self.calls, [("spot", DESIGN, "A", 2)])
        self.assertEqual(self.place("BBB - Forward super-superfiring", "B", 2000), 1)
        self.assertEqual(self.place("XX - Aft super-superfiring", "X", 1500), 500)
        self.assertEqual(self.place("Y - Aft", "Y", 2500), 2500)

    def label(self, turret):
        sp = STACK+0x8000
        self.put(sp-4, 0x5EB); self.put(sp-8, 0xC0DE)
        self.calls = []
        self.call(feature.label_thunk(CODE+0xC00, INFO, self.texts), at=CODE+0xC00, EAX=self.get(turret+feature.CODE) & 0xFFFF,
                  EDX=FRAME-0x14, EBX=turret, ESP=sp-8)
        letter_text = self.get(sp-4)
        return (self.text(letter_text) if letter_text != 0x5EB else None), [c for c in self.calls if c[0] == "assign"]

    def test_the_second_and_third_b_and_x_read_bb_bbb_xx(self):
        b1, x1, b2, b3, x2, a = self.turrets("B", "X", "B", "B", "X", "A")
        self.assertEqual(self.label(b1), (None, []))
        self.assertEqual(self.label(b2), ("BB", [("assign", FRAME-0x14, "Forward super-superfiring")]))
        self.assertEqual(self.label(b3), ("BBB", [("assign", FRAME-0x14, "Forward super-superfiring")]))
        self.assertEqual(self.label(x2), ("XX", [("assign", FRAME-0x14, "Aft super-superfiring")]))
        self.assertEqual(self.label(a), (None, []))

    def test_missile_at_b_keeps_gun_turret_labeled_bb_and_supports_missile_bb(self):
        # Order 1 (Larc's new bug): A gun (3000) + B gun (2000) + BB missile (1000) + BBB missile (1)
        # B gun MUST stay B (None), BB missile -> BB, BBB missile -> BBB!
        a, b_gun = self.turrets(("A", 2, 3000, 0), ("B", 2, 2000, 0))
        m_bb, m_bbb = self.missile_mounts(("B", 1000), ("B", 1))
        self.assertEqual(self.label(b_gun), (None, []))
        self.assertEqual(self.missile_label(m_bb), ("BB", [("assign", FRAME-0x14, "Forward super-superfiring")]))
        self.assertEqual(self.missile_label(m_bbb), ("BBB", [("assign", FRAME-0x14, "Forward super-superfiring")]))

        # Order 2 (Larc's original scenario): A gun (3000) + B missile (2000) + BB gun (1000)
        # B missile stays B (None), BB gun stays BB!
        a, bb_gun = self.turrets(("A", 2, 3000, 0), ("B", 2, 1000, 0))
        m_b = self.missile_mounts(("B", 2000))[0]
        self.assertEqual(self.missile_label(m_b), (None, []))
        self.assertEqual(self.label(bb_gun), ("BB", [("assign", FRAME-0x14, "Forward super-superfiring")]))

        # Order 3: two missiles in B (2000) and BB (1000) + BBB gun (1) -> gun is BBB!
        a, bbb_gun = self.turrets(("A", 2, 3000, 0), ("B", 2, 1, 0))
        m1, m2 = self.missile_mounts(("B", 2000), ("B", 1000))
        self.assertEqual(self.missile_label(m1), (None, []))
        self.assertEqual(self.missile_label(m2), ("BB", [("assign", FRAME-0x14, "Forward super-superfiring")]))
        self.assertEqual(self.label(bbb_gun), ("BBB", [("assign", FRAME-0x14, "Forward super-superfiring")]))

        # list_thunk counts across both guns & missiles: 1 -> offers BB, 2 -> offers BBB
        code_b = feature.list_thunk(CODE+0x2C00, INFO, "B", self.texts)
        self.calls = []; self.turrets("A"); self.missile_mounts(("B", 2000))
        self.call(code_b, at=CODE+0x2C00, EAX=DIALOG, EDX=0x7777)
        self.assertEqual([c for c in self.calls if c[0] == "added"], [("added", "BB - Forward super-superfiring")])
        self.calls = []; self.turrets(("A", 2, 3000, 0), ("B", 2, 2000, 0)); self.missile_mounts(("B", 1000))
        self.call(code_b, at=CODE+0x2C00, EAX=DIALOG, EDX=0x7777)
        self.assertEqual([c for c in self.calls if c[0] == "added"], [("added", "BBB - Forward super-superfiring")])

        # missile_place_thunk: BB missile shifts 1 spacing midships (A=3000, B=2000 -> 1000)
        self.vm.mem_write(TEXT, "BB - Forward super-superfiring".encode("utf-16-le")+b"\0\0")
        self.put(FRAME-0x10, TEXT); self.put(FRAME-0x4, m_b)
        self.put(FRAME-0x18, 55); self.put(FRAME-0x14, 2000)
        self.vm.mem_write(CODE+0x3100, feature.missile_place_thunk(CODE+0x3100, INFO, BACK))
        self.emulate(CODE+0x3100, BACK, ESI=DESIGNER)
        self.assertEqual((self.get(m_b+0x13), self.get(m_b+feature.MOUNT_DISTANCE)), (55, 1000))

    def test_superlinear_barbette_weight_with_extra_tier_flat(self):
        # 16" triple (guns=3, flat=7) with base weight 1000 -> native B=1107, X=1057
        b1, b2, b3, x1, x2, x3, a = self.turrets(
            ("B", 3, 2000, 0), ("B", 3, 1000, 0), ("B", 3, 500, 0),
            ("X", 3, 1500, 0), ("X", 3, 800, 0), ("X", 3, 400, 0), ("A", 3, 3000, 0),
        )
        stray = TURRETS+0x400
        self.vm.mem_write(stray, bytes(0x40)); self.put(stray+feature.CODE, ord("B"), 2); self.put(stray+feature.GUNS, 3)
        self.vm.mem_write(CODE+0x1000, feature.weight_thunk(CODE+0x1000, BACK))
        cases = (
            (b1, 1107, 1107),     # B: 1.10*1000 + 7
            (b2, 1107, 1294),     # BB: 1.28*1000 + 2*7
            (b3, 1107, 1571),     # BBB: 1.55*1000 + 3*7
            (x1, 1057, 1057),     # X: 1.05*1000 + 7
            (x2, 1057, 1194),     # XX: 1.18*1000 + 2*7
            (x3, 1057, 1401),     # XXX: 1.38*1000 + 3*7
            (a, 1000, 1000),
            (stray, 1107, 1107),
        )
        for turret, weight, expected in cases:
            self.put(turret+feature.WEIGHT, weight)
            self.emulate(CODE+0x1000, BACK, EBX=turret, EDI=DESIGN)
            self.assertEqual(self.get(turret+feature.WEIGHT), expected, hex(turret))
            self.assertEqual([self.reg(r) for r in (UC_X86_REG_EBX, UC_X86_REG_EDI, UC_X86_REG_EBP, UC_X86_REG_ESP)],
                             [turret, DESIGN, FRAME, STACK+0x8000])

    def test_topside_load_points_and_breakdown_labels(self):
        code = feature.topside_load_thunk(CODE+0x1400, INFO, self.texts, BACK)
        self.vm.mem_write(CODE+0x1400, code)
        b1, b2, b3, x1, x2, x3, a = self.turrets("B", "B", "B", "X", "X", "X", "A")

        def run_load(turret, cal, base_pts):
            self.calls = []
            self.put(DESIGN+feature.CALIBRE, cal)
            self.put(FRAME+8, PARENT_FRAME)
            self.put(PARENT_FRAME-4, DESIGN)
            self.put(PARENT_FRAME-8, base_pts)
            self.put(PARENT_FRAME-0x18, turret)
            self.put(PARENT_FRAME-0x20, 0xCAFEBABE)
            sp = STACK+0x8000
            self.emulate(CODE+0x1400, BACK, EBP=FRAME, ESP=sp)
            # Replaced instruction pushed [PARENT_FRAME - 0x20]
            self.assertEqual(self.reg(UC_X86_REG_ESP), sp-4)
            self.assertEqual(self.get(sp-4) & 0xFFFFFFFF, 0xCAFEBABE)
            return self.get(PARENT_FRAME-8), [c for c in self.calls if c[0] == "ustr_cat"]

        # Native A, B, X unchanged with no label appended
        self.assertEqual(run_load(a, 16, 5), (5, []))
        self.assertEqual(run_load(b1, 16, 5), (5, []))
        self.assertEqual(run_load(x1, 16, 5), (5, []))
        # 7,000t DP CL (5" twin, base 4): BB=9, BBB=17
        self.assertEqual(run_load(b2, 5, 4), (9, [("ustr_cat", PARENT_FRAME-0x20, " (BB super-superfiring)")]))
        self.assertEqual(run_load(b3, 5, 4), (17, [("ustr_cat", PARENT_FRAME-0x20, " (BBB super-superfiring)")]))
        # 12,000t CA (8" triple, base 5): BB=14, BBB=28
        self.assertEqual(run_load(b2, 8, 5), (14, [("ustr_cat", PARENT_FRAME-0x20, " (BB super-superfiring)")]))
        self.assertEqual(run_load(b3, 8, 5), (28, [("ustr_cat", PARENT_FRAME-0x20, " (BBB super-superfiring)")]))
        # 35,000t BB (16" triple, base 5): BB=18, BBB=38, XX=18, XXX=38
        self.assertEqual(run_load(b2, 16, 5), (18, [("ustr_cat", PARENT_FRAME-0x20, " (BB super-superfiring)")]))
        self.assertEqual(run_load(b3, 16, 5), (38, [("ustr_cat", PARENT_FRAME-0x20, " (BBB super-superfiring)")]))
        self.assertEqual(run_load(x2, 16, 5), (18, [("ustr_cat", PARENT_FRAME-0x20, " (XX super-superfiring)")]))
        self.assertEqual(run_load(x3, 16, 5), (38, [("ustr_cat", PARENT_FRAME-0x20, " (XXX super-superfiring)")]))
        # 100,000t BB (18" triple, base 5): BB=20, BBB=43
        self.assertEqual(run_load(b2, 18, 5), (20, [("ustr_cat", PARENT_FRAME-0x20, " (BB super-superfiring)")]))
        self.assertEqual(run_load(b3, 18, 5), (43, [("ustr_cat", PARENT_FRAME-0x20, " (BBB super-superfiring)")]))

    def test_topside_capacity_penalty_matches_calibre_and_tier(self):
        code = feature.topside_cap_thunk(CODE+0x1800, BACK)
        self.vm.mem_write(CODE+0x1800, code)

        def run_cap(letters, cal, cap):
            self.turrets(*letters)
            self.put(DESIGN+feature.CALIBRE, cal)
            sp = STACK+0x8000
            self.put(sp, 0)
            self.emulate(CODE+0x1800, BACK, ESI=DESIGN, EBX=cap, ESP=sp)
            self.assertEqual(self.reg(UC_X86_REG_EBX), self.get(sp))  # replaced mov [esp], ebx
            return self.reg(UC_X86_REG_EBX)

        self.assertEqual(run_cap(("A", "B", "X", "Y"), 16, 200), 200)              # native only: 0%
        self.assertEqual(run_cap(("A", "B", "B", "Y"), 5, 92), 89)                 # DP CL BB: -3%
        self.assertEqual(run_cap(("A", "B", "B", "B", "Y"), 5, 92), 84)            # DP CL BB+BBB: -9%
        self.assertEqual(run_cap(("A", "B", "B", "Y"), 8, 135), 128)               # CA BB: -5%
        self.assertEqual(run_cap(("A", "B", "B", "X", "Y"), 16, 200), 190)         # BB + BB: -5%
        self.assertEqual(run_cap(("A", "B", "B", "X", "X", "Y"), 16, 200), 180)    # BB + XX: -10%
        self.assertEqual(run_cap(("A", "B", "B", "B", "X", "X", "X", "Y"), 16, 200), 140)  # all 4 extra: -30%

    def test_bigger_ships_allow_more_centreline_mounts(self):
        code = feature.crowd_thunk(CODE+0x1200, INFO)
        for tons, allowed in ((5000, 7), (24999, 7), (25000, 8), (39999, 8), (40000, 9), (200000, 12)):
            self.put(DESIGN+feature.TONS, tons)
            self.call(code, at=CODE+0x1200, EAX=DESIGN)
            self.assertEqual(self.reg(UC_X86_REG_EAX), allowed, tons)

    def _run_ai(self, *, cls, year, tons, cal, dp=0, weight_left=500, load=50, cap=100,
                roll=0, turrets=None, torps=0, nelrich=0, recompute_hook=None):
        crowd_at, ai_at = CODE+0x1C00, CODE+0x1E00
        self.vm.mem_write(crowd_at, feature.crowd_thunk(crowd_at, INFO))
        ai_code = feature.ai_adopt_thunk(ai_at, INFO, crowd_at)
        self.calls = []; self.freed = []; self.next_new_turret = 0
        self.nelrich_result = nelrich
        self.random_result = roll
        self.topside_load_result = load
        self.topside_points_result = cap
        self.recompute_hook = recompute_hook
        self.put(DESIGN+feature.SHIP_TYPE, cls, 1)
        self.put(DESIGN+feature.DESIGN_YEAR, year)
        self.put(DESIGN+feature.TONS, tons)
        self.put(DESIGN+feature.CALIBRE, cal)
        self.put(DESIGN+feature.GUNS_DP, dp, 1)
        self.put(DESIGN+feature.WEIGHT_LEFT, weight_left)
        if turrets is None:
            turrets = [("A", 3, 5000, 0), ("B", 3, 3500, 0), ("X", 3, 3500, 180), ("Y", 3, 5000, 180)]
        self.turrets(*turrets)
        self.torp_mounts(torps)
        self.call(ai_code, at=ai_at, EAX=0x7777, EDX=DESIGN, ECX=NATION)
        # Return list of (pos, guns, dist) currently in design->Turrets
        cnt = self.get(LIST+8)
        out = []
        for i in range(cnt):
            t = self.get(ITEMS+4*i)
            out.append((chr(self.get_u16(t+feature.CODE)), self.get(t+feature.GUNS), self.get(t+feature.DISTANCE)))
        return out

    def test_ai_adoption_positive_cases_and_rank1_cap(self):
        # DP CL (roll 35 < 40): adopts BB (max 1 copy)
        res = self._run_ai(cls=4, year=1942, tons=7000, cal=5, dp=1, roll=35,
                           turrets=[("A", 2, 4000, 0), ("B", 2, 2800, 0), ("X", 2, 2800, 180), ("Y", 2, 4000, 180)])
        self.assertEqual(len(res), 5)
        self.assertEqual(res[-1], ("B", 2, 1600))
        # CA (roll 20 < 25): adopts BB (max 1 copy)
        res = self._run_ai(cls=3, year=1940, tons=14000, cal=8, roll=20)
        self.assertEqual(len(res), 5)
        self.assertEqual(res[-1], ("B", 3, 2000))
        # 45,000t BB (roll 20 < 25): adopts 1 copy (BB)
        res = self._run_ai(cls=0, year=1940, tons=45000, cal=16, roll=20)
        self.assertEqual(len(res), 5)
        self.assertEqual(res[-1], ("B", 3, 2000))
        # 60,000t BB (roll 35 < 40): adopts BOTH BB and XX
        res = self._run_ai(cls=0, year=1942, tons=60000, cal=16, roll=35)
        self.assertEqual(len(res), 6)
        self.assertEqual(res[-2:], [("B", 3, 2000), ("X", 3, 2000)])
        # Already has BB (two B turrets): AI never adds BBB, falls through to XX on 60kt BB
        res = self._run_ai(cls=0, year=1942, tons=60000, cal=16, roll=10,
                           turrets=[("A", 3, 5000, 0), ("B", 3, 3500, 0), ("B", 3, 2000, 0),
                                    ("X", 3, 3500, 180), ("Y", 3, 5000, 180)])
        self.assertEqual(len(res), 6)
        self.assertEqual(res[-1], ("X", 3, 2000))

    def test_ai_adoption_negative_gates(self):
        # DD (cls=9) rejected
        self.assertEqual(len(self._run_ai(cls=9, year=1942, tons=3000, cal=5, roll=0)), 4)
        # Pre-era BB (1920) rejected
        self.assertEqual(len(self._run_ai(cls=0, year=1920, tons=45000, cal=16, roll=0)), 4)
        # Variety roll miss (CA needs < 25)
        self.assertEqual(len(self._run_ai(cls=3, year=1940, tons=14000, cal=8, roll=25)), 4)
        # Missing 0x263 tech
        self.techs.discard(feature.TECH_FIVE_CL)
        self.assertEqual(len(self._run_ai(cls=0, year=1940, tons=45000, cal=16, roll=0)), 4)
        self.techs.add(feature.TECH_FIVE_CL)
        # IsNelRich rejected
        self.assertEqual(len(self._run_ai(cls=0, year=1940, tons=45000, cal=16, roll=0, nelrich=1)), 4)
        # Crowding gate: 4 turrets + 2 CL torps = 6 >= 7-1 on 14,000t CA -> rejected
        self.assertEqual(len(self._run_ai(cls=3, year=1940, tons=14000, cal=8, roll=0, torps=2)), 4)
        # Midships spacing too tight (2*1000 - 1800 = 200 < 400) -> rejected
        self.assertEqual(len(self._run_ai(cls=0, year=1940, tons=45000, cal=16, roll=0,
                                          turrets=[("A", 3, 1800, 0), ("B", 3, 1000, 0)])), 2)
        # V turret blocks XX while still allowing BB
        res = self._run_ai(cls=0, year=1942, tons=60000, cal=16, roll=0,
                           turrets=[("A", 3, 5000, 0), ("B", 3, 3500, 0), ("V", 3, 1000, 0),
                                    ("X", 3, 3500, 180), ("Y", 3, 5000, 180)])
        self.assertEqual(len(res), 6)
        self.assertEqual(res[-1][0], "B")  # BB added, XX skipped due to V

    def test_ai_adoption_atomic_rollback_on_overweight_or_topheavy(self):
        # Overweight: RecomputeValues sets WeightLeft = -10
        def make_overweight(design):
            self.put(design+feature.WEIGHT_LEFT, -10)
        res = self._run_ai(cls=0, year=1940, tons=45000, cal=16, roll=0, recompute_hook=make_overweight)
        self.assertEqual(len(res), 4)
        self.assertEqual(len(self.freed), 2)  # tried BB (rolled back) and XX (rolled back)
        self.assertEqual([c[0] for c in self.calls if c[0] == "list_delete"], ["list_delete", "list_delete"])
        # Top-heavy: load 96 > 95% of cap 100 -> rolled back
        res = self._run_ai(cls=0, year=1940, tons=45000, cal=16, roll=0, load=96, cap=100)
        self.assertEqual(len(res), 4)
        self.assertEqual(len(self.freed), 2)
        # Boundary: load 95 == 95% of cap 100 -> accepted!
        res = self._run_ai(cls=0, year=1940, tons=45000, cal=16, roll=0, load=95, cap=100)
        self.assertEqual(len(res), 5)
        self.assertEqual(len(self.freed), 0)

    def test_rebuild_matches_kth_super_superfiring_turret_against_original(self):
        edi_at, esi_at = CODE+0x2800, CODE+0x2A00
        code_edi = feature.orig_turret_thunk(edi_at, INFO, "edi")
        code_esi = feature.orig_turret_thunk(esi_at, INFO, "esi")

        def lookup(turret, reg="edi"):
            pos = self.get_u16(turret+feature.CODE)
            self.calls = []
            if reg == "edi":
                self.call(code_edi, at=edi_at, EAX=DESIGN, EDX=pos, EDI=turret, ESI=0x2222, EBX=0x1111)
                self.assertEqual([self.reg(r) for r in (UC_X86_REG_EBX, UC_X86_REG_ESI, UC_X86_REG_EDI, UC_X86_REG_EBP)],
                                 [0x1111, 0x2222, turret, FRAME])
            else:
                self.call(code_esi, at=esi_at, EAX=DESIGN, EDX=pos, ESI=turret, EDI=0x3333, EBX=0x1111)
                self.assertEqual([self.reg(r) for r in (UC_X86_REG_EBX, UC_X86_REG_ESI, UC_X86_REG_EDI, UC_X86_REG_EBP)],
                                 [0x1111, turret, 0x3333, FRAME])
            return self.reg(UC_X86_REG_EAX)

        # Case 1 (Larc's BB Francesco Caracciolo): B=3, BB=2 rebuilt as B=3, BB=2 -> legal!
        oa, ob1, ob2, ox1, ox2, oy = self.orig_turrets(("A", 3), ("B", 3), ("B", 2), ("X", 3), ("X", 2), ("Y", 3))
        a, b1, b2, x1, x2, y = self.turrets(
            ("A", 3, 5000, 0), ("B", 3, 3500, 0), ("B", 2, 2000, 0),
            ("X", 3, 3500, 180), ("X", 2, 2000, 180), ("Y", 3, 5000, 180),
        )
        for reg in ("edi", "esi"):
            self.assertEqual(lookup(b1, reg), ob1)
            self.assertEqual(lookup(b2, reg), ob2)
            self.assertEqual(self.get(lookup(b2, reg)+feature.GUNS), 2)
            self.assertEqual(lookup(x1, reg), ox1)
            self.assertEqual(lookup(x2, reg), ox2)
            # Non-B/X delegates to native orig_turret
            self.assertEqual(lookup(a, reg), oa)
            self.assertEqual(self.calls, [("native_orig_turret", DESIGN, "A")])

        # Case 2: B=3, BB=2 -> BB=3 (illegal gun-count change on BB) -> still matches orig BB (2 guns != 3)
        self.put(b2+feature.GUNS, 3)
        matched = lookup(b2, "edi")
        self.assertEqual(matched, ob2)
        self.assertNotEqual(self.get(matched+feature.GUNS), self.get(b2+feature.GUNS))

        # Case 3: Removing BB (B=3, BB=2 -> B=3) -> legal!
        a, b1 = self.turrets(("A", 3, 5000, 0), ("B", 3, 3500, 0))
        self.assertEqual(lookup(b1, "edi"), ob1)

        # Case 4: Illegally adding a new BB on same-calibre rebuild (orig only had B=3, rebuilt has B=3, BB=3) -> NULL!
        oa, ob1 = self.orig_turrets(("A", 3), ("B", 3))
        a, b1, b2 = self.turrets(("A", 3, 5000, 0), ("B", 3, 3500, 0), ("B", 3, 2000, 0))
        self.assertEqual(lookup(b1, "edi"), ob1)
        self.assertEqual(lookup(b2, "edi"), 0)
        self.assertEqual(lookup(b2, "esi"), 0)

    def test_the_sites_are_found_in_the_game_code_and_no_cross_mod_overlap(self):
        blob = (HERE/"native-designer-inspection.text.bin").read_bytes()
        info = feature.discover(blob, feature.BASE)
        self.assertEqual(info["sites"], {
            "list_B": 0x5B92CC, "list_X": 0x5B958E, "place": 0x5CCA32, "label": 0x5CCC27,
            "weight": 0x950C7D, "crowd": 0x94897A,
            "topside_load": 0x94A127, "topside_cap": 0x94C597, "ai_adopt": 0x7B6AAD,
            "rebuild_diff_hi": 0x5E3C3F, "rebuild_diff_lo": 0x5E3D82,
            "rebuild_same": 0x5E3F29, "rebuild_changed": 0x94939C,
            "list_mB1": 0x5BA147, "list_mX1": 0x5BA22B, "list_mB2": 0x5BA33A, "list_mX2": 0x5BA61C,
            "place_m": 0x5EEB98, "label_m": 0x5EE845,
        })
        self.assertEqual(info["designer"], 0x9F7A34)
        self.assertEqual(info["turret_class"], 0x933740)
        blocks, plans = feature.build(0x10000000, info)
        self.assertEqual([len(bytes.fromhex(p["replacement"])) for p in plans],
                         [5, 5, 12, 5, 5, 5, 6, 6, 5, 5, 5, 5, 5, 5, 5, 5, 5, 15, 5])
        self.assertEqual([bytes.fromhex(p["replacement"])[0] for p in plans],
                         [0xE8, 0xE8, 0xE9, 0xE8, 0xE9, 0xE8, 0xE9, 0xE9, 0xE8, 0xE8, 0xE8, 0xE8, 0xE8,
                          0xE8, 0xE8, 0xE8, 0xE8, 0xE9, 0xE8])
        # Verify mutated native code is rejected
        changed = bytearray(blob); changed[0x94A128-feature.BASE] ^= 1
        with self.assertRaisesRegex(ValueError, "changed native code: topside_load"):
            feature.discover(bytes(changed), feature.BASE)
        # Verify zero overlap with known neighbor sites in vls-cells, ai-modern, big-guns, frigate-type
        our_ranges = [(p["address"], p["address"]+len(bytes.fromhex(p["replacement"]))) for p in plans]
        neighbor_sites = [
            (0x7B6AC0, 0x7B6ADA),  # vls-cells
            (0x7B6AFE, 0x7B6B2D),  # ai-modern
            (0x7B6B2D, 0x7B6B41),  # vls-cells
            (0x94A0F5, 0x94A0FC),  # frigate-type (+9D3h read inside 0x94A010)
            (0x5CCEDC, 0x5CCF30),  # big-guns
            (0x5CCFA8, 0x5CCFAD),  # modern-research
        ]
        for a0, a1 in our_ranges:
            for b0, b1 in neighbor_sites:
                self.assertTrue(a1 <= b0 or b1 <= a0, f"Overlap between {hex(a0)}..{hex(a1)} and {hex(b0)}..{hex(b1)}")

    def test_discover_survives_aslr_relocation_and_earlier_adapter_patches(self):
        native_blob = (HERE/"native-designer-inspection.text.bin").read_bytes()
        rtti_ptrs = []
        pos = 0
        while True:
            hit = native_blob.find(b"\x10bnAddTurretClick", pos)
            if hit < 0:
                break
            if struct.unpack_from("<I", native_blob, hit - 4)[0] == 0x5CC938:
                rtti_ptrs.append(hit - 4)
            pos = hit + 1
        self.assertTrue(rtti_ptrs)
        for new_image_base in (0x00C40000, 0x002C0000):
            new_text_base = new_image_base + 0x1000
            delta = new_text_base - feature.BASE
            reloc = bytearray(native_blob)
            # Simulate Windows PE base relocations for every absolute address in or adjacent to our checked sites
            for off in (
                *rtti_ptrs,
                0x307837 - feature.BASE,       # random: call dword ptr [0x9EC040 + delta]
                0x5B8DF7 - feature.BASE,       # DESIGNER_LOAD: mov eax, [0x9F7A34 + delta]
                0x5CC9C2 - feature.BASE,       # TURRET_CLASS_LOAD: mov eax, [0x933740 + delta]
                0x94A12E - feature.BASE,       # topside_load neighbor: push 0x94A234 + delta
                0x94C59F - feature.BASE,       # topside_cap neighbor: fld xword ptr [0x94C634 + delta]
            ):
                val = struct.unpack_from("<I", reloc, off)[0]
                struct.pack_into("<I", reloc, off, (val + delta) & 0xFFFFFFFF)
            # Simulate earlier adapters' live patches in neighboring code
            for patch_va in (0x7B6AD4, 0x7B6B03, 0x7B6B2D, 0x5CCEDC, 0x5CCFA8, 0x94A0F5):
                off = patch_va - feature.BASE
                reloc[off:off+5] = b"\xe9\x11\x22\x33\x44"
            info = feature.discover(bytes(reloc), new_text_base)
            self.assertEqual(info["random"], 0x307834 + delta)
            self.assertEqual(info["designer"], 0x9F7A34 + delta)
            self.assertEqual(info["turret_class"], 0x933740 + delta)
            self.assertEqual(info["sites"]["topside_load"], 0x94A127 + delta)
            self.assertEqual(info["sites"]["topside_cap"], 0x94C597 + delta)
            self.assertEqual(info["sites"]["ai_adopt"], 0x7B6AAD + delta)
            self.assertEqual(info["sites"]["rebuild_same"], 0x5E3F29 + delta)
            self.assertEqual(info["sites"]["rebuild_changed"], 0x94939C + delta)
            self.assertEqual(info["sites"]["place_m"], 0x5EEB98 + delta)
            blocks, plans = feature.build(0x10000000, info)
            self.assertEqual(len(plans), 19)
            # Mutating the relocated operand in random must still be rejected
            bad = bytearray(reloc)
            bad[0x307837 - feature.BASE] ^= 1
            with self.assertRaisesRegex(ValueError, "changed native code: random"):
                feature.discover(bytes(bad), new_text_base)

    def test_package_wiring(self):
        package = mod_loader.read_manifest(HERE.parent/"Library"/"super-superfiring-turret")
        self.assertEqual((package["runtime"]["adapter"], package["files"]), ("super-superfiring-turret", []))
        self.assertIn("super-superfiring-turret", [s["adapter"] for s in runtime_registry.plan(["super-superfiring-turret"])])


if __name__ == "__main__":
    unittest.main()
