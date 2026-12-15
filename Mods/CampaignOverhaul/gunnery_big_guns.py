"""Extend RTW3Loader's Naval Guns +.dll (v0.8.9) from 20 in to 40 in when big-guns is active.

In-memory runtime patches only — zero edits to Naval Guns +.dll on disk.
Called at the end of big_guns.attach() ONLY when Naval Guns +.dll (v0.8.9) is loaded in
RTW3.exe and matches its exact verified native bytes (ASLR relocation-aware).
"""
import struct

DLL_NAME = "naval guns +.dll"
REF_DLL_BASE = 0x67340000
TEXT_RVA = 0x1000
TEXT_READ_SIZE = 0x3B100           # v0.8.9 .text vsz = 0x3afe8
MAX_CALIBRE = 40
NATIVE_GUNS = 0x11D
GUNS = 0xBC00                      # big_guns.GUNS (TBuilderNation.Guns[0..41])
TABLES_LOADED_RVA = 0x243120       # 0x67583120 - 0x67340000: forces 2-40" reload
TABLE_COUNT = 5
TABLE_SLOTS = MAX_CALIBRE + 1      # 41 doubles per table
TABLE_STRIDE = TABLE_SLOTS * 8     # 328 bytes per table (5 * 328 = 1640 bytes)
ALLOC_SIZE = 0x1000                # 4 KB page for the 5 double[41] tables

# All 55 instructions in Naval Guns +.dll v0.8.9 referencing TBuilderNation.Guns[] (+0x11D).
GUN_OFFSET_SITES = (
    (0x02B59, "8d9c811d010000"), (0x0FD08, "8b94931d010000"), (0x0FE20, "8d831d010000"),
    (0x0FE41, "8b84931d010000"), (0x105DB, "8d861d010000"), (0x13B3C, "8b84931d010000"),
    (0x13B9C, "8b8c931d010000"), (0x150B7, "8b84931d010000"), (0x15460, "8b9c961d010000"),
    (0x154E3, "83bc901d01000009"), (0x16AE2, "83bc971d01000009"), (0x1929A, "8d871d010000"),
    (0x1AEE4, "8b84901d010000"), (0x1D414, "8b84961d010000"), (0x1DD1B, "8b94881d010000"),
    (0x1DEC9, "8b8c901d010000"), (0x1E0D7, "8b84901d010000"), (0x1EBE3, "83bc971d01000009"),
    (0x1F1C9, "83bc931d01000009"), (0x1F1E3, "83bc901d01000009"), (0x1F234, "83bc901d01000009"),
    (0x1F37D, "8b94911d010000"), (0x1F710, "8d811d010000"), (0x1F77B, "8b84931d010000"),
    (0x1FF84, "ba1d010000"), (0x205CC, "ba1d010000"), (0x2075C, "051d010000"),
    (0x20C59, "8d801d010000"), (0x2181E, "8d04ad1d010000"), (0x21B58, "ba1d010000"),
    (0x223C3, "051d010000"), (0x2552F, "ba1d010000"), (0x25A66, "ba1d010000"),
    (0x25C8C, "ba1d010000"), (0x25CA9, "8d871d010000"), (0x26080, "8bbc901d010000"),
    (0x267C2, "8b84901d010000"), (0x26E87, "8b84881d010000"), (0x27C4B, "8bb4901d010000"),
    (0x2C9E7, "8b84901d010000"), (0x2D39E, "8d831d010000"), (0x2D68E, "8bb4861d010000"),
    (0x2D6F3, "8bb4861d010000"), (0x2D743, "8b84811d010000"), (0x2E0C5, "8b9c961d010000"),
    (0x31A60, "8b84911d010000"), (0x329DF, "8b94861d010000"), (0x32B5F, "8bb4811d010000"),
    (0x32D02, "8b84831d010000"), (0x3953D, "051d010000"), (0x39A69, "ba1d010000"),
    (0x39A7D, "8d831d010000"), (0x39EAD, "8b848e1d010000"), (0x39F8B, "8b849f1d010000"),
    (0x3A3B2, "39840f1d010000"),
)

