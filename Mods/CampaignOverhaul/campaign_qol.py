"""Specific prompt automation and bounded AI procurement, title-screen install."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import time
import weekly_runtime as rt
import modern_research as audit
from campaign_security import Code
from hull_rules import patch

REPORT = Path(__file__).with_name("campaign_qol_report.json")
DEFAULTS = dict(max_active_ships=400, max_building_ships=24, min_procurement_days=28, invade_possessions=1,
                allow_semi_home_invasions=1, build_programme_min_percent=60)
# 3-tier invasion rules:
# - Tier 1 (protected): ALL Value >= 200 primary capitals in HOMELANDS are always closed to amphibious invasion and
#   peace annexation. By default (allow_semi_home_invasions=1), the 9 SEMI_HOMES are open to amphibious invasion and
#   peace annexation (with scaled ground combat odds ~8-18%/turn); set allow_semi_home_invasions=0 to also protect all
#   Value >= 200 areas and all 9 SEMI_HOMES. Native home-area blockade checks (0x6E6351, 0x6F6172) are preserved.
# - Tier 2 (large colonies, Value 10-199 non-semi-home): India (40), South Afriica (25), Western Australia (15), etc.
#   survive CheckForInvasionBattles (0x7E0262/0x7E027A, also fixing native's 0x7E0282 typo), pass InvasionPossible
#   (including turn-time caller 0x7C96FB) and CheckForPlayerSurpriseInvasion (0x7EA813/0x7EA94B), and use clamped
#   effective Value in ground combat (0x7C8FD5/0x7C8F2F) for hard multi-turn campaigns (~8-20%/turn).
# - Tier 3 (neutral expeditions): peacetime execution via 0x7C8B41 (disallowed during wartime), multi-turn resistance,
#   ChangePossessionOwner (0x7EDE5C), expeditionary funds cost, and diplomatic tension spikes with SensitiveName and
#   regional powers (stronger for Value >= 8 like The Netherlands).
HOMELANDS = ("United Kingdom", "Germany", "Western France", "Northwestern Spain", "Italian West Coast", "Austria-Hungary",
             "Japan", "Western Russia", "Eastern USA", "Northern China", "Turkey", "Argentina", "Brazil", "Persia",
             "India", "Java", "South Afriica")   # primary capitals (used when allow_semi_home_invasions=1)
SEMI_HOMES = ("Southern France", "Eastern Spain", "Italian East Coast", "Southeastern seaboard", "Gulf coast",
              "Western USA", "Russian Far East", "Eastern Germany", "Southern China")
DOCK_LIMIT = 200000                               # largest dock the Build button reaches (native 90,000)
HOME_VALUE = 200                                  # a home area's Value
INVASION = (dict(site=0x6E6327, ok=0x6E6342, end=0x6E63E9),    # bnInvasionClick (blockade check kept native)
            dict(site=0x6F6148, ok=0x6F6163, end=0x6F6228))    # bnInvasionTargetClick (blockade check kept native)
HOMELAND_TEXT = "A nation's main home territory cannot be invaded."
# The invasion range routine also gives possessions worth more than 10 no range. For player UI buttons and the
# turn-time player invasion roll (0x7C96FB) it applies the Tier 1/2 rule; AI planning keeps the native rule.
INVASION_RANGE = dict(site=0x7F2DC4, ok=0x7F2DDF, zero=0x7F2DCD, players=(0x6E62E6, 0x6F61B5, 0x7C96FB))
# Invasion code in the 0x4000-byte allocation: (offset, room), placed in 0x1180..0x2FFF (after procurement state).
INVASION_CODE = dict(protected=(0x1180, 0x200), ui=(0x1380, 0x100), turn=(0x1480, 0x100), range=(0x1580, 0x100),
                     invasions=((0x1680, 0x80), (0x1700, 0x80)), peace=((0x1780, 0x80), (0x1800, 0x80)),
                     battle_target=(0x1880, 0x80), enemy_target=(0x1900, 0x80),
                     surprise=((0x1980, 0x80), (0x1A00, 0x80)),
                     combat_counter=(0x1A80, 0x80), combat_capture=(0x1B00, 0x80),
                     peace_neutral=(0x1B80, 0x380), literals=(0x1F00, 0xF80), peace_cost=(0x2F00, 0x80))
# Peace terms after a won war (SelectPossessionsAfterWar): Tier 2 colonies + semi-homes (cost capped at 60).
PEACE = (dict(site=0x7C460A, size=10, ok=0x7C4614, skip=0x7C4731),    # the defeated enemies' possessions
         dict(site=0x7C46AE, size=6, ok=0x7C46B4, skip=0x7C4731))     # one nation's possessions
PEACE_COST = dict(site=0x6E8761, size=8, as_class=0x309DD4, back=0x6E8769, cap=60)
COLONY = dict(ui=0x7B9B78, ui_set=0x7B9B96, turn=0x7C95B1, proceed=0x7C95D8, skip=0x7C98D9, weather=0x7C87C4,
              strength=0x7326CC, at_war=0x79D5FC, random=0x307834, change_owner=0x7EDE5C,
              at_war_site=0x7C8B41, at_war_continue=0x7C8B4E, peace_skip=0x7C98F4)
TIER2 = dict(player_site=0x7E0262, player_next=0x7E0270, enemy_site=0x7E027A, enemy_next=0x7E0288,
             surprise=((0x7EA813, 0x7EA819, 0x7EA861), (0x7EA94B, 0x7EA951, 0x7EA95C)),
             counter_site=0x7C8F2F, counter_back=0x7C8F35, capture_site=0x7C8FD5, capture_back=0x7C8FDD)
# Designer mouse wheel: FormShow installs a form OnMouseWheel handler that steps the box under the
# mouse pointer (Vcl.Controls.FindVCLWindow), whatever has the focus: a TSpinEdit by its Increment through
# its own SetValue, a TSpinButton through its own click events, a drop-down list (TComboBox with an OnChange:
# every designer list) by one item and its OnChange, except Ship type and Nation, which rebuild the design and
# stay native so a stray wheel turn cannot change them. Range clamps and change handlers run natively. Published
# field offsets and ItemIndex accessor slots are confirmed in the game's RTTI, the classes by name;
# TStrings.GetCount is VMT slot 14h (native Items.Count calls) and TComponent.FOwner +4 (Name is +8).
WHEEL = dict(form_show=0x5cd03c, spin_vmt=0x58f214, get_value=0x590c6c, set_value=0x590cc4, find_window=0x44fa44,
             combo_vmt=0x46bb60, button_vmt=0x58e93c)
WHEEL_FIELDS = dict(on_mouse_wheel=0x150, increment=0x310, owner=4, combo_change=0x2e0, combo_items=0x304,
                    up_click=0x2d8, down_click=0x2e0, get_index=0x16c, set_index=0x170, count_slot=0x14,
                    ship_type=0x550, nation=0x55c)   # TfrmDesignMain2 cbType, cbNation
PICTURE = dict(globe=0x7cc, rotate_button=0x350, middle=2)   # TMouseZoomButton: mzbLeft, mzbRight, mzbMiddle, mzbNone
# Government building programme (the player's nation: requested count +2AEh, months left +2B2h, type or group
# +2B6h). Its review (CheckBuildConstraint), the warning a month before and the main screen's " Must have N ...
# building" line count the ships of that type under construction (CountShipsBuilding), natively of any size, so a
# token hull satisfied it. Those three counts now take only ships of at least build_programme_min_percent of the
# average displacement of that type's ships in service in the world (all nations), rounded down to 100 t and at
# most DOCK_SHARE% of the player's largest dock; the line shows the minimum. Submarines keep the native count.
PROGRAMME = dict(count=0x72AE4C, filter=0x72AF6B, filter_back=0x72AF74, reviews=(0x781E53, 0x781EAF), shown=0x78250E,
                 line=0x7824DD, main_load=0x72AF17, list_get=0x3B6D6C, get_ship=0x71F6DC, in_group=0x7FB070,
                 is_building=0x82E554)
PROGRAMME_FIELDS = dict(nations=0xAE4, ships=0x109, type=0x14, tons=0x2B, cancelled=0x58, docks=0x11D, player=0x3204,
                        requested=0x2B6)
PROGRAMME_CODE = dict(counted=0x000, minimum=0x040, filter=0x140, line=0x180, putn=0x260, puts=0x2A0, slot=0x2C0,
                      prefix=0x2D0, suffix=0x2E0, buffer=0x340, end=0x400)
PROGRAMME_TEXT = (" (", " t or more) building")
DOCK_SHARE, SUBMARINE = 90, 14
# Invasions that fit the possession's owner (2026-11-23: an East Asian Federation player was told "With our fleet
# unable to interfere, enemy troops invade Weihaiwei!" for a Chinese possession, then China fought itself there and the
# player took the defeat's unrest). Natively, a battle with no ships on one side becomes an invasion of the battle's
# possession whoever owns it (the map mission may sit at either side's possession), and the turn's land combat takes
# every possession an enemy attacks for the player's. Now the enemy lands only on the player's possessions, the player
# is offered a surprise landing only on a possession of a nation at war with it, and an enemy's land combat at a
# possession the player does not own stops: that also ends such fights in existing saves. Always installed.
GUARDS = dict(unopposed=0x6B7037, unopposed_go=0x6B7044, unopposed_skip=0x6B7221,     # no friendly ships: enemy invades
              surprise=0x6B714D, surprise_ask=0x6B7156, surprise_no=0x6B71AA,         # no enemy ships: our landing offer
              landed=0x7F92C9, landed_back=0x7F92D2, landed_end=0x7F9317,             # HandleInvasionResults: enemy lands
              combat=0x7C8B89, combat_enemy=0x7C8B92, combat_rest=0x7C8BAD)           # the turn's land combat
GUARD_SITES = dict(unopposed=13, surprise=9, landed=9, combat=9)                      # bytes each replaces
GUARD_CODE = dict(unopposed=0x000, surprise=0x080, landed=0x100, combat=0x180, end=0x200)
GUARD_PAGE = 0x3400                     # in the allocation, after the building programme's code
# Ship Details (TdlgShipStatus): lbSAM (+0x5C0) sits at Left=6, Top=159, 146px left of aDisplayGlobe (+0x5BC, Left=152),
# 15px below lbSSM (+0x6C0, Top=144), and only 16px above lbASW (+0x6A0, Top=175), followed by lbTorpedoes1 (+0x5D0, 191),
# lbTorpedoes2 (+0x5EC, 207), lbMines (+0x62C, 223), and a 17px gap before lbFC (+0x654, 255). Hook the unconditional
# SetText(lbSSM, "") call at 0x6D6AEC right after lbSAM is filled to shift lbASW/lbTorpedoes1/lbTorpedoes2/lbMines down
# by one DPI-scaled row (idempotently: only when lbASW.Top < lbSAM.Top + 2*row + 2), then configure lbSAM with
# AutoSize=False, WordWrap=True, Width=max(40, Globe.Left-lbSAM.Left-4), Height=max(24, lbASW.Top-lbSAM.Top-2),
# ShowHint=True, and mirror lbSAM.Caption -> lbSAM.Hint so 3-tier SAM loadouts wrap cleanly on 2 non-overlapping lines.
SAM_WRAP_WINDOW = (0x6D6AE4, 0x13, "0a4efed3d43c1555b64b681cd8fbfe667aabcc5f805247f3e3666b593e715603")
SAM_WRAP = dict(site=0x6D6AEC, set_text=0x451CA0, get_text=0x451C50, set_word_wrap=0x476D58,
                set_show_hint=0x451DCC, set_top=0x450F24, ustr_asg=0x30BCCC, ustr_clr=0x30B8DC)
SAM_WRAP_FIELDS = dict(lb_ssm=0x6C0, lb_sam=0x5C0, lb_asw=0x6A0, lb_torps1=0x5D0, lb_torps2=0x5EC, lb_mines=0x62C,
                       globe=0x5BC, left=0x50, top=0x54, hint=0x90, set_auto_size=0x94, set_bounds=0xE0)
SAM_WRAP_PAGE = 0x3600                  # in the 0x4000 allocation, after GUARD_PAGE (0x3400..0x35FF)


def published(blob, name):
    """Field offsets read directly by published properties called `name` (GetProc $FFxxxxxx)."""
    needle = bytes([len(name)])+name.encode()
    getters = [struct.unpack_from("<I", blob, m.start()-22)[0] for m in re.finditer(re.escape(needle), blob)]
    return {get & 0xFFFFFF for get in getters if get >> 24 == 0xFF}


def form_field(blob, name):
    """Offsets of published form fields called `name` (vmtFieldTable records: offset, type index, short name)."""
    needle = bytes([len(name)])+name.encode()
    return {struct.unpack_from("<I", blob, m.start()-6)[0] for m in re.finditer(re.escape(needle), blob) if m.start() >= 6}


def discover(blob, base, settings=None):
    import live_cheats as live
    values = dict(DEFAULTS, **(settings or {}))
    limits = dict(max_active_ships=(50,10000), max_building_ships=(1,1000), min_procurement_days=(1,90), invade_possessions=(0,1),
                  allow_semi_home_invasions=(0,1), build_programme_min_percent=(0,100))
    if values.keys() != DEFAULTS.keys() or any(type(v) is not int or not limits[k][0] <= v <= limits[k][1] for k,v in values.items()):
        raise ValueError("Unsupported AI procurement limits.")
    normal = audit.normalize(blob, base)
    delta = base-0x301000
    windows = ((0x97ba3c,97,"2bd02a7e3e8b8ddbcda4b7f8d6dfcf63c82815eb50f1279cd214b197ea1fce99"),
               (0x78063c,124,"7c8acf3d6b4ebad37444a10b89bca2e7d5a77bd914a8c10082299759f026d09d"),
               (0x7b694c,147,"4238c36f79ba031e64e1c424a997815f8f852270ebbe48ba9d60f7ec2c3a607b"),
               (0x4d86c0,46,"201574693b0123d66640adcd17043685c5c94009d727ae52fb34861430a406f4"),
               (0x5cd03c,20,"863884e32ebbdcf4af1ef30c12fabd6b0819acc4f5bcf39f2f329e68c8ade544"),   # designer FormShow
               (0x44fa44,58,"5f0d6a27f2c458326e9ffc5eba904bbd0d08ec6b33e1676e090d01a6b33f3937"),   # FindVCLWindow
               (0x6e6327,44,"8b950e0fb87d8507e5c452f052789fdd5085208122afbc9fa39436235c199955"),   # invasion checks
               (0x6f6148,44,"35e52b129092e0980478c2cf2d4538d03e9b4b79c9f6eb493cf781717b728caf"),
               (0x7f2dc4,27,"f87ecc09d8a24a349059072b9837dd076741f52b974c076c41d66dcfebc7c0a1"),   # invasion range
               (0x7c45fd,0xb7,"3599c8990451113df1706a4e1c2ba10bbf441560648c345faee62a33102cb85f"),                                                             # peace terms list
               (0x7b9b6d,41,"9d77a1ed0e2252be2464055d00cdee15735d030d6d95d355b125dcb23d08c5bf"),   # invasion target button
               (0x7c95a3,605,"1b92b54fa001e9eefa51a29a455a1f34e34aedb88d3f7f819ce4c7cc21af1770"),  # turn-time invasion
               (0x7c87c4,94,"78b4a279bd6abf3cc750c1eb6e0e9bb702b67a5bca86def15a00d5ea4e22d122"),   # invasion weather
               (0x8203b8,101,"98d2d969340b1150ab8eb3b5b83a96402c4707aca4d87b6c9d63cbac3ac83eec"),  # blockade rule
               (0x7326cc,61,"239dec07547803219970b3bcc273a38edae9fd04d574e3f7ae0cb7735661ae6e"),   # fleet strength
               (0x72af0f,16,"87c876eeb839717b7ffe615a742df03898a0f53ea6c14203f4a5c4e95f94bed3"),   # building count: type group
               (0x72af60,24,"331b8a49f3ee8166b8da678368e9a6cf40255ac50f5f9b504fd1d99f66335f29"),   # building count: a ship counts
               (0x781e48,16,"bd6c194c52831c9de142bda87a0b93def8643749bbdb49a075f94e2d2f24c139"),   # programme warning count
               (0x781ea4,16,"90c633ceed10eabe734d45ef5571af65fafe6f4aadff0409b19ef8ed526dbb59"),   # programme review count
               (0x7824d2,24,"cc61e4a9f54d6dd7c2e278db5b5428d4ddd9b8faf6cedce4e7975b54b0c59367"),   # programme line text
               (0x782503,16,"8e86009ac5d550e7b982269d7c69ea6bd2596f93bfd45ebd0167e83c00232db7"),   # programme line count
               (0x6b7035,16,"80064ecdb6700d14205581072be1fde584540a60c10087d27672e503ddf67348"),   # unopposed enemy invasion
               (0x6b714a,12,"9c54f0fd4a3767ac69936b29e0b14a977acbf7d4c1fc70dd77011b24c501988f"),   # surprise landing offer
               (0x7f92c5,13,"b859a9ee9bbc13e6fa3a925cb63060f6622d20e2ffdba4fd7f804a0ae33ec535"),   # enemy landing after battle
               (0x7c8b89,36,"6339b9265ef6b2a3e292596ef7b5e7341a0cd22f6cdac2a2a377608026158bc3"),   # turn's land combat
               (0x7e0258,48,"66e37383a1ad9492fcd6db1a8549658eb12d2b10ad2e45bd7786fee8f05ce23e"),   # CheckForInvasionBattles
               (0x7ea80e,16,"8a314372b7dd2160feeee154c4f481d6a9d037fd56ca7e3e1e6961b8565b5dac"),   # surprise invasion 1
               (0x7ea949,20,"c5afc59b032a5f1fbfe82b4e8e487f1ff61a2d7beaa22ad2778ec9e237bfc0e6"),   # surprise invasion 2
               (0x7c8f2d,16,"dc892ad77bc0a32234ada63f823953aa10b2c558155d296854e85ef1272917b7"),   # ground combat counter
               (0x7c8fd3,21,"ec27246a5f8443562daac4926648994c44cb1f52c820b31796f02ba7663e2bcb"),   # ground combat capture
               (0x7c8b41,16,"43bd82fb8e9cf7b1bc2f580440c185a3d89eeddc461889447f8f61be484026c8"),   # AtWar gate
               (0x7ede5c,32,"513cb20a5d7c4c5c4552efdd5d2390a19672028aa4caff10955e61769f3ee831"),   # ChangePossessionOwner
               (0x6e875b,24,"7a80990644f3a4d4b83f8ced7f8e0c021341624329d47f03dbd897c99acd9623"))   # peace warscore sum
    for reference,size,digest in windows:
        at = reference-0x301000
        if hashlib.sha256(normal[at:at+size]).hexdigest() != digest:
            raise ValueError("Prompt automation refuses changed native code.")
    # This one MessageDlg has one help-context stack argument and compares its
    # answer with mrYes=6. Replay the exact mrNo=7 outcome and caller cleanup.
    strike = 0x97ba8d+delta
    plans = [patch("Keep current strike target without the confirmation", strike,
                   blob[strike-base:strike-base+8], bytes.fromhex("586a075883f80690"))]
    dock = 0x72b26e+delta            # BuildDock: cmp [nation dock size], 90000 / jl build
    if blob[dock-base:dock-base+12].hex() != "81be1d010000905f01007c1d": raise ValueError("Unsupported native dock size limit.")
    plans.append(patch("Docks can be built up to 200,000 tons", dock, blob[dock-base:dock-base+10],
                       blob[dock-base:dock-base+6]+struct.pack("<I", DOCK_LIMIT)))
    layout = live.discover(blob, base)
    build, monthly = (rt.method_address(blob, base, n) for n in ("AIBuildShip", "AIMonthlyBuild"))
    initial, initial_end = (rt.method_address(blob, base, n) for n in ("AIBuildInitialShips", "GetFileExtensionForNation"))
    if not 0 < initial_end-initial < 0x10000:
        raise ValueError("Unsupported initial fleet routine boundaries.")
    if blob[build-base:build-base+5].hex() != "558bec6a00" or blob[monthly-base:monthly-base+8].hex() != "558becb916000000":
        raise ValueError("Unsupported AI procurement entry contract.")
    update = rt.method_address(blob, base, "UpdateBudgetNumbers")-base
    clocks = [struct.unpack("<I", m[2])[0] for m in re.finditer(
        rb"\xff\x35(.{4})\xff\x35(.{4})\x8d\x4d", blob[update:update+0x100], re.DOTALL)
        if struct.unpack("<I",m[1])[0] == struct.unpack("<I",m[2])[0]+4]
    if len(clocks) != 1: raise ValueError("Cannot verify the native campaign date for procurement.")
    wheel = {k: v+delta for k, v in WHEEL.items()}
    def class_name(vmt):
        at = struct.unpack_from("<I", blob, vmt-0x38-base)[0]-base   # vmtClassName
        return blob[at+1:at+1+blob[at]]
    value = [m.start() for m in re.finditer(re.escape(b"\x05Value"), blob)
             if struct.unpack_from("<II", blob, m.start()-22) == (wheel["get_value"], wheel["set_value"])]
    index = [m.start() for m in re.finditer(re.escape(b"\x09ItemIndex"), blob)
             if struct.unpack_from("<II", blob, m.start()-22) == (0xFE000000 | WHEEL_FIELDS["get_index"],
                                                                 0xFE000000 | WHEEL_FIELDS["set_index"])]
    count = re.escape(b"\x8b\x80"+struct.pack("<I", WHEEL_FIELDS["combo_items"])+b"\x8b\x10\xff\x52"+bytes([WHEEL_FIELDS["count_slot"]]))
    if ([class_name(wheel[k]) for k in ("spin_vmt", "combo_vmt", "button_vmt")] != [b"TSpinEdit", b"TComboBox", b"TSpinButton"]
            or len(value) != 1 or not index or len(re.findall(count, blob)) < 10
            or any(offset not in published(blob, field) for field, offset in
                   (("OnMouseWheel", WHEEL_FIELDS["on_mouse_wheel"]), ("Increment", WHEEL_FIELDS["increment"]),
                    ("OnChange", WHEEL_FIELDS["combo_change"]), ("Items", WHEEL_FIELDS["combo_items"]),
                    ("OnUpClick", WHEEL_FIELDS["up_click"]), ("OnDownClick", WHEEL_FIELDS["down_click"])))
            or WHEEL_FIELDS["ship_type"] not in form_field(blob, "cbType")
            or WHEEL_FIELDS["nation"] not in form_field(blob, "cbNation")
            or 8 not in published(blob, "Name")):
        raise ValueError("Unsupported designer number boxes for the mouse wheel.")
    # Ship picture: the designer's TGlobe4 (its native wheel zoom reads it at [form+7CCh], Projection +2E0h)
    # rotates its spherical view, which pans the drawing, with MouseRotateButton; the DFM leaves it mzbNone.
    count = PROGRAMME["count"]+delta
    if (any(blob[at-base] != 0xE8 or at+5+struct.unpack_from("<i", blob, at-base+1)[0] != count
            for at in (x+delta for x in PROGRAMME["reviews"]+(PROGRAMME["shown"],)))
            or blob[PROGRAMME["filter"]+delta-base:PROGRAMME["filter"]+delta-base+9].hex() != "807858007503ff45f4"
            or blob[PROGRAMME["line"]+delta-base] != 0x68 or blob[PROGRAMME["main_load"]+delta-base] != 0xA1):
        raise ValueError("Unsupported government building programme count.")
    zoom = 0x5E84CC+delta
    if (blob[zoom-base:zoom-base+6] != b"\x8b\x83"+struct.pack("<I", PICTURE["globe"])
            or PICTURE["rotate_button"] not in published(blob, "MouseRotateButton") or 0x2E0 not in published(blob, "Projection")):
        raise ValueError("Unsupported designer ship picture.")
    sw_at, sw_size, sw_digest = SAM_WRAP_WINDOW
    if hashlib.sha256(blob[sw_at-0x301000:sw_at-0x301000+sw_size]).hexdigest() != sw_digest:
        raise ValueError("Unsupported Ship Details SAM label layout.")
    sam_wrap = {k: v+delta for k, v in SAM_WRAP.items()}
    sam_wrap["original"] = blob[sam_wrap["site"]-base:sam_wrap["site"]-base+5].hex()
    return dict(settings=values, static_patches=plans, clock=clocks[0],
                main_slot=layout["main_slot"], player_field=layout["player_field"],
                ship_list=layout["ship_list"], ship=layout["ship"], funds=layout["nation"]["funds"],
                year_slot=layout["year_slot"], build=build, build_original=blob[build-base:build-base+5].hex(),
                monthly=monthly, monthly_original=blob[monthly-base:monthly-base+8].hex(),
                initial=initial, initial_end=initial_end,
                name_calls=[0x7806b3+delta,0x7b69da+delta], string_assign=0x30bccc+delta,
                form_show_original=blob[wheel["form_show"]-base:wheel["form_show"]-base+7].hex(), **wheel, **WHEEL_FIELDS,
                picture=PICTURE["globe"], rotate_button=PICTURE["rotate_button"], pan_button=PICTURE["middle"],
                invasions=[{k: v+delta for k, v in item.items()} for item in INVASION], message=0x4d7124+delta,
                peace=[{k: (v+delta if k != "size" else v) for k, v in item.items()} for item in PEACE],
                peace_cost={k: (v+delta if k in ("site", "as_class", "back") else v) for k, v in PEACE_COST.items()},
                invasion_range={k: (tuple(x+delta for x in v) if isinstance(v, tuple) else v+delta) for k, v in INVASION_RANGE.items()},
                colony=dict({k: v+delta for k, v in COLONY.items()},
                            minimum=struct.unpack_from("<I", blob, 0x7C96C9+delta-base)[0]),   # its MOV EAX,[minimum force]
                tier2=dict({k: (tuple(tuple(x+delta for x in t) for t in v) if k == "surprise" else v+delta)
                            for k, v in TIER2.items()}),
                string_equal=0x30c7cc+delta,
                programme=dict({k: (tuple(x+delta for x in v) if isinstance(v, tuple) else v+delta) for k, v in PROGRAMME.items()},
                               main_var=struct.unpack_from("<I", blob, PROGRAMME["main_load"]+delta-base+1)[0],
                               building_text=struct.unpack_from("<I", blob, PROGRAMME["line"]+delta-base+1)[0],
                               filter_original=blob[PROGRAMME["filter"]+delta-base:PROGRAMME["filter"]+delta-base+9].hex(),
                               line_original=blob[PROGRAMME["line"]+delta-base:PROGRAMME["line"]+delta-base+5].hex()),
                guards={k: v+delta for k, v in GUARDS.items()},
                guard_originals={k: blob[GUARDS[k]+delta-base:GUARDS[k]+delta-base+size].hex() for k, size in GUARD_SITES.items()},
                sam_wrap=sam_wrap,
                player_orders_limited=False, existing_ships_deleted=False)


def name_thunk(address, info):
    c=Code(address)
    c.emit(bytes.fromhex("8b4424048bd1")); c.branch(b"\xe8", info["string_assign"])
    c.emit(bytes.fromhex("c20400")); return c.finish()


def wheel_handler(address, info):
    """Form OnMouseWheel (EAX form, ECX Shift; stack @Handled, @MousePos, WheelDelta; ret 0Ch): step the box
    under the mouse pointer, ten times with Shift, up when the wheel turns away. Anything else (the picture
    zoom, lists) stays native, and focus no longer matters: moving off a box ends its wheel input."""
    c=Code(address)
    c.emit(b"\x53\x56\x57\x55\x8b\xe8\xbe\x01\x00\x00\x00")                    # EBP form, ESI steps
    c.emit(b"\xf6\xc1\x01"); c.branch(b"\x0f\x84","sign"); c.emit(b"\xbe\x0a\x00\x00\x00")   # ssShift
    c.mark("sign"); c.emit(b"\x83\x7c\x24\x1c\x00"); c.branch(b"\x0f\x8f","find"); c.emit(b"\xf7\xde")   # WheelDelta
    c.mark("find"); c.emit(b"\x8b\x44\x24\x18"); c.branch(b"\xe8",info["find_window"])   # FindVCLWindow(MousePos)
    c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84","done"); c.emit(b"\x8b\xd8")
    c.emit(b"\x8b\x43"+bytes([info["owner"]])+b"\x3b\xc5"); c.branch(b"\x0f\x84","owned")   # this form's control,
    c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84","done")                                       # or one of its
    c.emit(b"\x3b\x68"+bytes([info["owner"]])); c.branch(b"\x0f\x85","done")               # controls' parts
    c.mark("owned")
    for vmt, kind in ((info["spin_vmt"], "spin"), (info["button_vmt"], "button")):
        c.emit(b"\x8b\xc3\xba"); c.u32(vmt); c.branch(b"\xe8","is"); c.branch(b"\x0f\x85",kind)
    c.emit(b"\x8b\xc3\xba"); c.u32(info["combo_vmt"]); c.branch(b"\xe8","is"); c.branch(b"\x0f\x84","done")
    c.emit(b"\x83\xbb"); c.u32(info["combo_change"]); c.emit(b"\x00"); c.branch(b"\x0f\x84","done")   # no OnChange
    for field in ("ship_type", "nation"):
        c.emit(b"\x3b\x9d"); c.u32(info[field]); c.branch(b"\x0f\x84","done")
    c.emit(b"\x8b\xc3\x8b\x10\xff\x92"); c.u32(info["get_index"]); c.emit(b"\x8b\xe8\x8d\x3c\x2e")   # EBP index, EDI wanted
    c.emit(b"\x8b\x83"); c.u32(info["combo_items"]); c.emit(b"\x8b\x10\xff\x52"+bytes([info["count_slot"]]))
    c.emit(b"\x48"); c.branch(b"\x0f\x8c","done")                                # empty list
    c.emit(b"\x3b\xf8\x0f\x4f\xf8\x33\xc0\x85\xff\x0f\x4c\xf8")                  # clamp to 0..Count-1
    c.emit(b"\x3b\xfd"); c.branch(b"\x0f\x84","handled")
    c.emit(b"\x8b\xd7\x8b\xc3\x8b\x08\xff\x91"); c.u32(info["set_index"])
    c.emit(b"\x8b\xd3\x8b\x83"); c.u32(info["combo_change"]+4); c.emit(b"\xff\x93"); c.u32(info["combo_change"])
    c.branch(b"\xe9","handled")
    c.mark("spin"); c.emit(b"\x8b\xbb"); c.u32(info["increment"]); c.emit(b"\x0f\xaf\xfe\x8b\xc3"); c.branch(b"\xe8",info["get_value"])
    c.emit(b"\x8d\x14\x38\x8b\xc3"); c.branch(b"\xe8",info["set_value"]); c.branch(b"\xe9","handled")
    c.mark("button"); c.emit(b"\xbf"); c.u32(info["up_click"]); c.emit(b"\x85\xf6"); c.branch(b"\x0f\x8f","clicks")
    c.emit(b"\xbf"); c.u32(info["down_click"]); c.emit(b"\xf7\xde")
    c.mark("clicks"); c.emit(b"\x83\x3c\x3b\x00"); c.branch(b"\x0f\x84","done")      # no click handler
    c.mark("click"); c.emit(b"\x8b\xd3\x8b\x44\x3b\x04\xff\x14\x3b\x4e"); c.branch(b"\x0f\x85","click")
    c.mark("handled"); c.emit(b"\x8b\x44\x24\x14\xc6\x00\x01")                      # Handled := True
    c.mark("done"); c.emit(b"\x5d\x5f\x5e\x5b\xc2\x0c\x00")
    c.mark("is"); c.emit(b"\x8b\x00")                    # EAX object, EDX class: ZF clear for it or a descendant
    c.mark("class"); c.emit(b"\x3b\xc2"); c.branch(b"\x0f\x84","yes")
    c.emit(b"\x8b\x40\xd0\x85\xc0"); c.branch(b"\x0f\x84","no")               # vmtParent (-30h): parent reference
    c.emit(b"\x8b\x00\x85\xc0"); c.branch(b"\x0f\x85","class")
    c.mark("no"); c.emit(b"\x33\xc0\xc3")
    c.mark("yes"); c.emit(b"\x83\xc8\x01\xc3")
    return c.finish()


def wheel_hook(address, handler, info):
    """Designer FormShow, EBX form: install the wheel handler unless the form already has another one."""
    c=Code(address); c.emit(b"\x8b\x83"); c.u32(info["on_mouse_wheel"]); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84","set")
    c.emit(b"\x3d"); c.u32(handler); c.branch(b"\x0f\x85","native")
    c.mark("set"); c.emit(b"\xc7\x83"); c.u32(info["on_mouse_wheel"]); c.u32(handler)
    c.emit(b"\x89\x9b"); c.u32(info["on_mouse_wheel"]+4)
    c.mark("native"); c.emit(b"\x8b\x83"); c.u32(info["picture"]); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84","shown")
    c.emit(b"\xc6\x80"); c.u32(info["rotate_button"]); c.emit(bytes([info["pan_button"]]))   # middle-drag pans the picture
    c.mark("shown"); c.emit(bytes.fromhex(info["form_show_original"])); c.branch(b"\xe9",info["form_show"]+7)
    return c.finish()


def sam_wrap_thunk(address, info):
    """Replaces SetText(lbSSM, '') at 0x6D6AEC right after TdlgShipStatus fills lbSAM (EBX=form):
    calls original SetText, idempotently shifts lbASW/lbTorpedoes1/lbTorpedoes2/lbMines down by one
    DPI-scaled row so lbSAM gets 2 non-overlapping lines above lbASW, then configures lbSAM with
    AutoSize=False, WordWrap=True, Width=max(40, Globe.Left-lbSAM.Left-4),
    Height=max(24, lbASW.Top-lbSAM.Top-2), ShowHint=True, and mirrors lbSAM.Caption -> lbSAM.Hint."""
    sw, F = info["sam_wrap"], SAM_WRAP_FIELDS
    c = Code(address)
    c.branch(b"\xe8", sw["set_text"])                         # original lbSSM.SetText(nil)
    c.emit(b"\x55\x8b\xec\x6a\x00\x53\x56\x57")               # [ebp-4]=temp UnicodeString; push ebx,esi,edi
    c.emit(b"\x8b\xb3"); c.u32(F["lb_sam"]); c.emit(b"\x85\xf6"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\x8b\xbb"); c.u32(F["globe"]); c.emit(b"\x85\xff"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\x8b\x83"); c.u32(F["lb_asw"]); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")
    # Measure 1 DPI-scaled row pitch: row = max(14, lbSAM.Top - lbSSM.Top) (15px @ 96 DPI)
    c.emit(b"\xb9\x0f\x00\x00\x00")                           # ecx = 15 (fallback)
    c.emit(b"\x8b\x93"); c.u32(F["lb_ssm"]); c.emit(b"\x85\xd2"); c.branch(b"\x0f\x84", "row_ok")
    c.emit(b"\x8b\x4e" + bytes([F["top"]]) + b"\x2b\x4a" + bytes([F["top"]]))
    c.emit(b"\x83\xf9\x0e"); c.branch(b"\x0f\x8d", "row_ok"); c.emit(b"\xb9\x0e\x00\x00\x00")
    c.mark("row_ok")
    # extra = (lbSAM.Top + 2*row + 2) - lbASW.Top; if extra > 0, shift lbASW..lbMines down by extra (idempotent)
    c.emit(b"\x8b\x56" + bytes([F["top"]]) + b"\x8d\x54\x4a\x02\x2b\x50" + bytes([F["top"]]))
    c.branch(b"\x0f\x8e", "no_shift")
    c.emit(b"\x52")                                           # [esp] = extra
    for key in ("lb_asw", "lb_torps1", "lb_torps2", "lb_mines"):
        c.emit(b"\x8b\x83"); c.u32(F[key]); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "skip_" + key)
        c.emit(b"\x8b\x50" + bytes([F["top"]]) + b"\x03\x14\x24")
        c.branch(b"\xe8", sw["set_top"])                      # SetTop(ctrl, ctrl.Top + extra)
        c.mark("skip_" + key)
    c.emit(b"\x5a")                                           # pop extra
    c.mark("no_shift")
    # AutoSize := False (VMT +0x94), WordWrap := True, ShowHint := True
    c.emit(b"\x8b\xc6\x33\xd2\x8b\x08\xff\x91"); c.u32(F["set_auto_size"])
    c.emit(b"\x8b\xc6\xb2\x01"); c.branch(b"\xe8", sw["set_word_wrap"])
    c.emit(b"\x8b\xc6\xb2\x01"); c.branch(b"\xe8", sw["set_show_hint"])
    # Width = max(40, Globe.Left - lbSAM.Left - 4)
    c.emit(b"\x8b\x47" + bytes([F["left"]]) + b"\x2b\x46" + bytes([F["left"]]) + b"\x83\xe8\x04")
    c.emit(b"\x83\xf8\x28"); c.branch(b"\x0f\x8d", "w_ok"); c.emit(b"\xb8\x28\x00\x00\x00")
    c.mark("w_ok"); c.emit(b"\x50")                           # push Width
    # Height = max(24, lbASW.Top - lbSAM.Top - 2)
    c.emit(b"\x8b\x83"); c.u32(F["lb_asw"])
    c.emit(b"\x8b\x40" + bytes([F["top"]]) + b"\x2b\x46" + bytes([F["top"]]) + b"\x83\xe8\x02")
    c.emit(b"\x83\xf8\x18"); c.branch(b"\x0f\x8d", "h_ok"); c.emit(b"\xb8\x18\x00\x00\x00")
    c.mark("h_ok"); c.emit(b"\x50")                           # push Height
    # SetBounds(lbSAM, Left=lbSAM.Left, Top=lbSAM.Top, Width, Height)
    c.emit(b"\x8b\x56" + bytes([F["left"]]) + b"\x8b\x4e" + bytes([F["top"]]) + b"\x8b\xc6")
    c.emit(b"\x8b\x38\xff\x97"); c.u32(F["set_bounds"])
    # Mirror lbSAM.Caption -> lbSAM.Hint via GetText + UStrAsg + UStrClr
    c.emit(b"\x8d\x55\xfc\x8b\xc6"); c.branch(b"\xe8", sw["get_text"])
    c.emit(b"\x8b\x55\xfc\x8d\x86"); c.u32(F["hint"]); c.branch(b"\xe8", sw["ustr_asg"])
    c.emit(b"\x8d\x45\xfc"); c.branch(b"\xe8", sw["ustr_clr"])
    c.mark("done")
    c.emit(b"\x5f\x5e\x5b\x8b\xe5\x5d\xc3")
    return c.finish()


def is_protected_thunk(address, names, info):
    """Tier 1 check: EAX possession -> AL=1 if protected (blocked from invasion/peace), AL=0 if allowed.
    Preserves EBX, ESI, EDI, EBP. Default (allow_semi_home_invasions=0): Value >= 200 OR Name in SEMI_HOMES.
    Opt-in (allow_semi_home_invasions=1): Value >= 200 AND Name in HOMELANDS."""
    c=Code(address); c.emit(b"\x53\x8b\xd8")                                         # push ebx; mov ebx, eax
    if info["settings"]["allow_semi_home_invasions"]:
        c.emit(b"\x81\x7b\x58"); c.u32(HOME_VALUE); c.branch(b"\x0f\x8c","allowed")
        for name in names:
            c.emit(b"\x8b\x43\x54\xba"); c.u32(name); c.branch(b"\xe8",info["string_equal"]); c.branch(b"\x0f\x84","protected")
        c.mark("allowed"); c.emit(b"\x33\xc0\x5b\xc3")
        c.mark("protected"); c.emit(b"\xb8\x01\x00\x00\x00\x5b\xc3")
    else:
        c.emit(b"\x81\x7b\x58"); c.u32(HOME_VALUE); c.branch(b"\x0f\x8d","protected")
        for name in names:
            c.emit(b"\x8b\x43\x54\xba"); c.u32(name); c.branch(b"\xe8",info["string_equal"]); c.branch(b"\x0f\x84","protected")
        c.emit(b"\x33\xc0\x5b\xc3")
        c.mark("protected"); c.emit(b"\xb8\x01\x00\x00\x00\x5b\xc3")
    return c.finish()


def invasion_thunk(address, item, is_protected, text, info):
    """Invasion button, EAX selected possession, in place of CMP [EAX+58h],10 / JL: Tier 2/3 pass; Tier 1 blocked."""
    c=Code(address); c.emit(b"\x50"); c.branch(b"\xe8",is_protected)
    c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85","home")
    c.emit(b"\x58"); c.branch(b"\xe9",item["ok"])
    c.mark("home"); c.emit(b"\x58\x83\xc9\xff\x83\xca\xff\xb8"); c.u32(text); c.branch(b"\xe8",info["message"]); c.branch(b"\xe9",item["end"])
    return c.finish()


def peace_thunk(address, item, is_protected, info):
    """Peace terms list, EBX possession: in place of CMP [EBX+58h],0Bh / JGE skip. Tier 2 passes; Tier 1 skipped."""
    c=Code(address); c.emit(b"\x8b\xc3"); c.branch(b"\xe8",is_protected)
    c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85",item["skip"])
    c.branch(b"\xe9",item["ok"])
    return c.finish()


def range_thunk(address, item, is_protected, info):
    """Invasion range routine, frame EBP, [ebp-0Ch] possession, [ebp+4] caller: Value <= 10 passes natively;
    larger possessions pass for whitelisted player callers (UI buttons + 0x7C96FB) unless Tier 1 protected."""
    c=Code(address); c.emit(b"\x8b\x45\xf4\x83\x78\x58\x0a"); c.branch(b"\x0f\x8e",item["ok"])
    c.emit(b"\x8b\x4d\x04")
    for player in item["players"]:
        c.emit(b"\x81\xf9"); c.u32(player); c.branch(b"\x0f\x84","player")
    c.branch(b"\xe9",item["zero"])
    c.mark("player"); c.branch(b"\xe8",is_protected)
    c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85",item["zero"])
    c.branch(b"\xe9",item["ok"])
    return c.finish()


def target_button_thunk(address, item, is_protected, info):
    """Possession details, EBX possession: DL := 'Set invasion target' enabled, then native SetEnabled call.
    Neutral: enabled only in peacetime (disallowing free wartime neutral grabs) and if not Tier 1.
    Owned: native relation test (>40), then allowed unless Tier 1 protected."""
    c=Code(address); c.emit(b"\x8b\x43\x61\x85\xc0"); c.branch(b"\x0f\x84","neutral")
    c.emit(b"\x81\xb8"); c.u32(0x256); c.u32(0x28); c.branch(b"\x0f\x8e","disabled")
    c.emit(b"\x8b\xc3"); c.branch(b"\xe8",is_protected); c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85","disabled")
    c.branch(b"\xe9","enabled")
    c.mark("neutral"); c.branch(b"\xe8",item["at_war"]); c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85","disabled")
    c.emit(b"\x8b\xc3"); c.branch(b"\xe8",is_protected); c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85","disabled")
    c.mark("enabled"); c.emit(b"\xb2\x01"); c.branch(b"\xe9",item["ui_set"])
    c.mark("disabled"); c.emit(b"\x33\xd2"); c.branch(b"\xe9",item["ui_set"])
    return c.finish()


def turn_thunk(address, item, is_protected, info):
    """Wartime turn processing at player's invasion target (EBX campaign, ESI slot): neutral targets are skipped
    during war (no free wartime neutral grabs); owned Tier 2 targets proceed; Tier 1 targets are cleared."""
    c=Code(address); c.emit(b"\x8b\x06\x8b\x50\x61\x85\xd2"); c.branch(b"\x0f\x84",item["skip"])
    c.emit(b"\x81\xba"); c.u32(0x256); c.u32(0x28); c.branch(b"\x0f\x8e",item["skip"])
    c.branch(b"\xe8",is_protected); c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84",item["proceed"])
    c.emit(b"\x33\xc0\x89\x83"); c.u32(0x4a8c); c.branch(b"\xe9",item["skip"])
    return c.finish()


def battle_target_thunk(address, field_offset, next_addr, is_protected):
    """CheckForInvasionBattles (0x7E0262 / 0x7E027A): EAX target, EBX campaign. Only clear if Tier 1 protected;
    for enemy target (0x7E027A), clears [EBX+0x4A94] instead of native's typo [EBX+0x4A8C]."""
    c=Code(address); c.branch(b"\xe8",is_protected); c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84",next_addr)
    c.emit(b"\x33\xc0\x89\x83"); c.u32(field_offset); c.branch(b"\xe9",next_addr)
    return c.finish()


