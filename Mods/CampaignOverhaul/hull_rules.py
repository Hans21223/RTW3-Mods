"""Guarded, build-discovered era/tech-progressive class limits and extended machinery table.

No absolute game addresses are stored here. Error strings anchor the private
validators; public methods are located using the game's Delphi metadata.
"""
import re
import struct
import weekly_runtime as rt

# Maximum late-era allowances (reached progressively by year and technology).
# DD: Zumwalt ~15,900t full load. CL: CG(X) cruiser studies ~25,000t. CA: Alaska 29,800t standard,
# 34,300t full load. KE: Type 26 frigate ~8,000t. CVL: America-class LHA ~45,000t.
LIMITS = {"DD": 16000, "CL": 25000, "CA": 35000, "KE": 8000,
          "CVL": 45000, "CV": 150000, "overall": 200000, "CVL_aircraft": 80}
# Class-identity bounds enforced in the designer's class-suggestion hook.
# Belt (+0x40) is stored in half-inches.
CA_MAX_CALIBRE, CA_MAX_BELT = 12, 20   # Alaska: 12"/50 guns, up to 10" belt (from 1938)
CL_MAX_CALIBRE, CL_MAX_BELT = 6, 8     # CL: <= 6" guns, <= 4" belt
DD_MAX_CALIBRE, DD_MAX_BELT = 6, 0     # DD: <= 6" guns, unarmoured (0" belt)
KE_MAX_CALIBRE, KE_MAX_BELT = 6, 2     # KE: <= 6" guns, <= 1" belt
# Large-hulls allocation: input hook +0, interpolation +0x100, class suggestion +0x180,
# designer visuals from +0x400, machinery table +0x1000, helper dispatch +0x8000, strings +0x8040.
SUGGESTION_OFFSET = 0x180
HELPER_DD_CAP = 0x8000
HELPER_CL_CAP = 0x8008
HELPER_CA_CAP = 0x8010
HELPER_KE_CAP = 0x8018
HELPER_CV_CAP = 0x8020
HELPER_CVL_CAPS = 0x8028
HELPER_SHIP_NATION = 0x8030
HELPER_YEAR = 0x8038
STRINGS_OFFSET = 0x8040

MODERN_TORPEDO_YEAR = 1950    # from this campaign year a KE may carry torpedoes (ASW tubes); before it the native ban
CA_LARGE_CRUISER_YEAR = 1938  # from this year large cruisers (Alaska/B-65) up to LIMITS["CA"] are allowed
DD_6IN_DP_YEAR = 1960         # from this year (with tech 0x343) DDs may mount 6" DP main guns

# Native & Expanded Timeline research IDs.
TECH_SUPERCARRIERS = 0xDF     # 1950 Supercarriers (223)
TECH_MISSILE_CL_NATIVE = 0x27D  # 1954 Improved High Speed Drag Calculations (checked by vanilla missile-CL rule)
TECH_MISSILE_CL = 0x27E       # 1956 Missile cruisers (638)
TECH_DD_3800 = 0x343          # 1960 DD of up to 3800 tons displacement (835)
TECH_LARGE_CV = 0x711         # 1926 Large aircraft carrier (1809)
TECH_HELIPAD = 0x721          # 1958 Helipad (1825)
MODERN_CV_TECHS = (1840, 1841, 1842, 1843, 1844)  # Area 18 modern carrier techs


class _Code:
    """Tiny x86-32 assembler with forward/backward relative branches."""
    def __init__(self, base):
        self.base = base
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    def emit(self, raw):
        self.buf.extend(raw)

    def u32(self, value):
        self.buf.extend(struct.pack("<I", value))

    def mark(self, name):
        self.labels[name] = len(self.buf)

    def branch(self, opcode, target):
        self.buf.extend(opcode)
        self.fixups.append((len(self.buf), target))
        self.buf.extend(b"\0" * 4)

    def finish(self):
        for offset, target in self.fixups:
            dest = self.base + self.labels[target] if isinstance(target, str) else target
            struct.pack_into("<i", self.buf, offset, dest - (self.base + offset + 4))
        return bytes(self.buf)


def unique(blob, pattern, label):
    found = [m.start() for m in re.finditer(re.escape(pattern), blob)]
    if len(found) != 1:
        raise ValueError(f"Unsupported game build: {label} has {len(found)} matches.")
    return found[0]


def message_refs(blob, base, message):
    raw = message.encode("utf-16-le") + b"\0\0"
    offset = unique(blob, raw, message)
    if struct.unpack_from("<I", blob, offset-4)[0] != len(message):
        raise ValueError("Unexpected Delphi message layout.")
    pointer = struct.pack("<I", base+offset)
    return [m.start() for m in re.finditer(re.escape(pointer), blob)
            if blob[m.start()-1] in (0xb8, 0xba, 0xb9, 0x68)]


def message_ref(blob, base, message):
    candidates = message_refs(blob, base, message)
    if len(candidates) != 1:
        raise ValueError(f"Cannot uniquely locate validator for {message}")
    return candidates[0]


def dpi_scaled(value, reference, design):
    """EDX := value, a position or size at 96 DPI, scaled like the form's own controls: x the reference control's
    width now ([EBX+reference], TControl.Width at +58h) / its design width. RTW3 is PerMonitorV2 DPI-aware, so with
    Windows display scaling above 100% it enlarges its forms; controls a mod adds must follow. Uses EAX and ECX."""
    return (b"\x8b\x83"+struct.pack("<I", reference)+b"\x8b\x40\x58\xba"+struct.pack("<i", value)
            +b"\xf7\xea\xb9"+struct.pack("<I", design)+b"\xf7\xf9\x8b\xd0")


def dpi_scale_routine(reference, design):
    """dpi_scaled as a routine, for code short of room: call it with EDX = value; it keeps every other register."""
    return (b"\x50\x51\x8b\x83"+struct.pack("<I", reference)+b"\x8b\x40\x58\xf7\xea\xb9"+struct.pack("<I", design)
            +b"\xf7\xf9\x8b\xd0\x59\x58\xc3")


def patch(label, address, original, replacement):
    if len(original) != len(replacement):
        raise ValueError("A code patch must retain its original length.")
    return {"label": label, "address": address, "original": original.hex(),
            "replacement": replacement.hex()}


def _discover_runtime_refs(blob, base):
    """Discover native campaign-year pointer, TMain pointer, GetBNation, HasResearchId, GetMaxCarrierDisplacement."""
    ke_ref = message_ref(blob, base, "A KE must be no larger than 2500 tons and have no torpedoes.")
    year = re.search(rb"\x8b\x15(.{4})\x81\x3a\x94\x07\x00\x00", blob[ke_ref-0x100:ke_ref], re.S)
    if not year:
        raise ValueError("Unsupported game build: cannot locate campaign year pointer.")
    year_ptr = struct.unpack("<I", year.group(1))[0]
    missile_cl = re.search(rb"\x8b\x56\x1c\xa1(.{4})\x8b\x00\xe8(.{4})\xba\x7d\x02\x00\x00",
                           blob[ke_ref-0x200:ke_ref], re.S)
    if not missile_cl:
        raise ValueError("Unsupported game build: cannot locate TMain / GetBNation.")
    main_ptr = struct.unpack("<I", missile_cl.group(1))[0]
    call_off = (ke_ref - 0x200) + missile_cl.start() + 10
    get_nation = base + call_off + 5 + struct.unpack("<i", missile_cl.group(2))[0]
    has_research = rt.method_address(blob, base, "HasResearchId")
    get_max_cv = rt.method_address(blob, base, "GetMaxCarrierDisplacement")
    return dict(year_ptr=year_ptr, main_ptr=main_ptr, get_nation=get_nation,
                has_research=has_research, get_max_cv=get_max_cv)


