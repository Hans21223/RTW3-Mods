"""Super-superfiring turrets: up to three B and three X turrets, shown as B, BB, BBB and X, XX, XXX.

A turret's position is one letter (turret +8h) that the game's rules read everywhere: bearing, arcs, weight,
raised status (B, V and X are raised), the 3D view. Where it is drawn is stored apart (+0Ah angle, +0Eh
distance). So BB and BBB are B turrets in every rule and in the save, a copy of B as the player sees it, and XX and
XXX copies of X; the adapter enforces full top-weight, capacity, barbette, tech-gate, and AI-adoption rules:
- The Add turret list (0x5B9208) offers "BB - Forward super-superfiring" after B while one B turret exists and
  "BBB - ..." while two do, and XX/XXX after X the same way, gated behind 5+ centreline turrets tech (0x263)
  and IsGunPosOKForShip (0x5E6210).
- Placement: the game puts a new turret on its position's default spot (0x83F41C). A BB/BBB/XX/XXX line moves it
  one or two turret spacings towards midships: the A-to-B spacing for BB, the Y-to-X one for XX.
- The main gun list labels the second and third B (X) in list order BB and BBB (XX and XXX).
- Weight (GetTurretWeight, 0x950C7D): superlinear barbette weight scaling (BB x1.28, BBB x1.55, XX x1.18, XXX x1.38
  of a plain turret, plus an extra 2*Guns+1 per tier).
- Topside Load (0x94A127 inside GetTopsideLoad's nested turret scorer): adds calibre-scaled extra topside load
  points for BB/XX and a 2.5x steep 4th-deck penalty for BBB/XXX, with explicit breakdown labels via @UStrCat.
- Topside Capacity (0x94C597 inside GetTopsidePoints): mirrors vanilla V's stability loss with -5% (-3% for <=6")
  per BB/XX and -10% (-6% for <=6") per BBB/XXX.
- Crowding (0x94897A): big ships allow one more centreline mount per full 15,000 t above 10,000 t, up to 12.
- AI Ship-Design Adoption (0x7B6AAD inside AIDesignShip): allows AI CL/CA/BC/BB designs meeting era, hull, tech,
  and crowding gates to adopt rank-1 BB/XX with ~25-40% fleet variety, RecomputeValues verification, and atomic
  rollback if WeightLeft < 0 or TopsideLoad > 95% TopsidePoints.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct
import time

import ai_runtime
import live_cheats as live
import week_display as memory
import weekly_runtime as rt
from hull_rules import patch

REPORT = Path(__file__).with_name("super_superfiring_report.json")
ADAPTER_VERSION = 7
ALLOC_SIZE = 0x3000
BASE = 0x301000
LETTERS = {"B": ("A", "Forward super-superfiring"), "X": ("Y", "Aft super-superfiring")}   # copy: (spacing from, name)
NATIVE = dict(
    add_item=(0x5B8DD0, "558bec51538955fc"),
    name=(0x91C5D8, "538bda0fb7c083c0"),
    location=(0x83F41C, "558bec83c4f05356"),
    assign=(0x30BCCC, "85d27426837af800"),
    limit=(0x948BE0, "8b402c3d59020000"),          # centreline mounts allowed, by displacement
    ustr_cat=(0x30C63C, "85d274508b0885c9"),       # @UStrCat(var s: UnicodeString; const add: UnicodeString)
    has_research=(0x729FA4, "53565783c4f4c604"),   # HasResearchId(nation, id) -> al
    pos_ok=(0x5E6210, "558bec6a005333c9"),         # IsGunPosOKForShip(designer, pos) -> al
    adjust_ai=(0x77F2F4, "558bec6a006a006a"),      # AdjustAIDesignWeights(campaign, design, nation)
    recompute=(0x9395F8, "538bd833c089839c"),      # TShipDesign.RecomputeValues(design)
    topside_load_fn=(0x94A5F0, "558becb932000000"),
    topside_points_fn=(0x94C498, "535657518bf08b4e"),
    is_nelrich=(0x94F5F4, "538bd88b839a0000"),
    add_turret=(0x94EB08, "535683c4f88bf28b"),
    turret_create=(0x309A98, "84d2740883c4f0e8"),
    list_delete=(0x3B6BE4, "5356578bf28bd885"),
    obj_free=(0x309AC8, "85c07407b2018b08"),
    random=(0x307834, "50ff15"),                   # push eax; call dword ptr [0x9EC040+delta]; pop edx; mul edx; mov eax, edx; ret
    is_cl_turret=(0x950FE0, "0fb7400883c0bf66"),
    is_cl_torp1=(0x952694, "0fb74008663dff00"),
    is_cl_torp2=(0x95270C, "0fb740086683e830"),
    orig_turret=(0x94934C, "53565755518bea8bf8"),  # GetOrigTurret(design, pos) -> TTurret* (searches design+0xB67)
)
DESIGNER_LOAD = (0x5B8DF6, "a1", "8b00")           # AddPositionItem: mov eax, [designer variable]; mov eax, [eax]
TURRET_CLASS_LOAD = (0x5CC9C1, "a1", "e8")         # bnAddTurretClick: mov eax, [TTurret class]; call TObject.Create
SITES = (   # (name, site, context start, context bytes): the hooked instruction is inside the checked context
    ("list_B", 0x5B92CC, 0x5B92C7, "8b55e48bc3e8fffaffff"),           # AddPositionItem(dialog, "B - ...")
    ("list_X", 0x5B958E, 0x5B9586, "8b955cffffff8bc3e83df8ffff"),     # AddPositionItem(dialog, "X - ...")
    ("place", 0x5CCA32, 0x5CCA2D, "e8ea2927008b45e889430a8b45ec89430e"),   # new turret's default spot stored
    ("label", 0x5CCC27, 0x5CCC20, "8d55ec0fb74308e8acf93400"),       # main gun list: name of the position
    ("weight", 0x950C7D, 0x950C7A, "89431766837b0856752c"),          # GetTurretWeight past its B and X terms
    ("crowd", 0x94897A, 0x948978, "8bc3e8610200008944240c"),         # CheckCentrelineMounts: its limit
    ("topside_load", 0x94A127, 0x94A11F, "e818259cff8b45088b4508ff70e0"),  # GetTopsideLoad nested turret scorer
    ("topside_cap", 0x94C597, 0x94C595, "8bd8891c24db0424db2d"),           # GetTopsidePoints after V -10% check
    ("ai_adopt", 0x7B6AAD, 0x7B6AA6, "8bc88b55e88bc7e84288fcff8b45"),      # AIDesignShip: 1st AdjustAIDesignWeights
    ("rebuild_diff_hi", 0x5E3C3F, 0x5E3C35, "0fb757088b866c0e0000e8085736008945f0"),   # rebuild diff-cal (>6"/10")
    ("rebuild_diff_lo", 0x5E3D82, 0x5E3D78, "0fb757088b866c0e0000e8c55536008945f0"),   # rebuild diff-cal (<=6"/10")
    ("rebuild_same", 0x5E3F29, 0x5E3F1F, "0fb757088b866c0e0000e81e5436008945f0"),      # rebuild same-calibre
    ("rebuild_changed", 0x94939C, 0x949396, "0fb756088bc3e8abffffff85c0"),             # IsTurretChanged
    ("list_mB1", 0x5BA147, 0x5BA142, "8b55f48bc6e884ecffff"),                          # missile dialog: B (branch 1)
    ("list_mX1", 0x5BA22B, 0x5BA226, "8b55c48bc6e8a0ebffff"),                          # missile dialog: X (branch 1)
    ("list_mB2", 0x5BA33A, 0x5BA335, "8b558c8bc6e891eaffff"),                          # missile dialog: B (branch 2)
    ("list_mX2", 0x5BA61C, 0x5BA614, "8b9514ffffff8bc6e8afe7ffff"),                    # missile dialog: X (branch 2)
    ("place_m", 0x5EEB98, 0x5EEB93, "e8840825008b45fc8b55e88950138b55ec895017"),       # bnAddMissileClick spot store
    ("label_m", 0x5EE845, 0x5EE83E, "8d55ec0fb74308e88edd3200"),                       # RefreshMissileList pos name
)
REPLACED = dict(list_B=5, list_X=5, place=12, label=5, weight=5, crowd=5, topside_load=6, topside_cap=6, ai_adopt=5,
                rebuild_diff_hi=5, rebuild_diff_lo=5, rebuild_same=5, rebuild_changed=5,
                list_mB1=5, list_mX1=5, list_mB2=5, list_mX2=5, place_m=15, label_m=5)
JUMPS = ("place", "weight", "topside_load", "topside_cap", "place_m")  # replaced by a jump; the rest are calls

# Designer / TShipDesign / TTurret field offsets
DESIGN, NATION = 0xE6C, 0xC63                                        # TfmShipDesigner fields
TONS, CALIBRE, GUNS_DP, TURRETS, TORPS = 0x2C, 0x6D, 0x85, 0x9A, 0x9E
SHIP_TYPE, WEIGHT_LEFT, DESIGN_YEAR, ORIG_TURRETS = 0x9D3, 0xB20, 0xB28, 0xB67
ITEMS, POSITIONS = 0x2D8, 0x44C                                      # TdlgAddTurret.lbPosition
GUNS, CODE, ANGLE, DISTANCE, WEIGHT = 4, 8, 0xA, 0xE, 0x17          # TTurret fields
MOUNT_DISTANCE = 0x17                                                # TTorpedoMount.LocationDistance

# Research IDs
TECH_FIVE_CL = 0x263                                                 # 5+ centreline turrets
TECH_POS_B, TECH_POS_X = 0x261, 0x25E                                # B and X superimposed turrets
TECH_CA_SUPER = 0x266                                                # CA superimposed turrets
TECH_CL_B, TECH_CL_X = 0x32D, 0x329                                  # CL superimposed forward / aft

# Barbette weight scaling: native B = 1.10x (110/100), X = 1.05x (105/100)
# Superlinear targets: BB = 1.28x, BBB = 1.55x, XX = 1.18x, XXX = 1.38x (+ 2*Guns+1 per extra tier)
BARBETTE_SCALE = {"B": (110, 128, 155), "X": (105, 118, 138)}

# Crowding limit scaling
CROWD_FROM, CROWD_STEP, CROWD_MAX = 10000, 15000, 12

# Topside load calibre tiers (max_calibre, tier_points) and capacity penalty percentages
TOPSIDE_CAL_TIERS = ((5, 1), (6, 2), (9, 4), (13, 6), (16, 8), (None, 10))
CAP_STEP_LIGHT, CAP_STEP_HEAVY, CAP_MAX_PENALTY = 3, 5, 50

# AI adoption gates
MIDSHIPS_MIN_DIST = 400
AI_TOPSIDE_PCT = 95                                                  # require Load * 100 <= Cap * 95
AI_CANDIDATES = (
    ("B", "A", TECH_POS_B, TECH_CL_B),
    ("X", "Y", TECH_POS_X, TECH_CL_X),
)


def discover(blob, text_base):
    delta = text_base-BASE
    def at(address, size): return blob[address-BASE:address-BASE+size]
    if rt.method_address(blob, text_base, "bnAddTurretClick") != 0x5CC938+delta:
        raise ValueError("Super-superfiring refuses a changed ship designer (Add turret).")
    for name, (address, prologue) in NATIVE.items():
        if at(address, len(prologue)//2).hex() != prologue:
            raise ValueError("Super-superfiring refuses changed native code: "+name)
    if (struct.unpack_from("<I", blob, 0x307837-BASE)[0] != 0x9EC040+delta
            or at(0x30783B, 6).hex() != "5af7e289d0c3"):
        raise ValueError("Super-superfiring refuses changed native code: random")
    for name, site, start, context in SITES:
        if at(start, len(context)//2).hex() != context:
            raise ValueError("Super-superfiring refuses changed native code: "+name)
    load, opcode, after = DESIGNER_LOAD
    if at(load, 1).hex() != opcode or at(load+5, 2).hex() != after:
        raise ValueError("Super-superfiring refuses changed native code: designer variable")
    tload, topcode, tafter = TURRET_CLASS_LOAD
    if at(tload, 1).hex() != topcode or at(tload+5, 1).hex() != tafter:
        raise ValueError("Super-superfiring refuses changed native code: turret class")
    info = {name: address+delta for name, (address, _) in NATIVE.items()}
    info["designer"] = struct.unpack_from("<I", blob, load-BASE+1)[0]
    info["turret_class"] = struct.unpack_from("<I", blob, tload-BASE+1)[0]
    info["sites"] = {name: site+delta for name, site, _, _ in SITES}
    info["originals"] = {name: at(site, REPLACED[name]).hex() for name, site, _, _ in SITES}
    return info


def delphi_string(value):
    return struct.pack("<HHiI", 1200, 2, -1, len(value)) + value.encode("utf-16-le") + b"\0\0"


def literals(address):
    """The texts at address: ({key: text pointer}, bytes)."""
    texts = {}
    for letter, (_, name) in LETTERS.items():
        for count in (2, 3):
            texts[("line", letter, count)] = f"{letter*count} - {name}"
            texts[("label", letter, count)] = letter*count
            texts[("topside", letter, count)] = f" ({letter*count} super-superfiring)"
        texts[("name", letter)] = name
    data, pointers = bytearray(), {}
    for key, text in texts.items():
        pointers[key] = address+len(data)+12
        data += delphi_string(text)
        data += bytes(-len(data) % 4)
    return pointers, bytes(data)


def count_turrets(c, info, letter, stop_at=None, include_torps=False, stop_in_torps=False):
    """EDX := the design's mounts with letter (before the object in stop_at, when given).
    When include_torps=True, counts across both Turrets (+0x9A) and TorpedomountList (+0x9E) so a missile
    launcher at B causes a gun turret (or second missile launcher) at B to stay BB instead of demoting to B.
    Uses EAX, ECX, ESI, EDI."""
    tag = f"{letter}_{int(bool(stop_at))}_{int(include_torps)}_{int(stop_in_torps)}"
    c.emit(b"\xa1"); c.u32(info["designer"]); c.emit(b"\x8b\x00\x8b\x80"); c.u32(DESIGN)
    c.emit(b"\x33\xd2")                                                # EDX = 0
    if include_torps:
        c.emit(b"\x50")                                                # push design
    lists = ((TURRETS, stop_at if not stop_in_torps else None),
             (TORPS, stop_at if stop_in_torps else None)) if include_torps else ((TURRETS, stop_at),)
    for idx, (list_off, stop_reg) in enumerate(lists):
        loop_lbl, next_lbl = f"cnt_{tag}_{idx}", f"cnt_end_{tag}_{idx}"
        if include_torps:
            c.emit(b"\x8b\x04\x24")                                    # mov eax, [esp] (design)
        c.emit(b"\x8b\x80"); c.u32(list_off)
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", next_lbl)
        c.emit(b"\x8b\x48\x08\x8b\x70\x04\x33\xff")                    # ECX count, ESI items, EDI=0
        c.mark(loop_lbl)
        c.emit(b"\x3b\xf9"); c.branch(b"\x0f\x8d", next_lbl); c.emit(b"\x8b\x04\xbe\x47")
        if stop_reg:
            c.emit(b"\x3b" + stop_reg); c.branch(b"\x0f\x84", next_lbl)
        c.emit(b"\x66\x83\x78" + bytes([CODE, ord(letter)])); c.branch(b"\x0f\x85", loop_lbl); c.emit(b"\x42")
        c.branch(b"\xe9", loop_lbl)
        c.mark(next_lbl)
    if include_torps:
        c.emit(b"\x58")                                                # pop design


def list_thunk(address, info, letter, texts):
    """Replaces AddPositionItem(EAX dialog, EDX line) for letter: the native line, then BB/BBB (XX/XXX) when
    the nation has 5+ centreline turrets (0x263) and IsGunPosOKForShip permits letter.
    Counts both gun turrets and missile/torpedo mounts so a missile at B enables offering BB."""
    from campaign_security import Code
    c = Code(address)
    c.emit(b"\x50"); c.branch(b"\xe8", info["add_item"]); c.emit(b"\x58\x60\x8b\xd8")   # EBX dialog
    # Gate 1: HasResearchId(designer.nation, 0x263)
    c.emit(b"\xa1"); c.u32(info["designer"]); c.emit(b"\x8b\x00\x85\xc0"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\x8b\xf0")                                                                 # ESI = designer
    c.emit(b"\x8b\x86"); c.u32(NATION); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\xba"); c.u32(TECH_FIVE_CL); c.branch(b"\xe8", info["has_research"])
    c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", "done")
    # Gate 2: IsGunPosOKForShip(designer, ord(letter))
    c.emit(b"\x8b\xc6\xba"); c.u32(ord(letter)); c.branch(b"\xe8", info["pos_ok"])
    c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", "done")
    count_turrets(c, info, letter, include_torps=True)
    for count in (2, 3):
        c.emit(b"\x83\xfa"+bytes([count-1])); c.branch(b"\x0f\x85", f"not{count}")
        c.emit(b"\xba"); c.u32(texts[("line", letter, count)]); c.branch(b"\xe9", "add")
        c.mark(f"not{count}")
    c.branch(b"\xe9", "done")
    c.mark("add"); c.emit(b"\x8b\x83"); c.u32(POSITIONS); c.emit(b"\x8b\x80"); c.u32(ITEMS)
    c.emit(b"\x8b\x08\xff\x51\x3c")                                                    # Items.Add(EDX)
    c.mark("done"); c.emit(b"\x61\xc3")
    return c.finish()


def place_thunk(address, info, back):
    """bnAddTurretClick (ESI designer, EBX the new turret, [EBP-10h] its line, [EBP-18h] its default spot):
    stores the spot, then a BB/BBB/XX/XXX line moves it one or two spacings towards midships."""
    from campaign_security import Code
    c = Code(address)
    c.emit(bytes.fromhex("8b45e889430a8b45ec89430e60"))             # the replaced stores; pushad
    c.emit(b"\x8b\x45\xf0\x85\xc0"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\x0f\xb7\x08\x66\x3b\x48\x02"); c.branch(b"\x0f\x85", "done")   # "BB..." / "XX..."
    c.emit(b"\xbf\x01\x00\x00\x00\x66\x3b\x48\x04"); c.branch(b"\x0f\x85", "steps"); c.emit(b"\x47")   # EDI steps
    c.mark("steps")
    for letter, (spacing, _) in LETTERS.items():
        c.emit(b"\xba"); c.u32(ord(spacing)); c.emit(b"\x83\xf9"+bytes([ord(letter)])); c.branch(b"\x0f\x84", "spot")
    c.branch(b"\xe9", "done")
    c.mark("spot")                                                     # the spacing letter's own default spot
    c.emit(b"\x83\xec\x08\x8b\xc4\x6a\x01\x50\x8b\x4b"+bytes([GUNS])+b"\x8b\x86"); c.u32(DESIGN)
    c.branch(b"\xe8", info["location"])
    c.emit(b"\x8b\x44\x24\x04\x83\xc4\x08\x8b\x4b"+bytes([DISTANCE]))   # EAX its distance, ECX ours
    c.emit(b"\x2b\xc1\x0f\xaf\xc7\x2b\xc8\x83\xf9\x01"); c.branch(b"\x0f\x8d", "keep")
    c.emit(b"\xb9\x01\x00\x00\x00")                                    # never 0: 0 asks for a default spot
    c.mark("keep"); c.emit(b"\x89\x4b"+bytes([DISTANCE]))
    c.mark("done"); c.emit(b"\x61"); c.branch(b"\xe9", back)
    return c.finish()


def rank_by_distance(c, info, letter, is_missile):
    """EDX := 0-based rank (0=B/X, 1=BB/XX, 2=BBB/XXX) of EBX across both Turrets (+0x9A) and
    TorpedomountList (+0x9E), ordered by LocationDistance descending (bow/stern -> midships), with
    tie-break: guns before missiles, and earlier list index within the same list. Preserves EBX, EBP."""
    tag = f"{letter}_{int(is_missile)}"
    my_dist_off = MOUNT_DISTANCE if is_missile else DISTANCE
    c.emit(b"\x6a\x00")                                                # [esp+8] = seen_self = 0
    c.emit(b"\xff\x73" + bytes([my_dist_off]))                         # [esp+4] = my_dist
    c.emit(b"\xa1"); c.u32(info["designer"]); c.emit(b"\x8b\x00\x8b\x80"); c.u32(DESIGN)
    c.emit(b"\x50\x33\xd2")                                            # [esp+0] = design; EDX = 0
    passes = ((TURRETS, DISTANCE, "ge"), (TORPS, MOUNT_DISTANCE, "self")) if is_missile else (
             (TURRETS, DISTANCE, "self"), (TORPS, MOUNT_DISTANCE, "gt"))
    for idx, (list_off, dist_off, mode) in enumerate(passes):
        loop_lbl, end_lbl = f"rk_{tag}_{idx}", f"rke_{tag}_{idx}"
        chk_lbl, inc_lbl = f"rkc_{tag}_{idx}", f"rki_{tag}_{idx}"
        c.emit(b"\x8b\x04\x24\x8b\x80"); c.u32(list_off)
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", end_lbl)
        c.emit(b"\x8b\x48\x08\x8b\x70\x04\x33\xff")                    # ECX=count, ESI=items, EDI=0
        c.mark(loop_lbl)
        c.emit(b"\x3b\xf9"); c.branch(b"\x0f\x8d", end_lbl)
        c.emit(b"\x8b\x04\xbe\x47")                                    # EAX = items[EDI++]
        if mode == "self":
            c.emit(b"\x3b\xc3"); c.branch(b"\x0f\x85", chk_lbl)
            c.emit(b"\xc7\x44\x24\x08\x01\x00\x00\x00"); c.branch(b"\xe9", loop_lbl)
            c.mark(chk_lbl)
        c.emit(b"\x66\x83\x78" + bytes([CODE, ord(letter)])); c.branch(b"\x0f\x85", loop_lbl)
        c.emit(b"\x8b\x40" + bytes([dist_off]) + b"\x3b\x44\x24\x04")  # cmp other_dist, my_dist
        if mode == "gt":
            c.branch(b"\x0f\x8e", loop_lbl)
        elif mode == "ge":
            c.branch(b"\x0f\x8c", loop_lbl)
        else:
            c.branch(b"\x0f\x8f", inc_lbl)
            c.branch(b"\x0f\x8c", loop_lbl)
            c.emit(b"\x83\x7c\x24\x08\x00"); c.branch(b"\x0f\x85", loop_lbl)
            c.mark(inc_lbl)
        c.emit(b"\x42"); c.branch(b"\xe9", loop_lbl)
        c.mark(end_lbl)
    c.emit(b"\x83\xc4\x0c")                                            # add esp, 12


def label_thunk(address, info, texts):
    """Replaces the main gun list's name call (EAX letter, EDX name variable, EBX turret; the letter's text pushed
    at [ESP+4] for the caption): ranks B/X by LocationDistance across guns and missiles."""
    from campaign_security import Code
    c = Code(address)
    c.branch(b"\xe8", info["name"]); c.emit(b"\x60\x0f\xb7\x4b"+bytes([CODE]))
    for letter in LETTERS:
        c.emit(b"\x83\xf9"+bytes([ord(letter)])); c.branch(b"\x0f\x84", "rank_"+letter)
    c.branch(b"\xe9", "done")
    for letter in LETTERS:
        c.mark("rank_"+letter)
        rank_by_distance(c, info, letter, is_missile=False)
        c.emit(b"\x83\xfa\x01"); c.branch(b"\x0f\x8c", "done")
        c.emit(b"\xb8"); c.u32(texts[("label", letter, 2)]); c.branch(b"\x0f\x84", "second_"+letter)
        c.emit(b"\xb8"); c.u32(texts[("label", letter, 3)])
        c.mark("second_"+letter); c.emit(b"\x89\x44\x24\x28\xba"); c.u32(texts[("name", letter)])
        c.branch(b"\xe9", "named")
    c.mark("named"); c.emit(b"\x8d\x45\xec"); c.branch(b"\xe8", info["assign"])  # the name variable [EBP-14h]
    c.mark("done"); c.emit(b"\x61\xc3")
    return c.finish()


def weight_thunk(address, back):
    """GetTurretWeight (EBX turret, EDI design, [EBX+17h] its weight with the native B or X factor + 2*Guns+1):
    applies superlinear barbette scaling (BB 1.28x, BBB 1.55x, XX 1.18x, XXX 1.38x) plus 2*Guns+1 per extra tier,
    then runs the replaced 'cmp word ptr [ebx+8], \"V\"'."""
    from campaign_security import Code
    c = Code(address)
    c.emit(b"\x60\x0f\xb7\x4b"+bytes([CODE]))                          # ECX = turret.pos
    for letter in BARBETTE_SCALE:
        c.emit(b"\x83\xf9"+bytes([ord(letter)])); c.branch(b"\x0f\x84", "count")
    c.branch(b"\xe9", "done")
    c.mark("count"); c.emit(b"\x8b\x87"); c.u32(TURRETS); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\x8b\x68\x08\x8b\x70\x04\x33\xd2\x33\xff")                 # EBP count, ESI items, EDX rank, EDI idx
    c.mark("next"); c.emit(b"\x3b\xfd"); c.branch(b"\x0f\x8d", "done")  # not in list: keep native
    c.emit(b"\x8b\x04\xbe\x47\x3b\xc3"); c.branch(b"\x0f\x84", "found")
    c.emit(b"\x66\x39\x48"+bytes([CODE])); c.branch(b"\x0f\x85", "next"); c.emit(b"\x42"); c.branch(b"\xe9", "next")
    c.mark("found"); c.emit(b"\x85\xd2"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\x83\xfa\x02"); c.branch(b"\x0f\x8e", "capped"); c.emit(b"\xba\x02\x00\x00\x00")
    c.mark("capped")
    # EDI = flat = 2*Guns + 1; EAX = scaled = max(0, [EBX+WEIGHT] - flat)
    c.emit(b"\x8b\x7b"+bytes([GUNS])+b"\x8d\x7c\x3f\x01")              # mov edi, [ebx+4]; lea edi, [edi+edi+1]
    c.emit(b"\x8b\x43"+bytes([WEIGHT])+b"\x2b\xc7")                    # mov eax, [ebx+0x17]; sub eax, edi
    c.branch(b"\x0f\x89", "scaled_ok"); c.emit(b"\x33\xc0")
    c.mark("scaled_ok")
    # Pick (ESI=num, EBP=den) from BARBETTE_SCALE[letter]
    den_b, num_bb, num_bbb = BARBETTE_SCALE["B"]
    den_x, num_xx, num_xxx = BARBETTE_SCALE["X"]
    c.emit(b"\x83\xf9"+bytes([ord("B")])); c.branch(b"\x0f\x85", "is_x")
    c.emit(b"\xbd"); c.u32(den_b)
    c.emit(b"\xbe"); c.u32(num_bb); c.emit(b"\x83\xfa\x01"); c.branch(b"\x0f\x84", "scale")
    c.emit(b"\xbe"); c.u32(num_bbb); c.branch(b"\xe9", "scale")
    c.mark("is_x")
    c.emit(b"\xbd"); c.u32(den_x)
    c.emit(b"\xbe"); c.u32(num_xx); c.emit(b"\x83\xfa\x01"); c.branch(b"\x0f\x84", "scale")
    c.emit(b"\xbe"); c.u32(num_xxx)
    c.mark("scale")
    # Save rank (EDX), compute (scaled * num + den//2) // den + (rank + 1) * flat
    c.emit(b"\x52")                                                    # push edx (rank)
    c.emit(b"\x0f\xaf\xc6")                                            # imul eax, esi
    c.emit(b"\x8b\xcd\xd1\xe9\x03\xc1")                                # mov ecx, ebp; shr ecx, 1; add eax, ecx
    c.emit(b"\x99\xf7\xfd")                                            # cdq; idiv ebp
    c.emit(b"\x59\x41\x0f\xaf\xcf\x03\xc1")                            # pop ecx; inc ecx; imul ecx, edi; add eax, ecx
    c.emit(b"\x89\x43"+bytes([WEIGHT]))                                # mov [ebx+0x17], eax
    c.mark("done"); c.emit(b"\x61\x66\x83\x7b"+bytes([CODE, ord("V")])); c.branch(b"\xe9", back)
    return c.finish()


def crowd_thunk(address, info):
    """Replaces CheckCentrelineMounts' call limit(EAX design): one more centreline mount for every full CROWD_STEP
    tons above CROWD_FROM, up to CROWD_MAX."""
    from campaign_security import Code
    c = Code(address)
    c.emit(b"\x50"); c.branch(b"\xe8", info["limit"]); c.emit(b"\x59\x8b\x49"+bytes([TONS])+b"\x81\xe9"); c.u32(CROWD_FROM)
    c.branch(b"\x0f\x8c", "done")
    c.emit(b"\x50\x8b\xc1\x33\xd2\xb9"); c.u32(CROWD_STEP); c.emit(b"\xf7\xf1\x8b\xc8\x58\x03\xc1\x83\xf8"+bytes([CROWD_MAX]))
    c.branch(b"\x0f\x8e", "done"); c.emit(b"\xb8"); c.u32(CROWD_MAX)
    c.mark("done"); c.emit(b"\xc3")
    return c.finish()


def topside_load_thunk(address, info, texts, back):
    """Hooks 0x94A127 inside GetTopsideLoad's nested turret scorer (0x94A010).
    For BB/XX (rank 1): adds base_pts + cal_tier to [EBP_parent-8].
    For BBB/XXX (rank 2): adds Round(2.5 * rank1_extra) = (5*rank1_extra + 1)//2.
    Appends explicit breakdown label to [EBP_parent-0x20] via @UStrCat."""
    from campaign_security import Code
    c = Code(address)
    c.emit(b"\x60")                                                    # pushad
    c.emit(b"\x8b\x6d\x08")                                            # mov ebp, [ebp+8] (EBP_parent)
    c.emit(b"\x8b\x5d\xe8\x85\xdb"); c.branch(b"\x0f\x84", "done")     # EBX = turret
    c.emit(b"\x0f\xb7\x4b"+bytes([CODE]))                              # ECX = turret.pos
    for letter in LETTERS:
        c.emit(b"\x83\xf9"+bytes([ord(letter)])); c.branch(b"\x0f\x84", "check_design")
    c.branch(b"\xe9", "done")
    c.mark("check_design")
    c.emit(b"\x8b\x7d\xfc\x85\xff"); c.branch(b"\x0f\x84", "done")     # EDI = design
    c.emit(b"\x8b\x87"); c.u32(TURRETS); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")
    # Count preceding turrets with same CODE before EBX
    c.emit(b"\x57\x51")                                                # push edi (design); push ecx (letter)
    c.emit(b"\x8b\x78\x08\x8b\x70\x04\x33\xd2\x33\xc9")                # EDI=count, ESI=items, EDX=rank, ECX=idx
    c.mark("next")
    c.emit(b"\x3b\xcf"); c.branch(b"\x0f\x8d", "pop_done")
    c.emit(b"\x8b\x04\x8e\x41")                                        # mov eax, [esi+ecx*4]; inc ecx
    c.emit(b"\x3b\xc3"); c.branch(b"\x0f\x84", "found")
    c.emit(b"\x0f\xb7\x40"+bytes([CODE])+b"\x3b\x04\x24")              # movzx eax, word [eax+8]; cmp eax, [esp]
    c.branch(b"\x0f\x85", "next")
    c.emit(b"\x42"); c.branch(b"\xe9", "next")                         # inc edx
    c.mark("pop_done")
    c.emit(b"\x59\x5f"); c.branch(b"\xe9", "done")
    c.mark("found")
    c.emit(b"\x59\x5f")                                                # pop ecx (letter); pop edi (design)
    c.emit(b"\x85\xd2"); c.branch(b"\x0f\x84", "done")                 # rank == 0: native B/X
    c.emit(b"\x83\xfa\x02"); c.branch(b"\x0f\x8e", "rank_ok")
    c.emit(b"\xba\x02\x00\x00\x00")
    c.mark("rank_ok")
    # Calibre tier -> ESI
    c.emit(b"\x8b\x47"+bytes([CALIBRE]))                               # mov eax, [edi+0x6d]
    for idx, (max_cal, pts) in enumerate(TOPSIDE_CAL_TIERS):
        c.emit(b"\xbe"); c.u32(pts)
        if max_cal is not None:
            c.emit(b"\x83\xf8"+bytes([max_cal])); c.branch(b"\x0f\x8e", "cal_done")
    c.mark("cal_done")
    c.emit(b"\x8b\x45\xf8\x03\xc6")                                    # EAX = base_pts + cal_tier (rank1_extra)
    c.emit(b"\x83\xfa\x01"); c.branch(b"\x0f\x84", "add_extra")
    c.emit(b"\x8d\x44\x80\x01\xd1\xf8")                                # (5 * rank1_extra + 1) >> 1
    c.mark("add_extra")
    c.emit(b"\x01\x45\xf8")                                            # [EBP_parent - 8] += extra
    # Append explicit label via @UStrCat(EAX = EBP_parent - 0x20, EDX = label_ptr)
    c.emit(b"\x83\xf9"+bytes([ord("B")])); c.branch(b"\x0f\x85", "lbl_x")
    c.emit(b"\x83\xfa\x01"); c.branch(b"\x0f\x85", "lbl_bbb")
    c.emit(b"\xba"); c.u32(texts[("topside", "B", 2)]); c.branch(b"\xe9", "do_cat")
    c.mark("lbl_bbb")
    c.emit(b"\xba"); c.u32(texts[("topside", "B", 3)]); c.branch(b"\xe9", "do_cat")
    c.mark("lbl_x")
    c.emit(b"\x83\xfa\x01"); c.branch(b"\x0f\x85", "lbl_xxx")
    c.emit(b"\xba"); c.u32(texts[("topside", "X", 2)]); c.branch(b"\xe9", "do_cat")
    c.mark("lbl_xxx")
    c.emit(b"\xba"); c.u32(texts[("topside", "X", 3)])
    c.mark("do_cat")
    c.emit(b"\x8d\x45\xe0"); c.branch(b"\xe8", info["ustr_cat"])
    c.mark("done")
    c.emit(b"\x61")                                                    # popad
    c.emit(bytes.fromhex("8b4508ff70e0"))                              # replaced: mov eax, [ebp+8]; push [eax-0x20]
    c.branch(b"\xe9", back)
    return c.finish()


def topside_cap_thunk(address, back):
    """Hooks 0x94C597 inside GetTopsidePoints (ESI design, EBX capacity) right after native V's -10% check.
    Reduces capacity by 5% (3% for <=6") per BB/XX and 10% (6% for <=6") per BBB/XXX, capped at 50%."""
    from campaign_security import Code
    c = Code(address)
    c.emit(b"\x60")                                                    # pushad (EBX is at [esp+0x10])
    c.emit(b"\x85\xdb"); c.branch(b"\x0f\x8e", "done")                 # cap <= 0
    c.emit(b"\x8b\x86"); c.u32(TURRETS); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\x8b\x48\x08\x8b\x78\x04\x33\xd2\x33\xed")                # ECX=count, EDI=items, EDX=nB, EBP=nX
    c.mark("next")
    c.emit(b"\x85\xc9"); c.branch(b"\x0f\x8e", "counted")
    c.emit(b"\x49\x8b\x04\x8f")                                        # dec ecx; mov eax, [edi+ecx*4]
    c.emit(b"\x66\x83\x78"+bytes([CODE, ord("B")])); c.branch(b"\x0f\x85", "chk_x")
    c.emit(b"\x42"); c.branch(b"\xe9", "next")
    c.mark("chk_x")
    c.emit(b"\x66\x83\x78"+bytes([CODE, ord("X")])); c.branch(b"\x0f\x85", "next")
    c.emit(b"\x45"); c.branch(b"\xe9", "next")
    c.mark("counted")
    c.emit(b"\x33\xc0")                                                # EAX = penalty units
    c.emit(b"\x83\xfa\x02"); c.branch(b"\x0f\x8c", "b_done")
    c.emit(b"\x40\x83\xfa\x03"); c.branch(b"\x0f\x8c", "b_done"); c.emit(b"\x83\xc0\x02")
    c.mark("b_done")
    c.emit(b"\x83\xfd\x02"); c.branch(b"\x0f\x8c", "x_done")
    c.emit(b"\x40\x83\xfd\x03"); c.branch(b"\x0f\x8c", "x_done"); c.emit(b"\x83\xc0\x02")
    c.mark("x_done")
    c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\xb9"); c.u32(CAP_STEP_LIGHT)
    c.emit(b"\x83\x7e"+bytes([CALIBRE, 6])); c.branch(b"\x0f\x8e", "step_ok")
    c.emit(b"\xb9"); c.u32(CAP_STEP_HEAVY)
    c.mark("step_ok")
    c.emit(b"\x0f\xaf\xc1\x83\xf8"+bytes([CAP_MAX_PENALTY])); c.branch(b"\x0f\x8e", "pct_ok")
    c.emit(b"\xb8"); c.u32(CAP_MAX_PENALTY)
    c.mark("pct_ok")
    c.emit(b"\xb9\x64\x00\x00\x00\x2b\xc8")                            # ECX = 100 - pct
    c.emit(b"\x8b\xc3\x0f\xaf\xc1\x83\xc0\x32\x99")                    # EAX = cap * (100 - pct) + 50; cdq
    c.emit(b"\xb9\x64\x00\x00\x00\xf7\xf9")                            # idiv 100
    c.emit(b"\x89\x44\x24\x10")                                        # update saved EBX
    c.mark("done")
    c.emit(b"\x61")                                                    # popad
    c.emit(bytes.fromhex("891c24db0424"))                              # replaced: mov [esp], ebx; fild dword [esp]
    c.branch(b"\xe9", back)
    return c.finish()


def ai_adopt_thunk(address, info, crowd_addr):
    """Replaces 1st CALL AdjustAIDesignWeights(EAX campaign, EDX design, ECX nation) in AIDesignShip (0x7B6AAD).
    Calls native AdjustAIDesignWeights, then evaluates strict class/tech/era/hull/crowding gates to optionally
    add rank-1 BB and/or XX turrets with RecomputeValues and atomic rollback if WeightLeft < 0 or Load > 95% Cap."""
    from campaign_security import Code
    c = Code(address)
    # Local frame offsets (relative to EBP)
    L_CLS, L_MAX, L_ADDED, L_BTUR, L_STUR, L_DIST, L_NEW, L_CL, L_LOAD = (
        0xFC, 0xF8, 0xF4, 0xF0, 0xEC, 0xE8, 0xE4, 0xE0, 0xDC
    )
    c.emit(b"\x60")                                                    # pushad (EAX+1C, ECX+18, EDX+14)
    c.branch(b"\xe8", info["adjust_ai"])                               # native AdjustAIDesignWeights
    c.emit(b"\x8b\x74\x24\x14\x8b\x7c\x24\x18")                        # ESI = design, EDI = nation
    c.emit(b"\x55\x8b\xec\x83\xec\x28")                                # push ebp; mov ebp, esp; sub esp, 0x28

    # Basic null checks
    c.emit(b"\x85\xf6"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\x85\xff"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\x8b\x86"); c.u32(TURRETS); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")

    # Class gate: BB (0), BC (1), CA (3), CL (4) only
    c.emit(b"\x0f\xb6\x86"); c.u32(SHIP_TYPE)
    c.emit(b"\x89\x45"+bytes([L_CLS]))
    c.emit(b"\x83\xf8\x00"); c.branch(b"\x0f\x84", "cls_ok")
    c.emit(b"\x83\xf8\x01"); c.branch(b"\x0f\x84", "cls_ok")
    c.emit(b"\x83\xf8\x03"); c.branch(b"\x0f\x84", "cls_ok")
    c.emit(b"\x83\xf8\x04"); c.branch(b"\x0f\x84", "cls_ok")
    c.branch(b"\xe9", "done")
    c.mark("cls_ok")

    # Base tech gate: 5+ centreline turrets (0x263)
    c.emit(b"\x8b\xc7\xba"); c.u32(TECH_FIVE_CL); c.branch(b"\xe8", info["has_research"])
    c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", "done")

    # Reject Nelson/Richelieu all-forward layouts
    c.emit(b"\x8b\xc6"); c.branch(b"\xe8", info["is_nelrich"])
    c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85", "done")

    # Era, hull, calibre, role gates -> set [L_MAX] and EBX = chance (25 or 40)
    c.emit(b"\x8b\x86"); c.u32(DESIGN_YEAR)                            # EAX = year
    c.emit(b"\x8b\x56"+bytes([TONS]))                                  # EDX = tons
    c.emit(b"\x8b\x4e"+bytes([CALIBRE]))                               # ECX = calibre
    c.emit(b"\x83\x7d"+bytes([L_CLS, 4])); c.branch(b"\x0f\x84", "gate_cl")
    c.emit(b"\x83\x7d"+bytes([L_CLS, 3])); c.branch(b"\x0f\x84", "gate_ca")

    # BB / BC: 1922..1962, tons >= 35000 (55000 for 2 copies), chance 40 if >= 50000 else 25
    c.emit(b"\x3d"); c.u32(1922); c.branch(b"\x0f\x8c", "done")
    c.emit(b"\x3d"); c.u32(1962); c.branch(b"\x0f\x8f", "done")
    c.emit(b"\x81\xfa"); c.u32(35000); c.branch(b"\x0f\x8c", "done")
    c.emit(b"\xc7\x45"+bytes([L_MAX])); c.u32(1)
    c.emit(b"\x81\xfa"); c.u32(55000); c.branch(b"\x0f\x8c", "bb_max_ok")
    c.emit(b"\xc7\x45"+bytes([L_MAX])); c.u32(2)
    c.mark("bb_max_ok")
    c.emit(b"\xbb"); c.u32(25)
    c.emit(b"\x81\xfa"); c.u32(50000); c.branch(b"\x0f\x8c", "roll")
    c.emit(b"\xbb"); c.u32(40); c.branch(b"\xe9", "roll")

    # CA: 1930..1956, cal <= 10, tons >= 12000, max 1, chance 25
    c.mark("gate_ca")
    c.emit(b"\x3d"); c.u32(1930); c.branch(b"\x0f\x8c", "done")
    c.emit(b"\x3d"); c.u32(1956); c.branch(b"\x0f\x8f", "done")
    c.emit(b"\x83\xf9\x0a"); c.branch(b"\x0f\x8f", "done")
    c.emit(b"\x81\xfa"); c.u32(12000); c.branch(b"\x0f\x8c", "done")
    c.emit(b"\xc7\x45"+bytes([L_MAX])); c.u32(1)
    c.emit(b"\xbb"); c.u32(25); c.branch(b"\xe9", "roll")

    # CL: 1934..1958, cal <= 6, tons >= 5500, max 1, chance 40 if DP else 25
    c.mark("gate_cl")
    c.emit(b"\x3d"); c.u32(1934); c.branch(b"\x0f\x8c", "done")
    c.emit(b"\x3d"); c.u32(1958); c.branch(b"\x0f\x8f", "done")
    c.emit(b"\x83\xf9\x06"); c.branch(b"\x0f\x8f", "done")
    c.emit(b"\x81\xfa"); c.u32(5500); c.branch(b"\x0f\x8c", "done")
    c.emit(b"\xc7\x45"+bytes([L_MAX])); c.u32(1)
    c.emit(b"\xbb"); c.u32(25)
    c.emit(b"\x80\xbe"); c.u32(GUNS_DP); c.emit(b"\x00"); c.branch(b"\x0f\x84", "roll")
    c.emit(b"\xbb"); c.u32(40)

    # Variety roll: Random(100) < EBX
    c.mark("roll")
    c.emit(b"\xb8"); c.u32(100); c.branch(b"\xe8", info["random"])
    c.emit(b"\x3b\xc3"); c.branch(b"\x0f\x8d", "done")
    c.emit(b"\xc7\x45"+bytes([L_ADDED])); c.u32(0)

    # Try each candidate ('B' -> BB, 'X' -> XX) up to [L_MAX]
    for letter, spacing, base_tech, cl_tech in AI_CANDIDATES:
        nxt = "after_"+letter
        c.emit(b"\x8b\x45"+bytes([L_ADDED])+b"\x3b\x45"+bytes([L_MAX])); c.branch(b"\x0f\x8d", "done")

        # Per-position tech gates
        c.emit(b"\x8b\xc7\xba"); c.u32(base_tech); c.branch(b"\xe8", info["has_research"])
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", nxt)
        c.emit(b"\x83\x7d"+bytes([L_CLS, 3])); c.branch(b"\x0f\x85", "not_ca_"+letter)
        c.emit(b"\x8b\xc7\xba"); c.u32(TECH_CA_SUPER); c.branch(b"\xe8", info["has_research"])
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", nxt)
        c.mark("not_ca_"+letter)
        c.emit(b"\x83\x7d"+bytes([L_CLS, 4])); c.branch(b"\x0f\x85", "tech_ok_"+letter)
        c.emit(b"\x8b\xc7\xba"); c.u32(cl_tech); c.branch(b"\xe8", info["has_research"])
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", nxt)
        c.mark("tech_ok_"+letter)

        # Scan design->Turrets: require n_letter == 1, spacing turret present, no V (for X), count centreline turrets
        c.emit(b"\x33\xc0\x89\x45"+bytes([L_BTUR])+b"\x89\x45"+bytes([L_STUR])+b"\x89\x45"+bytes([L_CL]))
        c.emit(b"\x8b\x86"); c.u32(TURRETS)
        c.emit(b"\x8b\x58\x08\x8b\x48\x04")                            # EBX = count, ECX = items
        c.emit(b"\x33\xd2")                                            # EDX = n_letter
        c.mark("scan_"+letter)
        c.emit(b"\x85\xdb"); c.branch(b"\x0f\x8e", "scan_done_"+letter)
        c.emit(b"\x4b\x8b\x04\x99")                                    # dec ebx; mov eax, [ecx+ebx*4]
        c.emit(b"\x50\x51\x52")                                        # push eax (turret), ecx (items), edx (n_letter)
        c.branch(b"\xe8", info["is_cl_turret"])
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", "not_cl_"+letter)
        c.emit(b"\xff\x45"+bytes([L_CL]))                              # inc cl_count
        c.mark("not_cl_"+letter)
        c.emit(b"\x5a\x59\x58")                                        # pop edx, ecx, eax
        c.emit(b"\x66\x83\x78"+bytes([CODE, ord(letter)])); c.branch(b"\x0f\x85", "chk_sp_"+letter)
        c.emit(b"\x42\x89\x45"+bytes([L_BTUR])); c.branch(b"\xe9", "scan_"+letter)
        c.mark("chk_sp_"+letter)
        c.emit(b"\x66\x83\x78"+bytes([CODE, ord(spacing)])); c.branch(b"\x0f\x85", "chk_v_"+letter)
        c.emit(b"\x89\x45"+bytes([L_STUR])); c.branch(b"\xe9", "scan_"+letter)
        c.mark("chk_v_"+letter)
        if letter == "X":
            c.emit(b"\x66\x83\x78"+bytes([CODE, ord("V")])); c.branch(b"\x0f\x84", nxt)
        c.branch(b"\xe9", "scan_"+letter)

        c.mark("scan_done_"+letter)
        # Require exactly 1 existing B/X (enforces rank-1 cap) and existing A/Y spacing turret
        c.emit(b"\x83\xfa\x01"); c.branch(b"\x0f\x85", nxt)
        c.emit(b"\x83\x7d"+bytes([L_STUR, 0])); c.branch(b"\x0f\x84", nxt)

        # Compute midships placement: new_dist = 2*b_dist - s_dist, require s_dist > b_dist and new_dist >= MIDSHIPS_MIN_DIST
        c.emit(b"\x8b\x45"+bytes([L_BTUR])+b"\x8b\x40"+bytes([DISTANCE]))   # EAX = b_dist
        c.emit(b"\x8b\x55"+bytes([L_STUR])+b"\x8b\x52"+bytes([DISTANCE]))   # EDX = s_dist
        c.emit(b"\x3b\xd0"); c.branch(b"\x0f\x8e", nxt)                     # require s_dist > b_dist
        c.emit(b"\x03\xc0\x2b\xc2")                                         # EAX = 2*b_dist - s_dist
        c.emit(b"\x3d"); c.u32(MIDSHIPS_MIN_DIST); c.branch(b"\x0f\x8c", nxt)
        c.emit(b"\x89\x45"+bytes([L_DIST]))

        # Add centreline torpedo mounts to cl_count
        c.emit(b"\x8b\x86"); c.u32(TORPS); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "torp_done_"+letter)
        c.emit(b"\x8b\x58\x08\x8b\x48\x04")                                 # EBX = count, ECX = items
        c.mark("tscan_"+letter)
        c.emit(b"\x85\xdb"); c.branch(b"\x0f\x8e", "torp_done_"+letter)
        c.emit(b"\x4b\x8b\x04\x99\x50\x51")                                 # dec ebx; eax=torp; push eax, ecx
        c.branch(b"\xe8", info["is_cl_torp1"])
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", "tnext_"+letter)
        c.emit(b"\x8b\x44\x24\x04"); c.branch(b"\xe8", info["is_cl_torp2"])
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85", "tnext_"+letter)
        c.emit(b"\xff\x45"+bytes([L_CL]))
        c.mark("tnext_"+letter)
        c.emit(b"\x59\x58"); c.branch(b"\xe9", "tscan_"+letter)
        c.mark("torp_done_"+letter)

        # Crowding gate: require cl_count < GetMaxCentrelineMounts(design) - 1
        c.emit(b"\x8b\xc6"); c.branch(b"\xe8", crowd_addr)
        c.emit(b"\x48\x39\x45"+bytes([L_CL])); c.branch(b"\x0f\x8d", nxt)   # if cl_count >= max_cl - 1: skip

        # Allocate and add turret
        c.emit(b"\xb2\x01\xa1"); c.u32(info["turret_class"]); c.branch(b"\xe8", info["turret_create"])
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", nxt)
        c.emit(b"\x89\x45"+bytes([L_NEW])+b"\x8b\xd8")                      # EBX = new_turret
        c.emit(b"\x8b\x45"+bytes([L_BTUR]))                                 # EAX = b_turret
        c.emit(b"\x8b\x50"+bytes([GUNS])+b"\x89\x53"+bytes([GUNS]))         # clone guns
        c.emit(b"\x66\xc7\x43"+bytes([CODE])+struct.pack("<H", ord(letter)))
        c.emit(b"\x8b\x50"+bytes([ANGLE])+b"\x89\x53"+bytes([ANGLE]))       # clone angle
        c.emit(b"\x8b\x55"+bytes([L_DIST])+b"\x89\x53"+bytes([DISTANCE]))   # set midships dist
        c.emit(b"\x8b\xc6\x8b\xd3"); c.branch(b"\xe8", info["add_turret"])  # AddTurret(design, new_turret)
        c.emit(b"\x8b\xc6"); c.branch(b"\xe8", info["recompute"])           # RecomputeValues(design)

        # Verify WeightLeft >= 0
        c.emit(b"\x83\xbe"); c.u32(WEIGHT_LEFT); c.emit(b"\x00"); c.branch(b"\x0f\x8c", "rollback_"+letter)
        # Verify GetTopsideLoad(design, 0) * 100 <= GetTopsidePoints(design) * 95
        c.emit(b"\x8b\xc6\x33\xd2"); c.branch(b"\xe8", info["topside_load_fn"])
        c.emit(b"\x89\x45"+bytes([L_LOAD]))
        c.emit(b"\x8b\xc6"); c.branch(b"\xe8", info["topside_points_fn"])
        c.emit(b"\x6b\xc0"+bytes([AI_TOPSIDE_PCT]))                         # EAX = cap * 95
        c.emit(b"\x8b\x55"+bytes([L_LOAD])+b"\x6b\xd2\x64")                 # EDX = load * 100
        c.emit(b"\x3b\xd0"); c.branch(b"\x0f\x8f", "rollback_"+letter)      # if load*100 > cap*95: rollback

        c.emit(b"\xff\x45"+bytes([L_ADDED])); c.branch(b"\xe9", nxt)

        # Atomic rollback: pop last turret, free it, recompute
        c.mark("rollback_"+letter)
        c.emit(b"\x8b\x86"); c.u32(TURRETS)
        c.emit(b"\x8b\x50\x08\x4a"); c.branch(b"\xe8", info["list_delete"]) # TList.Delete(list, count-1)
        c.emit(b"\x8b\x45"+bytes([L_NEW])); c.branch(b"\xe8", info["obj_free"])
        c.emit(b"\x8b\xc6"); c.branch(b"\xe8", info["recompute"])

        c.mark(nxt)

    c.mark("done")
    c.emit(b"\x8b\xe5\x5d\x61\xc3")                                    # mov esp, ebp; pop ebp; popad; ret
    return c.finish()


def orig_turret_thunk(address, info, turret_reg):
    """Replaces GetOrigTurret(EAX design, DX pos) in rebuild validation / IsTurretChanged: for B and X turrets,
    matches the k-th B/X in design->Turrets against the k-th B/X in design->OrigTurrets (+0xB67), returning NULL
    if the original ship had fewer copies (catching illegal additions while allowing B=3, BB=2 rebuilds)."""
    from campaign_security import Code
    c = Code(address)
    c.emit(b"\x66\x83\xfa" + bytes([ord("B")])); c.branch(b"\x0f\x84", "match")
    c.emit(b"\x66\x83\xfa" + bytes([ord("X")])); c.branch(b"\x0f\x84", "match")
    c.branch(b"\xe9", info["orig_turret"])
    c.mark("match")
    c.emit(b"\x53\x56\x57\x55")                                        # push ebx, esi, edi, ebp
    c.emit(b"\x8b\xdf" if turret_reg == "edi" else b"\x8b\xde")        # EBX = current turret
    c.emit(b"\x8b\xf8\x0f\xb7\xea")                                    # EDI = design, EBP = pos
    c.emit(b"\x8b\x87"); c.u32(TURRETS); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "fallback")
    c.emit(b"\x8b\x48\x08\x8b\x70\x04\x33\xd2\x57\x33\xff")            # ECX=cnt, ESI=items, EDX=rank, push EDI, EDI=0
    c.mark("rank_loop")
    c.emit(b"\x3b\xf9"); c.branch(b"\x0f\x8d", "not_in_list")
    c.emit(b"\x8b\x04\xbe\x47\x3b\xc3"); c.branch(b"\x0f\x84", "rank_found")
    c.emit(b"\x66\x39\x68" + bytes([CODE])); c.branch(b"\x0f\x85", "rank_loop")
    c.emit(b"\x42"); c.branch(b"\xe9", "rank_loop")
    c.mark("not_in_list")
    c.emit(b"\x5f"); c.branch(b"\xe9", "fallback")
    c.mark("rank_found")
    c.emit(b"\x5f")                                                    # pop EDI (design)
    c.emit(b"\x8b\x87"); c.u32(ORIG_TURRETS); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "ret_null")
    c.emit(b"\x8b\x48\x08\x8b\x70\x04\x33\xdb")                        # ECX=orig_cnt, ESI=orig_items, EBX=0
    c.mark("orig_loop")
    c.emit(b"\x3b\xd9"); c.branch(b"\x0f\x8d", "ret_null")
    c.emit(b"\x8b\x04\x9e\x43")                                        # EAX = orig_items[EBX++]
    c.emit(b"\x66\x39\x68" + bytes([CODE])); c.branch(b"\x0f\x85", "orig_loop")
    c.emit(b"\x85\xd2"); c.branch(b"\x0f\x84", "ret_eax")
    c.emit(b"\x4a"); c.branch(b"\xe9", "orig_loop")
    c.mark("ret_null")
    c.emit(b"\x33\xc0")
    c.mark("ret_eax")
    c.emit(b"\x5d\x5f\x5e\x5b\xc3")
    c.mark("fallback")
    c.emit(b"\x8b\xc7\x8b\xd5\x5d\x5f\x5e\x5b")
    c.branch(b"\xe9", info["orig_turret"])
    return c.finish()


def missile_place_thunk(address, info, back):
    """bnAddMissileClick (0x5EEB98: ESI designer, [EBP-4] new mount, [EBP-10h] its line, [EBP-18h] default spot):
    stores angle (+0x13) and distance (+0x17), then a BB/BBB/XX/XXX line moves distance 1 or 2 spacings midships."""
    from campaign_security import Code
    c = Code(address)
    c.emit(bytes.fromhex("8b45fc8b55e88950138b55ec89501760"))         # replaced 15B stores; pushad
    c.emit(b"\x8b\x5d\xfc\x85\xdb"); c.branch(b"\x0f\x84", "done")    # EBX = mount
    c.emit(b"\x8b\x45\xf0\x85\xc0"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\x0f\xb7\x08\x66\x3b\x48\x02"); c.branch(b"\x0f\x85", "done")
    c.emit(b"\xbf\x01\x00\x00\x00\x66\x3b\x48\x04"); c.branch(b"\x0f\x85", "steps"); c.emit(b"\x47")
    c.mark("steps")
    for letter, (spacing, _) in LETTERS.items():
        c.emit(b"\xba"); c.u32(ord(spacing)); c.emit(b"\x83\xf9"+bytes([ord(letter)])); c.branch(b"\x0f\x84", "spot")
    c.branch(b"\xe9", "done")
    c.mark("spot")
    c.emit(b"\x83\xec\x08\x8b\xc4\x6a\x01\x50\xb9\x02\x00\x00\x00\x8b\x86"); c.u32(DESIGN)
    c.branch(b"\xe8", info["location"])
    c.emit(b"\x8b\x44\x24\x04\x83\xc4\x08\x8b\x4b"+bytes([MOUNT_DISTANCE]))
    c.emit(b"\x2b\xc1\x0f\xaf\xc7\x2b\xc8\x83\xf9\x01"); c.branch(b"\x0f\x8d", "keep")
    c.emit(b"\xb9\x01\x00\x00\x00")
    c.mark("keep"); c.emit(b"\x89\x4b"+bytes([MOUNT_DISTANCE]))
    c.mark("done"); c.emit(b"\x61"); c.branch(b"\xe9", back)
    return c.finish()


def missile_label_thunk(address, info, texts):
    """Replaces RefreshMissileList's name call (0x5EE845: EBX mount, [EBP-14h] name var, letter text at [ESP+8]):
    labels a missile launcher at B/X as BB/BBB (XX/XXX) when preceded by gun turrets or earlier mounts at B/X."""
    from campaign_security import Code
    c = Code(address)
    c.branch(b"\xe8", info["name"]); c.emit(b"\x60\x0f\xb7\x4b"+bytes([CODE]))
    for letter in LETTERS:
        c.emit(b"\x83\xf9"+bytes([ord(letter)])); c.branch(b"\x0f\x84", "rank_"+letter)
    c.branch(b"\xe9", "done")
    for letter in LETTERS:
        c.mark("rank_"+letter)
        rank_by_distance(c, info, letter, is_missile=True)
        c.emit(b"\x83\xfa\x01"); c.branch(b"\x0f\x8c", "done")
        c.emit(b"\xb8"); c.u32(texts[("label", letter, 2)]); c.branch(b"\x0f\x84", "second_"+letter)
        c.emit(b"\xb8"); c.u32(texts[("label", letter, 3)])
        c.mark("second_"+letter); c.emit(b"\x89\x44\x24\x28\xba"); c.u32(texts[("name", letter)])
        c.branch(b"\xe9", "named")
    c.mark("named"); c.emit(b"\x8d\x45\xec"); c.branch(b"\xe8", info["assign"])
    c.mark("done"); c.emit(b"\x61\xc3")
    return c.finish()


def build(allocation, info):
    texts, data = literals(allocation)
    sites = info["sites"]
    at = dict(
        list_B=allocation+0x500,
        list_X=allocation+0x680,
        place=allocation+0x800,
        label=allocation+0x2100,
        weight=allocation+0xB00,
        crowd=allocation+0xD00,
        topside_load=allocation+0xE00,
        topside_cap=allocation+0x1100,
        ai_adopt=allocation+0x1300,
        rebuild_edi=allocation+0x1E00,
        rebuild_esi=allocation+0x1F00,
        place_m=allocation+0x2000,
        label_m=allocation+0x2400,
    )
    code = dict(
        list_B=list_thunk(at["list_B"], info, "B", texts),
        list_X=list_thunk(at["list_X"], info, "X", texts),
        place=place_thunk(at["place"], info, sites["place"]+REPLACED["place"]),
        label=label_thunk(at["label"], info, texts),
        weight=weight_thunk(at["weight"], sites["weight"]+REPLACED["weight"]),
        crowd=crowd_thunk(at["crowd"], info),
        topside_load=topside_load_thunk(at["topside_load"], info, texts, sites["topside_load"]+REPLACED["topside_load"]),
        topside_cap=topside_cap_thunk(at["topside_cap"], sites["topside_cap"]+REPLACED["topside_cap"]),
        ai_adopt=ai_adopt_thunk(at["ai_adopt"], info, at["crowd"]),
        rebuild_edi=orig_turret_thunk(at["rebuild_edi"], info, "edi"),
        rebuild_esi=orig_turret_thunk(at["rebuild_esi"], info, "esi"),
        place_m=missile_place_thunk(at["place_m"], info, sites["place_m"]+REPLACED["place_m"]),
        label_m=missile_label_thunk(at["label_m"], info, texts),
    )
    room = dict(
        list_B=0x180, list_X=0x180, place=0x100, label=0x300, weight=0x200,
        crowd=0x100, topside_load=0x300, topside_cap=0x200, ai_adopt=0xB00,
        rebuild_edi=0x100, rebuild_esi=0x100, place_m=0x100, label_m=0x300,
    )
    if len(data) > 0x500 or any(len(code[k]) > room[k] for k in code):
        raise ValueError("Super-superfiring code exceeds its reservation.")
    blocks = [dict(name="Super-superfiring: texts", address=allocation, bytes=data.hex())]
    blocks += [dict(name="Super-superfiring: "+k, address=at[k], bytes=v.hex()) for k, v in code.items()]
    target_for = {
        "rebuild_diff_hi": at["rebuild_edi"],
        "rebuild_diff_lo": at["rebuild_edi"],
        "rebuild_same": at["rebuild_edi"],
        "rebuild_changed": at["rebuild_esi"],
        "list_mB1": at["list_B"],
        "list_mB2": at["list_B"],
        "list_mX1": at["list_X"],
        "list_mX2": at["list_X"],
    }
    plans = []
    for name, site, _, _ in SITES:
        original = bytes.fromhex(info["originals"][name])
        opcode = b"\xe9" if name in JUMPS else b"\xe8"
        jump = opcode+struct.pack("<i", target_for.get(name, at.get(name))-sites[name]-5)
        plans.append(patch("Super-superfiring: "+name, sites[name], original, jump+b"\x90"*(len(original)-5)))
    return blocks, plans


def attach(wait=30):
    memory.configure()
    rt.configure_api()
    deadline = time.monotonic()+wait
    while True:
        games = [(pid, path) for pid, path in rt.process_candidates()
                 if path.resolve() == (rt.GAME/"RTW3.exe").resolve()]
        if len(games) == 1:
            break
        if time.monotonic() >= deadline:
            raise ValueError("Open this local RTW3 copy through Play with mods first.")
        time.sleep(0.5)
    pid, _ = games[0]
    handle = rt.K.OpenProcess(0x438, False, pid)
    if not handle:
        raise rt.win_error("Cannot open RTW3 for the super-superfiring turrets")
    try:
        module, base, _ = live.unhooked_text(pid, handle)
        if REPORT.exists():
            prior = json.loads(REPORT.read_text(encoding="utf-8"))
            if (prior.get("adapter_version") == ADAPTER_VERSION and prior.get("attached") and prior.get("pid") == pid
                    and prior.get("base") == module and rt.report_is_current(REPORT, pid)):
                ai_runtime.verify(handle, prior["patches"], "replacement")
                return prior
        _, text_base, blob = live.unhooked_text(pid, handle)
        info = discover(blob, text_base)
        ai_runtime.require_title_screen(handle, live.discover(blob, text_base))
        allocation = rt.K.VirtualAllocEx(handle, None, ALLOC_SIZE, 0x3000, 0x40)
        if not allocation:
            raise rt.win_error("Cannot allocate the super-superfiring turret code")
        allocation = int(allocation)
        applied = []
        try:
            blocks, plans = build(allocation, info)
            for block in blocks:
                memory.write(handle, block["address"], bytes.fromhex(block["bytes"]))
            rt.K.FlushInstructionCache(handle, allocation, ALLOC_SIZE)
            ai_runtime.verify(handle, plans, "original")
            for item in plans:
                rt.write_code(handle, item["address"], bytes.fromhex(item["original"]), bytes.fromhex(item["replacement"]))
                applied.append(item)
            ai_runtime.verify(handle, plans, "replacement")
            saved = {"adapter": "super-superfiring-turret", "adapter_version": ADAPTER_VERSION, "attached": True,
                     "pid": pid, "base": module, "allocation": allocation, "patches": plans,
                     "positions": "BB/BBB copy B, XX/XXX copy X; saved as B and X; topside, barbette, tech gate & AI",
                     "campaign_gameplay_verified": False}
            REPORT.write_text(json.dumps(saved, indent=2)+"\n", encoding="utf-8")
            return saved
        except Exception:
            for item in reversed(applied):
                rt.write_code(handle, item["address"], bytes.fromhex(item["replacement"]), bytes.fromhex(item["original"]))
            rt.K.VirtualFreeEx(handle, allocation, 0, 0x8000)
            raise
    finally:
        rt.K.CloseHandle(handle)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("attach",))
    args = parser.parse_args()
    try:
        print(json.dumps(attach()))
    except (OSError, ValueError, TypeError) as error:
        print(json.dumps({"ok": False, "message": str(error)}))
        raise SystemExit(1)