def surprise_thunk(address, ok_addr, blocked_addr, is_protected):
    """CheckForPlayerSurpriseInvasion (0x7EA813 / 0x7EA94B): EBX possession. Allow Tier 2; block Tier 1."""
    c=Code(address); c.emit(b"\x8b\xc3"); c.branch(b"\xe8",is_protected)
    c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85",blocked_addr); c.branch(b"\xe9",ok_addr)
    return c.finish()


def combat_counter_thunk(address, back_addr):
    """Ground combat defender counterattack roll (0x7C8F2F): EAX random(100) preserved, EDX possession.
    Sets EDX = eff_val(Value) + 20 where eff_val(v) = v if v<=10 else min(22, 10 + (v-10)//4)."""
    c=Code(address); c.emit(b"\x8b\x52\x58\x83\xfa\x0a"); c.branch(b"\x0f\x8e","done")
    c.emit(b"\x83\xea\x0a\xc1\xfa\x02\x83\xc2\x0a\x83\xfa\x16"); c.branch(b"\x0f\x8e","done")
    c.emit(b"\xba\x16\x00\x00\x00")
    c.mark("done"); c.emit(b"\x83\xc2\x14"); c.branch(b"\xe9",back_addr)
    return c.finish()


def combat_capture_thunk(address, back_addr):
    """Ground combat attacker capture roll (0x7C8FD5): EAX random(100) preserved, EDX possession.
    Sets ECX = 30 - eff_val(Value) where eff_val(v) = v if v<=10 else min(22, 10 + (v-10)//4)."""
    c=Code(address); c.emit(b"\x8b\x4a\x58\x83\xf9\x0a"); c.branch(b"\x0f\x8e","done")
    c.emit(b"\x83\xe9\x0a\xc1\xf9\x02\x83\xc1\x0a\x83\xf9\x16"); c.branch(b"\x0f\x8e","done")
    c.emit(b"\xb9\x16\x00\x00\x00")
    c.mark("done"); c.emit(b"\xf7\xd9\x83\xc1\x1e"); c.branch(b"\xe9",back_addr)
    return c.finish()


