"""Frigate (FF): a true new ship type number, 15, as a separate test mod.

RTW3 has fifteen ship types (0-14) and reads a ship's type byte (+9D3h) in 1,637 places (frigate_type_sites.json,
found in the reference code). Type 15 is new to every one of them, so each read is rerouted through a small routine
that reports type 15 as a corvette (KE, 10): the game's rules, limits, AI, battle and campaign code treat a frigate
as a corvette. IDENTITY reads keep the real number: the type text of the ship window, two lists, four news texts and the
designer's class warning,
the ShipType key of saved designs and ships, the designer's Ship type list selection, and three copies of one
object's type into another (designer working copy, ship copies). VISUAL reads report a frigate as a destroyer
(DD, 9) instead: the ship picture's default hull outline and its size curve (frigates are destroyer-sized).
Type 15's text is FF: a new entry of the type-text routine's jump table. FF reads back as 15 through Expanded
Timeline's type reader, whose two data slots this adapter sets; that also turns off its corvette-to-FF rename, so
KE stays KE. The designer's Ship type list gains "FF - Frigate" when the designer opens (both of its entry routines:
the form itself is made at game start, before any mod attaches). Reads another adapter already hooks stay theirs.
Sizes: the designer's class rule for KE (also the frigate's, through the reroute) takes the real type: a corvette is
KE_SIZE tons, a frigate FF_SIZE, each with the KE torpedo test (Historical Hulls lets modern ones carry torpedoes);
the designer's type suggestion keeps an explicitly chosen KE or FF of its size (else it may offer another type).
Auto design: the designer's button designs types 0-10 only; for a frigate the AI designs a destroyer (DD), which
becomes a frigate before the designer takes it.
Saves: a frigate is saved as ShipType=FF. Without this mod Expanded Timeline loads it as a corvette.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import time

import weekly_runtime as rt

REPORT = Path(__file__).with_name("frigate_type_report.json")
SITES_FILE = Path(__file__).with_name("frigate_type_sites.json")
BASE = 0x301000                       # text base of the reference code the sites were found in
FF, KE, DD, TYPE = 15, 10, 9, 0x9D3
ITEM, TEXT = "FF - Frigate", "FF"
KE_SIZE, FF_SIZE = (200, 4500), (1500, 8500)   # late-era bounds; era tiers scale up to these
KE_TIERS = ((1970, 4500), (1950, 3500), (0, 2500))
FF_TIERS = ((2000, 8500), (1975, 6500), (1955, 4500), (0, 2500))
FF_MIN_YEAR = 1938                             # frigates unlock in the modern escort era (1938+)
ESCORT_MAX_CALIBRE, ESCORT_MAX_BELT = 6, 2     # <= 6" main guns, <= 1" belt (half-inches), no flight deck
SIZE_TEXT = ("A KE (corvette) must be between {} and {} tons (by era: 2500t / 3500t 1950+ / 4500t 1970+) and, before 1950, have no torpedoes.",
             "An FF (frigate) is available from 1938, must be between {} and {} tons (by era: 2500t / 4500t 1955+ / 6500t 1975+ / 8500t 2000+) and, before 1950, have no torpedoes.")
# Reads that keep the real type number (see the docstring), reference addresses.
IDENTITY = {
    0x69F4E2: "ship window caption", 0x75CDDB: "list text", 0x94C865: "list text",
    0x7CF6E6: "news text", 0x7E83FE: "news text", 0x7E852B: "news text",
    0x7E8682: "news text", 0x7E8805: "news text", 0x7E8932: "news text",
    0x93BA3F: "ship text", 0x93F595: "ShipType key of saved designs and ships",
    0x5E308D: "the designer's class warning",
    0x5D4935: "KE 24-knot max speed cap (exempt FF)",
    0x5EC03A: "designer Ship type list selection",
    0x5E76FC: "designer working copy", 0x83BE65: "ship copy", 0x83C49C: "ship copy",
    0x5BDCA4: "refit campaign ship type copy", 0x5BDDBF: "rebuild campaign ship type copy",
    0x66C517: "campaign ship type copy", 0x75B596: "campaign ship type copy", 0x7EE508: "campaign ship type load",
    # TypeText wrapper (0x928C38) display callers: Design report, Open design, Build screen, ship/list labels
    0x5AFDCD: "type text", 0x5B5A0C: "type text", 0x5BFC27: "type text",
    0x5D46DF: "designer check type text", 0x5D4A20: "designer check type text", 0x5D4A69: "designer check type text",
    0x5D737E: "Design report title",
    0x61FA9B: "Open design / Build list", 0x6202B3: "Open design / Build list",
    0x621108: "Open design list", 0x6214C7: "Open design list",
    0x624D33: "Build screen list", 0x62510D: "Build screen list",
    0x62611E: "Build screen list", 0x626B6C: "Build screen list",
    0x860118: "type text", 0x899F53: "type text", 0x89A1DD: "type text",
    0x8B4DDF: "type text", 0x8B4E01: "type text", 0x8B4E3E: "type text",
    0x8F165C: "type text", 0x9045C4: "ship display name",
    0x90FFED: "type text", 0x9100EE: "type text", 0x956F9A: "type text",
}
# Reads that draw a frigate as a destroyer: the hull outline reset (range, outline table, size) and the eight reads
# that feed the picture's size curve (designer, render, redraw of a resized hull).
VISUAL = {0x91AAED: "outline range", 0x91AAFF: "default outline", 0x91AB1E: "outline size",
          0x5CFF65: "picture size", 0x8401FE: "picture size", 0x8411DC: "picture size", 0x950327: "picture size",
          0x950338: "picture size", 0x950350: "picture size", 0x95037C: "picture size", 0x9503AB: "picture size",
          0x9503BC: "picture size"}
NATIVE = dict(type_text=0x9514E0, table=0x95150E, default_case=0x9516AC, case_tail=0x95160A, ustr_asg=0x30BCCC,
              ke_rule=0x5E3001, class_ok=0x5E3084, class_error=0x5E301E, suggest=0x5E22E4,
              auto=0x5E284A, auto_done=0x5E29AD,                       # sbAutoBuildClick (ESI the form)
              fs_epilogue=0x825C86, upkeep_epilogue=0x729F48, asw_epilogue=0x813F87,
              popup_ship=0x75E48C, menu_vmt=0x52450C, menu_create=0x52729C, menu_caption=0x52A91C,
              menu_add=0x52AF2C, menu_enabled=0x52A9E4, menu_visible=0x52AB00, lv_selected=0x4BC49C,
              get_nation=0x750040, get_design=0x74832C, tship_create=0x948D18, tlist_add=0x3B6B8C,
              tship_copy=0x83BD3C, next_design_id=0x74848C, ustr_cat3=0x30C694, ustr_clr=0x30B8DC,
              refresh_ships=0x7F6EB8)
POPUP_SHIP = "53568bd88b8394050000"       # PopupShipPopup prologue (10 bytes): push ebx; push esi; mov ebx,eax; mov eax,[ebx+594h]
RECLASS_CAPTION = "Reclassify as Frigate (FF)"
RECLASS_SUFFIX = " (FF)"
RECLASS_SIZE = (1500, 12000)              # tons eligible for DD -> FF reclassification
THUNKS_OFFSET = 0x2000
FS_EPILOGUE = "8b45fc5f5e5b59595dc3"      # ColonialTonnageValue epilogue: mov eax,[ebp-4]; pop edi..ebp; ret
UPKEEP_EPILOGUE = "8bc6595a5d5f5e5bc3"    # GetShipMaintenanceCost epilogue: mov eax,esi; pop ecx..ebx; ret
ASW_EPILOGUE = "8bc65d5f5e5bc3"           # GetASWValue epilogue (after modern_navy 0x813ED5): mov eax,esi; pop ebp..ebx; ret
KE_RULE = "7f1381ffc80000007c0b8bc6e8"   # the KE class rule after its ceiling: jg, cmp edi,200, jl, mov eax,esi, call
SUGGEST = "8bd880fb11"                   # after SuggestShipType: mov ebx,eax / cmp bl,11h
AUTO_TYPE = "8bd880fb0a"                 # the listed type: mov ebx,eax / cmp bl,0Ah, then JA "cannot auto design"
AUTO_DESIGN = "8b9e6c0e0000"             # the AI's design: mov ebx,[esi+0E6Ch], before the designer takes it
OPEN_SITES = (0x5D1544, 0x5D1ECF)   # the designer's two entry routines, ESI the form: cmp dword [eax],780h (the year)
YEAR_TEST = "813880070000"
TYPE_TEXT = "0fb6c383f8160f87"   # TypeText: movzx eax,bl / cmp eax,16h / ja
CB_TYPE, ITEMS, ADD = 0x550, 0x304, 0x3C   # TfrmDesignMain2.cbType, TComboBox.Items, TStrings.Add (virtual slot)
SLOTS = ("Modern fleet: frigate year", "Modern fleet: frigate type")
SLOT_VALUES = (0x7FFFFFFF, FF)     # never rename KE; "FF" reads as type 15


def sites():
    data = json.loads(SITES_FILE.read_text(encoding="utf-8"))
    if data["text_base"] != BASE: raise ValueError("Frigate type sites belong to another reference.")
    return [(address, bytes.fromhex(code)) for address, code in data["sites"]]


def decode(code):
    """(form, register, base register, immediate) of a type read; ValueError for anything else."""
    disp = lambda at: struct.unpack_from("<I", code, at)[0]
    if code[:2] == b"\x0f\xb6" and len(code) == 7: form, modrm, rest = "movzx", code[2], 3
    elif code[:1] == b"\x8a" and len(code) == 6: form, modrm, rest = "mov8", code[1], 2
    elif code[:1] == b"\x3a" and len(code) == 6: form, modrm, rest = "cmp_reg", code[1], 2
    elif code[:1] == b"\x80" and len(code) == 7 and (code[1] >> 3) & 7 == 7: form, modrm, rest = "cmp_imm", code[1], 2
    else: raise ValueError("Unsupported type read: "+code.hex())
    if modrm >> 6 != 2 or modrm & 7 == 4 or disp(rest) != TYPE: raise ValueError("Unsupported type operand: "+code.hex())
    return form, (modrm >> 3) & 7, modrm & 7, code[6] if form == "cmp_imm" else None


def thunk(code, seen=KE):
    """A routine called in place of the read: the same result, with type 15 seen as KE (or DD for the picture)."""
    form, reg, base, imm = decode(code)
    mem = lambda r: bytes([0x80 | r << 3 | base])+struct.pack("<I", TYPE)            # [base+9D3h]
    if form == "movzx":                       # flags kept: pushfd/popfd
        return (b"\x9c\x0f\xb6"+mem(reg)+bytes([0x83, 0xF8 | reg, FF, 0x75, 0x05, 0xB8 | reg])+struct.pack("<I", seen)
                + b"\x9d\xc3")
    if form == "mov8":
        return b"\x9c\x8a"+mem(reg)+bytes([0x80, 0xF8 | reg, FF, 0x75, 0x02, 0xB0 | reg, seen])+b"\x9d\xc3"
    taken = {base, reg & 3} if form == "cmp_reg" else {base}
    scratch = next(r for r in (0, 1, 2, 3) if r not in taken)   # a register with a low byte, saved around the read
    body = (bytes([0x50 | scratch, 0x0F, 0xB6])+mem(scratch)+bytes([0x83, 0xF8 | scratch, FF, 0x75, 0x05, 0xB8 | scratch])
            + struct.pack("<I", seen))
    if form == "cmp_imm": body += bytes([0x80, 0xF8 | scratch, imm])                 # cmp scratch8, imm8
    else: body += bytes([0x3A, 0xC0 | reg << 3 | scratch])                           # cmp r8, scratch8
    return body+bytes([0x58 | scratch, 0xC3])


def literal(text):
    return struct.pack("<HHiI", 1200, 2, -1, len(text))+text.encode("utf-16-le")+b"\0\0"


def discover(blob, base, owned=()):
    """Live text (other adapters' hooks in place) -> the sites to reroute and the native addresses, live.
    owned: (address, size) ranges other adapters hold; a read inside one is skipped."""
    delta = base-BASE
    mv = memoryview(blob)
    at = lambda address: mv[address-base:]
    n = {key: value+delta for key, value in NATIVE.items()}
    if at(n["type_text"]+0x1B)[:8].hex() != TYPE_TEXT or at(n["type_text"]+0x27)[:3] != b"\xff\x24\x85":
        raise ValueError("Frigate type refuses changed native code: the type text routine.")
    if struct.unpack_from("<I", at(n["type_text"]+0x2A))[0] != n["table"]:
        raise ValueError("Frigate type refuses changed native code: the type text table.")
    table = struct.unpack_from("<23I", at(n["table"]))
    if table[FF] != n["default_case"] or table[16] != n["default_case"] or at(n["case_tail"])[:1] != b"\xe8":
        raise ValueError("Frigate type refuses changed native code: the type text cases.")
    if n["case_tail"]+5+struct.unpack_from("<i", at(n["case_tail"]+1))[0] != n["ustr_asg"]:
        raise ValueError("Frigate type refuses changed native code: the type text assignment.")
    items = b"\x8b\x86"+struct.pack("<I", CB_TYPE)+b"\x8b\x80"+struct.pack("<I", ITEMS)   # mov eax,[esi+550h]; ...Items
    n["open"] = [site+delta for site in OPEN_SITES]
    for site in n["open"]:
        if at(site-5)[:1] != b"\xa1" or at(site)[:6].hex() != YEAR_TEST or at(site+6)[:1] != b"\x7f" or at(site+8)[:12] != items:
            raise ValueError("Frigate type refuses changed native code: the designer's Ship type list.")
    n["year"] = struct.unpack_from("<I", at(n["open"][0]-4))[0]
    if at(n["ke_rule"])[:13].hex() != KE_RULE or at(n["suggest"])[:5].hex() != SUGGEST or at(n["class_error"])[:1] != b"\xe8":
        raise ValueError("Frigate type refuses changed native code: the designer's KE class rule.")
    if (at(n["auto"])[:5].hex() != AUTO_TYPE or at(n["auto"]+5)[:1] != b"\x77" or at(n["auto_done"])[:6].hex() != AUTO_DESIGN
            or any(site < a+s and a < site+6 for site in (n["auto"], n["auto_done"]) for a, s in owned)):
        raise ValueError("Frigate type refuses changed native code: the designer's auto design.")
    for key, expected, label in (("fs_epilogue", FS_EPILOGUE, "ColonialTonnageValue"),
                                 ("upkeep_epilogue", UPKEEP_EPILOGUE, "GetShipMaintenanceCost"),
                                 ("asw_epilogue", ASW_EPILOGUE, "GetASWValue"),
                                 ("popup_ship", POPUP_SHIP, "PopupShipPopup")):
        raw = bytes.fromhex(expected)
        if at(n[key])[:len(raw)] != raw or any(n[key] < a+s and a < n[key]+len(raw) for a, s in owned):
            raise ValueError(f"Frigate type refuses changed native code: {label}.")
    n["main_root"] = 0x9F7A70 + delta
    torpedo = n["ke_rule"]+12                                                           # Historical Hulls may hold it
    n["torpedoes"] = torpedo+5+struct.unpack_from("<i", at(torpedo+1))[0]
    reroute, skipped = [], []
    for address, code in sites():
        live = address+delta
        if address in IDENTITY: continue
        if at(live)[:len(code)] != code or any(live < a+s and a < live+len(code) for a, s in owned):
            skipped.append(live); continue
        reroute.append((live, code))
    return dict(delta=delta, native=n, reroute=reroute, skipped=skipped)


def build(allocation, info):
    """Code at allocation: the type-15 text case, texts and the designer hook in the first page, then the read
    routines. Returns (code bytes, patches)."""
    from campaign_security import Code
    from hull_rules import patch
    n = info["native"]
    at = dict(case=allocation, add=allocation+0x40, open=allocation+0x80, text=allocation+0x100, item=allocation+0x140,
              added=allocation+0x180, auto=allocation+0x500, auto_done=allocation+0x540, auto_flag=allocation+0x580,
              ke_text=allocation+0x600, ff_text=allocation+0x800, size=allocation+0xA00, suggest=allocation+0xC00,
              fs=allocation+0xE00, upkeep=allocation+0xE60, asw=allocation+0xEC0,
              reclass_caption=allocation+0x1000, reclass_suffix=allocation+0x1080,
              reclass_state=allocation+0x10C0, reclass_eligible=allocation+0x1100,
              reclass_popup=allocation+0x1200, reclass_click=allocation+0x1300,
              wstr_eq=allocation+0x1600,
              thunks=allocation+THUNKS_OFFSET)
    year_ptr = n.get("year", 0x9F7328 + info["delta"])
    main_root = n.get("main_root", 0x9F7A70 + info["delta"])
    image = bytearray(at["thunks"]-allocation)
    put = lambda address, body: image.__setitem__(slice(address-allocation, address-allocation+len(body)), body)
    put(at["text"], literal(TEXT)); put(at["item"], literal(ITEM))
    put(at["ke_text"], literal(SIZE_TEXT[0].format(*KE_SIZE))); put(at["ff_text"], literal(SIZE_TEXT[1].format(*FF_SIZE)))
    c = Code(at["case"]); c.emit(b"\x8b\xc6\xba"); c.u32(at["text"]+12); c.branch(b"\xe9", n["case_tail"])   # like case KE
    put(at["case"], c.finish())
    # add(EAX form): the Ship type list gains the item once per list object (added: the last list it went to).
    c = Code(at["add"]); c.emit(b"\x8b\x80"); c.u32(CB_TYPE); c.emit(b"\x8b\x80"); c.u32(ITEMS)
    c.emit(b"\x3b\x05"); c.u32(at["added"]); c.branch(b"\x0f\x84", "done"); c.emit(b"\xa3"); c.u32(at["added"])
    c.emit(b"\xba"); c.u32(at["item"]+12); c.emit(b"\x8b\x08\xff\x51"+bytes([ADD]))
    c.mark("done"); c.emit(b"\xc3")
    put(at["add"], c.finish())
    plans = [patch("Frigate type: text case", n["table"]+4*FF, struct.pack("<I", n["default_case"]), struct.pack("<I", at["case"]))]
    for index, site in enumerate(n["open"]):   # add FF to list from FF_MIN_YEAR (1938+), then native year test
        c = Code(at["open"]+0x30*index)
        c.emit(b"\x81\x38"); c.u32(FF_MIN_YEAR); c.branch(b"\x0f\x8c", "skip")
        c.emit(b"\x60\x8b\xc6"); c.branch(b"\xe8", at["add"]); c.emit(b"\x61")
        c.mark("skip"); c.emit(bytes.fromhex(YEAR_TEST)); c.branch(b"\xe9", site+6)
        put(at["open"]+0x30*index, c.finish())
        plans.append(patch("Frigate type: Ship type list item", site, bytes.fromhex(YEAR_TEST),
                           b"\xe9"+struct.pack("<i", at["open"]+0x30*index-site-5)+b"\x90"))
    # The KE class rule (EDI tons, ESI design): era-progressive size per type (FF gated 1938+), then torpedo test.
    c = Code(at["size"])
    c.emit(b"\xa1"); c.u32(year_ptr); c.emit(b"\x8b\x10")                     # edx = campaign year
    c.emit(b"\x0f\xb6\x86"); c.u32(TYPE)
    for kind, low, tiers in ((FF, FF_SIZE[0], FF_TIERS), (KE, KE_SIZE[0], KE_TIERS)):
        if kind == FF:
            c.emit(b"\x83\xf8"+bytes([FF])); c.branch(b"\x0f\x85", "ke")
            c.emit(b"\x81\xfa"); c.u32(FF_MIN_YEAR); c.branch(b"\x0f\x8c", f"error{FF}")
        else: c.mark("ke")
        for yr, cap in tiers:
            if yr:
                c.emit(b"\x81\xfa"); c.u32(yr); c.branch(b"\x0f\x8c", f"below_{kind}_{yr}")
            c.emit(b"\xb8"); c.u32(cap); c.branch(b"\xe9", f"chk_{kind}")
            if yr:
                c.mark(f"below_{kind}_{yr}")
        c.mark(f"chk_{kind}")
        c.emit(b"\x3b\xf8"); c.branch(b"\x0f\x8f", f"error{kind}")            # tons > era_cap
        c.emit(b"\x81\xff"); c.u32(low); c.branch(b"\x0f\x8c", f"error{kind}")
        c.emit(b"\x8b\xc6"); c.branch(b"\xe8", n["torpedoes"]); c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85", f"error{kind}")
        c.branch(b"\xe9", n["class_ok"])
    for kind, text in ((FF, at["ff_text"]), (KE, at["ke_text"])):
        c.mark(f"error{kind}"); c.emit(b"\x8d\x45\xfc\xba"); c.u32(text+12); c.branch(b"\xe9", n["class_error"])
    put(at["size"], c.finish())
    plans.append(patch("Frigate type: KE and FF sizes", n["ke_rule"], bytes.fromhex(KE_RULE[:20]),
                       b"\xe9"+struct.pack("<i", at["size"]-n["ke_rule"]-5)+b"\x90"*5))
    # After SuggestShipType (EAX its type, ESI the design): keep an explicitly chosen KE or FF only if it
    # fits its era displacement range AND escort class-identity bounds (cal <= 6", belt <= 1", no flight deck).
    c = Code(at["suggest"]); c.emit(b"\x51\x52\x53")                          # push ecx, edx, ebx
    c.emit(b"\x0f\xb6\x8e"); c.u32(TYPE); c.emit(b"\x8b\x56\x2c")            # ecx = type, edx = tons
    c.emit(b"\x83\x7e\x6d"+bytes([ESCORT_MAX_CALIBRE])); c.branch(b"\x0f\x8f", "keep")
    c.emit(b"\x83\x7e\x40"+bytes([ESCORT_MAX_BELT])); c.branch(b"\x0f\x8f", "keep")
    c.emit(b"\x80\xbe\xd9\x09\x00\x00\x00"); c.branch(b"\x0f\x85", "keep")   # no flight deck
    c.emit(b"\x8b\x1d"); c.u32(year_ptr); c.emit(b"\x8b\x1b")                # ebx = campaign year
    for kind, low, tiers in ((FF, FF_SIZE[0], FF_TIERS), (KE, KE_SIZE[0], KE_TIERS)):
        c.emit(b"\x83\xf9"+bytes([kind])); c.branch(b"\x0f\x85", f"not{kind}")
        if kind == FF:
            c.emit(b"\x81\xfb"); c.u32(FF_MIN_YEAR); c.branch(b"\x0f\x8c", "keep")
        c.emit(b"\x81\xfa"); c.u32(low); c.branch(b"\x0f\x8c", "keep")
        for yr, cap in tiers:
            if yr:
                c.emit(b"\x81\xfb"); c.u32(yr); c.branch(b"\x0f\x8c", f"sbelow_{kind}_{yr}")
            c.emit(b"\x81\xfa"); c.u32(cap); c.branch(b"\x0f\x8f", "keep")
            c.emit(b"\xb8"+struct.pack("<I", KE)); c.branch(b"\xe9", "keep") # the game reads a frigate as KE
            if yr:
                c.mark(f"sbelow_{kind}_{yr}")
        c.mark(f"not{kind}")
    c.mark("keep"); c.emit(b"\x5b\x5a\x59"+bytes.fromhex(SUGGEST)+b"\xc3")
    put(at["suggest"], c.finish())
    plans.append(patch("Frigate type: type suggestion", n["suggest"], bytes.fromhex(SUGGEST),
                       b"\xe8"+struct.pack("<i", at["suggest"]-n["suggest"]-5)))
    # Auto design: a listed frigate is designed as a destroyer (the flag remembers it), then the new design is retyped
    # before the designer takes it, so the type suggestion and the class rule see a frigate.
    c = Code(at["auto"]); c.emit(b"\x8b\xd8\xc6\x05"); c.u32(at["auto_flag"]); c.emit(b"\x00")
    c.emit(b"\x80\xfb"+bytes([FF])); c.branch(b"\x0f\x85", "native")
    c.emit(b"\xc6\x05"); c.u32(at["auto_flag"]); c.emit(b"\x01\xb3"+bytes([DD]))
    c.mark("native"); c.emit(b"\x80\xfb\x0a"); c.branch(b"\xe9", n["auto"]+5)
    put(at["auto"], c.finish())
    c = Code(at["auto_done"]); c.emit(bytes.fromhex(AUTO_DESIGN))
    c.emit(b"\x80\x3d"); c.u32(at["auto_flag"]); c.emit(b"\x00"); c.branch(b"\x0f\x84", "back")
    c.emit(b"\xc6\x83"); c.u32(TYPE); c.emit(bytes([FF]))
    c.mark("back"); c.branch(b"\xe9", n["auto_done"]+6)
    put(at["auto_done"], c.finish())
    for name, code, label in (("auto", AUTO_TYPE, "auto design as a destroyer"), ("auto_done", AUTO_DESIGN, "auto design to frigate")):
        old = bytes.fromhex(code)
        plans.append(patch("Frigate type: "+label, n[name], old,
                           b"\xe9"+struct.pack("<i", at[name]-n[name]-5)+b"\x90"*(len(old)-5)))
    # Strategic & political role bonuses for FF (ShipType == 15):
    # 1. Foreign Station / Colonial tonnage: 1.5x credit in ColonialTonnageValue (EBX = TCampaignShip, +0x14 = ShipType).
    if "fs_epilogue" in n:
        c = Code(at["fs"])
        c.emit(b"\x8b\x45\xfc\x80\x7b\x14"+bytes([FF])); c.branch(b"\x0f\x85", "done")
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x8e", "done")
        c.emit(b"\x8d\x44\x40\x01\xd1\xe8")                                   # (3*eax + 1) >> 1 = round(1.5x)
        c.mark("done"); c.emit(bytes.fromhex("5f5e5b59595dc3"))
        put(at["fs"], c.finish())
        old = bytes.fromhex(FS_EPILOGUE)
        plans.append(patch("Frigate type: 1.5x foreign station tonnage", n["fs_epilogue"], old,
                           b"\xe9"+struct.pack("<i", at["fs"]-n["fs_epilogue"]-5)+b"\x90"*(len(old)-5)))
    # 2. Cheaper monthly upkeep: -25% in GetShipMaintenanceCost (EBX = TCampaignShip, +0x14 = ShipType, ESI = cost).
    if "upkeep_epilogue" in n:
        c = Code(at["upkeep"])
        c.emit(b"\x8b\xc6\x80\x7b\x14"+bytes([FF])); c.branch(b"\x0f\x85", "done")
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x8e", "done")
        c.emit(b"\x8d\x44\x40\x02\xc1\xe8\x02")                               # (3*eax + 2) >> 2 = round(0.75x)
        c.mark("done"); c.emit(bytes.fromhex("595a5d5f5e5bc3"))
        put(at["upkeep"], c.finish())
        old = bytes.fromhex(UPKEEP_EPILOGUE)
        plans.append(patch("Frigate type: -25% monthly upkeep", n["upkeep_epilogue"], old,
                           b"\xe9"+struct.pack("<i", at["upkeep"]-n["upkeep_epilogue"]-5)+b"\x90"*(len(old)-5)))
    # 3. Stronger ASW / Trade Protection: +25% in GetASWValue epilogue (EBX = TShip, +0x9D3 = ShipType, ESI = ASW).
    if "asw_epilogue" in n:
        c = Code(at["asw"])
        c.emit(b"\x8b\xc6\x80\xbb"); c.u32(TYPE); c.emit(bytes([FF])); c.branch(b"\x0f\x85", "done")
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x8e", "done")
        c.emit(b"\x8d\x44\x80\x02\xc1\xe8\x02")                               # (5*eax + 2) >> 2 = round(1.25x)
        c.mark("done"); c.emit(bytes.fromhex("5d5f5e5bc3"))
        put(at["asw"], c.finish())
        old = bytes.fromhex(ASW_EPILOGUE)
        plans.append(patch("Frigate type: +25% ASW/TP value", n["asw_epilogue"], old,
                           b"\xe9"+struct.pack("<i", at["asw"]-n["asw_epilogue"]-5)+b"\x90"*(len(old)-5)))
    # 4. DD -> FF Reclassification right-click menu item on TfrmMain's Ships list (PopupShipPopup 0x75E48C).
    if "popup_ship" in n:
        put(at["reclass_caption"], literal(RECLASS_CAPTION))
        put(at["reclass_suffix"], literal(RECLASS_SUFFIX))
        # wstr_eq(EAX=s1, EDX=s2) -> EAX=1 if equal Delphi UnicodeStrings else 0 (preserves EBX, ESI, EDI).
        c = Code(at["wstr_eq"])
        c.emit(b"\x56\x57\x85\xc0"); c.branch(b"\x0f\x84", "no")
        c.emit(b"\x85\xd2"); c.branch(b"\x0f\x84", "no")
        c.emit(b"\x8b\x48\xfc\x3b\x4a\xfc"); c.branch(b"\x0f\x85", "no")       # compare lengths at [str-4]
        c.emit(b"\x8b\xf0\x8b\xfa\xf3\x66\xa7"); c.branch(b"\x0f\x85", "no")  # repe cmpsw
        c.emit(b"\xb8\x01\x00\x00\x00\x5f\x5e\xc3")
        c.mark("no"); c.emit(b"\x33\xc0\x5f\x5e\xc3")
        put(at["wstr_eq"], c.finish())

        # reclass_eligible(EAX=form) -> EAX=TCampaignShip* if eligible DD for FF reclassification, else 0.
        c = Code(at["reclass_eligible"])
        c.emit(b"\x53\x56\x8b\xd8")                                           # ebx = form
        c.emit(b"\xa1"); c.u32(year_ptr); c.emit(b"\x81\x38"); c.u32(FF_MIN_YEAR)
        c.branch(b"\x0f\x8c", "no")                                           # year >= 1938
        c.emit(b"\x8b\x83"); c.u32(0x594); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "no")
        c.branch(b"\xe8", n["lv_selected"]); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "no")
        c.emit(b"\x8b\x70\x28\x85\xf6"); c.branch(b"\x0f\x84", "no")          # esi = TCampaignShip*
        c.emit(b"\x8b\x46\x61\x3b\x83"); c.u32(0x3204); c.branch(b"\x0f\x85", "no")  # player nation
        c.emit(b"\x80\x7e\x14"+bytes([DD])); c.branch(b"\x0f\x85", "no")      # ShipType == DD (9)
        c.emit(b"\x83\x7e\x25\x00"); c.branch(b"\x0f\x8f", "no")              # not under construction
        c.emit(b"\x80\xbe"); c.u32(0xAC); c.emit(b"\x06"); c.branch(b"\x0f\x87", "no")  # status <= 6 (not refit/rebuild/sunk)
        c.emit(b"\x8b\x46\x2b")                                               # Displacement
        c.emit(b"\x3d"); c.u32(RECLASS_SIZE[0]); c.branch(b"\x0f\x8c", "no")
        c.emit(b"\x3d"); c.u32(RECLASS_SIZE[1]); c.branch(b"\x0f\x8f", "no")
        c.emit(b"\x8b\xc6\x5e\x5b\xc3")
        c.mark("no"); c.emit(b"\x33\xc0\x5e\x5b\xc3")
        put(at["reclass_eligible"], c.finish())

        # reclass_popup: PopupShipPopup prologue (EAX=form, EDX=PopupShip).
        # state+0 = saved_popup, state+4 = menu_item.
        st = at["reclass_state"]
        c = Code(at["reclass_popup"])
        c.emit(b"\x60\x8b\xd8\x8b\xf2")                                       # ebx = form, esi = PopupShip
        c.emit(b"\x85\xf6"); c.branch(b"\x0f\x84", "resume")
        c.emit(b"\x3b\x35"); c.u32(st); c.branch(b"\x0f\x84", "have_item")
        c.emit(b"\xb8"); c.u32(n["menu_vmt"]); c.emit(b"\xb2\x01\x8b\xcb")
        c.branch(b"\xe8", n["menu_create"]); c.emit(b"\x8b\xf8")              # edi = new TMenuItem
        c.emit(b"\xc7\x87"); c.u32(0x98); c.u32(at["reclass_click"])
        c.emit(b"\x89\x9f"); c.u32(0x9C)
        c.emit(b"\xba"); c.u32(at["reclass_caption"]+12); c.emit(b"\x8b\xc7"); c.branch(b"\xe8", n["menu_caption"])
        c.emit(b"\x8b\x46\x44\x8b\xd7"); c.branch(b"\xe8", n["menu_add"])
        c.emit(b"\x89\x35"); c.u32(st); c.emit(b"\x89\x3d"); c.u32(st+4)
        c.mark("have_item")
        c.emit(b"\x8b\xc3"); c.branch(b"\xe8", at["reclass_eligible"])
        c.emit(b"\x85\xc0\x0f\x95\xc2\x52")                                   # dl = eligible != 0; push edx
        c.emit(b"\xa1"); c.u32(st+4); c.branch(b"\xe8", n["menu_enabled"])
        c.emit(b"\x5a\xa1"); c.u32(st+4); c.branch(b"\xe8", n["menu_visible"])
        c.mark("resume")
        c.emit(b"\x61" + bytes.fromhex(POPUP_SHIP)); c.branch(b"\xe9", n["popup_ship"]+10)
        put(at["reclass_popup"], c.finish())
        old = bytes.fromhex(POPUP_SHIP)
        plans.append(patch("Frigate type: DD->FF popup menu", n["popup_ship"], old,
                           b"\xe9"+struct.pack("<i", at["reclass_popup"]-n["popup_ship"]-5)+b"\x90"*(len(old)-5)))

        # reclass_click(EAX=form, EDX=sender): clone/dedupe "<OrigClassName> (FF)" design, rebind cship, refresh UI.
        # Locals: [ebp-4]=target_name (UnicodeString), [ebp-8]=cship, [ebp-12]=nation, [ebp-16]=orig_tship
        c = Code(at["reclass_click"])
        c.emit(b"\x55\x8b\xec\x83\xc4\xf0\x53\x56\x57\x8b\xd8")               # ebx = form
        c.emit(b"\x33\xc0\x89\x45\xfc")                                       # target_name := nil
        c.emit(b"\x8b\xc3"); c.branch(b"\xe8", at["reclass_eligible"])
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")
        c.emit(b"\x89\x45\xf8")                                               # [ebp-8] = cship
        c.emit(b"\x8b\x93"); c.u32(0x3204)                                    # edx = player nation idx
        c.emit(b"\xa1"); c.u32(main_root); c.emit(b"\x8b\x00")                # eax = TMain*
        c.branch(b"\xe8", n["get_nation"]); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")
        c.emit(b"\x89\x45\xf4\x8b\xf8")                                       # [ebp-12] = edi = nation
        c.emit(b"\x8b\x45\xf8\x8b\x50\x08\x8b\xc7"); c.branch(b"\xe8", n["get_design"])
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")
        c.emit(b"\x89\x45\xf0")                                               # [ebp-16] = orig_tship
        # target_name := orig_tship.ClassName + " (FF)"
        c.emit(b"\x8b\x50\x04\xb9"); c.u32(at["reclass_suffix"]+12)
        c.emit(b"\x8d\x45\xfc"); c.branch(b"\xe8", n["ustr_cat3"])
        # Scan nation.Designs ([edi+0x119]) for existing FF design with ClassName == target_name
        c.emit(b"\x33\xf6")                                                   # esi = found ff_tship = 0
        c.emit(b"\x8b\x87"); c.u32(0x119); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "need_clone")
        c.emit(b"\x8b\x48\x08\x8b\x40\x04")                                   # ecx = Count, eax = Items
        c.mark("scan"); c.emit(b"\x49"); c.branch(b"\x0f\x88", "need_clone")
        c.emit(b"\x50\x51\x8b\x34\x88\x85\xf6"); c.branch(b"\x0f\x84", "scan_next")
        c.emit(b"\x80\xbe"); c.u32(TYPE); c.emit(bytes([FF])); c.branch(b"\x0f\x85", "scan_next")
        c.emit(b"\x8b\x46\x04\x8b\x55\xfc"); c.branch(b"\xe8", at["wstr_eq"])
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x85", "found_existing")
        c.mark("scan_next"); c.emit(b"\x59\x58"); c.branch(b"\xe9", "scan")
        c.mark("found_existing"); c.emit(b"\x59\x58"); c.branch(b"\xe9", "rebind")
        # Not found: clone orig_tship via native TShip.Create + TList.Add + CopyAll + NextDesignID
        c.mark("need_clone")
        c.emit(b"\x8b\x45\xf0\x8b\x00\xb2\x01"); c.branch(b"\xe8", n["tship_create"])
        c.emit(b"\x8b\xf0")                                                   # esi = new ff_tship
        c.emit(b"\x8b\x87"); c.u32(0x119); c.emit(b"\x8b\xd6"); c.branch(b"\xe8", n["tlist_add"])
        c.emit(b"\x8b\x45\xf0\x8b\xd6"); c.branch(b"\xe8", n["tship_copy"])
        c.emit(b"\x8b\xc7"); c.branch(b"\xe8", n["next_design_id"])
        c.emit(b"\x89\x46\x18")                                               # ff_tship.DesignID := fresh ID
        c.emit(b"\xc6\x86"); c.u32(TYPE); c.emit(bytes([FF]))                 # ff_tship.ShipType := FF (15)
        c.emit(b"\x8d\x46\x04\x8b\x55\xfc"); c.branch(b"\xe8", n["ustr_asg"]) # ff_tship.ClassName := target_name
        # Rebind selected TCampaignShip to ff_tship and refresh Ships list UI
        c.mark("rebind")
        c.emit(b"\x8b\x45\xf8")                                               # eax = cship
        c.emit(b"\xc6\x40\x14"+bytes([FF]))                                   # cship.ShipType := FF (15)
        c.emit(b"\x8b\x56\x18\x89\x50\x08")                                   # cship.DesignID := ff_tship.DesignID
        c.emit(b"\x8d\x45\xfc"); c.branch(b"\xe8", n["ustr_clr"])
        c.emit(b"\x8b\xc3"); c.branch(b"\xe8", n["refresh_ships"])
        c.mark("done")
        c.emit(b"\x5f\x5e\x5b\x8b\xe5\x5d\xc3")
        put(at["reclass_click"], c.finish())
    cursor = at["thunks"]
    for address, code in info["reroute"]:
        body = thunk(code, DD if address-info["delta"] in VISUAL else KE); image += body
        plans.append(patch("Frigate type: read", address, code, b"\xe8"+struct.pack("<i", cursor-address-5)+b"\x90"*(len(code)-5)))
        cursor += len(body)
    return bytes(image), plans


def owned_ranges(pid):
    """Hooks the other adapters of this launch already hold (the runtime host's report)."""
    import runtime_host
    if not runtime_host.REPORT.exists(): return []
    report = json.loads(runtime_host.REPORT.read_text(encoding="utf-8"))
    if (report.get("session") or {}).get("pid") != pid: return []
    return [(hook["address"], hook["size"]) for hook in report.get("hooks", []) if hook.get("owner") != "frigate-type"]


def navy_slots(pid, module):
    import modern_research
    saved = json.loads(modern_research.REPORT.read_text(encoding="utf-8")) if modern_research.REPORT.exists() else {}
    if not (saved.get("attached") and saved.get("pid") == pid and saved.get("base") == module):
        raise ValueError("The frigate type needs Expanded Timeline attached first.")
    blocks = {block["name"]: block["address"] for block in saved.get("code_blocks", [])}
    if any(name not in blocks for name in SLOTS):
        raise ValueError("The frigate type needs Expanded Timeline 1.31.0 or later.")
    return [blocks[name] for name in SLOTS]


def attach(wait=30):
    import week_display as memory
    import live_cheats as live
    memory.configure()
    deadline = time.monotonic()+wait
    while True:
        games = [(pid, path) for pid, path in rt.process_candidates() if path == rt.GAME/"RTW3.exe"]
        if len(games) == 1: break
        if time.monotonic() >= deadline: raise ValueError("Open the local game through Play with mods first.")
        time.sleep(0.5)
    pid, _ = games[0]
    handle = rt.K.OpenProcess(0x438, False, pid)
    if not handle: raise rt.win_error("Cannot open the local game")
    try:
        module, _ = rt.module_info(pid)
        if REPORT.exists():
            saved = json.loads(REPORT.read_text(encoding="utf-8"))
            if saved.get("attached") and saved.get("pid") == pid and saved.get("base") == module and rt.report_is_current(REPORT, pid):
                verify(handle, saved["patches"], "replacement")
                return saved
        module, base, blob = live.unhooked_text(pid, handle)
        info = discover(blob, base, owned_ranges(pid))
        slots = navy_slots(pid, module)
        size = THUNKS_OFFSET+((sum(len(thunk(code)) for _, code in info["reroute"])+0xFFF) & ~0xFFF)
        allocation = rt.K.VirtualAllocEx(handle, None, size, 0x3000, 0x40)
        if not allocation: raise rt.win_error("Cannot allocate the frigate type")
        applied, old_slots = [], [rt.read(handle, slot, 4) for slot in slots]
        try:
            image, plans = build(allocation, info)
            memory.write(handle, allocation, image); rt.K.FlushInstructionCache(handle, allocation, len(image))
            verify(handle, plans, "original")
            batch = [(plan["address"], bytes.fromhex(plan["original"]), bytes.fromhex(plan["replacement"])) for plan in plans]
            rt.write_code_batch(handle, batch)
            applied.extend(plans)
            verify(handle, plans, "replacement")
            for slot, value in zip(slots, SLOT_VALUES): memory.write(handle, slot, struct.pack("<I", value))
            saved = {"pid": pid, "base": module, "attached": True, "allocation": allocation, "patches": plans,
                     "rerouted": len(info["reroute"]), "skipped": info["skipped"], "identity": len(IDENTITY),
                     "slots": [dict(address=slot, old=old.hex()) for slot, old in zip(slots, old_slots)],
                     "code_sha256": hashlib.sha256(image).hexdigest(), "personal_saves_modified": False}
            REPORT.write_text(json.dumps(saved, indent=2)+"\n", encoding="utf-8")
            return saved
        except Exception:
            for slot, old in zip(slots, old_slots): memory.write(handle, slot, old)
            for plan in reversed(applied):
                rt.write_code(handle, plan["address"], bytes.fromhex(plan["replacement"]), bytes.fromhex(plan["original"]))
            if not applied: rt.K.VirtualFreeEx(handle, allocation, 0, 0x8000)
            raise
    finally: rt.K.CloseHandle(handle)


def verify(handle, plans, key):
    if not plans:
        return
    min_addr = min(plan["address"] for plan in plans)
    max_end = max(plan["address"] + len(plan[key]) // 2 for plan in plans)
    if max_end - min_addr <= 16 * 1024 * 1024:
        try:
            span = rt.read(handle, min_addr, max_end - min_addr)
            for plan in plans:
                data = bytes.fromhex(plan[key])
                off = plan["address"] - min_addr
                if span[off:off + len(data)] != data:
                    raise ValueError("The frigate type attachment changed; operation refused.")
            return
        except OSError:
            pass
    for plan in plans:
        data = bytes.fromhex(plan[key])
        if rt.read(handle, plan["address"], len(data)) != data:
            raise ValueError("The frigate type attachment changed; operation refused.")


def detach():
    import week_display as memory
    memory.configure()
    saved = json.loads(REPORT.read_text(encoding="utf-8"))
    if not saved.get("attached"): return saved
    if dict(rt.process_candidates()).get(saved["pid"]) != rt.GAME/"RTW3.exe":
        raise ValueError("The frigate type session has ended.")
    handle = rt.K.OpenProcess(0x438, False, saved["pid"])
    if not handle: raise rt.win_error("Cannot open the local game")
    try:
        if rt.module_info(saved["pid"])[0] != saved["base"]: raise ValueError("The game session changed.")
        verify(handle, saved["patches"], "replacement")
        for slot in saved["slots"]: memory.write(handle, slot["address"], bytes.fromhex(slot["old"]))
        for plan in reversed(saved["patches"]):
            rt.write_code(handle, plan["address"], bytes.fromhex(plan["replacement"]), bytes.fromhex(plan["original"]))
        saved["attached"] = False
        REPORT.write_text(json.dumps(saved, indent=2)+"\n", encoding="utf-8")
        return saved
    finally: rt.K.CloseHandle(handle)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("attach", "detach"))
    args = parser.parse_args()
    print(json.dumps(attach() if args.command == "attach" else detach()))