def _emit_helpers(base_addr, refs, limits):
    """Build the shared era/tech cap helpers in allocation+0x8000+offset.
    Returns (dict of helper_name -> address, bytes)."""
    code = bytearray()
    addrs = {}

    def add_fn(name, builder):
        while len(code) % 16:
            code.append(0x90)
        fn_addr = base_addr + len(code)
        addrs[name] = fn_addr
        c = _Code(fn_addr)
        builder(c)
        code.extend(c.finish())

    # get_year() -> EAX = int32 campaign year (preserves all other regs)
    def build_year(c):
        c.emit(b"\xa1"); c.u32(refs["year_ptr"])    # mov eax, [year_ptr]
        c.emit(b"\x8b\x00\xc3")                     # mov eax, [eax]; ret
    add_fn("year", build_year)

    # get_ship_nation(EAX=ship) -> EAX = TBNation* (preserves EBX, ECX, EDX, ESI, EDI)
    def build_ship_nation(c):
        c.emit(b"\x51\x52")                         # push ecx; push edx
        c.emit(b"\x8b\x50\x1c")                     # mov edx, [eax+0x1c]
        c.emit(b"\xa1"); c.u32(refs["main_ptr"])    # mov eax, [main_ptr]
        c.emit(b"\x8b\x00")                         # mov eax, [eax]
        c.branch(b"\xe8", refs["get_nation"])       # call GetBNation
        c.emit(b"\x5a\x59\xc3")                     # pop edx; pop ecx; ret
    add_fn("ship_nation", build_ship_nation)

    # dd_cap() -> EAX = era DD cap (preserves all other regs)
    # <1960: 3800, 1960+: 5000, 1970+: 8000, 1985+: 10500, 2005+: limits["DD"]
    def build_dd_cap(c):
        dd_max = max(3800, limits["DD"])
        tiers = ((2005, dd_max), (1985, min(10500, dd_max)), (1970, min(8000, dd_max)), (1960, min(5000, dd_max)))
        c.branch(b"\xe8", addrs["year"])
        for yr, cap in tiers:
            c.emit(b"\x3d"); c.u32(yr)              # cmp eax, yr
            c.branch(b"\x0f\x8c", f"below_{yr}")
            c.emit(b"\xb8"); c.u32(cap); c.emit(b"\xc3")
            c.mark(f"below_{yr}")
        c.emit(b"\xb8"); c.u32(3800); c.emit(b"\xc3")
    add_fn("dd_cap", build_dd_cap)

    # ca_cap() -> EAX = era CA cap (26000 before 1938, limits["CA"] from 1938)
    def build_ca_cap(c):
        ca_max = max(26000, limits["CA"])
        c.branch(b"\xe8", addrs["year"])
        c.emit(b"\x3d"); c.u32(CA_LARGE_CRUISER_YEAR)
        c.branch(b"\x0f\x8c", "native")
        c.emit(b"\xb8"); c.u32(ca_max); c.emit(b"\xc3")
        c.mark("native")
        c.emit(b"\xb8"); c.u32(26000); c.emit(b"\xc3")
    add_fn("ca_cap", build_ca_cap)

    # ke_cap() -> EAX = era KE cap (<1950: 2500, 1950+: 3500, 1970+: 4500, capped by limits["KE"])
    def build_ke_cap(c):
        ke_max = max(2500, limits["KE"])
        c.branch(b"\xe8", addrs["year"])
        c.emit(b"\x3d"); c.u32(1970)
        c.branch(b"\x0f\x8c", "below_1970")
        c.emit(b"\xb8"); c.u32(min(4500, ke_max)); c.emit(b"\xc3")
        c.mark("below_1970")
        c.emit(b"\x3d"); c.u32(1950)
        c.branch(b"\x0f\x8c", "native")
        c.emit(b"\xb8"); c.u32(min(3500, ke_max)); c.emit(b"\xc3")
        c.mark("native")
        c.emit(b"\xb8"); c.u32(2500); c.emit(b"\xc3")
    add_fn("ke_cap", build_ke_cap)

    # cl_cap(EAX=ship) -> EAX = era CL cap (preserves EBX, ECX, EDX, ESI, EDI)
    # <1928: 8000, 1928..39: 10000, 1940..44: 12000, 1945+: 15000,
    # 1956+ with missile tech (0x27e or 0x27d): 18000, 1980+: limits["CL"]
    def build_cl_cap(c):
        cl_max = max(12000, limits["CL"])
        c.emit(b"\x53\x51\x52\x8b\xd8")             # push ebx; push ecx; push edx; mov ebx, eax (ship)
        c.branch(b"\xe8", addrs["year"])            # eax = year
        c.emit(b"\x3d"); c.u32(1928); c.branch(b"\x0f\x8c", "t8k")
        c.emit(b"\x3d"); c.u32(1940); c.branch(b"\x0f\x8c", "t10k")
        c.emit(b"\x3d"); c.u32(1945); c.branch(b"\x0f\x8c", "t12k")
        c.emit(b"\x3d"); c.u32(1980); c.branch(b"\x0f\x8d", "t_max")
        c.emit(b"\x3d"); c.u32(1956); c.branch(b"\x0f\x8c", "t15k")
        # 1956..1979: check missile cruiser tech 0x27e or 0x27d
        c.emit(b"\x8b\xc3"); c.branch(b"\xe8", addrs["ship_nation"])
        c.emit(b"\x8b\xd8")                         # ebx = nation
        c.emit(b"\xba"); c.u32(TECH_MISSILE_CL)
        c.emit(b"\x8b\xc3"); c.branch(b"\xe8", refs["has_research"])
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85", "t18k")
        c.emit(b"\xba"); c.u32(TECH_MISSILE_CL_NATIVE)
        c.emit(b"\x8b\xc3"); c.branch(b"\xe8", refs["has_research"])
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85", "t18k")
        c.mark("t15k"); c.emit(b"\xb8"); c.u32(min(15000, cl_max)); c.branch(b"\xe9", "done")
        c.mark("t18k"); c.emit(b"\xb8"); c.u32(min(18000, cl_max)); c.branch(b"\xe9", "done")
        c.mark("t_max"); c.emit(b"\xb8"); c.u32(cl_max); c.branch(b"\xe9", "done")
        c.mark("t12k"); c.emit(b"\xb8"); c.u32(12000); c.branch(b"\xe9", "done")
        c.mark("t10k"); c.emit(b"\xb8"); c.u32(10000); c.branch(b"\xe9", "done")
        c.mark("t8k"); c.emit(b"\xb8"); c.u32(8000)
        c.mark("done"); c.emit(b"\x5a\x59\x5b\xc3")
    add_fn("cl_cap", build_cl_cap)

    # cv_cap(EAX=nation) -> EAX = designer CV max displacement (preserves EBX, ECX, EDX, ESI, EDI)
    # 100% native until Supercarriers (0xdf, 1950); then +20k + 10k per modern Area 18 tech 1840..1844,
    # clamped to limits["CV"] (never below native).
    def build_cv_cap(c):
        c.emit(b"\x53\x51\x52\x56\x8b\xd8")         # push ebx,ecx,edx,esi; mov ebx, eax (nation)
        c.branch(b"\xe8", refs["get_max_cv"])       # eax = native GetMaxCarrierDisplacement(nation)
        c.emit(b"\x8b\xf0")                         # esi = native_max
        c.emit(b"\xba"); c.u32(TECH_SUPERCARRIERS)
        c.emit(b"\x8b\xc3"); c.branch(b"\xe8", refs["has_research"])
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", "ret_esi")
        c.emit(b"\x81\xc6"); c.u32(20000)           # esi += 20000
        for tid in MODERN_CV_TECHS:
            c.emit(b"\xba"); c.u32(tid)
            c.emit(b"\x8b\xc3"); c.branch(b"\xe8", refs["has_research"])
            c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", f"skip_{tid}")
            c.emit(b"\x81\xc6"); c.u32(10000)       # esi += 10000
            c.mark(f"skip_{tid}")
        c.emit(b"\x81\xfe"); c.u32(limits["CV"])
        c.branch(b"\x0f\x8e", "ret_esi")
        c.emit(b"\xbe"); c.u32(limits["CV"])
        c.mark("ret_esi")
        c.emit(b"\x8b\xc6\x5e\x5a\x59\x5b\xc3")     # mov eax, esi; pop esi,edx,ecx,ebx; ret
    add_fn("cv_cap", build_cv_cap)

    # cvl_caps(EAX=nation) -> EAX = max_tons, EDX = max_aircraft (preserves EBX, ECX, ESI, EDI)
    # Native 16k/34 until Large aircraft carrier (0x711) & 1942+; then 20k/55 (1942+) ->
    # 30k/65 (1958+ & Helipad 0x721) -> 45k/80 (1975+ & Helipad 0x721), capped by limits & cv_cap(nation).
    def build_cvl_caps(c):
        c.emit(b"\x53\x51\x56\x57")                 # push ebx, ecx, esi, edi
        c.emit(b"\x8b\xd8")                         # ebx = nation
        c.emit(b"\xbe"); c.u32(16000)               # esi = max_tons = 16000
        c.emit(b"\xbf"); c.u32(34)                  # edi = max_ac = 34
        c.emit(b"\xba"); c.u32(TECH_LARGE_CV)
        c.emit(b"\x8b\xc3"); c.branch(b"\xe8", refs["has_research"])
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", "clamp")
        c.branch(b"\xe8", addrs["year"])
        c.emit(b"\x3d"); c.u32(1942); c.branch(b"\x0f\x8c", "clamp")
        c.emit(b"\xbe"); c.u32(20000)               # 1942+: 20k / 55 (Saipan)
        c.emit(b"\xbf"); c.u32(55)
        c.emit(b"\x3d"); c.u32(1958); c.branch(b"\x0f\x8c", "clamp")
        c.emit(b"\x50")                             # save year
        c.emit(b"\xba"); c.u32(TECH_HELIPAD)
        c.emit(b"\x8b\xc3"); c.branch(b"\xe8", refs["has_research"])
        c.emit(b"\x84\xc0"); c.emit(b"\x59")        # pop year -> ecx (flags preserved by pop!)
        c.branch(b"\x0f\x84", "clamp")
        c.emit(b"\xbe"); c.u32(30000)               # 1958+ w/ Helipad: 30k / 65
        c.emit(b"\xbf"); c.u32(65)
        c.emit(b"\x81\xf9"); c.u32(1975); c.branch(b"\x0f\x8c", "clamp")
        c.emit(b"\xbe"); c.u32(45000)               # 1975+ w/ Helipad: 45k / 80 (LHA)
        c.emit(b"\xbf"); c.u32(80)
        c.mark("clamp")
        # Clamp to configured limits
        c.emit(b"\x81\xfe"); c.u32(limits["CVL"]); c.branch(b"\x0f\x8e", "ac_clamp")
        c.emit(b"\xbe"); c.u32(limits["CVL"])
        c.mark("ac_clamp")
        c.emit(b"\x81\xff"); c.u32(limits["CVL_aircraft"]); c.branch(b"\x0f\x8e", "cv_clamp")
        c.emit(b"\xbf"); c.u32(limits["CVL_aircraft"])
        c.mark("cv_clamp")
        # Always cap CVL displacement by the nation's designer CV max
        c.emit(b"\x8b\xc3"); c.branch(b"\xe8", addrs["cv_cap"])
        c.emit(b"\x3b\xf0"); c.branch(b"\x0f\x8e", "done")
        c.emit(b"\x8b\xf0")                         # esi = cv_max
        c.mark("done")
        c.emit(b"\x8b\xc6\x8b\xd7")                 # eax = max_tons, edx = max_ac
        c.emit(b"\x5f\x5e\x59\x5b\xc3")             # pop edi, esi, ecx, ebx; ret
    add_fn("cvl_caps", build_cvl_caps)

    return addrs, bytes(code)