def peace_cost_thunk(address, item):
    """Peace terms warscore sum (0x6E8761): calls AsClass, then adds min(Value, cap=60) to EDI so Value==200
    semi-homes cost 60 warscore points instead of an unreachable 200 (small/medium colonies <=60 unchanged)."""
    c=Code(address); c.branch(b"\xe8",item["as_class"])
    c.emit(b"\x8b\x40\x58\x83\xf8"+bytes([item["cap"]])); c.branch(b"\x0f\x8e","add")
    c.emit(b"\xb8"); c.u32(item["cap"])
    c.mark("add"); c.emit(b"\x03\xf8"); c.branch(b"\xe9",item["back"])
    return c.finish()


def peace_neutral_thunk(address, item, is_protected, info):
    """AtWar gate (0x7C8B41, EBX campaign, ESI possession slot, EBP frame with [ebp-14h] sea area):
    At war -> normal flow (0x7C8B4E). At peace -> if [esi] is player's Neutral InvasionTarget, run multi-turn
    peacetime expedition with fleet scaling, funds cost, tension spike, and ChangePossessionOwner (0x7EDE5C):
    - Value < 8 (small neutrals): min 2 turns, 500*max(Value,1) funds, SensitiveName +3, regional +1.
    - 8 <= Value < 15 (e.g. The Netherlands=8): min 2 turns, 500*Value funds, SensitiveName +6, regional +2.
    - Value >= 15 (major decolonized nations like India=40, South Afriica=25): min 3 turns, 1500*Value funds,
      SensitiveName +15 (major diplomatic crisis / war risk), regional +5."""
    c=Code(address)
    c.branch(b"\xe8",item["at_war"]); c.emit(b"\x84\xc0"); c.branch(b"\x0f\x85",item["at_war_continue"])
    c.emit(b"\x8b\x83"); c.u32(0x4a8c); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84",item["peace_skip"])
    c.emit(b"\x3b\x06"); c.branch(b"\x0f\x85",item["peace_skip"])
    c.emit(b"\x83\x78\x61\x00"); c.branch(b"\x0f\x85",item["peace_skip"])
    c.branch(b"\xe8",is_protected); c.emit(b"\x84\xc0"); c.branch(b"\x0f\x84","weather")
    c.emit(b"\x33\xc0\x89\x83"); c.u32(0x4a8c); c.branch(b"\xe9",item["peace_skip"])
    c.mark("weather"); c.emit(b"\x55"); c.branch(b"\xe8",item["weather"]); c.emit(b"\x59\x84\xc0"); c.branch(b"\x0f\x84",item["peace_skip"])
    # Fleet strength > 2*min + 1 + 2*Value
    c.emit(b"\x8b\x4d\xec\x8b\x93"); c.u32(0x3204); c.emit(b"\x8b\xc3"); c.branch(b"\xe8",item["strength"])
    c.emit(b"\x8b\x15"); c.u32(item["minimum"]); c.emit(b"\x03\xd2\x42\x8b\x0e\x8b\x49\x58\x03\xc9\x03\xd1\x3b\xc2")
    c.branch(b"\x0f\x8e",item["peace_skip"])
    # Multi-turn resistance: min 2 turns (min 3 turns for Value >= 15); turn N rolls random(100) < 35 - min(Value,20) + 5*N
    c.emit(b"\xff\x83"); c.u32(0x4a90); c.emit(b"\x8b\x8b"); c.u32(0x4a90)
    c.emit(b"\x8b\x16\x8b\x52\x58\xb8\x02\x00\x00\x00\x83\xfa\x0f"); c.branch(b"\x0f\x8c","min_turns_ok")
    c.emit(b"\xb8\x03\x00\x00\x00")
    c.mark("min_turns_ok"); c.emit(b"\x3b\xc8"); c.branch(b"\x0f\x8c",item["peace_skip"])
    c.emit(b"\x6b\xc9\x05\x83\xc1\x23\x83\xfa\x14"); c.branch(b"\x0f\x8e","val_clamped")
    c.emit(b"\xba\x14\x00\x00\x00")
    c.mark("val_clamped"); c.emit(b"\x2b\xca\x51\xb8\x64\x00\x00\x00"); c.branch(b"\xe8",item["random"])
    c.emit(b"\x59\x3b\xc1"); c.branch(b"\x0f\x8d",item["peace_skip"])
    # Victory: 1) expeditionary funds cost = 1500*Value (Value>=15) else 500*max(Value, 1)
    c.emit(b"\x57\x8b\x06\x8b\x40\x58\x83\xf8\x01"); c.branch(b"\x0f\x8d","val_pos"); c.emit(b"\xb8\x01\x00\x00\x00")
    c.mark("val_pos"); c.emit(b"\x83\xf8\x0f"); c.branch(b"\x0f\x8c","cost_std")
    c.emit(b"\x69\xc0"); c.u32(1500); c.branch(b"\xe9","cost_sub")
    c.mark("cost_std"); c.emit(b"\x69\xc0"); c.u32(500)
    c.mark("cost_sub"); c.emit(b"\x8b\x93"); c.u32(0x3204); c.emit(b"\x29\x82"); c.u32(info["funds"])
    # 2) diplomatic tension spike: Value<8 (+3/+1), 8<=Value<15 (+6/+2), Value>=15 (+15/+5)
    c.emit(b"\x8b\x06\x8b\x40\x58\xb9\x03\x00\x00\x00\xbf\x01\x00\x00\x00\x83\xf8\x08"); c.branch(b"\x0f\x8c","apply_t")
    c.emit(b"\xb9\x06\x00\x00\x00\xbf\x02\x00\x00\x00\x83\xf8\x0f"); c.branch(b"\x0f\x8c","apply_t")
    c.emit(b"\xb9\x0f\x00\x00\x00\xbf\x05\x00\x00\x00")
    c.mark("apply_t"); c.emit(b"\x8b\x45\xec\x8b\x50\x58\x85\xd2"); c.branch(b"\x0f\x84","no_sens")
    c.emit(b"\x3b\x93"); c.u32(0x3204); c.branch(b"\x0f\x84","no_sens")
    c.emit(b"\x01\x8a"); c.u32(0x256)
    c.mark("no_sens"); c.emit(b"\x52\x57")                                            # [esp]=reg_delta, [esp+4]=sens
    c.emit(b"\x8b\x83"); c.u32(0xae4); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84","done_reg")
    c.emit(b"\x8b\x48\x08\x85\xc9"); c.branch(b"\x0f\x8e","done_reg")
    c.emit(b"\x8b\x55\xec\x8b\x92"); c.u32(0x84); c.emit(b"\x85\xd2"); c.branch(b"\x0f\x84","done_reg")
    c.emit(b"\x8b\x40\x04")                                                           # eax=nations items, ecx=count, edx=area.Possessions
    c.mark("outer"); c.emit(b"\x8b\x38\x85\xff"); c.branch(b"\x0f\x84","next_n")
    c.emit(b"\x3b\xbb"); c.u32(0x3204); c.branch(b"\x0f\x84","next_n")
    c.emit(b"\x3b\x7c\x24\x04"); c.branch(b"\x0f\x84","next_n")
    c.emit(b"\x50\x51\x8b\x4a\x08\x85\xc9"); c.branch(b"\x0f\x8e","end_inner")
    c.emit(b"\x8b\x42\x04")
    c.mark("inner"); c.emit(b"\x52\x8b\x10\x85\xd2"); c.branch(b"\x0f\x84","next_p")
    c.emit(b"\x39\x7a\x61"); c.branch(b"\x0f\x84","hit_reg")
    c.mark("next_p"); c.emit(b"\x5a\x83\xc0\x04\x49"); c.branch(b"\x0f\x85","inner"); c.branch(b"\xe9","end_inner")
    c.mark("hit_reg"); c.emit(b"\x5a\x8b\x44\x24\x08\x01\x87"); c.u32(0x256)
    c.mark("end_inner"); c.emit(b"\x59\x58")
    c.mark("next_n"); c.emit(b"\x83\xc0\x04\x49"); c.branch(b"\x0f\x85","outer")
    c.mark("done_reg"); c.emit(b"\x83\xc4\x08\x5f")
    # 3) ChangePossessionOwner(campaign=ebx, possession=[esi], new_owner=player, 0) & clear target
    c.emit(b"\x6a\x00\x8b\x8b"); c.u32(0x3204); c.emit(b"\x8b\x16\x8b\xc3"); c.branch(b"\xe8",item["change_owner"])
    c.emit(b"\x33\xc0\x89\x83"); c.u32(0x4a8c); c.emit(b"\x89\x83"); c.u32(0x4a90)
    c.branch(b"\xe9",item["peace_skip"])
    return c.finish()


