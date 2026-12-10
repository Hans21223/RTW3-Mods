"""Extend RTW3Loader's Naval Guns +.dll from 20 in to 40 in when big-guns is active.

In-memory runtime patches only — zero edits to Naval Guns +.dll on disk.
Called at the end of big_guns.attach() ONLY when Naval Guns +.dll is loaded in
RTW3.exe and matches its exact verified native bytes (ASLR relocation-aware).
"""
import struct

DLL_NAME = "naval guns +.dll"
REF_DLL_BASE = 0x67340000
TEXT_RVA = 0x1000
MAX_CALIBRE = 40
NATIVE_GUNS = 0x11D
GUNS = 0xBC00                      # big_guns.GUNS (TBuilderNation.Guns[0..41])
TABLES_LOADED_RVA = 0x230180       # 0x67570180 - 0x67340000: forces 2-40" reload
TABLE_COUNT = 5
TABLE_SLOTS = MAX_CALIBRE + 1      # 41 doubles per table
TABLE_STRIDE = TABLE_SLOTS * 8     # 328 bytes per table (5 * 328 = 1640 bytes)
ALLOC_SIZE = 0x1000                # 4 KB page for the 5 double[41] tables

# All 57 instructions in Naval Guns +.dll referencing TBuilderNation.Guns[] (+0x11D).
GUN_OFFSET_SITES = (
    (0x02AF9, "8d9c811d010000"), (0x0C90D, "8b948a1d010000"), (0x0F2E0, "8d831d010000"),
    (0x0F2F4, "8b84b31d010000"), (0x0F88B, "8d861d010000"), (0x10622, "8b948a1d010000"),
    (0x1066C, "8b848a1d010000"), (0x113FD, "8b948a1d010000"), (0x124C0, "8b94831d010000"),
    (0x12EEB, "83bc901d01000009"), (0x159F4, "8b94931d010000"), (0x15A00, "8b84831d010000"),
    (0x15AA7, "83bc821d01000009"), (0x1824A, "8d871d010000"), (0x19575, "8b948a1d010000"),
    (0x1ABFB, "8b84901d010000"), (0x1B51B, "8b94881d010000"), (0x1B6AF, "8b8c901d010000"),
    (0x1B8A0, "8b84811d010000"), (0x1C343, "83bc8a1d01000009"), (0x1C8D0, "83bc861d01000009"),
    (0x1C8E8, "83bc8e1d01000009"), (0x1C91A, "83bc8e1d01000009"), (0x1CA4A, "8b94901d010000"),
    (0x1E46C, "8d811d010000"), (0x1E4C4, "8b84831d010000"), (0x1ECB4, "ba1d010000"),
    (0x1F2EC, "ba1d010000"), (0x1F47C, "051d010000"), (0x1F979, "8d801d010000"),
    (0x203EE, "8d04ad1d010000"), (0x207D8, "ba1d010000"), (0x21033, "051d010000"),
    (0x240D2, "ba1d010000"), (0x24636, "ba1d010000"), (0x2485C, "ba1d010000"),
    (0x24879, "8d861d010000"), (0x24C28, "8bbc901d010000"), (0x24DB7, "8b84901d010000"),
    (0x255DD, "8b84881d010000"), (0x26441, "8b948a1d010000"), (0x2A17F, "8b84821d010000"),
    (0x2ABED, "8b94811d010000"), (0x2E4A8, "8b84901d010000"), (0x2EFEA, "8bb4901d010000"),
    (0x2F682, "8b94b11d010000"), (0x2F7D0, "8b948a1d010000"), (0x31B4E, "8d831d010000"),
    (0x31E0F, "8bb4821d010000"), (0x31E61, "8b84901d010000"), (0x31E9D, "8b8c911d010000"),
    (0x375CD, "051d010000"), (0x37AF9, "ba1d010000"), (0x37B0D, "8d871d010000"),
    (0x37F3D, "8b848f1d010000"), (0x38019, "8b849f1d010000"), (0x3840F, "39840b1d010000"),
)