def class_patches(blob, base, allocation, limits=LIMITS, free_rules=False):
    patches = []
    # Reserve 0x40 bytes at allocation+0x8000 for the fixed helper dispatch table.
    strings = bytearray(STRINGS_OFFSET - 0x8000)
    refs = _discover_runtime_refs(blob, base)

    def add_string(value):
        while len(strings) % 4:
            strings.append(0)
        address = allocation + 0x8000 + len(strings) + 12
        strings.extend(struct.pack("<HHiI", 1200, 2, -1, len(value)))
        strings.extend(value.encode("utf-16-le") + b"\0\0")
        return address

    def add_code(builder):
        while len(strings) % 16:
            strings.append(0x90)
        addr = allocation + 0x8000 + len(strings)
        c = _Code(addr)
        builder(c)
        strings.extend(c.finish())
        return addr

    # Pre-allocate updated error messages so all strings live cleanly before code.
    msg_dd = add_string(f"A DD must be within the era displacement limit (up to {limits['DD']} tons), have at least 20 knots and have torpedoes.")
    msg_cl = add_string(f"A CL must be larger than 2000 tons, within the era displacement limit (up to {limits['CL']} tons), and have a speed of at least 17 knots.")
    msg_ca = add_string(f"Error: CA cannot exceed the era displacement limit (26000t before {CA_LARGE_CRUISER_YEAR}, {limits['CA']}t from {CA_LARGE_CRUISER_YEAR})!")
    msg_ke = add_string(f"A KE must be between 200 and the era limit (2500t / 3500t 1950+ / 4500t 1970+), and before {MODERN_TORPEDO_YEAR} have no torpedoes.")
    msg_cvl = add_string(f"A CVL must carry at least 4 aircraft and stay within the era aircraft and displacement limits (up to {limits['CVL']}t / {limits['CVL_aircraft']} aircraft).")
    msg_cvl_rep_ac = add_string(f"Error: A CVL exceeds the era aircraft limit (up to {limits['CVL_aircraft']} aircraft)!")
    msg_cvl_rep_tons = add_string(f"Error: A CVL exceeds the era displacement limit (up to {limits['CVL']} tons)!")

    # Emit shared era/tech helper routines and fill the dispatch table at allocation+0x8000.
    while len(strings) % 16:
        strings.append(0x90)
    helpers, helper_bytes = _emit_helpers(allocation + 0x8000 + len(strings), refs, limits)
    strings.extend(helper_bytes)
    for slot, name in ((HELPER_DD_CAP, "dd_cap"), (HELPER_CL_CAP, "cl_cap"), (HELPER_CA_CAP, "ca_cap"),
                       (HELPER_KE_CAP, "ke_cap"), (HELPER_CV_CAP, "cv_cap"), (HELPER_CVL_CAPS, "cvl_caps"),
                       (HELPER_SHIP_NATION, "ship_nation"), (HELPER_YEAR, "year")):
        off = slot - 0x8000
        strings[off:off+5] = b"\xe9" + struct.pack("<i", helpers[name] - (allocation + slot + 5))
        strings[off+5:off+8] = b"\x90\x90\x90"

    # 1. DD class ceiling (CheckClass): cmp dword [esi+2ch], 3800 -> call dd_class_thunk; nop; nop
    dd_ref = message_ref(blob, base, "A DD must not be larger than 3800 tons, have a speed of at least 20 knots and have torpedoes.")
    dd_cmp = dd_ref - 0x50 + unique(blob[dd_ref-0x50:dd_ref], b"\x81\x7e\x2c" + struct.pack("<I", 3800), "DD class ceiling")
    dd_class_thunk = add_code(lambda c: (
        c.emit(b"\x50"),                            # push eax
        c.branch(b"\xe8", helpers["dd_cap"]),       # eax = era DD cap
        c.emit(b"\x39\x46\x2c"),                    # cmp dword [esi+0x2c], eax
        c.emit(b"\x58\xc3"),                        # pop eax; ret (pop preserves flags)
    ))
    patches.append(patch("DD class ceiling", base + dd_cmp, blob[dd_cmp:dd_cmp+7],
                         b"\xe8" + struct.pack("<i", dd_class_thunk - (base + dd_cmp + 5)) + b"\x90\x90"))
    patches.append(patch("DD class ceiling message", base + dd_ref, blob[dd_ref:dd_ref+4], struct.pack("<I", msg_dd)))

    # 2. CL 12000 ceiling (CheckClass, 1940+): keep Protected CL (11k), pre-1928 (8k), 1928-39 (10k), Missile CL (14k) native!
    # Patch only the final 12000t cmp (eax = [esi+2ch]) to compare against cl_cap(esi).
    cl_ref = message_ref(blob, base, "A CL must be larger than 2000 tons, no larger than 12000 tons and have a speed of at least 17 knots.")
    cl_cmp = cl_ref - 0x50 + unique(blob[cl_ref-0x50:cl_ref], b"\x3d" + struct.pack("<I", 12000), "CL 12000 ceiling")
    cl_class_thunk = add_code(lambda c: (
        c.emit(b"\x50\x51"),                        # push eax (tons); push ecx
        c.emit(b"\x8b\xc6"),                        # mov eax, esi (ship)
        c.branch(b"\xe8", helpers["cl_cap"]),       # eax = era CL cap
        c.emit(b"\x8b\xc8"),                        # mov ecx, eax
        c.emit(b"\x8b\x44\x24\x04"),                # mov eax, [esp+4] (tons)
        c.emit(b"\x3b\xc1"),                        # cmp eax, ecx
        c.emit(b"\x59\x58\xc3"),                    # pop ecx; pop eax; ret (pop preserves flags)
    ))
    patches.append(patch("CL era ceiling", base + cl_cmp, blob[cl_cmp:cl_cmp+5],
                         b"\xe8" + struct.pack("<i", cl_class_thunk - (base + cl_cmp + 5))))
    patches.append(patch("CL era ceiling message", base + cl_ref, blob[cl_ref:cl_ref+4], struct.pack("<I", msg_cl)))

    # 3. CA design-report ceiling: 26000t before 1938, limits["CA"] from 1938.
    ca_ref = message_ref(blob, base, "Error: CA cannot be larger than 26000 tons!")
    ca_cmp = ca_ref - 0x10 + unique(blob[ca_ref-0x10:ca_ref], b"\x81\x7b\x2c" + struct.pack("<I", 26000), "CA class ceiling")
    ca_report_thunk = add_code(lambda c: (
        c.emit(b"\x50"),                            # push eax
        c.branch(b"\xe8", helpers["ca_cap"]),       # eax = era CA cap
        c.emit(b"\x39\x43\x2c"),                    # cmp dword [ebx+0x2c], eax
        c.emit(b"\x58\xc3"),                        # pop eax; ret
    ))
    patches.append(patch("CA class ceiling", base + ca_cmp, blob[ca_cmp:ca_cmp+7],
                         b"\xe8" + struct.pack("<i", ca_report_thunk - (base + ca_cmp + 5)) + b"\x90\x90"))
    patches.append(patch("CA class ceiling message", base + ca_ref, blob[ca_ref:ca_ref+4], struct.pack("<I", msg_ca)))

    # 4. KE class ceiling (CheckClass): cmp edi, 2500 (6 bytes at 0x5e2ffb, before frigate_type's 0x5e3001!).
    ke_ref = message_ref(blob, base, "A KE must be no larger than 2500 tons and have no torpedoes.")
    ke_cmp = ke_ref - 0x50 + unique(blob[ke_ref-0x50:ke_ref], b"\x81\xff" + struct.pack("<I", 2500), "KE class ceiling")
    if blob[ke_cmp+6:ke_cmp+18] != bytes.fromhex("7f1381ffc80000007c0b8bc6") or blob[ke_cmp+18] != 0xE8:
        raise ValueError("Unsupported KE class torpedo test.")
    ke_torp_site = ke_cmp + 18
    ke_torp_native = base + ke_torp_site + 5 + struct.unpack_from("<i", blob, ke_torp_site + 1)[0]
    ke_class_thunk = add_code(lambda c: (
        c.emit(b"\x50"),                            # push eax
        c.branch(b"\xe8", helpers["ke_cap"]),       # eax = era KE cap
        c.emit(b"\x3b\xf8"),                        # cmp edi, eax
        c.emit(b"\x58\xc3"),                        # pop eax; ret
    ))
    patches.append(patch("KE class ceiling", base + ke_cmp, blob[ke_cmp:ke_cmp+6],
                         b"\xe8" + struct.pack("<i", ke_class_thunk - (base + ke_cmp + 5)) + b"\x90"))
    patches.append(patch("KE class ceiling message", base + ke_ref, blob[ke_ref:ke_ref+4], struct.pack("<I", msg_ke)))

    # KE torpedoes allowed from MODERN_TORPEDO_YEAR (1950).
    ke_torp_thunk = add_code(lambda c: (
        c.emit(b"\x51\x8b\x0d"), c.u32(refs["year_ptr"]),
        c.emit(b"\x81\x39"), c.u32(MODERN_TORPEDO_YEAR),
        c.emit(b"\x59\x7c\x03\x33\xc0\xc3"),
        c.branch(b"\xe9", ke_torp_native),
    ))
    patches.append(patch("KE torpedoes from the modern year", base + ke_torp_site, blob[ke_torp_site:ke_torp_site+5],
                         b"\xe8" + struct.pack("<i", ke_torp_thunk - (base + ke_torp_site + 5))))

    # 5. CVL class ceiling & aircraft (CheckClass): era/tech-progressive via cvl_caps(nation).
    cvl_msg = "A CVL must have at least 4 aircraft and no more than 34 aircraft and have Displacement no more than 16 000 tons."
    cvl_ref = message_ref(blob, base, cvl_msg)
    cvl_cmp_tons = cvl_ref - 0x50 + unique(blob[cvl_ref-0x50:cvl_ref], b"\x81\x7e\x2c" + struct.pack("<I", 16000), "CVL class ceiling")
    cvl_cmp_ac = cvl_cmp_tons - 0x10 + unique(blob[cvl_cmp_tons-0x10:cvl_cmp_tons], b"\x83\xfa\x22", "CVL class aircraft")
    if cvl_cmp_tons - cvl_cmp_ac != 5 or blob[cvl_cmp_ac+3] != 0x7F or blob[cvl_cmp_tons+7] != 0x7E:
        raise ValueError("Unsupported CVL class check layout.")
    cvl_fail_addr = base + cvl_cmp_ac + 5 + struct.unpack_from("<b", blob, cvl_cmp_ac + 4)[0]
    cvl_ok_addr = base + cvl_cmp_tons + 9 + struct.unpack_from("<b", blob, cvl_cmp_tons + 8)[0]
    cvl_refit_addr = base + cvl_cmp_tons + 9  # cmp byte [eax+0xc11], 0
    cvl_class_thunk = add_code(lambda c: (
        c.emit(b"\x50"),                            # push eax (form pointer for refit check)
        c.emit(b"\x8b\xc6"),                        # mov eax, esi (ship)
        c.branch(b"\xe8", helpers["ship_nation"]),  # eax = nation
        c.branch(b"\xe8", helpers["cvl_caps"]),     # eax = max_tons, edx = max_ac
        c.emit(b"\x39\x96\xe0\x09\x00\x00"),        # cmp dword [esi+0x9e0], edx (aircraft <= max_ac?)
        c.branch(b"\x0f\x8f", "fail"),
        c.emit(b"\x39\x46\x2c"),                    # cmp dword [esi+0x2c], eax (tons <= max_tons?)
        c.branch(b"\x0f\x8e", "ok"),
        c.emit(b"\x58"),                            # pop eax (form)
        c.branch(b"\xe9", cvl_refit_addr),          # fall back to native refit flag
        c.mark("ok"),
        c.emit(b"\x58"),
        c.branch(b"\xe9", cvl_ok_addr),
        c.mark("fail"),
        c.emit(b"\x58"),
        c.branch(b"\xe9", cvl_fail_addr),
    ))
    cvl_span = (cvl_cmp_tons + 9) - cvl_cmp_ac  # 14 bytes
    patches.append(patch("CVL class era ceiling", base + cvl_cmp_ac, blob[cvl_cmp_ac:cvl_cmp_ac+cvl_span],
                         b"\xe9" + struct.pack("<i", cvl_class_thunk - (base + cvl_cmp_ac + 5)) + b"\x90" * (cvl_span - 5)))
    patches.append(patch("CVL class ceiling message", base + cvl_ref, blob[cvl_ref:cvl_ref+4], struct.pack("<I", msg_cvl)))

    # 6. CheckDDSize: keep 0x72a605 as `cmp esi, limits["DD"]` (vls_cells.py:140 reads [0x72A607]),
    #    and patch 0x72a628..0x72a633 to fix the 0x72a62a fallthrough bug AND enforce era DD tiers.
    dd_fn = rt.method_address(blob, base, "CheckDDSize") - base
    dd_hard = dd_fn + unique(blob[dd_fn:dd_fn+0x30], b"\x81\xfe" + struct.pack("<I", 3800), "DD research hard maximum")
    patches.append(patch("DD research hard maximum", base + dd_hard, blob[dd_hard:dd_hard+6],
                         b"\x81\xfe" + struct.pack("<I", limits["DD"])))
    # Locate the `>3500` 0x343 research check right after dd_hard:
    # test al, al (84 c0); je +7 (74 07); mov bl, 1 (b3 01); jmp exit (e9 <rel32>)
    dd_fall = dd_hard + unique(blob[dd_hard:dd_hard+0x30], b"\x84\xc0\x74\x07\xb3\x01\xe9", "CheckDDSize 0x343 fallthrough")
    dd_fail_jump = base + dd_hard + 8               # xor ebx, ebx; jmp exit (0x72a60d)
    dd_exit_addr = base + dd_fall + 11 + struct.unpack_from("<i", blob, dd_fall + 7)[0]
    dd_size_thunk = add_code(lambda c: (
        c.emit(b"\x84\xc0"),                        # test al, al (HasResearchId(0x343))
        c.branch(b"\x0f\x84", dd_fail_jump),        # NOT researched -> fail (no fallthrough to 0x33c!)
        c.branch(b"\xe8", helpers["dd_cap"]),       # eax = era DD cap
        c.emit(b"\x3b\xf0"),                        # cmp esi, eax (tons <= era DD cap?)
        c.branch(b"\x0f\x8f", dd_fail_jump),        # over era cap -> fail
        c.emit(b"\xb3\x01"),                        # mov bl, 1
        c.branch(b"\xe9", dd_exit_addr),            # return True
    ))
    patches.append(patch("DD research 0x343 fallthrough & era cap", base + dd_fall, blob[dd_fall:dd_fall+11],
                         b"\xe9" + struct.pack("<i", dd_size_thunk - (base + dd_fall + 5)) + b"\x90" * 6))

    # 7. Designer CV limit: wrap GetMaxCarrierDisplacement (native until Supercarriers 0xdf, then Area 18 + 1840..1844).
    cv_ref = message_ref(blob, base, "Error:  Building nation cannot build carriers larger than ")
    cv_calls = [off for off in range(cv_ref-0x30, cv_ref+0x40)
                if blob[off] == 0xe8 and base + off + 5 + struct.unpack_from("<i", blob, off+1)[0] == refs["get_max_cv"]]
    if len(cv_calls) != 2:
        raise ValueError("Unexpected designer carrier displacement checks.")
    for index, off in enumerate(cv_calls):
        patches.append(patch(f"Designer CV limit {index+1}", base + off, blob[off:off+5],
                             b"\xe8" + struct.pack("<i", helpers["cv_cap"] - (base + off + 5))))

    # 8. Design-report rules: by default (free_rules=False), restore all TPS checks, tech/year gates,
    #    armour/balance/displacement/class-identity rules, and CV/CVL minima; only keep era-progressive
    #    CVL report checks and modern DD 6" DP (>=1960 & 0x343).
    if free_rules:
        patches += freed_error_patches(blob, base) + [catapult_patch(blob, base)]
    else:
        # CVL design-report max aircraft: cmp dword [ebx+9e0h], 22h -> call cvl_report_ac_thunk; nop; nop
        rep_ac_ref = message_ref(blob, base, "Error: A CVL cannot have more than 34 aircraft!")
        rep_ac_cmp = rep_ac_ref - 0x20 + unique(blob[rep_ac_ref-0x20:rep_ac_ref], b"\x83\xbb\xe0\x09\x00\x00\x22", "CVL report aircraft")
        cvl_rep_ac_thunk = add_code(lambda c: (
            c.emit(b"\x50\x52"),                    # push eax; push edx
            c.emit(b"\x8b\x86\x63\x0c\x00\x00"),    # mov eax, [esi+0xc63] (building nation)
            c.branch(b"\xe8", helpers["cvl_caps"]), # edx = max_ac
            c.emit(b"\x39\x93\xe0\x09\x00\x00"),    # cmp dword [ebx+0x9e0], edx
            c.emit(b"\x5a\x58\xc3"),                # pop edx; pop eax; ret
        ))
        patches.append(patch("CVL report era aircraft", base + rep_ac_cmp, blob[rep_ac_cmp:rep_ac_cmp+7],
                             b"\xe8" + struct.pack("<i", cvl_rep_ac_thunk - (base + rep_ac_cmp + 5)) + b"\x90\x90"))
        patches.append(patch("CVL report era aircraft message", base + rep_ac_ref, blob[rep_ac_ref:rep_ac_ref+4],
                             struct.pack("<I", msg_cvl_rep_ac)))

        # CVL design-report max displacement: cmp dword [ebx+2ch], 16000 -> call cvl_report_tons_thunk; nop; nop
        rep_t_ref = message_ref(blob, base, "Error: A CVL cannot have displacement of more than 16 000 tons!")
        rep_t_cmp = rep_t_ref - 0x20 + unique(blob[rep_t_ref-0x20:rep_t_ref], b"\x81\x7b\x2c" + struct.pack("<I", 16000), "CVL report displacement")
        cvl_rep_tons_thunk = add_code(lambda c: (
            c.emit(b"\x50\x52"),                    # push eax; push edx
            c.emit(b"\x8b\x86\x63\x0c\x00\x00"),    # mov eax, [esi+0xc63] (building nation)
            c.branch(b"\xe8", helpers["cvl_caps"]), # eax = max_tons
            c.emit(b"\x39\x43\x2c"),                # cmp dword [ebx+0x2c], eax
            c.emit(b"\x5a\x58\xc3"),                # pop edx; pop eax; ret
        ))
        patches.append(patch("CVL report era displacement", base + rep_t_cmp, blob[rep_t_cmp:rep_t_cmp+7],
                             b"\xe8" + struct.pack("<i", cvl_rep_tons_thunk - (base + rep_t_cmp + 5)) + b"\x90\x90"))
        patches.append(patch("CVL report era displacement message", base + rep_t_ref, blob[rep_t_ref:rep_t_ref+4],
                             struct.pack("<I", msg_cvl_rep_tons)))

        # Modern DD 6" DP main guns: allow cal == 6" DP on DD/KE when year >= 1960 and HasResearchId(nation, 0x343).
        dd_dp_ref = message_ref(blob, base, "Error: 6 inch dual purpose guns can not be used as main amament for DD.")
        dd_dp_start = dd_dp_ref - 1                 # mov edx, <msg> (5 bytes)
        if blob[dd_dp_start] != 0xBA or blob[dd_dp_start-2] != 0x7C:
            raise ValueError("Unsupported DD 6in DP check layout.")
        dd_dp_skip = base + dd_dp_start + struct.unpack_from("<b", blob, dd_dp_start - 1)[0]
        dd_dp_orig = blob[dd_dp_start:dd_dp_start+5]
        dd_dp_thunk = add_code(lambda c: (
            c.emit(b"\x83\x7b\x6d\x06"),            # cmp dword [ebx+0x6d], 6 (only 6", not >6"!)
            c.branch(b"\x0f\x85", "emit_err"),
            c.branch(b"\xe8", helpers["year"]),
            c.emit(b"\x3d"), c.u32(DD_6IN_DP_YEAR),
            c.branch(b"\x0f\x8c", "emit_err"),
            c.emit(b"\x8b\x86\x63\x0c\x00\x00"),    # mov eax, [esi+0xc63] (building nation)
            c.emit(b"\xba"), c.u32(TECH_DD_3800),   # 0x343
            c.branch(b"\xe8", refs["has_research"]),
            c.emit(b"\x84\xc0"),
            c.branch(b"\x0f\x85", dd_dp_skip),      # allowed!
            c.mark("emit_err"),
            c.emit(dd_dp_orig),
            c.branch(b"\xe9", base + dd_dp_start + 5),
        ))
        patches.append(patch("Modern DD 6in DP (>=1960 & 0x343)", base + dd_dp_start, dd_dp_orig,
                             b"\xe9" + struct.pack("<i", dd_dp_thunk - (base + dd_dp_start + 5))))

    # 9. DP triple/quad mounts require twin DP research (always active).
    while len(strings) % 16:
        strings.append(0)
    clamp, calls = dp_mount_clamp(blob, base, allocation + 0x8000 + len(strings))
    strings.extend(clamp)
    return patches + calls, bytes(strings)


