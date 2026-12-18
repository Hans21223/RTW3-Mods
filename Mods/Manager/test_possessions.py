"""campaign-qol's MapData.dat: the vanilla map plus complete neutral possessions on South America's Pacific coast."""
from pathlib import Path
import re
import struct
import unittest

HERE = Path(__file__).resolve().parent
PACKAGED = HERE.parent/"Library"/"campaign-qol"/"Files"/"Data"/"MapData.dat"
BASELINE = HERE/"baseline"/"Data"/"MapData.dat"   # the loader's copy of the vanilla file, once installed
DATA = HERE.parent.parent/"Data"
ZERO = "00000E 00000N"


def parse_lyr(path):
    """Parse TGlobe4 binary .LYR polygon rings -> [(min_lon, max_lon, min_lat, max_lat, [(lon, lat), ...])]."""
    raw = path.read_bytes()
    idx = raw.find(b"TGeoDataObject")
    count = struct.unpack_from("<I", raw, idx - 5)[0]
    pos = idx + len(b"TGeoDataObject")
    scale32 = 1.0 / (60.0 * 90000.0)
    rings = []
    for _ in range(count):
        flags = struct.unpack_from("<H", raw, pos)[0]; pos += 2
        if flags & 1: pos += 1 + raw[pos]
        if flags & 2: pos += 4
        if flags & 0x80: pos += 8
        pos += 2
        if flags & 0x20:
            pos += (4 if (flags & 8) else 8) + ((2 if (flags & 8) else 4) if (flags & 4) else 0)
            continue
        sub = struct.unpack_from("<H", raw, pos)[0] if (flags & 0x400) else 1
        if flags & 0x400: pos += 2
        rf = flags
        for s in range(sub):
            npts = struct.unpack_from("<I" if (rf & 0x40) else "<H", raw, pos)[0]
            pos += 4 if (rf & 0x40) else 2
            is_short, has_z, is_delta = bool(rf & 8), bool(rf & 4), bool(rf & 0x10)
            if is_short:
                x, y = struct.unpack_from("<hh", raw, pos); pos += 4
                if has_z: pos += 2
                ring = [(x / 60.0, y / 60.0)]
            else:
                x, y = struct.unpack_from("<ii", raw, pos); pos += 8
                if has_z: pos += 4
                ring = [(x * scale32, y * scale32)]
            for _ in range(npts - 1):
                if is_delta:
                    if is_short:
                        dx = struct.unpack_from("<b", raw, pos)[0]
                        if dx == 127: pos += 1; x, y = struct.unpack_from("<hh", raw, pos); pos += 4
                        else: dy = struct.unpack_from("<b", raw, pos+1)[0]; pos += 2; x += dx; y += dy
                        ring.append((x / 60.0, y / 60.0))
                    else:
                        dx = struct.unpack_from("<h", raw, pos)[0]
                        if dx == 32767: pos += 2; x, y = struct.unpack_from("<ii", raw, pos); pos += 8
                        else: dy = struct.unpack_from("<h", raw, pos+2)[0]; pos += 4; x += dx; y += dy
                        ring.append((x * scale32, y * scale32))
                else:
                    if is_short:
                        x, y = struct.unpack_from("<hh", raw, pos); pos += 4
                        if has_z: pos += 2
                        ring.append((x / 60.0, y / 60.0))
                    else:
                        x, y = struct.unpack_from("<ii", raw, pos); pos += 8
                        if has_z: pos += 4
                        ring.append((x * scale32, y * scale32))
            if len(ring) >= 3:
                xs = [p[0] for p in ring]; ys = [p[1] for p in ring]
                rings.append((min(xs), max(xs), min(ys), max(ys), ring))
            if s < sub - 1:
                rf = struct.unpack_from("<H", raw, pos)[0]; pos += 2
    return rings


def in_rings(lon, lat, rings):
    for x0, x1, y0, y1, ring in rings:
        if not (x0 <= lon <= x1 and y0 <= lat <= y1): continue
        inside = False; n = len(ring); j = n - 1
        for i in range(n):
            xi, yi = ring[i]; xj, yj = ring[j]
            if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / (yj - yi) + xi):
                inside = not inside
            j = i
        if inside: return True
    return False


def lines(path):
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"\n" not in raw.replace(b"\r\n", b"")
    return raw[3:].decode("utf-8").split("\r\n")


