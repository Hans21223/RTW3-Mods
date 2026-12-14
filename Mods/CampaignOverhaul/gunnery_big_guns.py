"""Extend RTW3Loader's Naval Guns +.dll (v0.8.6) from 20 in to 40 in when big-guns is active.

In-memory runtime patches only — zero edits to Naval Guns +.dll on disk.
Called at the end of big_guns.attach() ONLY when Naval Guns +.dll (v0.8.6) is loaded in
RTW3.exe and matches its exact verified native bytes (ASLR relocation-aware).
"""
import struct

DLL_NAME = "naval guns +.dll"
REF_DLL_BASE = 0x67340000
TEXT_RVA = 0x1000
TEXT_READ_SIZE = 0x3AD00           # v0.8.6 .text vsz = 0x3abf8
MAX_CALIBRE = 40
NATIVE_GUNS = 0x11D
GUNS = 0xBC00                      # big_guns.GUNS (TBuilderNation.Guns[0..41])
TABLES_LOADED_RVA = 0x242120       # 0x67582120 - 0x67340000: forces 2-40" reload
TABLE_COUNT = 5
TABLE_SLOTS = MAX_CALIBRE + 1      # 41 doubles per table
TABLE_STRIDE = TABLE_SLOTS * 8     # 328 bytes per table (5 * 328 = 1640 bytes)
ALLOC_SIZE = 0x1000                # 4 KB page for the 5 double[41] tables

# All 55 instructions in Naval Guns +.dll v0.8.6 referencing TBuilderNation.Guns[] (+0x11D).
GUN_OFFSET_SITES = (
    (0x02AD9, "8d9c811d010000"), (0x0FBA8, "8b94931d010000"), (0x0FCC0, "8d831d010000"),
    (0x0FCE1, "8b84931d010000"), (0x1027B, "8d861d010000"), (0x137DC, "8b84931d010000"),
    (0x1383C, "8b8c931d010000"), (0x14D57, "8b84931d010000"), (0x15100, "8b9c961d010000"),
    (0x15183, "83bc901d01000009"), (0x16782, "83bc971d01000009"), (0x18F3A, "8d871d010000"),
    (0x1AB84, "8b84901d010000"), (0x1D0B4, "8b84961d010000"), (0x1D9BB, "8b94881d010000"),
    (0x1DB69, "8b8c901d010000"), (0x1DD77, "8b84901d010000"), (0x1E883, "83bc971d01000009"),
    (0x1EE69, "83bc931d01000009"), (0x1EE83, "83bc901d01000009"), (0x1EED4, "83bc901d01000009"),
    (0x1F01D, "8b94911d010000"), (0x1F3B0, "8d811d010000"), (0x1F41B, "8b84931d010000"),
    (0x1FC24, "ba1d010000"), (0x2026C, "ba1d010000"), (0x203FC, "051d010000"),
    (0x208F9, "8d801d010000"), (0x214BE, "8d04ad1d010000"), (0x217F8, "ba1d010000"),
    (0x22053, "051d010000"), (0x252A5, "ba1d010000"), (0x256E6, "ba1d010000"),
    (0x2590C, "ba1d010000"), (0x25929, "8d871d010000"), (0x25D00, "8bbc901d010000"),
    (0x26442, "8b84901d010000"), (0x26B07, "8b84881d010000"), (0x278BC, "8bb4901d010000"),
    (0x2C687, "8b84901d010000"), (0x2D03E, "8d831d010000"), (0x2D32E, "8bb4861d010000"),
    (0x2D393, "8bb4861d010000"), (0x2D3E3, "8b84811d010000"), (0x2DD65, "8b9c961d010000"),
    (0x31680, "8b84911d010000"), (0x325FF, "8b94861d010000"), (0x3277F, "8bb4811d010000"),
    (0x32922, "8b84831d010000"), (0x3915D, "051d010000"), (0x39689, "ba1d010000"),
    (0x3969D, "8d831d010000"), (0x39ACD, "8b848e1d010000"), (0x39BAB, "8b849f1d010000"),
    (0x39FD2, "39840f1d010000"),
)