def monthly_thunk(address, state, info):
    c=Code(address); c.emit(b"\x9c\x60\x3b\x90"); c.u32(info["player_field"])
    c.branch(b"\x0f\x84","native")
    c.emit(b"\x8b\x98"); c.u32(info["player_field"])
    c.emit(b"\x39\x05"); c.u32(state); c.branch(b"\x0f\x85","clear")
    c.emit(b"\x39\x1d"); c.u32(state+4); c.branch(b"\x0f\x84","ready")
    c.mark("clear"); c.emit(b"\xa3"); c.u32(state)
    c.emit(b"\x89\x1d"); c.u32(state+4)
    c.emit(b"\xbf"); c.u32(state+0x100); c.emit(b"\x31\xc0\xb9"); c.u32(18); c.emit(b"\xfc\xf3\xab")
    c.mark("ready"); c.emit(b"\x83\xec\x04\xdd\x05"); c.u32(info["clock"])
    c.emit(bytes.fromhex("db1c248b1c2483c404be")); c.u32(state+0x100)
    c.emit(b"\xb9"); c.u32(9)
    c.mark("find"); c.emit(b"\x39\x16"); c.branch(b"\x0f\x84","found")
    c.emit(b"\x83\x3e\x00"); c.branch(b"\x0f\x84","claim")
    c.emit(b"\x83\xc6\x08\x49"); c.branch(b"\x0f\x85","find"); c.branch(b"\xe9","native")
    c.mark("claim"); c.emit(bytes.fromhex("8916c7460400000000"))
    c.mark("found"); c.emit(b"\x8b\x7e\x04\x85\xff"); c.branch(b"\x0f\x84","allow")
    c.emit(b"\x3b\xdf"); c.branch(b"\x0f\x8c","allow")
    c.emit(b"\x8b\xc3\x2b\xc7\x3d"); c.u32(info["settings"]["min_procurement_days"])
    c.branch(b"\x0f\x82","blocked")
    c.mark("allow"); c.emit(b"\x89\x5e\x04")
    c.mark("native"); c.emit(b"\x61\x9d"+bytes.fromhex(info["monthly_original"]))
    c.branch(b"\xe9",info["monthly"]+8)
    c.mark("blocked"); c.emit(b"\xff\x05"); c.u32(state+8); c.emit(b"\x61\x9d\xc3")
    return c.finish()