def lead(*parts):
    """Instructions that may come before a rule's message load: bytes literally, an int that many any bytes."""
    return re.compile(b"".join(re.escape(p) if isinstance(p, bytes) else b".{%d}" % p for p in parts)+rb"\Z", re.S)


# The designer's checks that hold opt-in freed rules (only applied when free_rules=True).
CHECKS = dict(
    report=((lead(b"\x8d\x45\xfc"), lead(b"\xc6\x45\xfa\x00"), lead(b"\x33\xd2\x8b\x45\xf4\x8b\x08\xff\x51\x3c")),
            b"\xc6\x45\xfa\x00"),                                                        # the design report
    turrets=((lead(b"\x8b\x45\xfc"), lead(b"\xc6\x45\xfb\x00")), b"\xc6\x45\xfb\x00"),     # TurretCheck
    mount=((lead(b"\x8b\x45\x08"), lead(b"\xc6\x45\xff\x00")), b"\xc6\x45\xff\x00"),      # mount guns, position, superimposed
    armour=((lead(b"\x8b\xc7"), lead(b"\x33\xdb")), b"\x33\xdb"),
    balance=((lead(b"\x8b\x04\x24"),), b"\xc6\x44\x24\x04\x00"),
    launchers=((lead(b"\x8d\x45\xf0\x0f\xb7\x56\x08\xe8", 4, b"\x8b\x4d\xf0\x8b\x45\xfc"),), b"\xc6\x45\xfb\x00"),
)
# Opt-in sandbox freed rules (disabled by default; enabled only with free_rules=True).
FREED_ERRORS = (
    ("Error: A seaplane carrier cannot have displacement of more than 14 000 tons!", 1),
    ("Ship type cannot have unit machinery", 1), ("Ship type cannot have TPS", 1),
    ("Hull is too narrow for speed > 21 kt and triple/quad turrets in A or Y positions and TPS more than 1.", 1),
    ("Hull is too narrow for speed > 23 kt and triple/quad turrets in A or Y positions and TPS more than 0.", 1),
    ("Error: A ship with this displacement can have a maximum total of ", 1),
    ("Error: Carriers cannot have armour scheme protected cruiser", 1),
    ("Error:  A CVL must have at least 4 aircraft!", 1), ("Error: A CVL cannot have more than 34 aircraft!", 1),
    ("Error: A CVL cannot have displacement of more than 16 000 tons!", 1),
    ("Error: A CV must have more than 34 aircraft or more than 16 000 tons displacement!", 1),
    ("Error: A CV must have more than 24 aircraft!", 1), ("Error: A CVL must have a displacement of at least 6 000 tons!", 1),
    ("Error: A CVL must have a speed of at least 15 knots!", 1), ("Error: A CV must have a speed of at least 20 knots!", 1),
    ("Error:  The design board will not authorise such a large ship without at least 8 x 8 in guns!", 1),
    ("Error:  The design board will not authorise such a large ship without at least 8 x 6 in guns!", 1),
    ("Error: Displacement of at least 500 tons is necessary for depth charge throwers!", 1),
    ("Error: Displacement of at least 900 tons is necessary to carry 4 depth charge throwers!", 1),
    ("Error: Only DD and KE can carry depth charge throwers! Depth charge throwers removed", 1),
    ("Error:  Displacement of 600 tons is necessary for ASW mortars!", 1),
    ("Error:  Ship type cannot carry ASW mortars/rockets! ASW mortar removed.", 1),
    ("Error:  Displacement of 300 tons is necessary for extra depth charge storage!", 1),
    ("Error:  Only DD and KE can carry depth charges! Extra depth charges removed.", 1),
    ("Error:  Only DD and KE can carry minesweeping gear! Minesweeping gear removed.", 1),
    ("Error: Ships of type KE have max speed 24 knots (unless missile corvettes and tech developed).", 1),
    ("Error: Aircraft carriers cannot have aluminium superstructure.", 1),
    ("Error! Ships of type ", 2),   # BB, BC and CA without an armour deck
    ("Error: Destroyers cannot be armoured!", 1),
    ("Error: AMC cannot have speed above 21 knots before 1925!", 1), ("Error: AMC cannot have speed above 25 knots!", 1),
    ("Error: Ships with all or nothing armour scheme cannot have narrow belt!", 1),
    ("Error: Protected cruisers cannot have narrow belt!", 1),
    ("Error: Ships with this armour scheme cannot have upper belt!", 1),
    ("Error: If a ship has cross deck fire, it cannot have more than 4 secondary guns above 3 in calibre not in casemates!", 1),
    ("Error: Long range ships cannot have low freeboard!", 1), ("Error: Long range ships cannot have cramped accomodation!", 1),
    ("Error: AMC cannot be larger than 26000 tons!", 1),
    ("Error: Ship type cannot be equipped with catapults!", 1),
    ("Error: Ships must have at least 10 000 tons displacement to operate heavy SAM systems!", 1),
    ("Error: Ships must have at least 3 600 tons displacement to operate medium SAM systems!", 1),
    ("Error: 6 inch dual purpose guns can not be used as main amament for DD.", 1),
    ("Error: Dual purpose guns as main amament not allowed for AMC.", 1),
    ("Error: Destroyers cannot be specially fitted for colonial service!", 1),
    ("Error: Ships fitted for colonial service cannot have cramped accomodation!", 1),
    ("Error: Ships fitted for colonial service cannot have short range!", 1),
    ("Error: Ships fitted for colonial service must have a displacement of at least 1500 tons!", 1),
    ("Error: Only ships of type CL, DD, KE or AMC can carry mines! Mines removed.", 1),
    ("Error: Ship can carry a maximum of ", 1),
    ("Error: Too many and/or too heavy secondary guns for displacement!", 3),
    ("Error: Too many tertiary guns for displacement!", 1),
    ("Error: Director for secondary guns not developed for ships smaller than CA.", 1),
    ("Error: Unarmoured ships can have a maximum gun calibre of 6 inches", 1),
    ("Error: This ship has too many medium or heavy turrets!", 1), ("Error: This ship has too many heavy turrets!", 1),
    ("Error: Triple secondary turrets not possible for this ship type!", 1),
    ("Error: Ship has to much unused displacement! Maximum is 5%, which on this ship means ", 1),
)
FREED_REASONS = (
    ("turrets", "Cannot have guns in casemates on ships smaller than 1200 tons!"),
    ("turrets", "Casemate guns cannot be larger than 10 in!"),
    ("turrets", "Triple or quadruple gun mounts not allowed on this ship type!"),
    ("turrets", "Cannot have double wing turrets with long guns > 8 inches on ships smaller than 15 000 tons!"),
    ("turrets", "Cannot have double wing turrets for main battery guns > 7 inches on ships smaller than 10 000 tons!"),
    ("turrets", "Ship type can not have centerline gun mounts!"),
    ("turrets", "Protected cruisers can have a maximum of 2 centerline turrets"),
    ("mount", "Triple mounts not allowed for DD"), ("mount", "Quadruple mounts not allowed for CL"),
    ("mount", "Only single turrets are allowed for this ship type"),
    ("mount", "Only single turrets allowed in positions 1,2,3 or 4 if long guns and displacement < 14 000 tons"),
    ("mount", "Superimposed turrets for this ship type not allowed"),
    ("armour", "Belt extended armour cannot be thicker than belt!"),
    ("armour", "Upper belt armour cannot be thicker than belt!"),
    ("armour", "Deck extended armour cannot be more than two inches thicker than deck armor!"),
    ("armour", "Deck extended armour cannot be thicker than deck!"),
    ("armour", "Deck armour cannot be thicker than belt armour!"),
    ("armour", "Ship must have belt armour if it has armoured guns"),
    ("balance", "Turrets are not balanced!"),
    ("launchers", "Torpedo mounts, missiles or catapults are not balanced! Mount: "),
)
FREED_PREFIXED = (
    ("report", "Error: Turret ", ": Protected cruisers can have double turrets in position A and Y only!"),
    ("report", "Error: Turret ", ": Triple or quadruple turrets not allowed in wing positions!"),
    ("report", "Error: Turret ", ": Double turrets for calibres larger than 6 in not allowed on CL!"),
    ("turrets", "Error: Turret: ", ". Twin DP 5 inch guns not allowed on ships below 1800 tons."),
)


