"""Unified runtime event readouts and high-DPI dialog fix for TdlgEventAnswer.

Hooks:
- BuildHint (TdlgEventAnswer.Execute nested helper): fixes both native bugs
  (dead selected-nation branch and wrong Prestige/Tension negative check) and
  formats complete, accurate tooltips for all Events.dat effects and conditions
  1..74, including Base Resources vs Budget, global boom/recession, tension
  target scope, Funds -500 on condition 14, and Corruption +/-5 on 73/74.
- FormShow (TdlgEventAnswer.FormShow): replaces the unscaled 729px prompt width
  with Panel1.Width (fixing high-DPI clipping) and attaches a readout bar on
  TdlgEventAnswer showing the hovered or selected option's readout for both
  Events.dat (100 events) and hardcoded ExecuteGeneral (102 events).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import time
import weekly_runtime as rt
import modern_research as audit
from hull_rules import patch

REPORT = Path(__file__).with_name("event_readouts_report.json")

BUILD_HINT_SIZE = 0x10A
BUILD_HINT_SHA256 = "616c74a14f4bb7602a1dae9a1501577b04add583c4942a6034c589e18badc7ed"
FORM_SHOW_SIZE = 0x11
FORM_SHOW_SHA256 = "7d1de5b2943b2792943ae09faef37c0e99233ed7ec095131baff62a3e601761d"

# Offsets on TdlgEventAnswer (verified against RTW3 Steam build 24739009)
OFF_LB_EVENT_CAPTION = 0x438
OFF_BUTTON1 = 0x43C
OFF_PANEL1 = 0x440
OFF_RADIO1 = 0x444
OFF_RADIO2 = 0x448
OFF_RADIO3 = 0x44C
OFF_BUTTON2 = 0x454
OFF_BUTTON3 = 0x458
BASE = 0x301000
SET_TOP_VA = 0x450F24
SET_HEIGHT_VA = 0x450F90
SET_SHOW_HINT_VA = 0x451DCC

# Offsets on TControl / TCustomLabel (verified via Delphi RTTI)
OFF_LEFT = 0x50
OFF_TOP = 0x54
OFF_WIDTH = 0x58
OFF_HEIGHT = 0x5C
OFF_VISIBLE = 0x69
OFF_HINT = 0x90
OFF_ON_CLICK = 0x120
OFF_ON_MOUSE_ENTER = 0x148
OFF_WORD_WRAP = 0x1F5

# Virtual method table slots
VMT_CREATE = 0x3C
VMT_SET_AUTO_SIZE = 0x94
VMT_SET_PARENT = 0xA0
VMT_SET_BOUNDS = 0xE0
VMT_GET_CHECKED = 0x16C

CONDITION_LABELS = {
    1: "36-mo tech-sharing",
    2: "Treaty talks",
    3: "Large SS build req",
    4: "Small SS build req",
    5: "Large DD build req",
    6: "Small DD build req",
    7: "Large cruiser build req",
    8: "Small cruiser build req",
    9: "BB build req",
    10: "Reduced BB build req",
    11: "Social reform",
    12: "Unrest +",
    13: "Tech leak risk",
    14: "Tech gain, Funds -500",
    15: "Possible unrest +",
    16: "Possible unrest -",
    20: "Sabotage op",
    25: "Colony rebellion risk",
    26: "Support rebels",
    27: "Help suppress rebels",
    30: "Cruiser deployment",
    31: "Capital ship deployment",
    40: "Arms-control talks",
    41: "Stronger arms talks",
    50: "Peace talks",
    51: "Low-chance peace talks",
    52: "Peace (victory terms)",
    53: "Peace (defeat terms)",
    54: "Peace (defeat terms)",
    55: "Peace with gains",
    56: "Continue war",
    60: "Army setback risk",
    61: "Army victory chance",
    65: "Revolution risk",
    66: "Crew quality +, half maint cost",
    70: "Base Resources -500",
    71: "Base Resources +500",
    72: "Half maint cost",
    73: "Corruption +5",
    74: "Corruption -5",
}


class Code:
    def __init__(self, address):
        self.address = address
        self.data = bytearray()
        self.labels = {}
        self.fixups = []

    def emit(self, data):
        self.data.extend(data)

    def u32(self, value):
        self.emit(struct.pack("<I", value & 0xFFFFFFFF))

    def i32(self, value):
        self.emit(struct.pack("<i", value))

    def mark(self, name):
        self.labels[name] = len(self.data)

    def branch(self, opcode, target):
        self.emit(opcode)
        if isinstance(target, str):
            self.fixups.append((len(self.data), target))
            self.u32(0)
        else:
            self.i32(target - self.address - len(self.data) - 4)

    def finish(self):
        for offset, target in self.fixups:
            struct.pack_into("<i", self.data, offset, self.labels[target] - offset - 4)
        return bytes(self.data)


def discover(blob, base):
    import live_cheats as live
    normalized = audit.normalize(blob, base)
    execute_general = rt.method_address(blob, base, "ExecuteGeneral")
    clear_hints = rt.method_address(blob, base, "ClearHints")

    form_show = clear_hints + 0x58
    fs_off = form_show - base
    if hashlib.sha256(normalized[fs_off:fs_off + FORM_SHOW_SIZE]).hexdigest() != FORM_SHOW_SHA256:
        raise ValueError("Event readouts refuses changed native code: TdlgEventAnswer.FormShow")
    if blob[fs_off + 0xB] != 0xE8:
        raise ValueError("Unexpected TdlgEventAnswer.FormShow SetWidth call.")
    set_width = form_show + 0xB + 5 + struct.unpack_from("<i", blob, fs_off + 0xC)[0]

    ch_off = clear_hints - base
    if blob[ch_off + 0xE] != 0xE8:
        raise ValueError("Unexpected TdlgEventAnswer.ClearHints UStrClr call.")
    ustr_clr = clear_hints + 0xE + 5 + struct.unpack_from("<i", blob, ch_off + 0xF)[0]

    eg_off = execute_general - base
    if blob[eg_off + 0xA4] != 0xE8:
        raise ValueError("Unexpected TdlgEventAnswer.ExecuteGeneral SetText call.")
    set_text = execute_general + 0xA4 + 5 + struct.unpack_from("<i", blob, eg_off + 0xA5)[0]

    rtti = blob.find(b"\x0fTdlgEventAnswer")
    if rtti == -1:
        raise ValueError("Cannot locate TdlgEventAnswer RTTI.")
    exec_rtti = blob.find(b"\x07Execute", rtti, rtti + 0x300)
    if exec_rtti == -1:
        raise ValueError("Cannot locate TdlgEventAnswer.Execute RTTI.")
    execute = struct.unpack_from("<I", blob, exec_rtti - 4)[0]
    ex_off = execute - base
    if blob[ex_off + 0x4E4] != 0xE8:
        raise ValueError("Unexpected TdlgEventAnswer.Execute BuildHint call.")
    build_hint = execute + 0x4E4 + 5 + struct.unpack_from("<i", blob, ex_off + 0x4E5)[0]
    bh_off = build_hint - base
    if hashlib.sha256(normalized[bh_off:bh_off + BUILD_HINT_SIZE]).hexdigest() != BUILD_HINT_SHA256:
        raise ValueError("Event readouts refuses changed native code: TdlgEventAnswer.BuildHint")
    if blob[bh_off + 0x1F] != 0xE8 or blob[bh_off + 0x5B] != 0xE8:
        raise ValueError("Unexpected BuildHint UnicodeString helper calls.")
    ustr_asg = build_hint + 0x1F + 5 + struct.unpack_from("<i", blob, bh_off + 0x20)[0]
    ustr_cat = build_hint + 0x5B + 5 + struct.unpack_from("<i", blob, bh_off + 0x5C)[0]

    layout = live.discover(blob, base)
    delta = base - BASE
    return {
        "main_slot": layout["main_slot"],
        "player_field": layout["player_field"],
        "build_hint": build_hint,
        "build_hint_original": blob[bh_off:bh_off + 6].hex(),
        "form_show": form_show,
        "form_show_original": blob[fs_off:fs_off + 6].hex(),
        "execute": execute,
        "execute_general": execute_general,
        "clear_hints": clear_hints,
        "ustr_clr": ustr_clr,
        "ustr_asg": ustr_asg,
        "ustr_cat": ustr_cat,
        "set_width": set_width,
        "set_top": SET_TOP_VA + delta,
        "set_height": SET_HEIGHT_VA + delta,
        "set_show_hint": SET_SHOW_HINT_VA + delta,
        "set_text": set_text,
    }


def build_strings(table_base):
    """Build immutable Delphi UnicodeStrings and the condition pointer table."""
    buf = bytearray()
    ptrs = {}

    def add_str(key, text):
        while len(buf) % 4:
            buf.append(0)
        buf.extend(struct.pack("<HHiI", 1200, 2, -1, len(text)))
        ptr = table_base + len(buf)
        buf.extend(text.encode("utf-16-le") + b"\x00\x00")
        ptrs[key] = ptr
        return ptr

    add_str("sep", ", ")
    add_str("budget", "Budget ")
    add_str("base_res", "Base Resources ")
    add_str("boom", " (global boom)")
    add_str("recession", " (global recession)")
    add_str("prestige", "Prestige ")
    add_str("tension", "Tension ")
    add_str("scope_all", " (all powers)")
    add_str("scope_most", " (most tense)")
    add_str("scope_sel", " (selected nation)")
    add_str("scope_target", " (target nation)")
    add_str("no_change", "No change")
    add_str("prompt_hint", "Hover or select an option to view its effects.")
    add_str("no_option_hint", "No effect listed for this option.")

    cond_ptrs = [0] * 75
    for code, label in CONDITION_LABELS.items():
        cond_ptrs[code] = add_str(f"cond_{code}", label)

    while len(buf) % 4:
        buf.append(0)
    cond_table = table_base + len(buf)
    for p in cond_ptrs:
        buf.extend(struct.pack("<I", p))
    ptrs["cond_table"] = cond_table
    return ptrs, bytes(buf)


def build_code(code_base, state_addr, str_ptrs, info):
    """Assemble build_hint_thunk, form_show_thunk, and on_option_event."""
    c = Code(code_base)

    # --- Helper: append_sep (ESI = &Result) ---
    c.mark("append_sep")
    c.emit(b"\x83\x3e\x00")  # cmp dword ptr [esi], 0
    c.branch(b"\x0f\x84", "append_sep_ret")
    c.emit(b"\x8b\xc6\xba")
    c.u32(str_ptrs["sep"])
    c.branch(b"\xe8", info["ustr_cat"])
    c.mark("append_sep_ret")
    c.emit(b"\xc3")

    # --- Helper: append_signed (EAX = signed int32, ESI = &Result) ---
    # Stack frame:
    #   [ebp-0x38 .. ebp-0x2d] : 12-byte Delphi UnicodeString header (codePage=1200, elemSize=2, refCnt=-1, len)
    #   [ebp-0x2c .. ebp-0x12] : up to 13 UTF-16LE chars + NUL
    #   [ebp-0x10 .. ebp-0x01] : temp reversed ASCII digits
    c.mark("append_signed")
    c.emit(b"\x55\x8b\xec\x83\xec\x38\x53\x56\x57")  # push ebp; mov ebp,esp; sub esp,0x38; push ebx,esi,edi
    c.emit(b"\x89\x75\xfc")  # mov [ebp-4], esi (save &Result)
    # Determine sign char in [ebp-0x2c] (UTF-16LE '+' or '-')
    c.emit(b"\x85\xc0")  # test eax, eax
    c.branch(b"\x0f\x8d", "as_pos")
    c.emit(b"\x66\xc7\x45\xd4\x2d\x00")  # mov word ptr [ebp-0x2c], '-'
    c.emit(b"\xf7\xd8")  # neg eax
    c.branch(b"\xe9", "as_digits")
    c.mark("as_pos")
    c.emit(b"\x66\xc7\x45\xd4\x2b\x00")  # mov word ptr [ebp-0x2c], '+'
    c.mark("as_digits")
    c.emit(b"\xbb\x0a\x00\x00\x00")  # mov ebx, 10
    c.emit(b"\x33\xc9")  # xor ecx, ecx (digit count)
    c.emit(b"\x8d\x7d\xf0")  # lea edi, [ebp-0x10]
    c.mark("as_div")
    c.emit(b"\x33\xd2")  # xor edx, edx
    c.emit(b"\xf7\xf3")  # div ebx (eax = q, edx = rem)
    c.emit(b"\x80\xc2\x30")  # add dl, '0'
    c.emit(b"\x88\x14\x0f")  # mov [edi + ecx], dl
    c.emit(b"\x41")  # inc ecx
    c.emit(b"\x85\xc0")  # test eax, eax
    c.branch(b"\x0f\x85", "as_div")
    # Write Delphi header at [ebp-0x38]: codePage=1200 (0x04B0), elemSize=2, refCnt=-1, len=ecx+1
    c.emit(b"\xc7\x45\xc8\xb0\x04\x02\x00")  # mov dword ptr [ebp-0x38], 0x000204B0
    c.emit(b"\xc7\x45\xcc\xff\xff\xff\xff")  # mov dword ptr [ebp-0x34], -1
    c.emit(b"\x8d\x41\x01\x89\x45\xd0")  # lea eax, [ecx+1]; mov [ebp-0x30], eax
    # Copy reversed digits into UTF-16LE starting at [ebp-0x2a]
    c.emit(b"\x8d\x75\xd6")  # lea esi, [ebp-0x2a]
    c.mark("as_copy")
    c.emit(b"\x49")  # dec ecx
    c.emit(b"\x0f\xb6\x04\x0f")  # movzx eax, byte ptr [edi + ecx]
    c.emit(b"\x66\x89\x06")  # mov word ptr [esi], ax
    c.emit(b"\x83\xc6\x02")  # add esi, 2
    c.emit(b"\x85\xc9")  # test ecx, ecx
    c.branch(b"\x0f\x85", "as_copy")
    c.emit(b"\x66\xc7\x06\x00\x00")  # mov word ptr [esi], 0 (NUL terminator)
    # Call UStrCat(eax=[ebp-4], edx=ebp-0x2c)
    c.emit(b"\x8b\x45\xfc")  # mov eax, [ebp-4]
    c.emit(b"\x8d\x55\xd4")  # lea edx, [ebp-0x2c]
    c.branch(b"\xe8", info["ustr_cat"])
    c.emit(b"\x5f\x5e\x5b\x8b\xe5\x5d\xc3")  # pop edi,esi,ebx; mov esp,ebp; pop ebp; ret

    # --- BuildHint replacement ---
    # EAX = choice index (0, 1, 2), EDX = &Result, [ESP+4] = parent_ebp.
    # Preserves EBX, ESI, EDI, EBP; returns with plain ret.
    c.mark("build_hint")
    c.emit(b"\x55\x8b\xec\x53\x56\x57")  # push ebp; mov ebp,esp; push ebx,esi,edi
    c.emit(b"\x8b\xf2")  # mov esi, edx (&Result)
    c.emit(b"\x6b\xc0\x18")  # imul eax, eax, 24
    c.emit(b"\x8b\x7d\x08")  # mov edi, [ebp+8] (parent_ebp)
    c.emit(b"\x8d\x1c\x07")  # lea ebx, [edi + eax] (choice base)

    # Clear Result
    c.emit(b"\x8b\xc6")
    c.branch(b"\xe8", info["ustr_clr"])

    # 1. Budget / Base Resources ([ebx - 0x5c])
    c.emit(b"\x8b\x43\xa4")  # mov eax, [ebx - 0x5c]
    c.emit(b"\x85\xc0")
    c.branch(b"\x0f\x84", "bh_prestige")
    c.emit(b"\x83\xf8\x0a")  # cmp eax, 10
    c.branch(b"\x0f\x8f", "bh_base_res")
    c.emit(b"\x83\xf8\xf6")  # cmp eax, -10
    c.branch(b"\x0f\x8c", "bh_base_res")

    # Small budget modifier (abs <= 10)
    c.emit(b"\x50")  # push budget
    c.branch(b"\xe8", "append_sep")
    c.emit(b"\x8b\xc6\xba"); c.u32(str_ptrs["budget"])
    c.branch(b"\xe8", info["ustr_cat"])
    c.emit(b"\x58")  # pop budget
    c.branch(b"\xe8", "append_signed")
    c.branch(b"\xe9", "bh_prestige")

    # Base Resources (abs > 10) + global boom/recession check
    c.mark("bh_base_res")
    c.emit(b"\x50")
    c.branch(b"\xe8", "append_sep")
    c.emit(b"\x8b\xc6\xba"); c.u32(str_ptrs["base_res"])
    c.branch(b"\xe8", info["ustr_cat"])
    c.emit(b"\x58")
    c.branch(b"\xe8", "append_signed")
    # Global boom: all 3 choices [edi-0x5c], [edi-0x44], [edi-0x2c] > 10
    c.emit(b"\x83\x7f\xa4\x0a"); c.branch(b"\x0f\x8e", "bh_check_recession")
    c.emit(b"\x83\x7f\xbc\x0a"); c.branch(b"\x0f\x8e", "bh_check_recession")
    c.emit(b"\x83\x7f\xd4\x0a"); c.branch(b"\x0f\x8e", "bh_check_recession")
    c.emit(b"\x8b\xc6\xba"); c.u32(str_ptrs["boom"])
    c.branch(b"\xe8", info["ustr_cat"])
    c.branch(b"\xe9", "bh_prestige")
    c.mark("bh_check_recession")
    c.emit(b"\x83\x7f\xa4\xf6"); c.branch(b"\x0f\x8d", "bh_prestige")
    c.emit(b"\x83\x7f\xbc\xf6"); c.branch(b"\x0f\x8d", "bh_prestige")
    c.emit(b"\x83\x7f\xd4\xf6"); c.branch(b"\x0f\x8d", "bh_prestige")
    c.emit(b"\x8b\xc6\xba"); c.u32(str_ptrs["recession"])
    c.branch(b"\xe8", info["ustr_cat"])

    # 2. Prestige ([ebx - 0x58])
    c.mark("bh_prestige")
    c.emit(b"\x8b\x43\xa8")  # mov eax, [ebx - 0x58]
    c.emit(b"\x85\xc0")
    c.branch(b"\x0f\x84", "bh_tension")
    c.emit(b"\x50")
    c.branch(b"\xe8", "append_sep")
    c.emit(b"\x8b\xc6\xba"); c.u32(str_ptrs["prestige"])
    c.branch(b"\xe8", info["ustr_cat"])
    c.emit(b"\x58")
    c.branch(b"\xe8", "append_signed")

    # 3. Tension ([ebx - 0x54]) + target scope ([ebx - 0x50] / [edi - 0x04])
    c.mark("bh_tension")
    c.emit(b"\x8b\x43\xac")  # mov eax, [ebx - 0x54]
    c.emit(b"\x85\xc0")
    c.branch(b"\x0f\x84", "bh_cond")
    c.emit(b"\x50")
    c.branch(b"\xe8", "append_sep")
    c.emit(b"\x8b\xc6\xba"); c.u32(str_ptrs["tension"])
    c.branch(b"\xe8", info["ustr_cat"])
    c.emit(b"\x58")
    c.branch(b"\xe8", "append_signed")
    # Resolve scope: A_nat = [ebx - 0x50]; if 99, fall back to Q_nat = [edi - 0x04]
    c.emit(b"\x8b\x43\xb0")  # mov eax, [ebx - 0x50]
    c.emit(b"\x83\xf8\x63")  # cmp eax, 99
    c.branch(b"\x0f\x85", "bh_scope_dispatch")
    c.emit(b"\x8b\x47\xfc")  # mov eax, [edi - 0x04] (aNationIndex / Q_nat)
    c.mark("bh_scope_dispatch")
    c.emit(b"\x83\xf8\x0a"); c.branch(b"\x0f\x84", "bh_scope_all")
    c.emit(b"\x83\xf8\x0b"); c.branch(b"\x0f\x84", "bh_scope_most")
    c.emit(b"\x83\xf8\x0f"); c.branch(b"\x0f\x84", "bh_scope_sel")
    c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "bh_cond")
    c.emit(b"\xba"); c.u32(str_ptrs["scope_target"])
    c.branch(b"\xe9", "bh_scope_append")
    c.mark("bh_scope_all")
    c.emit(b"\xba"); c.u32(str_ptrs["scope_all"])
    c.branch(b"\xe9", "bh_scope_append")
    c.mark("bh_scope_most")
    c.emit(b"\xba"); c.u32(str_ptrs["scope_most"])
    c.branch(b"\xe9", "bh_scope_append")
    c.mark("bh_scope_sel")
    c.emit(b"\xba"); c.u32(str_ptrs["scope_sel"])
    c.mark("bh_scope_append")
    c.emit(b"\x8b\xc6")
    c.branch(b"\xe8", info["ustr_cat"])

    # 4. Special condition ([ebx - 0x4c], 1..74)
    c.mark("bh_cond")
    c.emit(b"\x8b\x43\xb4")  # mov eax, [ebx - 0x4c]
    c.emit(b"\x83\xf8\x01"); c.branch(b"\x0f\x8c", "bh_empty_check")
    c.emit(b"\x83\xf8\x4a"); c.branch(b"\x0f\x8f", "bh_empty_check")
    c.emit(b"\x8b\x14\x85"); c.u32(str_ptrs["cond_table"])  # mov edx, [cond_table + eax*4]
    c.emit(b"\x85\xd2"); c.branch(b"\x0f\x84", "bh_empty_check")
    c.emit(b"\x52")
    c.branch(b"\xe8", "append_sep")
    c.emit(b"\x5a\x8b\xc6")
    c.branch(b"\xe8", info["ustr_cat"])

    # 5. Empty fallback -> "No change"
    c.mark("bh_empty_check")
    c.emit(b"\x83\x3e\x00")
    c.branch(b"\x0f\x85", "bh_done")
    c.emit(b"\x8b\xc6\xba"); c.u32(str_ptrs["no_change"])
    c.branch(b"\xe8", info["ustr_asg"])

    c.mark("bh_done")
    c.emit(b"\x5f\x5e\x5b\x5d\xc3")

    # --- Helper: any_radio_has_hint (EBX = Self -> AL = 1 if any visible radio has FHint != 0) ---
    c.mark("any_hint")
    for off in (OFF_RADIO1, OFF_RADIO2, OFF_RADIO3):
        c.emit(b"\x8b\x83"); c.u32(off)
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", f"ah_next_{off:x}")
        c.emit(b"\x80\x78" + bytes([OFF_VISIBLE]) + b"\x00")
        c.branch(b"\x0f\x84", f"ah_next_{off:x}")
        c.emit(b"\x83\xb8"); c.u32(OFF_HINT); c.emit(b"\x00")
        c.branch(b"\x0f\x85", "ah_yes")
        c.mark(f"ah_next_{off:x}")
    c.emit(b"\x33\xc0\xc3")  # xor eax, eax; ret
    c.mark("ah_yes")
    c.emit(b"\xb0\x01\xc3")  # mov al, 1; ret

    # --- on_option_event(Self=EAX, Sender=EDX) ---
    # Wired to RadioButton1/2/3 OnClick and OnMouseEnter.
    c.mark("on_option_event")
    c.emit(b"\x53\x56")  # push ebx; push esi
    c.emit(b"\x8b\xd8")  # mov ebx, eax (Self)
    c.emit(b"\x8b\x35"); c.u32(state_addr)  # mov esi, [state+0] (readout label)
    c.emit(b"\x85\xf6"); c.branch(b"\x0f\x84", "oe_done")
    c.emit(b"\x85\xd2"); c.branch(b"\x0f\x84", "oe_done")
    c.emit(b"\x8b\x92"); c.u32(OFF_HINT)  # mov edx, [Sender + FHint]
    c.emit(b"\x85\xd2"); c.branch(b"\x0f\x85", "oe_set")
    # Sender has no hint: show fallback only if another option on this dialog has a hint
    c.branch(b"\xe8", "any_hint")
    c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", "oe_clear")
    c.emit(b"\xba"); c.u32(str_ptrs["no_option_hint"])
    c.branch(b"\xe9", "oe_set")
    c.mark("oe_clear")
    c.emit(b"\x33\xd2")  # edx = NULL ("")
    c.mark("oe_set")
    c.emit(b"\x52\x8b\xc6")  # push text_ptr; mov eax, readout_label
    c.branch(b"\xe8", info["set_text"])
    # Mirror readout text into readout_label.FHint so hovering the label shows full tooltip if ever huge
    c.emit(b"\x5a\x8d\x86"); c.u32(OFF_HINT)
    c.branch(b"\xe8", info["ustr_asg"])
    c.mark("oe_done")
    c.emit(b"\x5e\x5b\xc3")

    # --- FormShow replacement (Self=EAX, Sender=EDX) ---
    c.mark("form_show")
    c.emit(b"\x53\x56\x57")  # push ebx, esi, edi
    c.emit(b"\x8b\xd8")  # mov ebx, eax (Self)

    # 1. Fix unscaled 729px DPI clipping bug: lbEventCaption.Width := Panel1.Width
    c.emit(b"\x8b\x83"); c.u32(OFF_PANEL1)  # mov eax, [ebx + Panel1]
    c.emit(b"\x8b\x50" + bytes([OFF_WIDTH]))  # mov edx, [Panel1 + FWidth]
    c.emit(b"\x8b\x83"); c.u32(OFF_LB_EVENT_CAPTION)  # mov eax, [ebx + lbEventCaption]
    c.branch(b"\xe8", info["set_width"])

    # 2. Ensure readout TLabel exists for this form instance
    c.emit(b"\x3b\x1d"); c.u32(state_addr + 4)  # cmp ebx, [state+4]
    c.branch(b"\x0f\x85", "fs_create_label")
    c.emit(b"\x8b\x35"); c.u32(state_addr)  # mov esi, [state+0]
    c.emit(b"\x85\xf6"); c.branch(b"\x0f\x85", "fs_position_label")

    c.mark("fs_create_label")
    # TLabel.Create(AOwner=Self): EAX=TLabelVMT, DL=1, ECX=Self, call [VMT+0x3c]
    c.emit(b"\x8b\x83"); c.u32(OFF_LB_EVENT_CAPTION)
    c.emit(b"\x8b\x00")  # mov eax, [lbEventCaption] (TLabel VMT)
    c.emit(b"\xb2\x01")  # mov dl, 1
    c.emit(b"\x8b\xcb")  # mov ecx, ebx (AOwner = Self)
    c.emit(b"\xff\x50" + bytes([VMT_CREATE]))  # call [eax + 0x3c]
    c.emit(b"\x8b\xf0")  # mov esi, eax (new TLabel)
    c.emit(b"\x89\x35"); c.u32(state_addr)  # [state+0] = label
    c.emit(b"\x89\x1d"); c.u32(state_addr + 4)  # [state+4] = Self
    # SetParent(Self)
    c.emit(b"\x8b\xc6\x8b\xd3\x8b\x08\xff\x91"); c.u32(VMT_SET_PARENT)
    # SetAutoSize(False)
    c.emit(b"\x8b\xc6\x33\xd2\x8b\x08\xff\x91"); c.u32(VMT_SET_AUTO_SIZE)
    # WordWrap := True, ShowHint := True
    c.emit(b"\xc6\x86"); c.u32(OFF_WORD_WRAP); c.emit(b"\x01")
    if "set_show_hint" in info:
        c.emit(b"\x8b\xc6\xb2\x01"); c.branch(b"\xe8", info["set_show_hint"])
    # Record initial (unexpanded) Button1.Top and expansion delta at [state+8] (0) and [state+12] (0)
    c.emit(b"\xc7\x05"); c.u32(state_addr + 8); c.u32(0)

    # 3. Position readout bar full-width ABOVE the bottom button row (below Panel1, height = 2 * Button1.Height),
    # growing form.Height and shifting Button1/Button2/Button3 down once per form instance so long 4-6 line
    # wrapped readouts never clip off the bottom edge at any DPI (100%-200%).
    c.mark("fs_position_label")
    c.emit(b"\x8b\xbb"); c.u32(OFF_BUTTON1)  # edi = Button1
    c.emit(b"\x8b\x47" + bytes([OFF_HEIGHT]))  # eax = Button1.Height (41px @ 96 DPI, 82px @ 200%)
    c.emit(b"\x85\xc0"); c.branch(b"\x0f\x8f", "fs_bh_ok")
    c.emit(b"\xb8\x29\x00\x00\x00")
    c.mark("fs_bh_ok")
    c.emit(b"\x03\xc0")  # eax = band_h = 2 * Button1.Height (~82px @ 96 DPI = ~5 lines, ~164px @ 200%)
    c.emit(b"\x50")  # [esp] = band_h
    c.emit(b"\x8b\xbb"); c.u32(OFF_PANEL1)  # edi = Panel1
    c.emit(b"\x8b\x57" + bytes([OFF_TOP]))  # edx = Panel1.Top
    c.emit(b"\x03\x57" + bytes([OFF_HEIGHT]))  # edx += Panel1.Height
    c.emit(b"\x8b\x0c\x24\xc1\xe9\x04\x03\xd1")  # gap = band_h // 16 (~5px @ 96 DPI); edx = label_top
    c.emit(b"\x52")  # [esp+0] = label_top, [esp+4] = band_h
    c.emit(b"\x03\x54\x24\x04\x03\xd1")  # edx = needed_btn1_top = label_top + band_h + gap
    # Shift form + Button1/Button2/Button3 down if Button1.Top < needed_btn1_top
    c.emit(b"\x8b\xbb"); c.u32(OFF_BUTTON1)
    c.emit(b"\x2b\x57" + bytes([OFF_TOP]))  # edx = extra = needed_btn1_top - Button1.Top
    c.emit(b"\x85\xd2"); c.branch(b"\x0f\x8e", "fs_no_grow")
    c.emit(b"\x52")  # push extra
    c.emit(b"\x03\x53" + bytes([OFF_HEIGHT]) + b"\x8b\xc3"); c.branch(b"\xe8", info["set_height"])
    for boff in (OFF_BUTTON1, OFF_BUTTON2, OFF_BUTTON3):
        c.emit(b"\x8b\x83"); c.u32(boff)
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", f"fs_bskip_{boff:x}")
        c.emit(b"\x8b\x50" + bytes([OFF_TOP]) + b"\x03\x14\x24"); c.branch(b"\xe8", info["set_top"])
        c.mark(f"fs_bskip_{boff:x}")
    c.emit(b"\x5a")  # pop extra
    c.mark("fs_no_grow")
    # SetBounds(label, Left=Panel1.Left, Top=label_top, Width=max(80, Panel1.Width), Height=band_h)
    c.emit(b"\x59\x58")  # ecx = label_top, eax = band_h
    c.emit(b"\x50")  # push band_h (Height) -> wait: SetBounds expects [esp+4]=Width, [esp]=Height!
    c.emit(b"\x8b\xbb"); c.u32(OFF_PANEL1)
    c.emit(b"\x8b\x47" + bytes([OFF_WIDTH]))  # eax = Panel1.Width
    c.emit(b"\x83\xf8\x50"); c.branch(b"\x0f\x8d", "fs_width_ok")
    c.emit(b"\xb8\x50\x00\x00\x00")
    c.mark("fs_width_ok")
    c.emit(b"\x5a")  # edx = band_h (popped)
    c.emit(b"\x50\x52")  # push Width ([esp+4]), push Height ([esp])
    c.emit(b"\x8b\x57" + bytes([OFF_LEFT]))  # edx = Panel1.Left
    c.emit(b"\x8b\xc6")  # eax = label
    c.emit(b"\x8b\x38\xff\x97"); c.u32(VMT_SET_BOUNDS)  # call [vmt + 0xe0] (SetBounds)

    # 4. Wire RadioButton1/2/3 OnClick & OnMouseEnter to on_option_event
    on_opt_va = code_base + c.labels["on_option_event"]
    for off in (OFF_RADIO1, OFF_RADIO2, OFF_RADIO3):
        c.emit(b"\x8b\x83"); c.u32(off)
        c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", f"fs_wire_skip_{off:x}")
        c.emit(b"\xc7\x80"); c.u32(OFF_ON_CLICK); c.u32(on_opt_va)
        c.emit(b"\x89\x98"); c.u32(OFF_ON_CLICK + 4)
        c.emit(b"\xc7\x80"); c.u32(OFF_ON_MOUSE_ENTER); c.u32(on_opt_va)
        c.emit(b"\x89\x98"); c.u32(OFF_ON_MOUSE_ENTER + 4)
        c.mark(f"fs_wire_skip_{off:x}")

    # 5. Populate initial readout bar text (selected option's hint, or prompt if any hint exists, else "")
    for off in (OFF_RADIO1, OFF_RADIO2, OFF_RADIO3):
        c.emit(b"\x8b\xbb"); c.u32(off)
        c.emit(b"\x85\xff"); c.branch(b"\x0f\x84", f"fs_chk_next_{off:x}")
        c.emit(b"\x80\x7f" + bytes([OFF_VISIBLE]) + b"\x00")
        c.branch(b"\x0f\x84", f"fs_chk_next_{off:x}")
        c.emit(b"\x8b\xc7\x8b\x10\xff\x92"); c.u32(VMT_GET_CHECKED)
        c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", f"fs_chk_next_{off:x}")
        c.emit(b"\x8b\x97"); c.u32(OFF_HINT)
        c.emit(b"\x85\xd2"); c.branch(b"\x0f\x85", "fs_set_initial")
        c.mark(f"fs_chk_next_{off:x}")

    c.branch(b"\xe8", "any_hint")
    c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84", "fs_clear_initial")
    c.emit(b"\xba"); c.u32(str_ptrs["prompt_hint"])
    c.branch(b"\xe9", "fs_set_initial")
    c.mark("fs_clear_initial")
    c.emit(b"\x33\xd2")
    c.mark("fs_set_initial")
    c.emit(b"\x52\x8b\xc6")
    c.branch(b"\xe8", info["set_text"])
    c.emit(b"\x5a\x8d\x86"); c.u32(OFF_HINT)
    c.branch(b"\xe8", info["ustr_asg"])

    c.emit(b"\x5f\x5e\x5b\xc3")

    code = c.finish()
    entry_points = {
        "build_hint": code_base + c.labels["build_hint"],
        "form_show": code_base + c.labels["form_show"],
        "on_option_event": code_base + c.labels["on_option_event"],
    }
    return code, entry_points


def attach(wait=30):
    import ai_runtime
    import week_display as memory
    memory.configure()
    deadline = time.monotonic() + wait
    while True:
        games = [(pid, path) for pid, path in rt.process_candidates() if path == rt.GAME / "RTW3.exe"]
        if len(games) == 1:
            break
        if time.monotonic() >= deadline:
            raise ValueError("Open this local game with mods first.")
        time.sleep(0.5)
    pid, _ = games[0]
    handle = rt.K.OpenProcess(0x438, False, pid)
    if not handle:
        raise rt.win_error("Cannot open event readouts target")
    try:
        module, _ = rt.module_info(pid)
        if REPORT.exists():
            previous = json.loads(REPORT.read_text(encoding="utf-8"))
            if (previous.get("attached") and previous.get("pid") == pid
                    and previous.get("base") == module and rt.report_is_current(REPORT, pid)):
                ai_runtime.verify(handle, previous["patches"], "replacement")
                return previous
        base, blob = rt.text_section(handle, module)
        info = discover(blob, base)
        ai_runtime.require_title_screen(handle, info)
        allocation = rt.K.VirtualAllocEx(handle, None, 0x4000, 0x3000, 0x40)
        if not allocation:
            raise rt.win_error("Cannot allocate event readouts buffer")
        state_addr = allocation + 0x1000
        table_base = allocation + 0x1100
        str_ptrs, str_blob = build_strings(table_base)
        code, entries = build_code(allocation, state_addr, str_ptrs, info)
        if len(code) > 0x1000 or len(str_blob) > 0x2F00:
            rt.K.VirtualFreeEx(handle, allocation, 0, 0x8000)
            raise ValueError("Event readouts payload exceeds reserved area.")
        plans = []
        for name, key in (("BuildHint unified tooltips", "build_hint"),
                          ("FormShow DPI width + unified readout bar", "form_show")):
            addr = info[key]
            orig = bytes.fromhex(info[key + "_original"])
            repl = b"\xe9" + struct.pack("<i", entries[key] - addr - 5) + b"\x90" * (len(orig) - 5)
            plans.append(patch("Event readouts: " + name, addr, orig, repl))
        applied = []
        try:
            memory.write(handle, allocation, code)
            memory.write(handle, state_addr, bytes(0x100))
            memory.write(handle, table_base, str_blob)
            rt.K.FlushInstructionCache(handle, allocation, len(code))
            ai_runtime.verify(handle, plans, "original")
            for plan in plans:
                rt.write_code(handle, plan["address"], bytes.fromhex(plan["original"]), bytes.fromhex(plan["replacement"]))
                applied.append(plan)
            ai_runtime.verify(handle, plans, "replacement")
            saved = {
                "attached": True,
                "pid": pid,
                "base": module,
                "allocation": allocation,
                "state": state_addr,
                "entries": entries,
                "patches": plans,
                "details": info,
            }
            REPORT.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
            return saved
        except Exception:
            for plan in reversed(applied):
                rt.write_code(handle, plan["address"], bytes.fromhex(plan["replacement"]), bytes.fromhex(plan["original"]))
            if not applied:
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
    except (OSError, ValueError) as error:
        print(json.dumps({"ok": False, "message": str(error)}))
        raise SystemExit(1)