# 50 verified (unsigned)(cal - 2) <= 0x12 checks in v0.8.9 (excludes stack int[21] array and switch-table sites).
CAL_RANGE_12_SITES = (
    (0x02B49, "83fa12"), (0x06C03, "83f812"), (0x07552, "83f812"), (0x0FD03, "83f912"),
    (0x13B37, "83f812"), (0x13B97, "83f812"), (0x150B2, "83f812"), (0x1545B, "83f812"),
    (0x154DE, "83f912"), (0x16ADD, "83f812"), (0x1AED7, "83f812"), (0x1D40B, "83f812"),
    (0x1D909, "83f812"), (0x1DD12, "83fa12"), (0x1DEBA, "83f812"), (0x1E0CC, "83f812"),
    (0x1EBDC, "83f812"), (0x1F167, "83f812"), (0x1F1C0, "83f812"), (0x1F22C, "83f812"),
    (0x1F282, "83f812"), (0x1F374, "83f812"), (0x1F776, "83f812"), (0x20166, "83f812"),
    (0x208F1, "83f812"), (0x2152C, "83f812"), (0x21E6F, "83f812"), (0x2530B, "83f812"),
    (0x25347, "83f812"), (0x260DF, "83f912"), (0x267BD, "83f912"), (0x26E7E, "83fe12"),
    (0x27A06, "83f812"), (0x27BF1, "83f812"), (0x27C42, "83fe12"), (0x28353, "83f812"),
    (0x2C54F, "83f812"), (0x2C7D2, "83f812"), (0x2C9DE, "83f812"), (0x2D685, "83fa12"),
    (0x2D6EE, "83fa12"), (0x2D73A, "83fa12"), (0x2E0BC, "83f812"), (0x2F5E1, "83f812"),
    (0x31AF0, "83f812"), (0x329DA, "83ff12"), (0x32B54, "83fa12"), (0x32CF9, "83fa12"),
    (0x3965C, "83f812"), (0x3A137, "83f812"),
)

# Explicit 8-bit calibre loop/range bounds in v0.8.9 (excludes 0x1ed8e & 0x31fff Shell/Charge Weight 0.50..1.50 loops,
# BarrelMax .rdata table, UpgradeUse stack arrays, and diagnostic log counters).
EXPLICIT_BOUNDS = (
    (0x018BC, "83f911", MAX_CALIBRE - 3),   # downward interpolate: cal - 3 <= 37 (3..40")
    (0x01911, "83f911", MAX_CALIBRE - 3),   # upward interpolate: cal - 2 <= 37 (so cal+1 <= 40")
    (0x02C64, "83f915", MAX_CALIBRE + 1),   # calibre table reader loop: 2..40
    (0x02D58, "83f815", MAX_CALIBRE + 1),   # calibre table clear loop: 0..40
    (0x06C48, "83fa13", MAX_CALIBRE - 1),   # nearest-researched-calibre helper search radius: 1..39
    (0x1EC19, "83fd13", MAX_CALIBRE - 1),   # Gun Designer 0x7d3 CB_SETITEMDATA research-lock loop: 0..38 (2..40")
    (0x1F1F6, "83f814", MAX_CALIBRE),       # Gun Designer calibre upper check
    (0x1F243, "83f913", MAX_CALIBRE - 1),   # nearest-researched-calibre search radius: 1..39
    (0x26092, "83fb15", MAX_CALIBRE + 1),   # Starting-fleet gun builder loop
    (0x31A95, "83fe15", MAX_CALIBRE + 1),   # Nation Data / Guns tab loop 1
    (0x31DA4, "83fe15", MAX_CALIBRE + 1),   # Gun Designer calibre ComboBox (0x7d3)
    (0x345D5, "83f914", MAX_CALIBRE),       # Battle calibre clamp
)

# Explicit 32-bit tenths-of-an-inch calibre bounds.
# (rva, native_hex, imm_offset, new_val)
EXPLICIT_BOUNDS_32 = (
    (0x0FE04, "3dbd000000", 1, MAX_CALIBRE * 10 + 5 - 16),  # cal_tenths - 16 <= 389 (1.6"..40.5")
    (0x16B07, "81f9c3000000", 2, MAX_CALIBRE * 10 - 5),     # fractional calibre max: <= 39.5" (395 tenths)
    (0x1EC4C, "3dc3000000", 1, MAX_CALIBRE * 10 - 5),       # Gun Designer +.1..+.5 lock: <= 39.5"
    (0x32DF9, "81f9c3000000", 2, MAX_CALIBRE * 10 - 5),     # Gun Designer fractional calibre lock: <= 39.5"
)