# 49 verified (unsigned)(cal - 2) <= 0x12 checks in v0.8.6 (excludes stack int[21] array and switch-table sites).
CAL_RANGE_12_SITES = (
    (0x02AC9, "83fa12"), (0x073F2, "83f812"), (0x0FBA3, "83f912"), (0x137D7, "83f812"),
    (0x13837, "83f812"), (0x14D52, "83f812"), (0x150FB, "83f812"), (0x1517E, "83f912"),
    (0x1677D, "83f812"), (0x1AB77, "83f812"), (0x1D0AB, "83f812"), (0x1D5A9, "83f812"),
    (0x1D9B2, "83fa12"), (0x1DB5A, "83f812"), (0x1DD6C, "83f812"), (0x1E87C, "83f812"),
    (0x1EE07, "83f812"), (0x1EE60, "83f812"), (0x1EECC, "83f812"), (0x1EF22, "83f812"),
    (0x1F014, "83f812"), (0x1F416, "83f812"), (0x1FE06, "83f812"), (0x20591, "83f812"),
    (0x211CC, "83f812"), (0x21B0F, "83f812"), (0x24F7B, "83f812"), (0x24FB7, "83f812"),
    (0x25D5F, "83f912"), (0x2643D, "83f912"), (0x26AFE, "83fe12"), (0x2767E, "83f812"),
    (0x2784D, "83f812"), (0x278B3, "83fe12"), (0x27F10, "83f812"), (0x2C1EF, "83f812"),
    (0x2C472, "83f812"), (0x2C67E, "83f812"), (0x2D325, "83fa12"), (0x2D38E, "83fa12"),
    (0x2D3DA, "83fa12"), (0x2DD5C, "83f812"), (0x2F281, "83f812"), (0x31710, "83f812"),
    (0x325FA, "83ff12"), (0x32774, "83fa12"), (0x32919, "83fa12"), (0x3927C, "83f812"),
    (0x39D57, "83f812"),
)

# Explicit 8-bit calibre loop/range bounds in v0.8.6 (excludes 0x1ea2e & 0x31c1f Shell/Charge Weight 0.50..1.50 loops,
# BarrelMax .rdata table, UpgradeUse stack arrays, and diagnostic log counters).
EXPLICIT_BOUNDS = (
    (0x018BC, "83f911", MAX_CALIBRE - 3),   # downward interpolate: cal - 3 <= 37 (3..40")
    (0x01911, "83f911", MAX_CALIBRE - 3),   # upward interpolate: cal - 2 <= 37 (so cal+1 <= 40")
    (0x02BE4, "83f915", MAX_CALIBRE + 1),   # calibre table reader loop: 2..40
    (0x02CD8, "83f815", MAX_CALIBRE + 1),   # calibre table clear loop: 0..40
    (0x1E8B9, "83fd13", MAX_CALIBRE - 1),   # Gun Designer 0x7d3 CB_SETITEMDATA research-lock loop: 0..38 (2..40")
    (0x1EE96, "83f814", MAX_CALIBRE),       # Gun Designer calibre upper check
    (0x1EEE3, "83f913", MAX_CALIBRE - 1),   # nearest-researched-calibre search radius: 1..39
    (0x25D12, "83fb15", MAX_CALIBRE + 1),   # Starting-fleet gun builder loop
    (0x316B5, "83fe15", MAX_CALIBRE + 1),   # Nation Data / Guns tab loop 1
    (0x319C4, "83fe15", MAX_CALIBRE + 1),   # Gun Designer calibre ComboBox (0x7d3)
    (0x341F5, "83f914", MAX_CALIBRE),       # Battle calibre clamp
)