# 51 verified (unsigned)(cal - 2) <= 0x12 checks (excludes 0x1fe59/0x23efb/0x23f37 which index stack int[21]).
CAL_RANGE_12_SITES = (
    (0x02AE9, "83fa12"), (0x07009, "83fa12"), (0x0C908, "83fb12"), (0x0F2CE, "83f812"),
    (0x1061D, "83fb12"), (0x10667, "83fb12"), (0x113F8, "83fb12"), (0x124BB, "83fe12"),
    (0x12EE6, "83fe12"), (0x159EF, "83fe12"), (0x159FB, "83ff12"), (0x15A42, "83ff12"),
    (0x15AA2, "83f912"), (0x19568, "83fa12"), (0x1ABF2, "83fe12"), (0x1B117, "83f812"),
    (0x1B512, "83fa12"), (0x1B6A2, "83bd00f9ffff12"), (0x1B89B, "83fa12"), (0x1C33C, "83fd12"),
    (0x1C887, "83f812"), (0x1C8C7, "83f912"), (0x1C915, "83ff12"), (0x1C94C, "83ff12"),
    (0x1CA41, "83f912"), (0x1E4BB, "83fa12"), (0x1EE99, "83f812"), (0x1F611, "83f812"),
    (0x1FD1A, "83f812"), (0x20AEF, "83f812"), (0x24C6F, "83f912"), (0x24DB2, "83f912"),
    (0x255D4, "83fe12"), (0x260CE, "83f812"), (0x263E3, "83f812"), (0x26432, "83fa12"),
    (0x26909, "83f812"), (0x29D2B, "83f812"), (0x29F8C, "83fa12"), (0x2A176, "83fa12"),
    (0x2ABE4, "83fb12"), (0x2C141, "83f812"), (0x2E51A, "83fb12"), (0x2EFE5, "83f912"),
    (0x2F67D, "83ff12"), (0x2F7C7, "83fb12"), (0x31E06, "83f912"), (0x31E5C, "83f912"),
    (0x31E98, "83f812"), (0x376EC, "83f812"), (0x381C7, "83f812"),
)

# Explicit calibre loop/range bounds (excludes 0x1c4ce & 0x2ea35 Shell/Charge Weight 0.50..1.50 loops,
# BarrelMax 0x0ee58/0x24e35, UpgradeUse stack 0x37ae7..0x383f6, and diagnostic log counters).
EXPLICIT_BOUNDS = (
    (0x018AA, "83f911", MAX_CALIBRE - 3),   # interpolate: cal - 2 <= 37 (so cal+1 <= 40)
    (0x02C04, "83f915", MAX_CALIBRE + 1),   # calibre table reader loop: 2..40
    (0x02CF8, "83f815", MAX_CALIBRE + 1),   # calibre table clear loop: 0..40
    (0x15988, "83f813", MAX_CALIBRE - 1),   # fractional calibre max whole inch: <= 39 (up to 39.5")
    (0x1C375, "83ff13", MAX_CALIBRE - 1),   # Gun Designer 0x7d3 CB_SETITEMDATA research-lock loop: 0..38 (2..40")
    (0x1C8F7, "83f914", MAX_CALIBRE),       # Gun Designer calibre upper check
    (0x1C929, "83f813", MAX_CALIBRE - 1),   # nearest-researched-calibre search radius: 1..39
    (0x24C3A, "83fb15", MAX_CALIBRE + 1),   # Starting-fleet gun builder loop
    (0x2E4D9, "83fe15", MAX_CALIBRE + 1),   # Nation Data / Guns tab loop 1
    (0x2E7CC, "83fe15", MAX_CALIBRE + 1),   # Gun Designer calibre ComboBox (0x7d3)
    (0x32715, "83f914", MAX_CALIBRE),       # Battle calibre clamp
)