# RTW3 GunTable (0x723634) and OrdnanceTable (0x77FDE4) RVA / size sites in Naval Guns +.dll v0.8.9.
# (rva, native_hex, imm_offset, kind, extra_offset)
RTW3_TABLE_SITES = (
    (0x02BC2, "ba00130000", 1, "gun_size", 0),                # 19*0x100 -> 39*0x100 (0x2700)
    (0x02BC7, "8d8334367200", 2, "gun_table", 0),             # GunTable[2]
    (0x02C02, "8d934c367200", 2, "gun_table", 0x18),          # GunTable[2] + 0x18
    (0x02BEE, "bad2020000", 1, "ord_size", 0),                # 19*0x26 (0x2D2) -> 39*0x26 (0x5CA)
    (0x02BE8, "8d8330fe7700", 2, "ord_table", 2 * 0x26),      # OrdnanceTable[2]
    (0x02BFC, "8db336fe7700", 2, "ord_table", 2 * 0x26 + 6),  # OrdnanceTable[2].weight
    (0x07563, "8dac11e4fd7700", 3, "ord_table", 0),           # OrdnanceTable[cal]
    (0x1DD46, "8d8c02e4fd7700", 3, "ord_table", 0),           # OrdnanceTable[cal]
    (0x1E387, "8d8c02e4fd7700", 3, "ord_table", 0),           # OrdnanceTable[cal]
)

# All 19 references to the 5 double[21] calibre BSS tables in Naval Guns +.dll v0.8.9.
# (rva, ref_hex_at_0x67340000, addr_offset, table_index, elem_index)
BSS_TABLE_REFS = (
    (0x02C32, "dd1ccda8895967", 3, 0, 0),
    (0x02C3C, "dd1ccd508a5967", 3, 1, 0),
    (0x02C43, "dd1ccdf88a5967", 3, 2, 0),
    (0x02C50, "dd1ccda08b5967", 3, 3, 0),
    (0x02C5A, "dd1ccd488c5967", 3, 4, 0),
    (0x02C69, "dd05d8895967", 2, 0, 6),
    (0x02C79, "dd05b08a5967", 2, 1, 12),
    (0x02C89, "dd05a88c5967", 2, 4, 12),
    (0x02C95, "dd05588b5967", 2, 2, 12),
    (0x02D32, "dd14c5488c5967", 3, 4, 0),
    (0x02D39, "dd14c5a08b5967", 3, 3, 0),
    (0x02D40, "dd14c5f88a5967", 3, 2, 0),
    (0x02D47, "dd14c5508a5967", 3, 1, 0),
    (0x02D4E, "dd1cc5a8895967", 3, 0, 0),
    (0x0834A, "b8f88a5967", 1, 2, 0),
    (0x083AF, "b8a08b5967", 1, 3, 0),
    (0x083FA, "b8a8895967", 1, 0, 0),
    (0x08420, "b8508a5967", 1, 1, 0),
    (0x08441, "b8488c5967", 1, 4, 0),
)