def build_thunk(address, state, info):
    f=info["ship"]; c=Code(address); c.emit(b"\x9c\x60\x3b\x90"); c.u32(info["player_field"])
    c.branch(b"\x0f\x84","native")
    # AIBuildShip also creates the starting fleet. Exempt calls from that
    # audited routine; the procurement caps must not truncate a new campaign.
    c.emit(bytes.fromhex("8b4c242481f9")); c.u32(info["initial"])
    c.branch(b"\x0f\x82", "regular")
    c.emit(b"\x81\xf9"); c.u32(info["initial_end"])
    c.branch(b"\x0f\x82", "native")
    c.mark("regular")
    c.emit(b"\x85\xd2"); c.branch(b"\x0f\x84","native")
    c.emit(b"\x83\xba"); c.u32(info["funds"]); c.emit(b"\x00"); c.branch(b"\x0f\x8c","blocked")
    c.emit(b"\x8b\x2d"); c.u32(info["year_slot"]); c.emit(b"\x8b\x6d\x00\x8b\x82"); c.u32(info["ship_list"])
    c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84","native")
    c.emit(b"\x8b\x48\x08\x81\xf9"); c.u32(10000); c.branch(b"\x0f\x87","blocked")
    c.emit(b"\x8b\x58\x04\x31\xf6\x31\xff\x85\xc9"); c.branch(b"\x0f\x84","native")
    c.mark("loop"); c.emit(b"\x8b\x13\x83\xba"); c.u32(f["RepairTime"]); c.emit(b"\x64")
    c.branch(b"\x0f\x8d","next"); c.emit(b"\x46\x81\xfe"); c.u32(info["settings"]["max_active_ships"])
    c.branch(b"\x0f\x8d","blocked")
    c.emit(b"\x8b\x82"); c.u32(f["Cost"]); c.emit(b"\x3b\x82"); c.u32(f["BuildProgress"])
    c.branch(b"\x0f\x8e","next")
    c.emit(b"\x83\xba"); c.u32(f["MonthlyCost"]); c.emit(b"\x00"); c.branch(b"\x0f\x8e","next")
    c.emit(b"\x83\xba"); c.u32(f["BuildProgress"]); c.emit(b"\x00"); c.branch(b"\x0f\x8f","project")
    c.emit(b"\x39\xaa"); c.u32(f["YearBuilt"]); c.branch(b"\x0f\x8f","project")
    c.emit(b"\x80\xba"); c.u32(f["Rebuild"]); c.emit(b"\x00"); c.branch(b"\x0f\x84","next")
    c.mark("project"); c.emit(b"\x47\x81\xff"); c.u32(info["settings"]["max_building_ships"])
    c.branch(b"\x0f\x8d","blocked")
    c.mark("next"); c.emit(b"\x83\xc3\x04\x49"); c.branch(b"\x0f\x85","loop")
    c.mark("native"); c.emit(b"\x61\x9d"+bytes.fromhex(info["build_original"]))
    c.branch(b"\xe9",info["build"]+5)
    c.mark("blocked"); c.emit(b"\xff\x05"); c.u32(state+12); c.emit(bytes.fromhex("619d31c0c20400"))
    return c.finish()