def error_skip(blob, base, label, start, inside, check):
    """Jump over one rule. `start` loads its message; the conditional jump just before the
    block skips it when the rule is met, so the block is replaced by a jump to that target."""
    leads, flag = CHECKS[check]
    for pattern in leads:
        found = pattern.search(blob, max(0, start-0x20), start)
        if found:
            start = found.start()
    if 0x70 <= blob[start-2] <= 0x7f:
        end = start+struct.unpack_from("<b", blob, start-1)[0]
    elif blob[start-6] == 0x0f and 0x80 <= blob[start-5] <= 0x8f:
        end = start+struct.unpack_from("<i", blob, start-4)[0]
    else:
        raise ValueError(f"Unsupported game build: no guard for {label}")
    if not start < inside < end or flag not in blob[start:end]:
        raise ValueError(f"Unsupported game build: unexpected rule block for {label}")
    jump = b"\xeb"+bytes([end-start-2]) if end-start-2 < 0x80 else b"\xe9"+struct.pack("<i", end-start-5)
    return patch(label, base+start, blob[start:start+len(jump)], jump)


def freed_error_patches(blob, base):
    patches = []
    for message, count in FREED_ERRORS:
        refs = message_refs(blob, base, message)
        if len(refs) != count:
            raise ValueError(f"Unsupported game build: {message} has {len(refs)} checks.")
        for index, ref in enumerate(refs):
            label = "Freed rule: "+message.replace("Error:", "").replace("Error!", "").strip()+(f" #{index+1}" if count > 1 else "")
            patches.append(error_skip(blob, base, label, ref-1, ref, "report"))
    for check, message in FREED_REASONS:
        ref = message_ref(blob, base, message)
        patches.append(error_skip(blob, base, "Freed rule: "+message.strip(), ref-1, ref, check))
    for check, prefix, message in FREED_PREFIXED:
        literal = struct.pack("<I", len(prefix))+prefix.encode("utf-16-le")+b"\0\0"

        def pushes_prefix(at):   # push <a copy of the prefix literal>
            pointer = struct.unpack_from("<I", blob, at+1)[0]-base
            return blob[at] == 0x68 and 4 <= pointer and blob[pointer-4:pointer-4+len(literal)] == literal
        ref = message_ref(blob, base, message)
        start = max((at for at in range(ref-0x40, ref-1) if pushes_prefix(at)), default=None)
        if start is None:
            raise ValueError(f"Unsupported game build: no message prefix for {message}")
        patches.append(error_skip(blob, base, "Freed rule: Turret"+message, start, ref, check))
    return patches