# Explicit 32-bit tenths-of-an-inch calibre bounds introduced in v0.8.6.
# (rva, native_hex, imm_offset, new_val)
EXPLICIT_BOUNDS_32 = (
    (0x0FCA4, "3dbd000000", 1, MAX_CALIBRE * 10 + 5 - 16),  # cal_tenths - 16 <= 389 (1.6"..40.5")
    (0x167A7, "81f9c3000000", 2, MAX_CALIBRE * 10 - 5),     # fractional calibre max: <= 39.5" (395 tenths)
    (0x1E8EC, "3dc3000000", 1, MAX_CALIBRE * 10 - 5),       # Gun Designer +.1..+.5 lock: <= 39.5"
    (0x32A19, "81f9c3000000", 2, MAX_CALIBRE * 10 - 5),     # Gun Designer fractional calibre lock: <= 39.5"
)

# RTW3 GunTable (0x723634) and OrdnanceTable (0x77FDE4) RVA / size sites in Naval Guns +.dll v0.8.6.
# (rva, native_hex, imm_offset, kind, extra_offset)
RTW3_TABLE_SITES = (
    (0x02B42, "ba00130000", 1, "gun_size", 0),                # 19*0x100 -> 39*0x100 (0x2700)
    (0x02B47, "8d8334367200", 2, "gun_table", 0),             # GunTable[2]
    (0x02B82, "8d934c367200", 2, "gun_table", 0x18),          # GunTable[2] + 0x18
    (0x02B6E, "bad2020000", 1, "ord_size", 0),                # 19*0x26 (0x2D2) -> 39*0x26 (0x5CA)
    (0x02B68, "8d8330fe7700", 2, "ord_table", 2 * 0x26),      # OrdnanceTable[2]
    (0x02B7C, "8db336fe7700", 2, "ord_table", 2 * 0x26 + 6),  # OrdnanceTable[2].weight
    (0x07403, "8dac11e4fd7700", 3, "ord_table", 0),           # OrdnanceTable[cal]
    (0x1D9E6, "8d8c02e4fd7700", 3, "ord_table", 0),           # OrdnanceTable[cal]
    (0x1E027, "8d8c02e4fd7700", 3, "ord_table", 0),           # OrdnanceTable[cal]
)

# All 19 references to the 5 double[21] calibre BSS tables in Naval Guns +.dll v0.8.6.
# (rva, ref_hex_at_0x67340000, addr_offset, table_index, elem_index)
BSS_TABLE_REFS = (
    (0x02BB2, "dd1ccda8795967", 3, 0, 0),
    (0x02BBC, "dd1ccd507a5967", 3, 1, 0),
    (0x02BC3, "dd1ccdf87a5967", 3, 2, 0),
    (0x02BD0, "dd1ccda07b5967", 3, 3, 0),
    (0x02BDA, "dd1ccd487c5967", 3, 4, 0),
    (0x02BE9, "dd05d8795967", 2, 0, 6),
    (0x02BF9, "dd05b07a5967", 2, 1, 12),
    (0x02C09, "dd05a87c5967", 2, 4, 12),
    (0x02C15, "dd05587b5967", 2, 2, 12),
    (0x02CB2, "dd14c5487c5967", 3, 4, 0),
    (0x02CB9, "dd14c5a07b5967", 3, 3, 0),
    (0x02CC0, "dd14c5f87a5967", 3, 2, 0),
    (0x02CC7, "dd14c5507a5967", 3, 1, 0),
    (0x02CCE, "dd1cc5a8795967", 3, 0, 0),
    (0x081EA, "b8f87a5967", 1, 2, 0),
    (0x0824F, "b8a07b5967", 1, 3, 0),
    (0x0829A, "b8a8795967", 1, 0, 0),
    (0x082C0, "b8507a5967", 1, 1, 0),
    (0x082E1, "b8487c5967", 1, 4, 0),
)


def plans(dll_text, dll_base, rtw3_base, new_gun_table, new_ordnance, new_bss_tables):
    """Build verified in-memory patch plans extending Naval Guns +.dll v0.8.6 from 20 in to 40 in.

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
    """If Naval Guns +.dll (v0.8.6) is loaded in pid and matches its verified bytes, extend it to 40 in.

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