# RTW3 GunTable (0x723634) and OrdnanceTable (0x77FDE4) RVA / size sites in Naval Guns +.dll.
# (rva, native_hex, imm_offset, kind, extra_offset)
RTW3_TABLE_SITES = (
    (0x02B62, "ba00130000", 1, "gun_size", 0),            # 19*0x100 -> 39*0x100 (0x2700)
    (0x02B67, "8d8334367200", 2, "gun_table", 0),         # GunTable[2]
    (0x02BA2, "8d934c367200", 2, "gun_table", 0x18),      # GunTable[2] + 0x18
    (0x02B8E, "bad2020000", 1, "ord_size", 0),            # 19*0x26 (0x2D2) -> 39*0x26 (0x5CA)
    (0x02B88, "8d8330fe7700", 2, "ord_table", 2 * 0x26),  # OrdnanceTable[2]
    (0x02B9C, "8db336fe7700", 2, "ord_table", 2 * 0x26 + 6),  # OrdnanceTable[2].weight
    (0x07028, "8dac01e4fd7700", 3, "ord_table", 0),       # OrdnanceTable[cal]
    (0x1B546, "8d8c02e4fd7700", 3, "ord_table", 0),       # OrdnanceTable[cal]
    (0x1BB37, "8d8c02e4fd7700", 3, "ord_table", 0),       # OrdnanceTable[cal]
)

# All 19 references to the 5 double[21] calibre BSS tables in Naval Guns +.dll.
# (rva, ref_hex_at_0x67340000, addr_offset, table_index, elem_index)
BSS_TABLE_REFS = (
    (0x02BD2, "dd1ccde8595867", 3, 0, 0),
    (0x02BDC, "dd1ccd905a5867", 3, 1, 0),
    (0x02BE3, "dd1ccd385b5867", 3, 2, 0),
    (0x02BF0, "dd1ccde05b5867", 3, 3, 0),
    (0x02BFA, "dd1ccd885c5867", 3, 4, 0),
    (0x02C09, "dd05185a5867", 2, 0, 6),
    (0x02C19, "dd05f05a5867", 2, 1, 12),
    (0x02C29, "dd05e85c5867", 2, 4, 12),
    (0x02C35, "dd05985b5867", 2, 2, 12),
    (0x02CD2, "dd14c5885c5867", 3, 4, 0),
    (0x02CD9, "dd14c5e05b5867", 3, 3, 0),
    (0x02CE0, "dd14c5385b5867", 3, 2, 0),
    (0x02CE7, "dd14c5905a5867", 3, 1, 0),
    (0x02CEE, "dd1cc5e8595867", 3, 0, 0),
    (0x07E0A, "b8385b5867", 1, 2, 0),
    (0x07E69, "b8e05b5867", 1, 3, 0),
    (0x07E95, "b8e8595867", 1, 0, 0),
    (0x07EC0, "b8905a5867", 1, 1, 0),
    (0x07EDD, "b8885c5867", 1, 4, 0),
)


def plans(dll_text, dll_base, rtw3_base, new_gun_table, new_ordnance, new_bss_tables):
    """Build verified in-memory patch plans extending Naval Guns +.dll from 20 in to 40 in.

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
    """If Naval Guns +.dll is loaded in pid and matches its verified bytes, extend it to 40 in.

    Returns a dict suitable for storing in big_guns_report.json (or None if DLL is not loaded).
    """
    import launch
    import week_display as memory
    import weekly_runtime as rt

    dll_base = launch._find_module_base(pid, DLL_NAME)
    if not dll_base:
        return None
    # Read Naval Guns +.dll's .text section (vsz = 0x39078)
    dll_text = rt.read(handle, dll_base + TEXT_RVA, 0x39100)
    page = rt.K.VirtualAllocEx(handle, None, ALLOC_SIZE, 0x3000, 0x40)
    if not page:
        raise rt.win_error("Cannot allocate 40in calibre tables for Naval Guns +.dll")
    try:
        items = plans(dll_text, dll_base, rtw3_base, new_gun_table, new_ordnance, page)
    except ValueError:
        rt.K.VirtualFreeEx(handle, page, 0, 0x8000)
        return {"dll_base": dll_base, "skipped": "unrecognized_version", "patches": []}

    # Zero-initialize the 4 KB page and apply all DLL patches transactionally
    memory.write(handle, page, b"\x00" * ALLOC_SIZE)
    applied = []
    try:
        for item in items:
            rt.write_code(handle, item["address"], bytes.fromhex(item["original"]), bytes.fromhex(item["replacement"]))
            applied.append(item)
        # Force Naval Guns +.dll to re-read its 2-40" calibre tables on next access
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