def degrees(point):
    """'713730W 330200S' -> (-71.625, -33.0333): DDDMMSS longitude, DDMMSS latitude."""
    lon, lat = point.split()
    value = lambda text: int(text[:-5])+int(text[-5:-3])/60+int(text[-3:-1])/3600
    return (-1 if lon[-1] == "W" else 1)*value(lon), (-1 if lat[-1] == "S" else 1)*value(lat)


class PossessionDataTests(unittest.TestCase):
    def setUp(self):
        self.lines = lines(PACKAGED)
        self.values = dict(line.split("=", 1) for line in self.lines if "=" in line)

    def test_new_possessions_are_complete_and_inside_their_area(self):
        v = self.values
        self.assertEqual(v["MapArea10PossessionCount"], "2")
        template = [l.split("=")[0][len("MapArea9Possession1"):] for l in self.lines if l.startswith("MapArea9Possession1")]
        (west, north), (east, south) = degrees(v["MapArea10UL"]), degrees(v["MapArea10LR"])
        names = [v2 for k, v2 in v.items() if re.fullmatch(r"MapArea\d+Possession\d+Name", k)]
        for index, name in enumerate(("Chile", "Peru")):
            prefix = f"MapArea10Possession{index}"
            keys = [l.split("=")[0][len(prefix):] for l in self.lines if l.startswith(prefix)]
            self.assertEqual(keys, template, name)
            self.assertEqual((v[prefix+"Name"], v[prefix+"Owner"], names.count(name)), (name, "Neutral", 1))
            points = [v[prefix+k] for k in template if re.fullmatch(
                r"Location|BaseLocs\d|BaseENP\d|CAPositions\d|WM0(CenterPoint|StartPoints\d)", k) and v[prefix+k] != ZERO]
            self.assertGreater(len(points), 6)
            for point in points:
                lon, lat = degrees(point)
                self.assertTrue(west <= lon <= east and south <= lat <= north, (name, point))
            bases = [v[prefix+f"BaseNames{b}"] for b in range(6) if v[prefix+f"BaseSizes{b}"] != "0"]
            self.assertTrue(bases and all(v[prefix+f"BaseENP{b}"] != ZERO for b in range(len(bases))), name)
            self.assertEqual((v[prefix+"WM0Title"], v[prefix+"WM1Title"]), ("X", ""))

    def test_only_the_west_coast_possessions_and_new_ports_change(self):
        if not BASELINE.is_file(): self.skipTest("the vanilla MapData.dat is not baselined yet")
        import sys
        sys.path.insert(0, str(HERE.parent/"CampaignOverhaul"))
        import map_ports
        west = [l for l in self.lines if re.match(r"MapArea10Possession\d", l)]       # Chile and Peru, as packaged
        vanilla = [l.replace("MapArea10PossessionCount=0", "MapArea10PossessionCount=2") for l in lines(BASELINE)]
        at = vanilla.index("MapArea10PossessionCount=2")+1
        self.assertEqual(self.lines, map_ports.add("\r\n".join(vanilla[:at]+west+vanilla[at:])).split("\r\n"))
        ports = [port for group in map_ports.PORTS.values() for port, *_ in group]
        self.assertEqual(sum(self.lines.count(f"{k}={v}") for k, v in self.values.items() if "BaseNames" in k and v in ports), len(ports))


    def test_the_black_sea_is_a_seventeenth_area_next_to_the_mediterranean(self):
        v, area = self.values, "MapArea16"
        self.assertEqual((v["MapAreaCount"], v[area+"Name"], v[area+"AdjacentAreaNames0"]), ("17", "Black Sea", "The Mediterranean"))
        self.assertIn("Black Sea", [v[f"MapArea1AdjacentAreaNames{s}"] for s in range(5)])
        self.assertEqual((v["MapArea1UL"], v["MapArea1LR"]), ("75608W 421921N", "335803E 283820N"))   # the native box again
        (west, north), (east, south) = degrees(v[area+"UL"]), degrees(v[area+"LR"])
        owners = {"Southern Russia": "Russia", "Romania": "Neutral", "Bulgaria": "Neutral", "Northern Anatolia": "Neutral",
                  "Odessa": "Russia", "Kuban": "Russia", "Georgia": "Russia", "Donbass": "Russia", "Rostov": "Russia"}
        self.assertEqual([v[f"{area}Possession{p}Name"] for p in range(int(v[area+"PossessionCount"]))], list(owners))
        for p, (name, owner) in enumerate(owners.items()):
            key = f"{area}Possession{p}"
            self.assertEqual(v[key+"Owner"], owner)
            points = [v[key+f] for f in ("Location", "BaseLocs0", "BaseENP0", "WM0CenterPoint", "WM0StartPoints0", "WM0StartPoints1")]
            for lon, lat in map(degrees, points):
                self.assertTrue(west <= lon <= east and south <= lat <= north, (name, lon, lat))
        self.assertEqual(v[area+"Possession3BaseNames0"], "Sinop")
        year = (PACKAGED.parent/"MapData1920.dat").read_text(encoding="utf-8-sig")
        self.assertIn("Owner=Soviet Union\nMapArea16Possession0Name=Southern Russia", year)
        self.assertIn("Owner=Soviet Union\nMapArea16Possession8Name=Rostov", year)

    def test_new_regions_have_their_ports_and_no_port_is_on_the_map_twice(self):
        import sys
        sys.path.insert(0, str(HERE.parent/"CampaignOverhaul"))
        import map_ports
        v = self.values
        key = {n: k[:-4] for k, n in v.items() if re.fullmatch(r"MapArea\d+Possession\d+Name", k)}
        for area, name, owner, _, _, _, _, _, _, ports in map_ports.REGIONS:
            self.assertEqual((v[key[name].split("Possession")[0]+"Name"], v[key[name]+"Owner"]), (area, owner), name)
            self.assertEqual([v[f"{key[name]}BaseNames{s}"] for s in range(len(ports))], [p[0] for p in ports], name)
        for possession, gone in map_ports.MOVED.items():          # moved out, and the slots close up
            names = [v[f"{key[possession]}BaseNames{s}"] for s in range(6)]
            self.assertFalse(set(gone) & set(names), possession)
            self.assertEqual(names, sorted(names, key=lambda n: n == "Error"), possession)
        ports = [p for k, p in v.items() if re.fullmatch(r"MapArea\d+Possession\d+BaseNames\d", k) and p != "Error"]
        self.assertEqual(sorted({p for p in ports if ports.count(p) > 1}), [])

    def test_all_x_missions_have_valid_in_water_waypoints(self):
        if not (DATA/"WorldRTW.LYR").is_file(): self.skipTest("LYR map files not present")
        import sys
        sys.path.insert(0, str(HERE.parent/"CampaignOverhaul"))
        import map_ports
        world = parse_lyr(DATA/"WorldRTW.LYR")
        nogo = parse_lyr(DATA/"NoGo.LYR")
        v = self.values
        bad = []
        checked = 0
        for a in range(int(v["MapAreaCount"])):
            for p in range(int(v[f"MapArea{a}PossessionCount"])):
                px = f"MapArea{a}Possession{p}"
                name = v[px+"Name"]
                for wm in range(10):
                    if v.get(f"{px}WM{wm}Title") != "X": continue
                    wpt = v.get(f"{px}WM{wm}WaypointLL", ZERO)
                    checked += 1
                    if wpt == ZERO:
                        bad.append((name, wm, "ZERO")); continue
                    lon, lat = degrees(wpt)
                    if in_rings(lon, lat, world): bad.append((name, wm, "LAND", wpt))
                    if (name, wm) in map_ports.WAYPOINTS and in_rings(lon, lat, nogo):
                        bad.append((name, wm, "NOGO", wpt))
        self.assertGreater(checked, 150)
        self.assertEqual(bad, [])

    def test_mod_regions_geometry_netherlands_donbass_crete_and_last_year(self):
        if not (DATA/"WorldRTW.LYR").is_file(): self.skipTest("LYR map files not present")
        import sys
        sys.path.insert(0, str(HERE.parent/"CampaignOverhaul"))
        import map_ports
        world = parse_lyr(DATA/"WorldRTW.LYR")
        nogo = parse_lyr(DATA/"NoGo.LYR")
        shallow = parse_lyr(DATA/"RTWShallow.LYR")
        v = self.values
        key = {n: k[:-4] for k, n in v.items() if re.fullmatch(r"MapArea\d+Possession\d+Name", k)}
        mod_names = ("Chile", "Peru") + tuple(r[1] for r in map_ports.REGIONS)
        for name in mod_names:
            px = key[name]
            self.assertGreaterEqual(int(v[px+"WM0LastYear"]), 2030, name)
            self.assertLessEqual(int(v[px+"WM0StartpointRndDist0"]), 70, name)
            self.assertLessEqual(int(v[px+"WM0StartpointRndDist1"]), 70, name)
            for fld in ("WM0CenterPoint", "WM0StartPoints0", "WM0StartPoints1", "WM0WaypointLL"):
                lon, lat = degrees(v[px+fld])
                self.assertFalse(in_rings(lon, lat, world), (name, fld, v[px+fld]))
                self.assertFalse(in_rings(lon, lat, nogo), (name, fld, v[px+fld]))
            for s in range(6):
                if v[f"{px}BaseSizes{s}"] == "0": continue
                lon, lat = degrees(v[f"{px}BaseENP{s}"])
                self.assertFalse(in_rings(lon, lat, world), (name, f"BaseENP{s}", v[f"{px}BaseENP{s}"]))
                self.assertFalse(in_rings(lon, lat, nogo), (name, f"BaseENP{s}", v[f"{px}BaseENP{s}"]))
        # Specific Netherlands, Donbass, Crete assertions
        nl = key["The Netherlands"]
        self.assertEqual(v[nl+"Value"], "8")
        for s in range(3):
            lon, lat = degrees(v[f"{nl}BaseENP{s}"])
            self.assertFalse(in_rings(lon, lat, shallow), f"The Netherlands BaseENP{s} in RTWShallow")
        crete = key["Crete"]
        self.assertFalse(in_rings(*degrees(v[crete+"BaseLocs0"]), nogo), "Crete Heraklion BaseLoc0 in NoGo")

    def test_year_maps_have_zero_duplicate_keys_and_1to1_sequential_alignment(self):
        v = self.values
        base_seq = [(a, p, v[f"MapArea{a}Possession{p}Name"])
                    for a in range(int(v["MapAreaCount"]))
                    for p in range(int(v[f"MapArea{a}PossessionCount"]))]
        qol_dir = PACKAGED.parent
        tl_dir = HERE.parent/"Library"/"timeline-2030"/"Files"/"Data"
        files = [qol_dir/"MapData1890.dat", qol_dir/"MapData1920.dat"] + [
            tl_dir/f"MapData{y}.dat" for y in (1947, 1960, 1980, 2000)]
        for path in files:
            text = path.read_text(encoding="utf-8-sig")
            keys = [l.split("=", 1)[0] for l in text.splitlines() if "=" in l]
            self.assertEqual(len(keys), len(set(keys)), f"Duplicate INI keys in {path.name}")
            ym = dict(l.split("=", 1) for l in text.splitlines() if "=" in l)
            self.assertEqual(ym["MapAreaCount"], v["MapAreaCount"], path.name)
            seq = [(a, p, ym[f"MapArea{a}Possession{p}Name"])
                   for a in range(int(ym["MapAreaCount"]))
                   for p in range(int(ym[f"MapArea{a}PossessionCount"]))]
            self.assertEqual(seq, base_seq, f"0x820518 sequential mismatch in {path.name}")
        ym1920 = dict(l.split("=", 1) for l in (qol_dir/"MapData1920.dat").read_text(encoding="utf-8-sig").splitlines() if "=" in l)
        by_name = {val: k[:-4] for k, val in ym1920.items() if re.fullmatch(r"MapArea\d+Possession\d+Name", k)}
        self.assertEqual((ym1920[by_name["Northern Russia"]+"Owner"], ym1920[by_name["Northern Russia"]+"Value"]), ("Soviet Union", "200"))
        self.assertEqual((ym1920[by_name["The Netherlands"]+"Owner"], ym1920[by_name["The Netherlands"]+"Value"]), ("Neutral", "8"))

    def test_all_nine_semi_homes_have_valid_in_water_waypoints(self):
        if not (DATA/"WorldRTW.LYR").is_file(): self.skipTest("LYR map files not present")
        import sys
        sys.path.insert(0, str(HERE.parent/"CampaignOverhaul"))
        import campaign_qol as qol
        world = parse_lyr(DATA/"WorldRTW.LYR")
        nogo = parse_lyr(DATA/"NoGo.LYR")
        v = self.values
        key = {n: k[:-4] for k, n in v.items() if re.fullmatch(r"MapArea\d+Possession\d+Name", k)}
        for name in qol.SEMI_HOMES:
            px = key[name]
            x_slots = [wm for wm in range(10) if v.get(f"{px}WM{wm}Title") == "X"]
            self.assertTrue(x_slots, f"{name} has no X invasion slot")
            for wm in x_slots:
                wpt = v[f"{px}WM{wm}WaypointLL"]
                self.assertNotEqual(wpt, ZERO, (name, wm))
                lon, lat = degrees(wpt)
                self.assertFalse(in_rings(lon, lat, world), (name, wm, "LAND", wpt))
                self.assertFalse(in_rings(lon, lat, nogo), (name, wm, "NOGO", wpt))


if __name__ == "__main__":
    unittest.main()