def programme_code(page, info):
    """The building programme's rule on its page: (image bytes, [(name, site, original, replacement)]).
    counted(EAX nation, DL type, ECX flag) stands in for CountShipsBuilding at the programme's three counts: it
    sets the minimum, which the count's own per-ship test (filter) then applies, and clears it after."""
    n, F, at = info["programme"], PROGRAMME_FIELDS, {k: page+v for k, v in PROGRAMME_CODE.items()}
    percent = info["settings"]["build_programme_min_percent"]
    code = {}
    c = Code(at["counted"]); c.emit(b"\x50\x51\x52"); c.branch(b"\xe8", at["minimum"]); c.emit(b"\xa3"); c.u32(at["slot"])
    c.emit(b"\x5a\x59\x58"); c.branch(b"\xe8", n["count"]); c.emit(b"\xc7\x05"); c.u32(at["slot"]); c.u32(0); c.emit(b"\xc3")
    code["counted"] = c.finish()
    # minimum(EAX nation, DL type) -> EAX tons (0: no minimum). Keeps EBX, ESI, EDI, EBP. [esp] type, +4 sum, +8 count.
    c = Code(at["minimum"]); c.emit(b"\x53\x56\x57\x55\x83\xec\x0c\x8b\xe8\x0f\xb6\xd2\x89\x14\x24")
    c.emit(b"\x33\xc0\x89\x44\x24\x04\x89\x44\x24\x08\x83\xfa"+bytes([SUBMARINE])); c.branch(b"\x0f\x84", "zero")
    c.emit(b"\x33\xf6")
    c.mark("nation"); c.emit(b"\xa1"); c.u32(n["main_var"]); c.emit(b"\x8b\x80"); c.u32(F["nations"])
    c.emit(b"\x3b\x70\x08"); c.branch(b"\x0f\x8d", "average")
    c.emit(b"\x8b\xd6"); c.branch(b"\xe8", n["list_get"]); c.emit(b"\x8b\xd8\x33\xff")
    c.mark("ship"); c.emit(b"\x8b\x83"); c.u32(F["ships"]); c.emit(b"\x3b\x78\x08"); c.branch(b"\x0f\x8d", "next_nation")
    c.emit(b"\x8b\xd7\x8b\xc3"); c.branch(b"\xe8", n["get_ship"])
    c.emit(b"\x0f\xb6\x50"+bytes([F["type"]])+b"\x0f\xb6\x0c\x24\x3b\xd1"); c.branch(b"\x0f\x84", "typed")
    c.emit(b"\x50\xa1"); c.u32(n["main_var"]); c.branch(b"\xe8", n["in_group"]); c.emit(b"\x84\xc0\x58")
    c.branch(b"\x0f\x84", "next_ship")
    c.mark("typed"); c.emit(b"\x50"); c.branch(b"\xe8", n["is_building"]); c.emit(b"\x84\xc0\x58"); c.branch(b"\x0f\x85", "next_ship")
    c.emit(b"\x8b\x48"+bytes([F["tons"]])+b"\x01\x4c\x24\x04\xff\x44\x24\x08")      # in service: add its tons
    c.mark("next_ship"); c.emit(b"\x47"); c.branch(b"\xe9", "ship")
    c.mark("next_nation"); c.emit(b"\x46"); c.branch(b"\xe9", "nation")
    c.mark("average"); c.emit(b"\x8b\x4c\x24\x08\x85\xc9"); c.branch(b"\x0f\x84", "zero")
    c.emit(b"\x8b\x44\x24\x04\x33\xd2\xf7\xf1\x69\xc0"); c.u32(percent)               # average x percent
    c.emit(b"\x33\xd2\xb9"); c.u32(10000); c.emit(b"\xf7\xf1\x6b\xc0\x64\x50")         # / 100, down to 100 t
    c.emit(b"\x8b\x85"); c.u32(F["docks"]); c.emit(b"\x6b\xc0"+bytes([DOCK_SHARE])+b"\x33\xd2\xb9"); c.u32(10000)
    c.emit(b"\xf7\xf1\x6b\xc0\x64\x59\x3b\xc8"); c.branch(b"\x0f\x8e", "kept"); c.emit(b"\x8b\xc8")   # the dock cap
    c.mark("kept"); c.emit(b"\x8b\xc1"); c.branch(b"\xe9", "out")
    c.mark("zero"); c.emit(b"\x33\xc0")
    c.mark("out"); c.emit(b"\x83\xc4\x0c\x5d\x5f\x5e\x5b\xc3")
    code["minimum"] = c.finish()
    # CountShipsBuilding's per-ship test (EAX ship; ECX free): native, then the minimum while one is set.
    c = Code(at["filter"]); c.emit(b"\x80\x78"+bytes([F["cancelled"]])+b"\x00"); c.branch(b"\x0f\x85", "skip")
    c.emit(b"\x8b\x0d"); c.u32(at["slot"]); c.emit(b"\x85\xc9"); c.branch(b"\x0f\x84", "count")
    c.emit(b"\x39\x48"+bytes([F["tons"]])); c.branch(b"\x0f\x8c", "skip")
    c.mark("count"); c.emit(b"\xff\x45\xf4")
    c.mark("skip"); c.branch(b"\xe9", n["filter_back"])
    code["filter"] = c.finish()
    # The main screen line's last piece, called in place of PUSH " building" (EDI the main form): " (N t or more)
    # building" with the minimum, or the native piece without one.
    c = Code(at["line"]); c.emit(b"\x60\x8b\x87"); c.u32(F["player"]); c.emit(b"\x0f\xb6\x90"); c.u32(F["requested"])
    c.branch(b"\xe8", at["minimum"]); c.emit(b"\xbe"); c.u32(n["building_text"]); c.emit(b"\x85\xc0"); c.branch(b"\x0f\x84", "done")
    c.emit(b"\xbf"); c.u32(at["buffer"]+12); c.emit(b"\x50\xbe"); c.u32(at["prefix"]); c.branch(b"\xe8", at["puts"]); c.emit(b"\x58")
    c.emit(b"\x3d"); c.u32(1000); c.branch(b"\x0f\x82", "small")
    c.emit(b"\x33\xd2\xb9"); c.u32(1000); c.emit(b"\xf7\xf1\x52\xb9\x01\x00\x00\x00"); c.branch(b"\xe8", at["putn"])
    c.emit(b"\x66\xc7\x07\x2c\x00\x83\xc7\x02\x58\xb9\x03\x00\x00\x00"); c.branch(b"\xe8", at["putn"]); c.branch(b"\xe9", "suffix")
    c.mark("small"); c.emit(b"\xb9\x01\x00\x00\x00"); c.branch(b"\xe8", at["putn"])
    c.mark("suffix"); c.emit(b"\xbe"); c.u32(at["suffix"]); c.branch(b"\xe8", at["puts"]); c.emit(b"\x66\xc7\x07\x00\x00")
    c.emit(b"\x81\xef"); c.u32(at["buffer"]+12); c.emit(b"\xd1\xef\x89\x3d"); c.u32(at["buffer"]+8)
    c.emit(b"\xbe"); c.u32(at["buffer"]+12)
    c.mark("done"); c.emit(b"\x89\x74\x24\x1c\x61\x87\x04\x24\xff\xe0")      # the piece as EAX; push it, return
    code["line"] = c.finish()
    # putn(EAX value, ECX least digits, EDI text) and puts(ESI zero-ended text, EDI): write and advance EDI.
    c = Code(at["putn"]); c.emit(b"\x53\x56\x8b\xf1\xbb\x0a\x00\x00\x00\x33\xc9")
    c.mark("digit"); c.emit(b"\x33\xd2\xf7\xf3\x52\x41\x85\xc0"); c.branch(b"\x0f\x85", "digit")
    c.mark("pad"); c.emit(b"\x3b\xce"); c.branch(b"\x0f\x8d", "write"); c.emit(b"\x6a\x00\x41"); c.branch(b"\xe9", "pad")
    c.mark("write"); c.emit(b"\x58\x83\xc0\x30\x66\x89\x07\x83\xc7\x02\x49"); c.branch(b"\x0f\x85", "write"); c.emit(b"\x5e\x5b\xc3")
    code["putn"] = c.finish()
    c = Code(at["puts"]); c.mark("next"); c.emit(b"\x66\xad\x66\x85\xc0"); c.branch(b"\x0f\x84", "end"); c.emit(b"\x66\xab")
    c.branch(b"\xe9", "next"); c.mark("end"); c.emit(b"\xc3")
    code["puts"] = c.finish()
    image = bytearray(PROGRAMME_CODE["end"])
    order = sorted(PROGRAMME_CODE, key=PROGRAMME_CODE.get)
    for name, body in code.items():
        room = PROGRAMME_CODE[order[order.index(name)+1]]-PROGRAMME_CODE[name]
        if len(body) > room: raise ValueError("Building programme code exceeds its reservation: "+name)
        image[PROGRAMME_CODE[name]:PROGRAMME_CODE[name]+len(body)] = body
    for key, text in zip(("prefix", "suffix"), PROGRAMME_TEXT):
        data = text.encode("utf-16-le")+b"\0\0"; image[PROGRAMME_CODE[key]:PROGRAMME_CODE[key]+len(data)] = data
    image[PROGRAMME_CODE["buffer"]:PROGRAMME_CODE["buffer"]+12] = struct.pack("<HHiI", 1200, 2, -1, 0)
    sites = [("Building programme: only ships of the minimum size count", n["filter"], bytes.fromhex(n["filter_original"]),
              b"\xe9"+struct.pack("<i", at["filter"]-n["filter"]-5)+b"\x90"*4),
             ("Building programme: the minimum size on the main screen", n["line"], bytes.fromhex(n["line_original"]),
              b"\xe8"+struct.pack("<i", at["line"]-n["line"]-5))]
    for site in n["reviews"]+(n["shown"],):
        sites.append(("Building programme: count ships of the minimum size", site,
                      b"\xe8"+struct.pack("<i", n["count"]-site-5), b"\xe8"+struct.pack("<i", at["counted"]-site-5)))
    return bytes(image), sites


