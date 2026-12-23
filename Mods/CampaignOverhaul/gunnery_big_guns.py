"""Extend RTW3Loader's Naval Guns +.dll (v0.8.x) from 20 in to 40 in when big-guns is active.

In-memory runtime patches only — zero edits to Naval Guns +.dll on disk.
Called at the end of big_guns.attach() ONLY when Naval Guns +.dll is loaded in RTW3.exe.
Uses dynamic PE-header + Capstone structural discovery (ASLR relocation-aware, fail-closed)
so minor 0.8.x updates do not require manual RVA rebasing.
"""
from pathlib import Path
import struct
import sys

DLL_NAME = "naval guns +.dll"
MAX_CALIBRE = 40
NATIVE_GUNS = 0x11D
GUNS = 0xBC00                      # big_guns.GUNS (TBuilderNation.Guns[0..41])
GUN_TABLE_RVA = 0x723634           # RTW3.exe GunTable[2]
ORD_TABLE_RVA = 0x77FDE4           # RTW3.exe OrdnanceTable[0]
GUN_BLOCK = 0x100
ORD_RECORD = 0x26
NATIVE_SLOTS = 21
NATIVE_TABLE_BYTES = NATIVE_SLOTS * 8  # 168 bytes (0xA8) per native double[21] table
# Allow 5..8 double[21] calibre tables (5 in v0.8.x, 6 in v0.9.x with deck penetration).
MIN_TABLE_COUNT = 5
MAX_TABLE_COUNT = 8
TABLE_SLOTS = MAX_CALIBRE + 1      # 41 doubles per table
TABLE_STRIDE = TABLE_SLOTS * 8     # 328 bytes per table (up to 8 * 328 = 2624 <= 4096 bytes)
ALLOC_SIZE = 0x1000                # 4 KB page for the double[41] tables


def _load_capstone():
    try:
        import capstone
    except ImportError:
        vendor = str(Path(__file__).resolve().parent.parent / "Manager" / "vendor")
        if vendor not in sys.path:
            sys.path.insert(0, vendor)
        import capstone
    return capstone


def parse_pe_headers(header_bytes):
    """Parse MZ/PE32 headers and return (image_base, size_of_image, sections_dict)."""
    if len(header_bytes) < 0x100 or header_bytes[:2] != b"MZ":
        raise ValueError("Naval Guns +.dll: invalid MZ header.")
    pe = struct.unpack_from("<I", header_bytes, 0x3C)[0]
    if pe + 24 + 60 > len(header_bytes) or header_bytes[pe:pe + 4] != b"PE\x00\x00":
        raise ValueError("Naval Guns +.dll: invalid PE header.")
    nsec = struct.unpack_from("<H", header_bytes, pe + 6)[0]
    optsz = struct.unpack_from("<H", header_bytes, pe + 20)[0]
    img_base = struct.unpack_from("<I", header_bytes, pe + 24 + 28)[0]
    size_of_image = struct.unpack_from("<I", header_bytes, pe + 24 + 56)[0]
    sec_off = pe + 24 + optsz
    if sec_off + nsec * 40 > len(header_bytes):
        raise ValueError("Naval Guns +.dll: truncated PE section table.")
    secs = {}
    for i in range(nsec):
        nm, vsz, rva, rsz, rptr = struct.unpack_from("<8sIIII", header_bytes, sec_off + i * 40)
        secs[nm.rstrip(b"\x00").decode("ascii", "replace")] = (rva, vsz, rsz, rptr)
    if ".text" not in secs or ".bss" not in secs:
        raise ValueError("Naval Guns +.dll: missing .text or .bss section.")
    return img_base, size_of_image, secs


def _find_imm32_offset(raw, val):
    pat = struct.pack("<I", val & 0xFFFFFFFF)
    idx = raw.find(pat)
    if idx < 0 or raw.find(pat, idx + 1) >= 0:
        return None
    return idx


def _is_cmp_reg_imm8(b, val):
    return len(b) == 3 and b[0] == 0x83 and 0xF8 <= b[1] <= 0xFF and b[2] == val


