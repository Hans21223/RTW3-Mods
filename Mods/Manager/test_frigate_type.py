"""Frigate type 15 (frigate_type.py): every type read rerouted, identity reads kept, the text case and designer item."""
from pathlib import Path
import random
import struct
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE/"vendor"), str(HERE.parent/"CampaignOverhaul")]
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import *
from test_modern_combat import World, BLOB, STACK, DATA, SHIP
from test_modern_recon import call
import frigate_type as ff
import modern_research as modern

ALLOCATION = 0x2400000
FLAGS = 0x8D5                       # CF PF AF ZF SF OF
REGS = ("EAX", "ECX", "EDX", "EBX", "EBP", "ESI", "EDI")


def built(owned=()):
    info = ff.discover(BLOB, ff.BASE, owned)
    image, plans = ff.build(ALLOCATION, info)
    return info, image, plans


class SiteTests(unittest.TestCase):
    def test_the_site_list_matches_the_reference_code_and_every_read_is_supported(self):
        sites = ff.sites()
        self.assertEqual(len(sites), 1637)
        for address, code in sites:
            self.assertEqual(BLOB[address-ff.BASE:address-ff.BASE+len(code)], code, hex(address))
            ff.decode(code)
        self.assertTrue(set(ff.IDENTITY) <= {address for address, _ in sites})

    def test_all_but_identity_and_owned_reads_are_rerouted(self):
        info, image, plans = built(owned=[(0x950090, 7), (0x813ED5, 5)])
        rerouted = {address for address, _ in info["reroute"]}
        self.assertEqual((len(rerouted), info["skipped"], len(ff.IDENTITY)), (1637-48-2, [0x813ED5, 0x950090], 48))
        self.assertFalse(rerouted & set(ff.IDENTITY))
        reads = [p for p in plans if p["label"] == "Frigate type: read"]
        self.assertEqual(len(reads), len(rerouted))
        for plan in reads:   # a call into the routines, padded to the instruction's length
            new = bytes.fromhex(plan["replacement"])
            self.assertEqual((new[0], len(new)), (0xE8, len(bytes.fromhex(plan["original"]))))
            self.assertTrue(ALLOCATION+ff.THUNKS_OFFSET <= plan["address"]+5+struct.unpack_from("<i", new, 1)[0] < ALLOCATION+len(image))

    def test_each_routine_gives_the_native_result_and_reads_a_frigate_as_a_corvette(self):
        rng = random.Random(7)
        site, routine, data, stack = 0x10000, 0x20000, 0x30000, 0x40000
        vm = Uc(UC_ARCH_X86, UC_MODE_32)
        for address in (site, routine, data, stack): vm.mem_map(address, 0x10000)

        def run(start, length, value, regs, flags):
            vm.mem_write(data+ff.TYPE, bytes([value]))
            for name, number in regs.items(): vm.reg_write(globals()["UC_X86_REG_"+name], number)
            vm.reg_write(UC_X86_REG_ESP, stack+0x8000); vm.reg_write(UC_X86_REG_EFLAGS, flags | 2)
            vm.emu_start(start, start+length, count=100)
            return [vm.reg_read(globals()["UC_X86_REG_"+n]) for n in REGS+("ESP",)], vm.reg_read(UC_X86_REG_EFLAGS) & FLAGS
        forms = sorted({code for _, code in ff.sites()})
        for index, (code, seen) in enumerate((c, s) for c in forms for s in (ff.KE, ff.DD)):
            form, reg, base, imm = ff.decode(code)
            # code written once at its own addresses: the emulator keeps translated blocks across runs
            native, hooked, thunk = site+0x20*index, site+0x8000+0x20*index, routine+0x40*index
            vm.mem_write(native, code); vm.mem_write(thunk, ff.thunk(code, seen))
            vm.mem_write(hooked, b"\xe8"+struct.pack("<i", thunk-hooked-5)+b"\x90"*(len(code)-5))
            for value in (0, 3, 9, 10, 12, 14, 15):
                regs = {name: rng.getrandbits(32) for name in REGS}
                regs[REGS[(0, 1, 2, 3, None, 4, 5, 6)[base]]] = data
                flags = rng.choice((0, FLAGS))
                expected = run(native, len(code), seen if value == ff.FF else value, regs, flags)
                self.assertEqual(run(hooked, len(code), value, regs, flags), expected, (code.hex(), value, seen))

    def test_the_picture_reads_draw_a_frigate_as_a_destroyer(self):
        sites = dict(ff.sites())
        self.assertTrue(set(ff.VISUAL) <= set(sites) and not set(ff.VISUAL) & set(ff.IDENTITY))
        reroute = [(a, sites[a]) for a in sorted(ff.VISUAL)]+[(0x90D911, sites[0x90D911])]   # the outline type stays KE
        native = dict.fromkeys(("table", "default_case", "case_tail", "ke_rule", "suggest", "torpedoes", "class_ok",
                                "class_error", "auto", "auto_done"), 0x200000)
        image, _ = ff.build(0x100000, dict(delta=0, reroute=reroute, native=dict(native, open=[])))
        self.assertEqual(image[ff.THUNKS_OFFSET:], b"".join(ff.thunk(c, ff.DD if a in ff.VISUAL else ff.KE) for a, c in reroute))


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.world = w = World()
        w.vm.mem_map(ALLOCATION, 0x20000)
        info, image, self.plans = built()
        w.vm.mem_write(ALLOCATION, image)
        for plan in self.plans: w.vm.mem_write(plan["address"], bytes.fromhex(plan["replacement"]))
        blocks = {b["name"]: b["address"] for b in modern.build(0x2000000, modern.discover(BLOB, 0x301000))[0]}
        self.slots = [blocks[name] for name in ff.SLOTS]
        w.stubs[0x30BCCC] = lambda: w.put(w.reg("EAX"), w.reg("EDX")) or 0           # UStrAsg without the heap
        w.put(0x9F7328, STACK+0x200); w.put(STACK+0x200, 1990)                         # the campaign year

    def text(self, kind):
        w = self.world; w.put(STACK+0x100, 0)
        call(w, 0x9514E0, EAX=kind, EDX=STACK+0x100)
        pointer = w.get(STACK+0x100)
        return bytes(w.vm.mem_read(pointer, 2*w.get(pointer-4))).decode("utf-16-le")

    def read(self, value):
        w = self.world; address = DATA+0x10000
        w.vm.mem_write(address-12, struct.pack("<HHiI", 1200, 2, -1, len(value))+value.encode("utf-16-le")+b"\0\0")
        return call(w, 0x9518FC, EAX=address) & 0xFF

    def test_type_15_reads_ff_and_ff_reads_15_once_the_slots_are_set(self):
        self.assertEqual((self.text(ff.FF), self.text(ff.KE), self.read("FF"), self.text(9)), ("FF", "FF", ff.KE, "DD"))
        for slot, value in zip(self.slots, ff.SLOT_VALUES): self.world.put(slot, value)
        self.assertEqual((self.text(ff.FF), self.text(ff.KE), self.read("FF"), self.read("KE")), ("FF", "KE", ff.FF, ff.KE))

    def test_a_rerouted_read_sees_a_corvette_and_an_identity_read_the_frigate(self):
        w = self.world; w.vm.mem_write(SHIP, bytes(0xA00)); w.put(SHIP+ff.TYPE, ff.FF, 1)
        address, code = next((a, c) for a, c in ff.sites() if c.hex() == "80bbd309000009")   # cmp byte [ebx+9D3h], 9
        w.run(address, address+len(code), EBX=SHIP)
        self.assertFalse(w.reg("EFLAGS") & 0x40)                                   # not a destroyer
        address, code = next((a, c) for a, c in ff.sites() if c.hex() == "80bbd30900000a")   # ... KE
        w.run(address, address+len(code), EBX=SHIP)
        self.assertTrue(w.reg("EFLAGS") & 0x40)                                    # a corvette for the rules
        w.run(0x93F595, 0x93F59C, EDI=SHIP)                                        # the ShipType key: FF
        self.assertEqual(w.reg("EAX"), ff.FF)

    def test_frigate_exempt_from_ke_speed_cap_and_keeps_ff_in_design_report_build_and_open_design(self):
        w = self.world; w.vm.mem_write(SHIP, bytes(0xA00))
        # 1. KE 24-knot max speed cap check (0x5D4935: cmp byte [ebx+9D3h], 0Ah): KE matches, FF does not.
        w.put(SHIP+ff.TYPE, ff.KE, 1)
        w.run(0x5D4935, 0x5D493C, EBX=SHIP)
        self.assertTrue(w.reg("EFLAGS") & 0x40)
        w.put(SHIP+ff.TYPE, ff.FF, 1)
        w.run(0x5D4935, 0x5D493C, EBX=SHIP)
        self.assertFalse(w.reg("EFLAGS") & 0x40)
        # 2. Design report title (0x5D737E), Open design / Build screen (0x61FA9B, 0x621108, 0x624D33),
        #    and campaign ship type copies (0x5BDCA4, 0x5BDDBF, 0x66C517) all preserve FF (15).
        for addr, reg in ((0x5D737E, "EBX"), (0x61FA9B, "EAX"), (0x621108, "EAX"), (0x624D33, "EAX"),
                          (0x5BDCA4, "ESI"), (0x5BDDBF, "ESI"), (0x66C517, "EAX")):
            w.run(addr, addr+7, **{reg: SHIP})
            self.assertEqual(w.reg("EAX"), ff.FF, hex(addr))

    def test_the_designer_list_gains_the_frigate_item_once_when_the_designer_opens(self):
        w = self.world; form, items, vmt, added = DATA+0x11000, DATA+0x12000, DATA+0x12100, []
        w.put(form+ff.CB_TYPE, DATA+0x12200); w.put(DATA+0x12200+ff.ITEMS, items); w.put(items, vmt)
        w.put(vmt+ff.ADD, 0x300800)                                            # mapped, empty
        w.stubs[0x300800] = lambda: added.append((w.reg("EAX"), self.string(w.reg("EDX")))) or 1
        for site in ff.OPEN_SITES:
            for year in (1900, 2000):                                          # the year test still decides
                w.put(STACK+0x300, year)
                w.run(site, site+6, EAX=STACK+0x300, ESI=form, EBX=0x1111, EDI=0x2222)
                self.assertEqual((bool(w.reg("EFLAGS") & 0x40), w.reg("EFLAGS") & 0x80 == (w.reg("EFLAGS") >> 4) & 0x80),
                                 (False, year > 1920))
                self.assertEqual((w.reg("EAX"), w.reg("ESI"), w.reg("EBX"), w.reg("EDI")), (STACK+0x300, form, 0x1111, 0x2222))
        self.assertEqual(added, [(items, ff.ITEM)])

    def string(self, pointer):
        return bytes(self.world.vm.mem_read(pointer, 2*self.world.get(pointer-4))).decode("utf-16-le")

    def test_auto_design_makes_a_listed_frigate_as_a_destroyer_and_hands_it_over_as_a_frigate(self):
        w = self.world; form, design = DATA+0x13000, DATA+0x14000
        for listed, designed, retyped in ((ff.FF, 9, ff.FF), (9, 9, 9), (12, 12, 9)):
            w.run(0x5E284A, 0x5E284F, EAX=listed)                                  # the type read from the list
            flags = w.reg("EFLAGS")
            self.assertEqual((w.reg("EBX"), not flags & 0x41), (designed, designed > 10), listed)   # JA: refused
            w.vm.mem_write(design, bytes(0xA00)); w.put(design+ff.TYPE, 9, 1); w.put(form+0xE6C, design)
            w.run(0x5E29AD, 0x5E29B3, ESI=form, EAX=0x4444)                         # the AI's design, handed over
            self.assertEqual((w.reg("EBX"), w.reg("EAX"), w.get(design+ff.TYPE) & 0xFF), (design, 0x4444, retyped), listed)