def guards_code(page, info):
    """The invasion ownership guards on their page: (image bytes, [(name, site, original, replacement)]).
    Campaign +3204h the player's nation, +4A94h/+4A98h the enemy's invasion target and invader (-1 none, 0 the
    player), +33B2h the battle's possession; a possession's +61h owner, +75h who attacks it (-1 nobody, 0 the player)."""
    n, at, code = info["guards"], {k: page+v for k, v in GUARD_CODE.items()}, {}
    # No friendly ships (EAX campaign), in place of CMP [EAX+4A98h],0 / JLE: the enemy lands only on our possession.
    c = Code(at["unopposed"]); c.emit(b"\x83\xb8"); c.u32(0x4A98); c.emit(b"\x00"); c.branch(b"\x0f\x8e", n["unopposed_skip"])
    c.emit(b"\x8b\x88"); c.u32(0x4A94); c.emit(b"\x85\xc9"); c.branch(b"\x0f\x84", "cancel")
    c.emit(b"\x8b\x90"); c.u32(0x3204); c.emit(b"\x39\x51\x61"); c.branch(b"\x0f\x84", n["unopposed_go"])
    c.mark("cancel"); c.emit(b"\xc7\x80"); c.u32(0x4A98); c.u32(0xFFFFFFFF); c.emit(b"\xc7\x80"); c.u32(0x4A94); c.u32(0)
    c.branch(b"\xe9", n["unopposed_skip"])
    code["unopposed"] = c.finish()
    # No enemy ships (EAX the caller's frame, [EBX] campaign), in place of CMP BYTE [EAX-1DBh],0 / JE: the surprise
    # landing is offered only at a possession of a nation at war with us (tension 40 or more, the land combat's test).
    c = Code(at["surprise"]); c.emit(b"\x80\xb8"+struct.pack("<i", -0x1DB)+b"\x00"); c.branch(b"\x0f\x84", n["surprise_no"])
    c.emit(b"\x8b\x0b\x8b\x91"); c.u32(0x33B2); c.emit(b"\x85\xd2"); c.branch(b"\x0f\x84", n["surprise_no"])
    c.emit(b"\x8b\x52\x61\x85\xd2"); c.branch(b"\x0f\x84", n["surprise_no"])                          # neutral
    c.emit(b"\x3b\x91"); c.u32(0x3204); c.branch(b"\x0f\x84", n["surprise_no"])                       # ours
    c.emit(b"\x81\xba"); c.u32(0x256); c.u32(0x28); c.branch(b"\x0f\x8c", n["surprise_no"])          # not at war
    c.branch(b"\xe9", n["surprise_ask"])
    code["surprise"] = c.finish()
    # After a battle the enemy won (EAX the battle's possession, EBX campaign), in place of MOV EDX,[EBX+4A98h] /
    # MOV [EAX+75h],EDX: its troops land only on our possession; otherwise its invasion plan ends.
    c = Code(at["landed"]); c.emit(b"\x8b\x93"); c.u32(0x3204); c.emit(b"\x39\x50\x61"); c.branch(b"\x0f\x85", "other")
    c.emit(b"\x8b\x93"); c.u32(0x4A98); c.emit(b"\x89\x50\x75"); c.branch(b"\xe9", n["landed_back"])
    c.mark("other"); c.emit(b"\xc7\x83"); c.u32(0x4A98); c.u32(0xFFFFFFFF); c.emit(b"\xc7\x83"); c.u32(0x4A94); c.u32(0)
    c.branch(b"\xe9", n["landed_end"])
    code["landed"] = c.finish()
    # The turn's land combat ([ESI] the possession slot, EBX campaign), in place of MOV EAX,[ESI] / MOV EDI,[EAX+75h] /
    # TEST EDI,EDI / JLE: an enemy's attack on a possession that is not ours stops.
    c = Code(at["combat"]); c.emit(b"\x8b\x06\x8b\x78\x75\x85\xff"); c.branch(b"\x0f\x8e", n["combat_rest"])
    c.emit(b"\x8b\x48\x61\x3b\x8b"); c.u32(0x3204); c.branch(b"\x0f\x84", n["combat_enemy"])
    c.emit(b"\xc7\x40\x75\xff\xff\xff\xff"); c.branch(b"\xe9", n["combat_rest"])
    code["combat"] = c.finish()
    image = bytearray(GUARD_CODE["end"])
    order = sorted(GUARD_CODE, key=GUARD_CODE.get)
    for name, body in code.items():
        if len(body) > GUARD_CODE[order[order.index(name)+1]]-GUARD_CODE[name]:
            raise ValueError("Invasion guard code exceeds its reservation: "+name)
        image[GUARD_CODE[name]:GUARD_CODE[name]+len(body)] = body
    labels = dict(unopposed="Invasions: the enemy lands unopposed only on our possessions",
                  surprise="Invasions: surprise landings only on possessions of nations at war with us",
                  landed="Invasions: enemy troops land after a battle only on our possessions",
                  combat="Invasions: enemy land combat only at our possessions")
    sites = [(labels[k], n[k], bytes.fromhex(info["guard_originals"][k]),
              b"\xe9"+struct.pack("<i", at[k]-n[k]-5)+b"\x90"*(size-5)) for k, size in GUARD_SITES.items()]
    return bytes(image), sites