def dp_mount_clamp(blob, base, address):
    """Dual purpose triple and quadruple mounts need the twin mount's research instead of being
    refused: the designer's calls to the native DP test (EAX calibre, EDX guns per mount) ask
    about two guns when a mount has three or four. The AI's own calls stay native."""
    ref = message_ref(blob, base, ". Dual purpose mountings not allowed for triple or quadruple mounts.")
    site = ref-0x60+unique(blob[ref-0x60:ref], b"\x8b\x56\x04\x8b\x43\x6d\xe8", "turret DP test")+6
    test = base+site+5+struct.unpack_from("<i", blob, site+1)[0]
    calls = [site]   # TurretCheck; then the report's secondary and tertiary checks
    for message, setup in (("Error: Secondary guns - Building nation has not developed dual purpose mountings for that calibre or gun combination.",
                            b"\x8b\x93\xb6\x00\x00\x00\x8b\x43\x71\xe8"),
                           ("Error: Tertiary guns - Building nation has not developed dual purpose mountings for that calibre or gun combination.",
                            b"\x8b\x93\xba\x00\x00\x00\x8b\x43\x75\xe8")):
        ref = message_ref(blob, base, message)
        calls.append(ref-0x40+unique(blob[ref-0x40:ref], setup, "report DP test")+len(setup)-1)
    # The form's checkbox states: the design is loaded from the form ([ebx+0E6Ch]) just before.
    designer = {off for m in re.finditer(rb"\x8b[\x83\x93\x9b\xab\xb3\xbb]\x6c\x0e\x00\x00", blob)
                for off in range(m.end(), m.end()+16)
                if blob[off] == 0xe8 and base+off+5+struct.unpack_from("<i", blob, off+1)[0] == test}
    if len(designer) != 8:
        raise ValueError(f"Unsupported game build: {len(designer)} designer DP checkbox tests.")
    code = b"\x83\xfa\x03\x7c\x0a\x83\xfa\x04\x7f\x05\xba\x02\x00\x00\x00\xe9"+struct.pack("<i", test-(address+20))
    plans = [patch("DP triple/quad mounts: twin research", base+off, blob[off:off+5],
                   b"\xe8"+struct.pack("<i", address-(base+off+5))) for off in sorted(set(calls) | designer)]
    return code, plans