class ClassRuleTests(unittest.TestCase):
    """The designer's KE class rule: Historical Hulls (torpedoes from 1950), then this mod (KE and FF sizes)."""
    HULLS = 0x2800000

    def world(self, frigate):
        import hull_rules
        w = World(); w.vm.mem_map(self.HULLS, 0x10000)
        plans, strings = hull_rules.class_patches(BLOB, ff.BASE, self.HULLS)
        w.vm.mem_write(self.HULLS+0x8000, strings)
        for plan in plans: w.vm.mem_write(plan["address"], bytes.fromhex(plan["replacement"]))
        if frigate:
            w.vm.mem_map(ALLOCATION, 0x20000)
            info = ff.discover(bytes(w.vm.mem_read(ff.BASE, len(BLOB))), ff.BASE)   # with Historical Hulls in place
            image, plans = ff.build(ALLOCATION, info)
            w.vm.mem_write(ALLOCATION, image)
            for plan in plans: w.vm.mem_write(plan["address"], bytes.fromhex(plan["replacement"]))
        w.put(0x9F7328, STACK+0x200)
        return w

    def rule(self, w, kind, tons, year, torpedoes):
        """-> None when the design passes, else the message."""
        w.vm.mem_write(SHIP, bytes(0xA00)); w.put(SHIP+0x2C, tons); w.put(SHIP+ff.TYPE, kind, 1); w.put(STACK+0x200, year)
        w.stubs[0x9471E4] = lambda: torpedoes                                       # HasTorpedoes
        stops = (0x5E301E, 0x5E3084)
        hook = w.vm.hook_add(UC_HOOK_CODE, lambda vm, address, size, data: vm.emu_stop() if address in stops else None)
        try:
            for name, value in dict(ESI=SHIP, EBX=1, EBP=STACK+0x9000, ESP=STACK+0x8000).items():
                w.vm.reg_write(globals()["UC_X86_REG_"+name], value)
            w.vm.emu_start(0x5E2FF8, 0, count=10000)
        finally: w.vm.hook_del(hook)
        if w.reg("EIP") == 0x5E3084: return None
        self.assertEqual(w.reg("EIP"), 0x5E301E)
        pointer = w.reg("EDX")
        return bytes(w.vm.mem_read(pointer, 2*w.get(pointer-4))).decode("utf-16-le")

    def test_modern_corvettes_may_carry_torpedoes(self):
        w = self.world(frigate=False)
        self.assertIn("before 1950 have no torpedoes", self.rule(w, ff.KE, 1500, 1949, True))
        self.assertEqual([self.rule(w, ff.KE, 1500, 1950, True), self.rule(w, ff.KE, 3500, 1955, False),
                          self.rule(w, ff.KE, 4500, 1990, False)], [None, None, None])
        self.assertIn("between 200 and the era limit", self.rule(w, ff.KE, 2600, 1949, False))
        self.assertIn("between 200 and the era limit", self.rule(w, ff.KE, 3600, 1955, False))
        self.assertIn("between 200 and the era limit", self.rule(w, ff.KE, 4600, 1990, False))

    def test_with_the_frigate_a_corvette_is_small_and_a_frigate_large(self):
        w = self.world(frigate=True)
        ke, frigate = (text.format(*size) for text, size in zip(ff.SIZE_TEXT, (ff.KE_SIZE, ff.FF_SIZE)))
        for kind, tons, year, torpedoes, expected in (
                (ff.KE, 2500, 1940, False, None), (ff.KE, 2501, 1940, False, ke),
                (ff.KE, 3500, 1955, True, None), (ff.KE, 3501, 1955, False, ke),
                (ff.KE, 4500, 1990, True, None), (ff.KE, 4501, 1990, False, ke), (ff.KE, 199, 1990, False, ke),
                (ff.FF, 1499, 1990, False, frigate), (ff.FF, 2000, 1937, False, frigate),
                (ff.FF, 2500, 1938, False, None), (ff.FF, 2500, 1945, False, None), (ff.FF, 2501, 1945, False, frigate),
                (ff.FF, 4500, 1960, True, None), (ff.FF, 4501, 1960, True, frigate),
                (ff.FF, 6500, 1990, True, None), (ff.FF, 6501, 1990, False, frigate),
                (ff.FF, 8500, 2000, True, None), (ff.FF, 8501, 2000, False, frigate),
                (ff.FF, 2000, 1940, True, frigate), (ff.KE, 1000, 1940, True, ke)):
            self.assertEqual(self.rule(w, kind, tons, year, torpedoes), expected, (kind, tons, year, torpedoes))

    def test_the_type_suggestion_keeps_a_chosen_corvette_or_frigate_of_its_size(self):
        w = self.world(frigate=True)
        for kind, tons, year, cal, belt, fd, suggested, kept in (
                (ff.FF, 5000, 1990, 5, 0, 0, 9, ff.KE),       # 1990 FF <= 6500t kept
                (ff.FF, 2000, 1937, 5, 0, 0, 9, 9),           # pre-1938 FF rejected
                (ff.FF, 5000, 1960, 5, 0, 0, 9, 9),           # 1960 FF > 4500t rejected
                (ff.FF, 8500, 2000, 6, 2, 0, 9, ff.KE),       # 2000 FF <= 8500t, 6"/1" kept
                (ff.FF, 9000, 2000, 5, 0, 0, 9, 9),           # over 2000 FF cap
                (ff.FF, 1000, 1990, 5, 0, 0, 9, 9),           # under FF min
                (ff.FF, 5000, 1990, 8, 0, 0, 9, 9),           # 8" guns rejected as FF
                (ff.FF, 5000, 1990, 5, 6, 0, 9, 9),           # 3" belt rejected as FF
                (ff.FF, 5000, 1990, 5, 0, 1, 9, 9),           # flight deck rejected as FF
                (ff.KE, 2000, 1940, 5, 0, 0, 9, ff.KE),       # 1940 KE <= 2500t kept
                (ff.KE, 4500, 1990, 5, 0, 0, 4, ff.KE),       # 1990 KE <= 4500t kept
                (ff.KE, 5000, 1990, 5, 0, 0, 4, 4),           # over KE cap
                (ff.KE, 3000, 1990, 16, 28, 0, 4, 4),         # 16"/14" belt rejected as KE
                (9, 2000, 1990, 5, 0, 0, 4, 4)):
            w.vm.mem_write(SHIP, bytes(0xA00)); w.put(SHIP+0x2C, tons); w.put(SHIP+ff.TYPE, kind, 1)
            w.put(SHIP+0x6D, cal); w.put(SHIP+0x40, belt); w.put(SHIP+0x9D9, fd, 1); w.put(STACK+0x200, year)
            w.run(0x5E22E4, 0x5E22E9, EAX=0x12345600 | suggested, ESI=SHIP, ECX=0x1111, EDX=0x2222)
            self.assertEqual((w.reg("EBX") & 0xFF, w.reg("ECX"), w.reg("EDX")), (kept, 0x1111, 0x2222),
                             (kind, tons, year, cal, belt, fd))
            self.assertEqual(bool(w.reg("EFLAGS") & 0x40), kept == 0x11)

    def test_frigate_strategic_bonuses_fs_upkeep_and_asw(self):
        w = self.world(frigate=True)
        cship = DATA + 0x15000
        # 1. ColonialTonnageValue epilogue (0x825C86): 1.5x for FF (15), unchanged for KE (10) & DD (9).
        for kind, raw_fs, expected in ((ff.FF, 4000, 6000), (ff.FF, 2501, 3752), (ff.KE, 4000, 4000), (9, 4000, 4000)):
            w.vm.mem_write(cship, bytes(0x40)); w.put(cship + 0x14, kind, 1)
            frame = STACK + 0x9000; w.put(frame - 4, raw_fs)
            sp = STACK + 0x8000
            # Stack pops: edi, esi, ebx, ecx, ecx, ebp, ret_ip
            w.vm.mem_write(sp, struct.pack("<7I", 1, 2, 3, 4, 5, 6, 0x300400))
            for name, val in dict(EBX=cship, EBP=frame, ESP=sp).items():
                w.vm.reg_write(globals()["UC_X86_REG_" + name], val)
            w.vm.emu_start(0x825C86, 0x300400, count=200)
            self.assertEqual((w.reg("EIP"), w.reg("EAX")), (0x300400, expected), ("FS", kind, raw_fs))
        # 2. GetShipMaintenanceCost epilogue (0x729F48): -25% for FF (15), unchanged for KE (10).
        for kind, raw_cost, expected in ((ff.FF, 400, 300), (ff.FF, 100, 75), (ff.KE, 400, 400), (9, 400, 400)):
            w.vm.mem_write(cship, bytes(0x40)); w.put(cship + 0x14, kind, 1)
            sp = STACK + 0x8000
            # Stack pops: ecx, edx, ebp, edi, esi, ebx, ret_ip
            w.vm.mem_write(sp, struct.pack("<7I", 1, 2, 3, 4, 5, 6, 0x300400))
            for name, val in dict(EBX=cship, ESI=raw_cost, ESP=sp).items():
                w.vm.reg_write(globals()["UC_X86_REG_" + name], val)
            w.vm.emu_start(0x729F48, 0x300400, count=200)
            self.assertEqual((w.reg("EIP"), w.reg("EAX")), (0x300400, expected), ("upkeep", kind, raw_cost))
        # 3. GetASWValue epilogue (0x813F87): +25% for FF (15), unchanged for KE (10) & DD (9).
        for kind, raw_asw, expected in ((ff.FF, 12, 15), (ff.FF, 20, 25), (ff.KE, 12, 12), (9, 12, 12)):
            w.vm.mem_write(SHIP, bytes(0xA00)); w.put(SHIP + ff.TYPE, kind, 1)
            sp = STACK + 0x8000
            # Stack pops: ebp, edi, esi, ebx, ret_ip
            w.vm.mem_write(sp, struct.pack("<5I", 1, 2, 3, 4, 0x300400))
            for name, val in dict(EBX=SHIP, ESI=raw_asw, ESP=sp).items():
                w.vm.reg_write(globals()["UC_X86_REG_" + name], val)
            w.vm.emu_start(0x813F87, 0x300400, count=200)
            self.assertEqual((w.reg("EIP"), w.reg("EAX")), (0x300400, expected), ("ASW", kind, raw_asw))

    def test_dd_to_ff_reclassification_clones_deduplicates_and_preserves_sisters(self):
        w = self.world(frigate=True)
        n = ff.NATIVE
        form = DATA + 0x16000
        lv = DATA + 0x16400
        lv_item = DATA + 0x16500
        popup = DATA + 0x16600
        popup_items = DATA + 0x16700
        main_obj = DATA + 0x16800
        nation = DATA + 0x16900
        designs_list = DATA + 0x16A00
        designs_items = DATA + 0x16B00
        orig_tship = DATA + 0x17000
        cship1 = DATA + 0x18000
        cship2 = DATA + 0x18100
        cship3 = DATA + 0x18200
        next_alloc = [DATA + 0x19000]
        next_str = [DATA + 0x1B000]
        next_id = [201]

        def alloc_wstr(text):
            a = next_str[0]
            raw = struct.pack("<HHiI", 1200, 2, -1, len(text)) + text.encode("utf-16-le") + b"\0\0"
            w.vm.mem_write(a, raw)
            next_str[0] = (a + len(raw) + 15) & ~15
            return a + 12

        def read_wstr(ptr):
            if not ptr: return ""
            return bytes(w.vm.mem_read(ptr, 2 * w.get(ptr - 4))).decode("utf-16-le")

        # Wire form, popup, main, nation, and original DD class "Fletcher" (DesignID=101)
        w.put(form + 0x594, lv)
        w.put(form + 0x3204, 0)  # player nation idx = 0
        w.put(popup + 0x44, popup_items)
        w.put(0x9F7A70, DATA + 0x16780); w.put(DATA + 0x16780, main_obj)
        w.put(nation + 0x119, designs_list)
        w.put(designs_list + 4, designs_items); w.put(designs_list + 8, 1)
        w.put(designs_items, orig_tship)
        w.vm.mem_write(orig_tship, bytes(0xA40))
        w.put(orig_tship, 0x935898)  # TShip VMT
        w.put(orig_tship + 0x04, alloc_wstr("Fletcher"))
        w.put(orig_tship + 0x18, 101)
        w.put(orig_tship + 0x2C, 2400)
        w.put(orig_tship + ff.TYPE, ff.DD, 1)

        def init_cship(addr, kind=ff.DD, tons=2400, nation_idx=0, build_mo=0, status=0, did=101):
            w.vm.mem_write(addr, bytes(0xC0))
            w.put(addr + 0x08, did); w.put(addr + 0x14, kind, 1); w.put(addr + 0x25, build_mo)
            w.put(addr + 0x2B, tons); w.put(addr + 0x61, nation_idx); w.put(addr + 0xAC, status, 1)

        for cs in (cship1, cship2, cship3):
            init_cship(cs)

        # Stubs for VCL menu, TList, TShip clone, UnicodeString helpers, and UI refresh
        events = dict(menu_added=[], enabled=[], visible=[], clones=0, refreshed=0)
        selected_ship = [cship1]

        def stub_lv_sel():
            if not selected_ship[0]: return 0
            w.put(lv_item + 0x28, selected_ship[0])
            return lv_item

        def stub_menu_create():
            m = next_alloc[0]; next_alloc[0] += 0x100
            return m

        def stub_tship_create():
            events["clones"] += 1
            t = next_alloc[0]; next_alloc[0] += 0xB00
            w.vm.mem_write(t, bytes(0xA40))
            return t

        def stub_tlist_add():
            lst, item = w.reg("EAX"), w.reg("EDX")
            cnt = w.get(lst + 8)
            w.put(w.get(lst + 4) + cnt * 4, item)
            w.put(lst + 8, cnt + 1)
            return cnt

        def stub_tship_copy():
            src, dst = w.reg("EAX"), w.reg("EDX")
            w.vm.mem_write(dst, bytes(w.vm.mem_read(src, 0xA40)))
            return 0

        def stub_next_id():
            val = next_id[0]; next_id[0] += 1
            return val

        def stub_cat3():
            dest, s1, s2 = w.reg("EAX"), w.reg("EDX"), w.reg("ECX")
            w.put(dest, alloc_wstr(read_wstr(s1) + read_wstr(s2)))
            return 0

        w.stubs[n["lv_selected"]] = stub_lv_sel
        w.stubs[n["menu_create"]] = stub_menu_create
        w.stubs[n["menu_caption"]] = lambda: events["menu_added"].append(read_wstr(w.reg("EDX"))) or 0
        w.stubs[n["menu_add"]] = lambda: 0
        w.stubs[n["menu_enabled"]] = lambda: events["enabled"].append(bool(w.reg("EDX") & 0xFF)) or 0
        w.stubs[n["menu_visible"]] = lambda: events["visible"].append(bool(w.reg("EDX") & 0xFF)) or 0
        w.stubs[n["get_nation"]] = lambda: nation
        w.stubs[n["get_design"]] = lambda: orig_tship if w.reg("EDX") == 101 else 0
        w.stubs[n["tship_create"]] = stub_tship_create
        w.stubs[n["tlist_add"]] = stub_tlist_add
        w.stubs[n["tship_copy"]] = stub_tship_copy
        w.stubs[n["next_design_id"]] = stub_next_id
        w.stubs[n["ustr_cat3"]] = stub_cat3
        w.stubs[n["ustr_asg"]] = lambda: w.put(w.reg("EAX"), w.reg("EDX")) or 0
        w.stubs[n["ustr_clr"]] = lambda: w.put(w.reg("EAX"), 0) or 0
        w.stubs[n["refresh_ships"]] = lambda: events.__setitem__("refreshed", events["refreshed"] + 1) or 0

        # 1. Eligibility checks via reclass_eligible (ALLOCATION + 0x1100)
        for year, kwargs, expect in (
                (1937, dict(), False),                    # pre-1938 rejected
                (1945, dict(kind=4), False),              # CL rejected
                (1945, dict(nation_idx=1), False),        # enemy DD rejected
                (1945, dict(build_mo=6), False),          # under construction rejected
                (1945, dict(status=9), False),            # sunk/scrapped rejected
                (1945, dict(tons=1400), False),           # too small
                (1945, dict(tons=13000), False),          # too large
                (1945, dict(status=0), True),             # active 2400t DD eligible
                (1945, dict(status=2), True)):            # mothballed 2400t DD eligible
            w.put(STACK + 0x200, year)
            init_cship(cship1, **kwargs)
            res = call(w, ALLOCATION + 0x1100, EAX=form)
            self.assertEqual(bool(res), expect, (year, kwargs))

        # 2. Popup creates menu item once and sets Enabled/Visible (native PopupShipPopup also updates its own captions)
        init_cship(cship1)
        w.put(STACK + 0x200, 1945)
        w.stubs[0x79D5FC] = lambda: 0  # helper inside native PopupShipPopup
        call(w, 0x75E48C, EAX=form, EDX=popup)
        call(w, 0x75E48C, EAX=form, EDX=popup)  # second popup must NOT duplicate menu item
        self.assertEqual(events["menu_added"].count(ff.RECLASS_CAPTION), 1)
        self.assertEqual((events["enabled"][0], events["visible"][0]), (True, True))

        # 3. Click on sister DD #1 -> clones "Fletcher (FF)" (DesignID=201), rebinds cship1, keeps orig & cship3 intact
        call(w, ALLOCATION + 0x1300, EAX=form, EDX=0)
        self.assertEqual((events["clones"], events["refreshed"], w.get(designs_list + 8)), (1, 1, 2))
        ff_tship = w.get(designs_items + 4)
        self.assertEqual((w.get(ff_tship + 0x18), w.get(ff_tship + ff.TYPE) & 0xFF, read_wstr(w.get(ff_tship + 4))),
                         (201, ff.FF, "Fletcher (FF)"))
        self.assertEqual((w.get(cship1 + 0x14) & 0xFF, w.get(cship1 + 0x08)), (ff.FF, 201))
        # Original DD class & untouched sister #3 stay untouched
        self.assertEqual((w.get(orig_tship + ff.TYPE) & 0xFF, read_wstr(w.get(orig_tship + 4))), (ff.DD, "Fletcher"))
        self.assertEqual((w.get(cship3 + 0x14) & 0xFF, w.get(cship3 + 0x08)), (ff.DD, 101))

        # 4. Click on sister DD #2 -> reuses existing "Fletcher (FF)" (DesignID=201), NO duplicate clone!
        selected_ship[0] = cship2
        call(w, ALLOCATION + 0x1300, EAX=form, EDX=0)
        self.assertEqual((events["clones"], events["refreshed"], w.get(designs_list + 8)), (1, 2, 2))
        self.assertEqual((w.get(cship2 + 0x14) & 0xFF, w.get(cship2 + 0x08)), (ff.FF, 201))


if __name__ == "__main__":
    unittest.main()