def attach(wait=30, settings=None):
    import ai_runtime
    import live_cheats as live
    import week_display as memory
    memory.configure(); deadline=time.monotonic()+wait
    while True:
        games=[(pid,path) for pid,path in rt.process_candidates() if path==rt.GAME/"RTW3.exe"]
        if len(games)==1: break
        if time.monotonic()>=deadline: raise ValueError("Open the local game with mods first.")
        time.sleep(.5)
    pid,_=games[0]; handle=rt.K.OpenProcess(0x438,False,pid)
    if not handle: raise rt.win_error("Cannot open campaign QoL engine")
    try:
        module,_=rt.module_info(pid)
        if REPORT.exists():
            previous=json.loads(REPORT.read_text(encoding="utf-8"))
            if previous.get("attached") and previous.get("pid")==pid and previous.get("base")==module and rt.report_is_current(REPORT,pid):
                ai_runtime.verify(handle,previous["patches"],"replacement"); return previous
        base,blob=rt.text_section(handle,module); info=discover(blob,base,settings)
        ai_runtime.require_title_screen(handle,info)
        allocation=rt.K.VirtualAllocEx(handle,None,0x4000,0x3000,0x40)
        if not allocation: raise rt.win_error("Cannot allocate campaign QoL rules")
        state=allocation+0x1000; plans=list(info["static_patches"]); applied=[]
        try:
            code=name_thunk(allocation,info); memory.write(handle,allocation,code)
            rt.K.FlushInstructionCache(handle,allocation,len(code))
            for site in info["name_calls"]:
                old=blob[site-base:site-base+5]
                plans.append(patch("Accept generated ship-name fallback",site,old,b"\xe8"+struct.pack("<i",allocation-site-5)))
            for offset,key,factory in ((0x400,"monthly",monthly_thunk),(0x800,"build",build_thunk)):
                target=allocation+offset; code=factory(target,state,info)
                if len(code)>0x400: raise ValueError("QoL rules exceed the reserved code area.")
                memory.write(handle,target,code); rt.K.FlushInstructionCache(handle,target,len(code))
                old=bytes.fromhex(info[key+"_original"])
                plans.append(patch("Bounded AI procurement: "+key,info[key],old,
                                   b"\xe9"+struct.pack("<i",target-info[key]-5)+b"\x90"*(len(old)-5)))
            handler,hook=allocation+0xc00,allocation+0xe00
            for target,code in ((handler,wheel_handler(handler,info)),(hook,wheel_hook(hook,handler,info))):
                if len(code)>0x200: raise ValueError("QoL rules exceed the reserved code area.")
                memory.write(handle,target,code); rt.K.FlushInstructionCache(handle,target,len(code))
            if info["settings"]["invade_possessions"]:
                start,room=INVASION_CODE["literals"]; cursor=allocation+start; names=[]
                protected_list=HOMELANDS if info["settings"]["allow_semi_home_invasions"] else SEMI_HOMES
                for value in protected_list+(HOMELAND_TEXT,):
                    data=struct.pack("<HHiI",1200,2,-1,len(value))+value.encode("utf-16-le")+b"\0\0"
                    memory.write(handle,cursor,data); names.append(cursor+12); cursor+=(len(data)+15)&~15
                if cursor>allocation+start+room: raise ValueError("QoL rules exceed the reserved code area.")
                def install_thunk(key, code_of, label, site, size):
                    offset,room=INVASION_CODE[key]; target=allocation+offset; code=code_of(target)
                    if len(code)>room: raise ValueError("QoL rules exceed the reserved code area: "+key)
                    memory.write(handle,target,code); rt.K.FlushInstructionCache(handle,target,len(code))
                    if site is not None:
                        plans.append(patch(label,site,blob[site-base:site-base+size],
                                           b"\xe9"+struct.pack("<i",target-site-5)+b"\x90"*(size-5)))
                    return target
                is_protected=install_thunk("protected",lambda t: is_protected_thunk(t,names[:-1],info),None,None,0)
                item=info["colony"]
                install_thunk("ui",lambda t: target_button_thunk(t,item,is_protected,info),
                              "Invasion target button: Tier 2 colonies and peacetime neutrals",item["ui"],6)
                install_thunk("turn",lambda t: turn_thunk(t,item,is_protected,info),
                              "Turn-time invasion: Tier 2 colonies (no wartime neutral grabs)",item["turn"],5)
                install_thunk("peace_neutral",lambda t: peace_neutral_thunk(t,item,is_protected,info),
                              "Peacetime neutral expeditions with resistance, funds cost, and tension",item["at_war_site"],13)
                rng=info["invasion_range"]
                install_thunk("range",lambda t: range_thunk(t,rng,is_protected,info),
                              "Invasion range for Tier 2 colonies (UI + turn-time 0x7C96FB)",rng["site"],9)
                for (offset,room),inv in zip(INVASION_CODE["invasions"],info["invasions"]):
                    target=allocation+offset; code=invasion_thunk(target,inv,is_protected,names[-1],info)
                    if len(code)>room: raise ValueError("QoL rules exceed the reserved code area.")
                    memory.write(handle,target,code); rt.K.FlushInstructionCache(handle,target,len(code))
                    plans.append(patch("Invade Tier 2/3 possessions (Tier 1 protected)",inv["site"],blob[inv["site"]-base:inv["site"]-base+6],
                                       b"\xe9"+struct.pack("<i",target-inv["site"]-5)+b"\x90"))
                for (offset,room),pc in zip(INVASION_CODE["peace"],info["peace"]):
                    target=allocation+offset; code=peace_thunk(target,pc,is_protected,info)
                    if len(code)>room: raise ValueError("QoL rules exceed the reserved code area.")
                    memory.write(handle,target,code); rt.K.FlushInstructionCache(handle,target,len(code))
                    plans.append(patch("Peace terms offer Tier 2 colonies (Tier 1 protected)",pc["site"],
                                       blob[pc["site"]-base:pc["site"]-base+pc["size"]],
                                       b"\xe9"+struct.pack("<i",target-pc["site"]-5)+b"\x90"*(pc["size"]-5)))
                pcost=info["peace_cost"]
                install_thunk("peace_cost",lambda t: peace_cost_thunk(t,pcost),
                              "Peace terms warscore cost cap for Value==200 semi-homes",pcost["site"],pcost["size"])
                t2=info["tier2"]
                install_thunk("battle_target",lambda t: battle_target_thunk(t,0x4a8c,t2["player_next"],is_protected),
                              "CheckForInvasionBattles: keep Tier 2 player targets",t2["player_site"],6)
                install_thunk("enemy_target",lambda t: battle_target_thunk(t,0x4a94,t2["enemy_next"],is_protected),
                              "CheckForInvasionBattles: keep Tier 2 enemy targets and fix 0x4a94 typo",t2["enemy_site"],14)
                for (offset,room),(site,ok_addr,blocked_addr) in zip(INVASION_CODE["surprise"],t2["surprise"]):
                    target=allocation+offset; code=surprise_thunk(target,ok_addr,blocked_addr,is_protected)
                    if len(code)>room: raise ValueError("QoL rules exceed the reserved code area.")
                    memory.write(handle,target,code); rt.K.FlushInstructionCache(handle,target,len(code))
                    plans.append(patch("CheckForPlayerSurpriseInvasion: allow Tier 2 colonies",site,
                                       blob[site-base:site-base+6],b"\xe9"+struct.pack("<i",target-site-5)+b"\x90"))
                install_thunk("combat_counter",lambda t: combat_counter_thunk(t,t2["counter_back"]),
                              "Ground combat counterattack roll: clamp effective Value",t2["counter_site"],6)
                install_thunk("combat_capture",lambda t: combat_capture_thunk(t,t2["capture_back"]),
                              "Ground combat capture roll: clamp effective Value",t2["capture_site"],8)
            if info["settings"]["build_programme_min_percent"]:
                image,sites=programme_code(allocation+0x3000,info)
                memory.write(handle,allocation+0x3000,image); rt.K.FlushInstructionCache(handle,allocation+0x3000,len(image))
                plans+=[patch(name,site,old,new) for name,site,old,new in sites]
            image,sites=guards_code(allocation+GUARD_PAGE,info)
            memory.write(handle,allocation+GUARD_PAGE,image); rt.K.FlushInstructionCache(handle,allocation+GUARD_PAGE,len(image))
            plans+=[patch(name,site,old,new) for name,site,old,new in sites]
            sam_at=allocation+SAM_WRAP_PAGE; sam_code=sam_wrap_thunk(sam_at,info)
            if len(sam_code)>0x200: raise ValueError("QoL SAM wrap code exceeds reservation.")
            memory.write(handle,sam_at,sam_code); rt.K.FlushInstructionCache(handle,sam_at,len(sam_code))
            sw=info["sam_wrap"]
            plans.append(patch("Ship Details lbSAM word-wrap and tooltip",sw["site"],bytes.fromhex(sw["original"]),
                               b"\xe8"+struct.pack("<i",sam_at-sw["site"]-5)))
            old=bytes.fromhex(info["form_show_original"])
            plans.append(patch("Designer mouse wheel on the box under the pointer",info["form_show"],old,
                               b"\xe9"+struct.pack("<i",hook-info["form_show"]-5)+b"\x90"*(len(old)-5)))
            ai_runtime.verify(handle,plans,"original")
            for plan in plans:
                rt.write_code(handle,plan["address"],bytes.fromhex(plan["original"]),bytes.fromhex(plan["replacement"])); applied.append(plan)
            ai_runtime.verify(handle,plans,"replacement")
            saved=dict(attached=True,pid=pid,base=module,allocation=allocation,state=state,patches=plans,details=info,
                       personal_saves_modified=False,campaign_gameplay_verified=False)
            REPORT.write_text(json.dumps(saved,indent=2)+"\n",encoding="utf-8"); return saved
        except Exception:
            for plan in reversed(applied): rt.write_code(handle,plan["address"],bytes.fromhex(plan["replacement"]),bytes.fromhex(plan["original"]))
            if not applied: rt.K.VirtualFreeEx(handle,allocation,0,0x8000)
            raise
    finally: rt.K.CloseHandle(handle)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("command",choices=("attach",)); p.add_argument("--settings",default="{}"); args=p.parse_args()
    try: print(json.dumps(attach(settings=json.loads(args.settings))))
    except (OSError,ValueError) as error:
        print(json.dumps(dict(ok=False,message=str(error)))); raise SystemExit(1)