def catapult_patch(blob, base):
    """Opt-in (free_rules=True): jump past the designer's catapult type switch."""
    ref = message_ref(blob, base, "Ship type cannot have catapults")
    start = ref-0x60+unique(blob[ref-0x60:ref], b"\x0f\xb6\x86\xd3\x09\x00\x00\x83\xf8\x0e\x0f\x87", "catapult type switch")
    tail = ref+4+5                          # after the message's string assignment
    if blob[tail:tail+3] != b"\x33\xdb\xe9":   # xor ebx, ebx; jmp exit
        raise ValueError("Unsupported game build: catapult rule exit.")
    exit = tail+7+struct.unpack_from("<i", blob, tail+3)[0]
    return patch("Freed rule: catapult counts by ship type", base+start, blob[start:start+5],
                 b"\xe9"+struct.pack("<i", exit-(start+5)))


def extended_table(original_rows, max_tons=200000):
    """Preserve 1..90kt exactly; extrapolate only supported speed columns.

    Above 90kt this is a transparent estimate, not calibrated historical ship
    machinery: HP(D) = HP(90kt) * (D/90kt)**(2/3). Invalid speeds stay invalid.
    An extra endpoint makes native interpolation at the upper edge safe.
    """
    if len(original_rows) != 90*100:
        raise ValueError("Unexpected native machinery table dimensions.")
    first = struct.unpack_from("<25i", original_rows)
    last = struct.unpack_from("<25i", original_rows, 89*100)
    if first[0] <= 0 or last[0] < first[0] or not any(v > 0 for v in last):
        raise ValueError("The native machinery table is not initialized.")
    out = bytearray(100) + bytearray(original_rows)
    for kilotons in range(91, max_tons//1000+2):
        row = [round(v*(kilotons/90)**(2/3)) if v > 0 else v for v in last]
        out.extend(struct.pack("<25i", *row))
    return bytes(out)


def interpolation_thunk(address, resume, skip, limit=200):
    code = b"\x3d"+struct.pack("<I", limit)+b"\x0f\x8f"
    code += struct.pack("<i", skip-(address+11))
    code += b"\xe9"+struct.pack("<i", resume-(address+16))
    return code


def classification_thunk(address, original, limits=LIMITS, allocation=None):
    """Keep an explicitly selected expanded class in the designer only, enforcing class identity
    (calibre, belt armour, flight deck) and, when `allocation` is supplied, live era/tech caps.

    The native class validator still checks armament, speed and minima. The
    AI's calls to SuggestShipType are deliberately not redirected.
    """
    c = _Code(address)
    live = allocation is not None
    # Save EDX, ECX, ESI (we use ESI = ship when calling helpers, ECX = tons).
    c.emit(b"\x52\x51\x56\x8b\xf0")                     # push edx; push ecx; push esi; mov esi, eax (ship)
    c.emit(b"\x0f\xb6\x96\xd3\x09\x00\x00")             # movzx edx, byte [esi+0x9d3] (type)
    c.emit(b"\x8b\x4e\x2c")                             # mov ecx, dword [esi+0x2c] (tons)
    for value, name in ((9, "DD"), (4, "CL"), (10, "KE"), (6, "CVL"), (3, "CA")):
        c.emit(b"\x83\xfa" + bytes([value]))
        c.branch(b"\x0f\x84", name)
    c.branch(b"\xe9", "fallback")

    # CA: from 1938+, 4000 < tons <= ca_cap, cal <= 12", belt <= 10" (20 half-in), no flight deck.
    c.mark("CA")
    if live:
        c.branch(b"\xe8", allocation + HELPER_YEAR)
        c.emit(b"\x3d"); c.u32(CA_LARGE_CRUISER_YEAR); c.branch(b"\x0f\x8c", "fallback")
    c.emit(b"\x81\xf9"); c.u32(4000); c.branch(b"\x0f\x8e", "fallback")
    if live:
        c.branch(b"\xe8", allocation + HELPER_CA_CAP)
        c.emit(b"\x3b\xc8"); c.branch(b"\x0f\x8f", "fallback")
    else:
        c.emit(b"\x81\xf9"); c.u32(limits["CA"]); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x83\x7e\x6d" + bytes([CA_MAX_CALIBRE])); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x83\x7e\x40" + bytes([CA_MAX_BELT])); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x80\xbe\xd9\x09\x00\x00\x00"); c.branch(b"\x0f\x85", "fallback")
    c.emit(b"\xb8\x03\x00\x00\x00"); c.branch(b"\xe9", "return")

    # DD: 3800 < tons <= dd_cap, cal <= 6", belt == 0, no flight deck.
    c.mark("DD")
    c.emit(b"\x81\xf9"); c.u32(3800); c.branch(b"\x0f\x8e", "fallback")
    if live:
        c.branch(b"\xe8", allocation + HELPER_DD_CAP)
        c.emit(b"\x3b\xc8"); c.branch(b"\x0f\x8f", "fallback")
    else:
        c.emit(b"\x81\xf9"); c.u32(limits["DD"]); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x83\x7e\x6d" + bytes([DD_MAX_CALIBRE])); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x83\x7e\x40" + bytes([DD_MAX_BELT])); c.branch(b"\x0f\x85", "fallback")
    c.emit(b"\x80\xbe\xd9\x09\x00\x00\x00"); c.branch(b"\x0f\x85", "fallback")
    c.emit(b"\xb8\x09\x00\x00\x00"); c.branch(b"\xe9", "return")

    # CL: non-protected only (when live), 12000 < tons <= cl_cap(ship), cal <= 6", belt <= 4" (8 half-in), no flight deck.
    c.mark("CL")
    if live:
        c.emit(b"\x80\xbe\x9f\x09\x00\x00\x00"); c.branch(b"\x0f\x84", "fallback")  # protected CL stays native
    c.emit(b"\x81\xf9"); c.u32(12000); c.branch(b"\x0f\x8e", "fallback")
    if live:
        c.emit(b"\x8b\xc6"); c.branch(b"\xe8", allocation + HELPER_CL_CAP)
        c.emit(b"\x3b\xc8"); c.branch(b"\x0f\x8f", "fallback")
    else:
        c.emit(b"\x81\xf9"); c.u32(limits["CL"]); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x83\x7e\x6d" + bytes([CL_MAX_CALIBRE])); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x83\x7e\x40" + bytes([CL_MAX_BELT])); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x80\xbe\xd9\x09\x00\x00\x00"); c.branch(b"\x0f\x85", "fallback")
    c.emit(b"\xb8\x04\x00\x00\x00"); c.branch(b"\xe9", "return")

    # KE: 2500 < tons <= ke_cap, cal <= 6", belt <= 1" (2 half-in), no flight deck.
    c.mark("KE")
    c.emit(b"\x81\xf9"); c.u32(2500); c.branch(b"\x0f\x8e", "fallback")
    if live:
        c.branch(b"\xe8", allocation + HELPER_KE_CAP)
        c.emit(b"\x3b\xc8"); c.branch(b"\x0f\x8f", "fallback")
    else:
        c.emit(b"\x81\xf9"); c.u32(limits["KE"]); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x83\x7e\x6d" + bytes([KE_MAX_CALIBRE])); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x83\x7e\x40" + bytes([KE_MAX_BELT])); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x80\xbe\xd9\x09\x00\x00\x00"); c.branch(b"\x0f\x85", "fallback")
    c.emit(b"\xb8\x0a\x00\x00\x00"); c.branch(b"\xe9", "return")

    # CVL: flight deck (when live), 6000 <= tons <= max_tons, 4 <= aircraft <= max_ac,
    #      and only in the expanded range (tons > 16000 or aircraft > 34).
    c.mark("CVL")
    if live:
        c.emit(b"\x80\xbe\xd9\x09\x00\x00\x00"); c.branch(b"\x0f\x84", "fallback")  # must have flight deck
    c.emit(b"\x81\xf9"); c.u32(6000); c.branch(b"\x0f\x8c", "fallback")
    c.emit(b"\x83\xbe\xe0\x09\x00\x00\x04"); c.branch(b"\x0f\x8c", "fallback")
    if live:
        c.emit(b"\x8b\xc6"); c.branch(b"\xe8", allocation + HELPER_SHIP_NATION)
        c.branch(b"\xe8", allocation + HELPER_CVL_CAPS)  # eax = max_tons, edx = max_ac
        c.emit(b"\x3b\xc8"); c.branch(b"\x0f\x8f", "fallback")
        c.emit(b"\x39\x96\xe0\x09\x00\x00"); c.branch(b"\x0f\x8f", "fallback")
    else:
        c.emit(b"\x81\xf9"); c.u32(limits["CVL"]); c.branch(b"\x0f\x8f", "fallback")
        c.emit(b"\x83\xbe\xe0\x09\x00\x00" + bytes([limits["CVL_aircraft"]])); c.branch(b"\x0f\x8f", "fallback")
    c.emit(b"\x81\xf9"); c.u32(16000); c.branch(b"\x0f\x8f", "CVL_accept")
    c.emit(b"\x83\xbe\xe0\x09\x00\x00\x22"); c.branch(b"\x0f\x8e", "fallback")
    c.mark("CVL_accept")
    c.emit(b"\xb8\x06\x00\x00\x00")
    c.mark("return")
    c.emit(b"\x5e\x59\x5a\xc3")                         # pop esi; pop ecx; pop edx; ret
    c.mark("fallback")
    c.emit(b"\x8b\xc6\x5e\x59\x5a")                     # mov eax, esi (restore ship); pop esi, ecx, edx
    c.branch(b"\xe9", original)
    return c.finish()