def plans(dll_text, dll_base, rtw3_base, new_gun_table, new_ordnance, new_bss_tables):
    """Build verified in-memory patch plans extending Naval Guns +.dll v0.8.9 from 20 in to 40 in.

    dll_text: bytes of Naval Guns +.dll's .text section (starting at dll_base + TEXT_RVA).
    """
    from hull_rules import patch
    dll_delta = dll_base - REF_DLL_BASE
    out = []

    def check(rva, expected):
        off = rva - TEXT_RVA
        if off < 0 or off + len(expected) > len(dll_text) or dll_text[off:off + len(expected)] != expected:
            raise ValueError(f"Naval Guns +.dll mismatch at +0x{rva:x}.")

    old_11d = struct.pack("<I", NATIVE_GUNS)
    new_bc00 = struct.pack("<I", GUNS)
    for rva, hx in GUN_OFFSET_SITES:
        old = bytes.fromhex(hx)
        check(rva, old)
        new = old.replace(old_11d, new_bc00, 1)
        out.append(patch(f"Gunnery 40in: nation Guns (+0x{rva:x})", dll_base + rva, old, new))

    for rva, hx in CAL_RANGE_12_SITES:
        old = bytes.fromhex(hx)
        check(rva, old)
        new = old[:-1] + bytes([MAX_CALIBRE - 2])
        out.append(patch(f"Gunnery 40in: cal range (+0x{rva:x})", dll_base + rva, old, new))

    for rva, hx, new_val in EXPLICIT_BOUNDS:
        old = bytes.fromhex(hx)
        check(rva, old)
        new = old[:-1] + bytes([new_val])
        out.append(patch(f"Gunnery 40in: bound (+0x{rva:x})", dll_base + rva, old, new))

    for rva, hx, imm_off, new_val in EXPLICIT_BOUNDS_32:
        old = bytes.fromhex(hx)
        check(rva, old)
        new = bytearray(old)
        struct.pack_into("<I", new, imm_off, new_val)
        out.append(patch(f"Gunnery 40in: bound32 (+0x{rva:x})", dll_base + rva, old, bytes(new)))

    for rva, hx, imm_off, kind, extra in RTW3_TABLE_SITES:
        old = bytes.fromhex(hx)
        check(rva, old)
        if kind == "gun_size":
            val = (MAX_CALIBRE - 1) * 0x100
        elif kind == "ord_size":
            val = (MAX_CALIBRE - 1) * 0x26
        elif kind == "gun_table":
            val = (new_gun_table + extra - rtw3_base) & 0xFFFFFFFF
        elif kind == "ord_table":
            val = (new_ordnance + extra - rtw3_base) & 0xFFFFFFFF
        else:
            raise ValueError(f"Unknown table site kind: {kind}")
        new = bytearray(old)
        struct.pack_into("<I", new, imm_off, val)
        out.append(patch(f"Gunnery 40in: {kind} (+0x{rva:x})", dll_base + rva, old, bytes(new)))

    for rva, hx, addr_off, tbl_idx, elem_idx in BSS_TABLE_REFS:
        old = bytearray.fromhex(hx)
        ref_va = struct.unpack_from("<I", old, addr_off)[0]
        struct.pack_into("<I", old, addr_off, (ref_va + dll_delta) & 0xFFFFFFFF)
        old_bytes = bytes(old)
        check(rva, old_bytes)
        new = bytearray(old_bytes)
        struct.pack_into("<I", new, addr_off, (new_bss_tables + tbl_idx * TABLE_STRIDE + elem_idx * 8) & 0xFFFFFFFF)
        out.append(patch(f"Gunnery 40in: bss table {tbl_idx}[{elem_idx}] (+0x{rva:x})", dll_base + rva, old_bytes, bytes(new)))

    return out


def attach_to_loaded(handle, pid, rtw3_base, new_gun_table, new_ordnance):
    """If Naval Guns +.dll (v0.8.9) is loaded in pid and matches its verified bytes, extend it to 40 in.

    Returns a dict suitable for storing in big_guns_report.json (or None if DLL is not loaded).
    """
    import launch
    import week_display as memory
    import weekly_runtime as rt

    dll_base = launch._find_module_base(pid, DLL_NAME)
    if not dll_base:
        return None
    dll_text = rt.read(handle, dll_base + TEXT_RVA, TEXT_READ_SIZE)
    page = rt.K.VirtualAllocEx(handle, None, ALLOC_SIZE, 0x3000, 0x40)
    if not page:
        raise rt.win_error("Cannot allocate 40in calibre tables for Naval Guns +.dll")
    try:
        items = plans(dll_text, dll_base, rtw3_base, new_gun_table, new_ordnance, page)
    except ValueError:
        rt.K.VirtualFreeEx(handle, page, 0, 0x8000)
        return {"dll_base": dll_base, "skipped": "unrecognized_version", "patches": []}

    memory.write(handle, page, b"\x00" * ALLOC_SIZE)
    applied = []
    try:
        for item in items:
            rt.write_code(handle, item["address"], bytes.fromhex(item["original"]), bytes.fromhex(item["replacement"]))
            applied.append(item)
        memory.write(handle, dll_base + TABLES_LOADED_RVA, struct.pack("<I", 0))
    except Exception:
        for item in reversed(applied):
            rt.write_code(handle, item["address"], bytes.fromhex(item["replacement"]), bytes.fromhex(item["original"]))
        rt.K.VirtualFreeEx(handle, page, 0, 0x8000)
        raise
    return {"dll_base": dll_base, "page": page, "patches": items, "max_calibre": MAX_CALIBRE}


def detach_from_loaded(handle, pid, saved_gunnery):
    """Restore Naval Guns +.dll patches if still loaded at the same base."""
    if not saved_gunnery or not saved_gunnery.get("patches"):
        return
    import launch
    import week_display as memory
    import weekly_runtime as rt

    dll_base = launch._find_module_base(pid, DLL_NAME)
    if dll_base != saved_gunnery.get("dll_base"):
        return
    for item in reversed(saved_gunnery["patches"]):
        rt.write_code(handle, item["address"], bytes.fromhex(item["replacement"]), bytes.fromhex(item["original"]))
    memory.write(handle, dll_base + TABLES_LOADED_RVA, struct.pack("<I", 0))