def discover(dll_text, dll_base, text_rva=0x1000, bss_range=None):
    """Dynamically discover all 40" patch sites and TABLES_LOADED_RVA in Naval Guns +.dll.

    dll_text: bytes of .text as loaded at dll_base + text_rva (ASLR-relocated or un-relocated).
    bss_range: optional (bss_rva_start, bss_rva_end) from parse_pe_headers().
    Raises ValueError (fail-closed) if any required structural anchor is missing or ambiguous.
    """
    capstone = _load_capstone()
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    insns = list(md.disasm(dll_text, dll_base + text_rva))
    n = len(insns)
    if n < 20000:
        raise ValueError(f"Naval Guns +.dll .text too small ({n} instructions).")
    rvas = [ins.address - dll_base for ins in insns]

    def require_unique(name, items):
        if len(items) != 1:
            raise ValueError(f"Naval Guns +.dll: expected 1 {name}, found {len(items)}.")
        return items[0]

    def find_near(center, lo, hi, pred, name):
        hits = [j for j in range(max(0, center + lo), min(n, center + hi)) if pred(j, insns[j])]
        return require_unique(name, hits)

    # 1. RTW3 GunTable (0x723634) and OrdnanceTable (0x77FDE4) sites.
    gt_idx = require_unique("GunTable[2] lea", [
        i for i, ins in enumerate(insns)
        if ins.mnemonic == "lea" and _find_imm32_offset(ins.bytes, GUN_TABLE_RVA) is not None
    ])
    gun_sz_idx = find_near(
        gt_idx, -10, 10,
        lambda j, x: x.mnemonic == "mov" and _find_imm32_offset(x.bytes, 19 * GUN_BLOCK) is not None,
        "GunTable size 0x1300",
    )
    ord2_idx = find_near(
        gt_idx, 0, 25,
        lambda j, x: x.mnemonic == "lea" and _find_imm32_offset(x.bytes, ORD_TABLE_RVA + 2 * ORD_RECORD) is not None,
        "OrdnanceTable[2] lea",
    )
    ord_sz_idx = find_near(
        ord2_idx, -10, 10,
        lambda j, x: x.mnemonic == "mov" and _find_imm32_offset(x.bytes, 19 * ORD_RECORD) is not None,
        "OrdnanceTable size 0x2D2",
    )
    ord2w_idx = find_near(
        ord2_idx, 0, 20,
        lambda j, x: x.mnemonic == "lea" and _find_imm32_offset(x.bytes, ORD_TABLE_RVA + 2 * ORD_RECORD + 6) is not None,
        "OrdnanceTable[2].weight lea",
    )
    def _gt_lea_extra(ins):
        if ins.mnemonic != "lea" or len(ins.bytes) < 6:
            return None
        disp = struct.unpack_from("<I", ins.bytes, len(ins.bytes) - 4)[0]
        if GUN_TABLE_RVA < disp < GUN_TABLE_RVA + GUN_BLOCK:
            return disp - GUN_TABLE_RVA
        return None

    gt2_extra_idx = find_near(
        ord2w_idx, -5, 10,
        lambda j, x: _gt_lea_extra(x) is not None,
        "GunTable[2]+offset lea",
    )
    gt2_extra = _gt_lea_extra(insns[gt2_extra_idx])
    ord_cal_hits = [
        i for i, ins in enumerate(insns)
        if ins.mnemonic == "lea" and _find_imm32_offset(ins.bytes, ORD_TABLE_RVA) is not None
    ]
    if len(ord_cal_hits) != 3:
        raise ValueError(f"Naval Guns +.dll: expected 3 OrdnanceTable[cal] sites, found {len(ord_cal_hits)}.")

    rtw3_table_sites = [
        (rvas[gun_sz_idx], bytes(insns[gun_sz_idx].bytes), _find_imm32_offset(insns[gun_sz_idx].bytes, 19 * GUN_BLOCK), "gun_size", 0),
        (rvas[gt_idx], bytes(insns[gt_idx].bytes), _find_imm32_offset(insns[gt_idx].bytes, GUN_TABLE_RVA), "gun_table", 0),
        (rvas[gt2_extra_idx], bytes(insns[gt2_extra_idx].bytes), _find_imm32_offset(insns[gt2_extra_idx].bytes, GUN_TABLE_RVA + gt2_extra), "gun_table", gt2_extra),
        (rvas[ord_sz_idx], bytes(insns[ord_sz_idx].bytes), _find_imm32_offset(insns[ord_sz_idx].bytes, 19 * ORD_RECORD), "ord_size", 0),
        (rvas[ord2_idx], bytes(insns[ord2_idx].bytes), _find_imm32_offset(insns[ord2_idx].bytes, ORD_TABLE_RVA + 2 * ORD_RECORD), "ord_table", 2 * ORD_RECORD),
        (rvas[ord2w_idx], bytes(insns[ord2w_idx].bytes), _find_imm32_offset(insns[ord2w_idx].bytes, ORD_TABLE_RVA + 2 * ORD_RECORD + 6), "ord_table", 2 * ORD_RECORD + 6),
    ] + [
        (rvas[i], bytes(insns[i].bytes), _find_imm32_offset(insns[i].bytes, ORD_TABLE_RVA), "ord_table", 0)
        for i in ord_cal_hits
    ]

    # 2. Calibre table reader loop (cmp reg, 0x15) and the 5..8 BSS double[21] table bases.
    reader_cmp_idx = find_near(
        gt2_extra_idx, 5, 65,
        lambda j, x: j + 1 < n and _is_cmp_reg_imm8(x.bytes, 0x15) and insns[j + 1].mnemonic == "jne",
        "reader loop cmp 0x15",
    )
    bss_bases = []
    for j in range(gt2_extra_idx, reader_cmp_idx):
        ins = insns[j]
        if ins.mnemonic == "fstp" and "*8 + 0x" in ins.op_str and len(ins.bytes) == 7:
            va = struct.unpack_from("<I", ins.bytes, 3)[0]
            if va not in bss_bases:
                bss_bases.append(va)
    if not (MIN_TABLE_COUNT <= len(bss_bases) <= MAX_TABLE_COUNT):
        raise ValueError(f"Naval Guns +.dll: expected {MIN_TABLE_COUNT}..{MAX_TABLE_COUNT} BSS double[21] tables, found {len(bss_bases)}.")
    if bss_range:
        blo, bhi = bss_range
        for va in bss_bases:
            r = (va - dll_base) & 0xFFFFFFFF
            if not (blo <= r < bhi):
                raise ValueError(f"Naval Guns +.dll: BSS table VA 0x{va:08x} outside .bss.")

    # Find every reference across .text to any slot [0..20] of those 5 BSS tables.
    base_ranges = [(ti, va, va + NATIVE_TABLE_BYTES) for ti, va in enumerate(bss_bases)]
    bss_refs = []
    for i, ins in enumerate(insns):
        b = ins.bytes
        if len(b) not in (5, 6, 7) or ins.mnemonic not in ("fstp", "fst", "fld", "mov", "fadd", "fmul", "fsub", "fdiv"):
            continue
        addr_off = len(b) - 4
        va = struct.unpack_from("<I", b, addr_off)[0]
        for ti, lo, hi in base_ranges:
            if lo <= va < hi and (va - lo) % 8 == 0:
                bss_refs.append((rvas[i], bytes(b), addr_off, ti, (va - lo) // 8))
                break
    if len(bss_refs) < 15:
        raise ValueError(f"Naval Guns +.dll: expected >=15 BSS table refs, found {len(bss_refs)}.")

    # 3. Clear loop (cmp reg, 0x15) after reader and TABLES_LOADED_RVA.
    clear_cmp_idx = find_near(
        reader_cmp_idx, 10, 120,
        lambda j, x: j + 1 < n and _is_cmp_reg_imm8(x.bytes, 0x15) and insns[j + 1].mnemonic == "jne",
        "clear loop cmp 0x15",
    )
    tl_idx = find_near(
        clear_cmp_idx, 1, 8,
        lambda j, x: x.mnemonic == "mov" and x.op_str.endswith(", 0") and x.op_str.startswith("dword ptr [0x") and len(x.bytes) == 10,
        "TABLES_LOADED clear mov",
    )
    tables_loaded_va = struct.unpack_from("<I", insns[tl_idx].bytes, 2)[0]
    tables_loaded_rva = (tables_loaded_va - dll_base) & 0xFFFFFFFF
    if bss_range and not (bss_range[0] <= tables_loaded_rva < bss_range[1]):
        raise ValueError(f"Naval Guns +.dll: TABLES_LOADED_RVA 0x{tables_loaded_rva:x} outside .bss.")

    # 4. TBuilderNation.Guns[] (+0x11D): non-branch lea/mov/cmp/add with imm32/disp32 0x11D.
    gun_offset_sites = []
    for i, ins in enumerate(insns):
        if b"\x1d\x01\x00\x00" not in ins.bytes or ins.mnemonic not in ("lea", "mov", "cmp", "add"):
            continue
        if _find_imm32_offset(ins.bytes, NATIVE_GUNS) is not None:
            gun_offset_sites.append((rvas[i], bytes(ins.bytes)))
    if not (50 <= len(gun_offset_sites) <= 85):
        raise ValueError(f"Naval Guns +.dll: unexpected Guns[] (+0x11D) count ({len(gun_offset_sites)}).")

    # 5. Calibre range checks: (unsigned)(cal - 2) <= 0x12 (ja or jbe).
    # Excludes switch jump tables, local stack int[21] arrays, and ASCII-digit parser loops.
    cal_range_sites = []
    for i, ins in enumerate(insns):
        if not _is_cmp_reg_imm8(ins.bytes, 0x12):
            continue
        if i + 2 >= n or insns[i + 1].mnemonic not in ("ja", "jbe"):
            continue
        if insns[i + 2].mnemonic == "jmp" and "*4 +" in insns[i + 2].op_str:
            continue
        reg = ins.op_str.split(",")[0].strip()
        src_reg = None
        for j in range(max(0, i - 6), i):
            mn, op = insns[j].mnemonic, insns[j].op_str
            if mn == "lea" and op.startswith(reg + ", [") and op.endswith(" - 2]"):
                src_reg = op[len(reg) + 3:-5].strip()
                break
            if (mn == "sub" and op == f"{reg}, 2") or (mn == "add" and op == f"{reg}, -2"):
                src_reg = reg
                break
        if not src_reg:
            continue
        if any(
            (f"[esp + {src_reg}*4" in insns[j].op_str) or ("dword ptr [ebp + " in insns[j].op_str and "*4]" in insns[j].op_str)
            for j in range(i + 2, min(n, i + 8))
        ):
            continue
        if any(insns[j].mnemonic == "sub" and insns[j].op_str.endswith(", 0x30") for j in range(max(0, i - 8), i)):
            continue
        cal_range_sites.append((rvas[i], bytes(ins.bytes)))
    if not (45 <= len(cal_range_sites) <= 75):
        raise ValueError(f"Naval Guns +.dll: unexpected cal-range (0x12) count ({len(cal_range_sites)}).")

    # 6. Explicit 8-bit calibre loop/range bounds (strictly anchored; excludes Shell/Charge Weight 0.50..1.50 loops).
    interp_down = require_unique("interp_down bound", [
        i for i in range(1, n - 2)
        if _is_cmp_reg_imm8(insns[i].bytes, 0x11)
        and insns[i - 1].mnemonic == "lea" and "- 3]" in insns[i - 1].op_str
        and insns[i + 1].mnemonic == "ja"
        and insns[i + 2].mnemonic == "fld" and "*8]" in insns[i + 2].op_str
    ])
    interp_up = require_unique("interp_up bound", [
        i for i in range(1, n - 2)
        if _is_cmp_reg_imm8(insns[i].bytes, 0x11)
        and insns[i - 1].mnemonic == "lea" and "- 2]" in insns[i - 1].op_str
        and insns[i + 1].mnemonic == "ja"
        and insns[i + 2].mnemonic == "fld" and "*8]" in insns[i + 2].op_str
    ])
    near_h1 = require_unique("nearest-calibre helper radius", [
        i for i in range(5, n - 3)
        if _is_cmp_reg_imm8(insns[i].bytes, 0x13)
        and insns[i + 1].mnemonic == "jne"
        and insns[i + 2].mnemonic == "mov" and "0xfffffffe" in insns[i + 2].op_str
    ])
    cb_lock = require_unique("0x7d3 CB_SETITEMDATA lock loop", [
        i for i in range(6, n - 1)
        if _is_cmp_reg_imm8(insns[i].bytes, 0x13)
        and insns[i + 1].mnemonic == "jne"
        and any("0x7d3" in insns[j].op_str for j in range(i - 6, i))
        and any("0x151" in insns[j].op_str for j in range(i - 8, i))
    ])
    gd_upper = require_unique("Gun Designer upper 0x14 check", [
        i for i in range(2, n - 3)
        if _is_cmp_reg_imm8(insns[i].bytes, 0x14)
        and insns[i - 1].mnemonic == "lea" and " + " in insns[i - 1].op_str
        and insns[i + 1].mnemonic == "ja"
        and insns[i + 3].mnemonic == "fild"
    ])
    near_h2 = require_unique("nearest-calibre search radius", [
        i for i in range(gd_upper, min(n - 3, gd_upper + 40))
        if _is_cmp_reg_imm8(insns[i].bytes, 0x13)
        and insns[i + 1].mnemonic == "je"
        and any(insns[j].mnemonic == "sub" for j in range(i + 2, i + 5))
    ])
    sf_loop = require_unique("starting-fleet gun builder loop", [
        i for i in range(5, n - 3)
        if _is_cmp_reg_imm8(insns[i].bytes, 0x15)
        and insns[i + 1].mnemonic == "je"
        and insns[i - 1].mnemonic == "add" and insns[i - 1].op_str.endswith(", 1")
        and any("0x11d]" in insns[j].op_str for j in range(i - 6, i))
        and any(insns[j].mnemonic == "fild" for j in range(i + 2, i + 5))
    ])
    nd_loop = require_unique("Nation Data Guns tab loop", [
        i for i in range(12, n - 2)
        if _is_cmp_reg_imm8(insns[i].bytes, 0x15)
        and insns[i + 1].mnemonic == "je"
        and any(insns[j].mnemonic == "cmovg" for j in range(i - 10, i))
        and any(insns[j].mnemonic == "cmp" and insns[j].op_str.endswith(", 9") for j in range(i - 14, i - 6))
    ])
    cb_pop = require_unique("0x7d3 CB_ADDSTRING populate loop", [
        i for i in range(6, n - 2)
        if _is_cmp_reg_imm8(insns[i].bytes, 0x15)
        and insns[i + 1].mnemonic == "jne"
        and any("0x7d3" in insns[j].op_str for j in range(i - 6, i))
        and any("0x143" in insns[j].op_str for j in range(i - 8, i))
    ])
    bat_clamp = require_unique("battle calibre clamp", [
        i for i in range(2, n - 3)
        if _is_cmp_reg_imm8(insns[i].bytes, 0x14)
        and insns[i - 1].mnemonic == "mov" and insns[i - 1].op_str.endswith("]")
        and " + " not in insns[i - 1].op_str and " - " not in insns[i - 1].op_str
        and insns[i + 1].mnemonic == "ja"
        and insns[i + 3].mnemonic == "fild"
    ])
    explicit_bounds = [
        (rvas[interp_down], bytes(insns[interp_down].bytes), MAX_CALIBRE - 3),
        (rvas[interp_up], bytes(insns[interp_up].bytes), MAX_CALIBRE - 3),
        (rvas[reader_cmp_idx], bytes(insns[reader_cmp_idx].bytes), MAX_CALIBRE + 1),
        (rvas[clear_cmp_idx], bytes(insns[clear_cmp_idx].bytes), MAX_CALIBRE + 1),
        (rvas[near_h1], bytes(insns[near_h1].bytes), MAX_CALIBRE - 1),
        (rvas[cb_lock], bytes(insns[cb_lock].bytes), MAX_CALIBRE - 1),
        (rvas[gd_upper], bytes(insns[gd_upper].bytes), MAX_CALIBRE),
        (rvas[near_h2], bytes(insns[near_h2].bytes), MAX_CALIBRE - 1),
        (rvas[sf_loop], bytes(insns[sf_loop].bytes), MAX_CALIBRE + 1),
        (rvas[nd_loop], bytes(insns[nd_loop].bytes), MAX_CALIBRE + 1),
        (rvas[cb_pop], bytes(insns[cb_pop].bytes), MAX_CALIBRE + 1),
        (rvas[bat_clamp], bytes(insns[bat_clamp].bytes), MAX_CALIBRE),
    ]

    # 7. Explicit 32-bit tenths-of-an-inch bounds (1.6"..40.5", unlocking 0x7e1 -0.4"..+0.5").
    # (405 + 4) // 10 == 40, and interp_up skips table[41] cleanly for edx == 40.
    bd_i = require_unique("tenths 0xbd bound", [
        i for i in range(1, n - 1)
        if insns[i].mnemonic == "cmp" and _find_imm32_offset(insns[i].bytes, 0xBD) is not None
        and insns[i - 1].mnemonic == "lea" and "- 0x10]" in insns[i - 1].op_str
        and insns[i + 1].mnemonic == "ja"
    ])
    b32_c3 = [
        i for i in range(1, n - 1)
        if insns[i].mnemonic == "cmp" and _find_imm32_offset(insns[i].bytes, 0xC3) is not None
        and insns[i + 1].mnemonic in ("jg", "jle", "setg")
    ]
    if len(b32_c3) != 3:
        raise ValueError(f"Naval Guns +.dll: expected 3 tenths 0xc3 bounds, found {len(b32_c3)}.")
    explicit_bounds_32 = [
        (rvas[bd_i], bytes(insns[bd_i].bytes), _find_imm32_offset(insns[bd_i].bytes, 0xBD), MAX_CALIBRE * 10 + 5 - 16),
    ] + [
        (rvas[i], bytes(insns[i].bytes), _find_imm32_offset(insns[i].bytes, 0xC3), MAX_CALIBRE * 10 + 5)
        for i in b32_c3
    ]

    # Verify zero overlapping patch spans before returning.
    spans = sorted(
        (r, r + len(b))
        for r, b in (
            gun_offset_sites
            + cal_range_sites
            + [(r, b) for r, b, _ in explicit_bounds]
            + [(r, b) for r, b, _, _ in explicit_bounds_32]
            + [(r, b) for r, b, _, _, _ in rtw3_table_sites]
            + [(r, b) for r, b, _, _, _ in bss_refs]
        )
    )
    if any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
        raise ValueError("Naval Guns +.dll: discovered overlapping patch sites.")

    return {
        "text_rva": text_rva,
        "tables_loaded_rva": tables_loaded_rva,
        "bss_bases": bss_bases,
        "gun_offset_sites": gun_offset_sites,
        "cal_range_12_sites": cal_range_sites,
        "explicit_bounds": explicit_bounds,
        "explicit_bounds_32": explicit_bounds_32,
        "rtw3_table_sites": rtw3_table_sites,
        "bss_table_refs": bss_refs,
    }


def plans_from_discovered(info, dll_base, rtw3_base, new_gun_table, new_ordnance, new_bss_tables):
    """Build patch plans from a discover() result dict."""
    from hull_rules import patch
    out = []

    old_11d = struct.pack("<I", NATIVE_GUNS)
    new_bc00 = struct.pack("<I", GUNS)
    for rva, old in info["gun_offset_sites"]:
        new = old.replace(old_11d, new_bc00, 1)
        out.append(patch(f"Gunnery 40in: nation Guns (+0x{rva:x})", dll_base + rva, old, new))

    for rva, old in info["cal_range_12_sites"]:
        new = old[:-1] + bytes([MAX_CALIBRE - 2])
        out.append(patch(f"Gunnery 40in: cal range (+0x{rva:x})", dll_base + rva, old, new))

    for rva, old, new_val in info["explicit_bounds"]:
        new = old[:-1] + bytes([new_val])
        out.append(patch(f"Gunnery 40in: bound (+0x{rva:x})", dll_base + rva, old, new))

    for rva, old, imm_off, new_val in info["explicit_bounds_32"]:
        new = bytearray(old)
        struct.pack_into("<I", new, imm_off, new_val)
        out.append(patch(f"Gunnery 40in: bound32 (+0x{rva:x})", dll_base + rva, old, bytes(new)))

    for rva, old, imm_off, kind, extra in info["rtw3_table_sites"]:
        if kind == "gun_size":
            val = (MAX_CALIBRE - 1) * GUN_BLOCK
        elif kind == "ord_size":
            val = (MAX_CALIBRE - 1) * ORD_RECORD
        elif kind == "gun_table":
            val = (new_gun_table + extra - rtw3_base) & 0xFFFFFFFF
        elif kind == "ord_table":
            val = (new_ordnance + extra - rtw3_base) & 0xFFFFFFFF
        else:
            raise ValueError(f"Unknown table site kind: {kind}")
        new = bytearray(old)
        struct.pack_into("<I", new, imm_off, val)
        out.append(patch(f"Gunnery 40in: {kind} (+0x{rva:x})", dll_base + rva, old, bytes(new)))

    for rva, old, addr_off, tbl_idx, elem_idx in info["bss_table_refs"]:
        new = bytearray(old)
        struct.pack_into("<I", new, addr_off, (new_bss_tables + tbl_idx * TABLE_STRIDE + elem_idx * 8) & 0xFFFFFFFF)
        out.append(patch(f"Gunnery 40in: bss table {tbl_idx}[{elem_idx}] (+0x{rva:x})", dll_base + rva, old, bytes(new)))

    return out


def plans(dll_text, dll_base, rtw3_base, new_gun_table, new_ordnance, new_bss_tables, text_rva=0x1000, bss_range=None):
    """Discover and build verified in-memory patch plans extending Naval Guns +.dll to 40 in."""
    info = discover(dll_text, dll_base, text_rva=text_rva, bss_range=bss_range)
    return plans_from_discovered(info, dll_base, rtw3_base, new_gun_table, new_ordnance, new_bss_tables)


def attach_to_loaded(handle, pid, rtw3_base, new_gun_table, new_ordnance):
    """If Naval Guns +.dll is loaded in pid and passes structural discovery, extend it to 40 in.

    Returns a dict suitable for storing in big_guns_report.json (or None if DLL is not loaded).
    """
    import launch
    import week_display as memory
    import weekly_runtime as rt

    dll_base = launch._find_module_base(pid, DLL_NAME)
    if not dll_base:
        return None
    try:
        hdr = rt.read(handle, dll_base, 0x1000)
        _, _, secs = parse_pe_headers(hdr)
        text_rva, text_vsz, text_rsz, _ = secs[".text"]
        bss_rva, bss_vsz, _, _ = secs[".bss"]
        read_size = max(text_vsz, text_rsz)
        dll_text = rt.read(handle, dll_base + text_rva, read_size)
        info = discover(dll_text, dll_base, text_rva=text_rva, bss_range=(bss_rva, bss_rva + bss_vsz))
    except ValueError:
        return {"dll_base": dll_base, "skipped": "unrecognized_version", "patches": []}

    page = rt.K.VirtualAllocEx(handle, None, ALLOC_SIZE, 0x3000, 0x40)
    if not page:
        raise rt.win_error("Cannot allocate 40in calibre tables for Naval Guns +.dll")
    try:
        items = plans_from_discovered(info, dll_base, rtw3_base, new_gun_table, new_ordnance, page)
    except ValueError:
        rt.K.VirtualFreeEx(handle, page, 0, 0x8000)
        return {"dll_base": dll_base, "skipped": "unrecognized_version", "patches": []}

    tables_loaded_rva = info["tables_loaded_rva"]
    memory.write(handle, page, b"\x00" * ALLOC_SIZE)
    applied = []
    try:
        for item in items:
            rt.write_code(handle, item["address"], bytes.fromhex(item["original"]), bytes.fromhex(item["replacement"]))
            applied.append(item)
        memory.write(handle, dll_base + tables_loaded_rva, struct.pack("<I", 0))
    except Exception:
        for item in reversed(applied):
            rt.write_code(handle, item["address"], bytes.fromhex(item["replacement"]), bytes.fromhex(item["original"]))
        rt.K.VirtualFreeEx(handle, page, 0, 0x8000)
        raise
    return {
        "dll_base": dll_base,
        "page": page,
        "patches": items,
        "max_calibre": MAX_CALIBRE,
        "tables_loaded_rva": tables_loaded_rva,
    }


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
    tl_rva = saved_gunnery.get("tables_loaded_rva")
    if tl_rva is not None:
        memory.write(handle, dll_base + tl_rva, struct.pack("<I", 0))