def classification_patch(blob, base, allocation, limits=LIMITS):
    getter = rt.method_address(blob, base, "SuggestShipType")
    ref = message_ref(blob, base, "A DD must not be larger than 3800 tons, have a speed of at least 20 knots and have torpedoes.")
    calls = [off for off in range(max(0, ref-0x1000), ref)
             if blob[off] == 0xe8 and base+off+5+struct.unpack_from("<i", blob, off+1)[0] == getter]
    if len(calls) != 1:
        raise ValueError("Cannot uniquely identify designer-only class suggestion.")
    off, address = calls[0], allocation+SUGGESTION_OFFSET
    return (patch("Designer class suggestion", base+off, blob[off:off+5],
                  b"\xe8"+struct.pack("<i", address-(base+off+5))),
            classification_thunk(address, getter, limits, allocation=allocation))


def machinery_patches(blob, base, allocation, limits=LIMITS):
    ref = message_ref(blob, base, "Illegal displacement")
    start = blob.rfind(b"\x55\x8b\xec", max(0, ref-0x100), ref)
    if start < 0:
        raise ValueError("Cannot identify machinery calculation entry.")
    body = blob[start:start+0x260]
    table_match = list(re.finditer(rb"\x69\x3c\x85(.{4})\xe8\x03\x00\x00", body, re.DOTALL))
    if len(table_match) != 1:
        raise ValueError("Unsupported machinery lookup instructions.")
    native_table, = struct.unpack("<I", table_match[0].group(1))
    new_table = allocation+0x1000
    plans = []
    for delta, expected in ((0, 1), (100, 3)):
        pointer = struct.pack("<I", native_table+delta)
        offsets = [m.start() for m in re.finditer(re.escape(pointer), body)]
        if len(offsets) != expected:
            raise ValueError("Unexpected number of machinery table references.")
        for off in offsets:
            plans.append(patch("Extended machinery table", base+start+off, pointer, struct.pack("<I", new_table+delta)))
    offset = start+unique(body, b"\x83\xf8\x5a\x7f", "machinery interpolation edge")
    branch = struct.unpack_from("<b", blob, offset+4)[0]
    trampoline = allocation+0x100
    # Interpolate up to the last extended kiloton row; extended_table adds its endpoint.
    code = interpolation_thunk(trampoline, base+offset+5, base+offset+5+branch, limits["overall"]//1000)
    plans.append(patch("Machinery interpolation edge", base+offset, blob[offset:offset+5],
                       b"\xe9"+struct.pack("<i", trampoline-(base+offset+5))))
    instruction = b"\x81\x7b\x2c"+struct.pack("<I", 90000)
    offset = start+unique(body, instruction, "machinery hard maximum")
    # Enable the new range only after all lookup references have been redirected.
    plans.append(patch("Machinery hard maximum", base+offset, instruction, instruction[:-4]+struct.pack("<I", limits["overall"])))
    return plans, native_table, new_table, code, base+start
