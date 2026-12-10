# Historical and Paper Hulls

Select **Historical and Paper Hulls - 200,000t** in **RTW3 Mod Manager.exe**,
then choose **Play with mods**. Restart the game to load an updated adapter.
This replaces the earlier input-only Large Hulls mod under the same mod ID.
Change displacement once after opening a design to initialize the larger input
range. Use a separate testing campaign; full gameplay validation is outstanding.

## What changes

Version 0.3.4 fixes the **second** native battle-start fuel routine as well.
It had a separate 5,000-ton DD band and applied range/technology multipliers
after it. An oversized DD could retain an already scaled capacity, multiply
it by 1,000 again, then overflow the signed starting-fuel calculation. This
reproduces the observed **180,000,000 capacity with zero remaining fuel**.
Both initialization paths now cover the configured DD limit, with native
range, technology, starting percentage and raw-fuel inputs preserved.

Loaded oversized DDs with the matching inflated-capacity signature (35M..180M,
exactly divisible by 1,000) have capacity divided by 1,000. Plausible positive
remaining fuel is retained. A zero, negative or out-of-range overflow result
is restored to full once because the original value cannot be recovered.
Normal positive capacities, including genuinely empty tanks, are unchanged.
Fuel consumption remains native. Back up and reload the battle after a restart
through **Play with mods**; the old session cannot install this code update.

Version 0.3.3 also repairs **loaded** oversized DDs with invalid **0/0 fuel**.
Version 0.3.1 only fixed initialization; saved battle fuel values bypassed it.
Before the native maximum-speed, fuel-percentage or remaining-range query,
an alive, non-sinking DD above 5,000 tons and within the selected ceiling gets
its native fuel initialized if **both current fuel and capacity are zero**.
The old record contains no recoverable starting percentage, so recovery uses
100% once, with the native pre-1910 capacity reduction. Both sides follow the
same rule. A valid tank with zero remaining fuel is never refilled.

This removes the false no-fuel 5-knot maximum; damage can still reduce speed.
Existing current speed and orders are retained: increase the division's speed
if its saved order is still 5 knots. Restart through **Play with mods** to load
the new adapter. Recovery in the running battle persists when saved normally.

Version 0.3.2 fixes the separate **7,000-ton centreline torpedo-mount limit**
that could reject a 10,000-ton DD even when its hull/class checks passed.
For DDs only, the final mount limit now follows the configured DD ceiling
(16,000 tons by default, never below the native 7,000-ton mount allowance).
Other classes keep the original 7,000-ton limit. The earlier 2,500/3,500-ton
torpedo technology checks, AMC restrictions, mount types, fitted quantity and
all remaining design checks stay in effect. The native error message shows
the class-specific limits. Restart through **Play with mods**, reopen the
design and run the design check again; existing designs are not rewritten.

Version 0.3.1 extends the native destroyer fuel-capacity initializer through the
configured DD displacement limit. The original designer limit is 3,800 tons,
but the tactical fuel bands actually end at 5,000 tons. Larger DDs, such as a
7,000-ton design, skipped every band and began battles with **0/0 endurance**.
The final native DD band now continues through the selected class ceiling
(16,000 tons by default). Smaller DD capacity, other classes, pre-1910 reduction,
starting fuel percentage and fuel consumption remain native. This uses the
last existing DD capacity, rather than multiplying fuel by displacement.

The initializer continues to preserve the native starting fuel percentage
for new battles. Version 0.3.3 adds the separate loaded-record recovery above;
installing the adapter itself does not edit save files on disk.

Version 0.3.0 fixes the native visual-scaling cliff: several classes used their
small default factor again at **101,000 tons**, after working through 100,900.
Native visual sizes through 100,900 tons are preserved. Above that point,
class-specific size factors grow with the cube root of displacement, rounded
in 1,000-ton buckets, through the supported 280,000-ton setting range. This is
a continuation of the game's visual proportions, not a ship dimension calculator.

In the **Ship design** preview, three final drawing passes run in this order:

1. Added visuals (Graphics > Add visual, layers 1-6). They draw above every
   superstructure layer, the funnels and the torpedo mounts.
2. Missile mounts, including VLS banks.
3. Main guns, secondary turret and shield mounts, and tertiary guns.

So visuals sit above the superstructure and torpedoes but under missiles and
guns. Casemate guns are not redrawn: as in the game's own picture they sit under
superstructure layer 1. Positions, firing arcs, damage and combat rules do not change. The
battle visibility renderer is not patched by this drawing fix.

**Existing oversized designs:** saved hull points retain their old drawing;
the mod does not silently rewrite personal classes. To replace an old shrunken
outline, open the design, choose **Graphics**, right-click the **Equipment**
list, and choose **Reset hull outline (keep fitted weapons)**. The command is
enabled above 100,900 tons and rebuilds the class-default hull outline at the
current tonnage. **It replaces any custom hull outline.** Guns, mount positions,
equipment, superstructure and weights are retained; inspect their placement
afterwards. Changes remain in the current design until saved normally. The
reset is repeatable without repeatedly enlarging the same outline.

**Auto superstructure:** right-click the **Equipment** list and choose **Auto
superstructure (AI template)**. It draws a new superstructure (all 6 layers,
their colours and line settings, and funnels 1-4) from the game's own AI design
template (`Data/IDes`) of the same ship type that is closest in year (the
campaign year, else the design's build year; 4 points per year) and size (1
point per percent of displacement), scaled to the design's hull length. If no
hull is drawn yet it first draws the class-default outline. The hull outline,
guns, equipment and visuals stay, so it also redraws a ship for a refit; move or
resize the superstructure afterwards if it covers a turret. **It replaces the
current superstructure and funnels.** Frigates use corvette templates; carriers
(CV, CVL) and submarines have none, so the item is greyed out for them. The
templates are read from the player's own game files at launch (cached in
`Mods/CampaignOverhaul/superstructure_templates.bin`); nothing from the game is
shipped with the mod.

Native code emulation checks the original size curve, the 101,000-ton failure,
extended monotonic growth, outline rebuilding, drawing order, menu behavior,
register/stack preservation and relocated builds. Actual in-game visual testing
remains separate; no campaign is loaded, advanced or saved by these checks.

| Ship class | Era- and tech-progressive displacement allowance |
| --- | --- |
| DD | Native research gates through 3,800t (`CheckDDSize` fallthrough fixed so >3,500t strictly requires 1960 tech `0x343`), then 5,000t (1960+), 8,000t (1970+), 10,500t (1985+), up to `dd_tons` (default 16,000t, 2005+); enforces cal <= 6", belt == 0", no flight deck. 6" DP main guns unlock on modern DDs from 1960 with tech `0x343`. |
| CL | Native protected CL (11,000t), <1928 (8,000t), 1928–1939 (10,000t), 1940–1944 (12,000t); then 15,000t (1945+, Worcester), 18,000t (1956+ with missile cruiser tech), up to `cl_tons` (default 25,000t, 1980+); enforces cal <= 6", belt <= 4", no flight deck. |
| CA | Native 26,000t, <11" guns, <8" belt until 1938; from 1938+ large-cruiser allowance up to `ca_tons` (default 35,000t, Alaska/B-65) with guns <= 12", belt <= 10", and no flight deck. |
| KE | 2,500t (<1950), 3,500t (1950+), 4,500t (1970+) up to `ke_tons`; torpedoes allowed from 1950 (ASW tubes); enforces cal <= 6", belt <= 1", no flight deck. (With `frigate-test`, FF scales 2,500t -> 4,500t 1955+ -> 6,500t 1975+ -> 8,500t 2000+ with the same escort bounds.) |
| AV & AMC | Native caps restored (AV 14,000t; AMC 21 kt pre-1925, 25 kt post-1925, 26,000t). |
| CVL | Native 16,000t / 34 aircraft until `Large aircraft carrier` (`0x711`), then 20,000t / 55 a/c (1942+, Saipan), 30,000t / 65 a/c (1958+ with `Helipad` `0x721`), up to `cvl_tons` / `cvl_aircraft` (default 45,000t / 80 a/c, 1975+ LHA), always capped by the nation's designer CV max. Native CV/CVL minimums restored. |
| CV | 100% native `GetMaxCarrierDisplacement` until `Supercarriers` (`0xdf`, 1950), then +20,000t plus +10,000t per modern Area 18 carrier tech (`1840..1844`) up to `cv_tons` (default 150,000t), still bounded by dock size. |
| BB, BC & overall | 200,000t machinery/input ceiling, subject to dock size, treaties, TPS, and native design rules. |

These are era- and technology-gated **mod allowances**. The designer respects your
explicitly selected class only when it satisfies its era ceiling and class-identity
bounds (calibre, belt armour, and flight deck); the AI's automatic class-suggestion
calls are unchanged.

## Design rules and opt-in `free_rules`

As of version 0.7.0, **all native TPS checks, tech/year gates, armour physics,
turret/launcher balance, displacement-scaled weapon/equipment limits, catapult
counts, AV/AMC limits, and CV/CVL minimums are enforced by default**:

- TPS: pre-1932 narrow-hull limits (>21 kt with TPS > 1 and >23 kt with TPS > 0
  for triple/quad A/Y turrets until `Improved hull design` `0x278`) and ship-type
  TPS restrictions remain enforced.
- Tech/year gates: `Secondary director for CL` (`0x147`), `Missile corvettes`
  (`0x27f`, KE > 24 kt), `Improved double gun mounts` (`0x206`, protected cruiser
  A/Y doubles), pre-1943 CV 8x8"/8x6" gun-board rules, and pre-1925 AMC 21 kt
  limits remain enforced.
- Justified modern exceptions always active: dual-purpose triple/quad mounts use
  twin DP research (`dp_mount_clamp`), KE/FF may carry torpedoes from 1950, modern
  DDs may mount 6" DP main guns from 1960 with 3,800t DD tech (`0x343`), and
  carriers with heavy SAMs are handled by `vls-cells`.
- **Sandbox opt-in (`free_rules: 1`)**: players who still want the legacy
  unrestricted sandbox rule-freeing can enable `"free_rules": 1` in the
  `large-hulls` runtime settings (disabled by default: `0`).

Tests verify both default enforcement (`test_design_rules.py`, `test_hull_progression.py`)
and every era/tech/class boundary against the retained native code.

BB and BC hulls with a flight deck and aircraft act as **BBV hybrids** (air
operations as a carrier, battleship tactics); see "BBV hybrids" in
`MODERN_TECH_TREE.md` (part of the Expanded Timeline package).

## Research: actual ships and paper studies

| Benchmark | Displacement and source basis | What it checks |
| --- | --- | --- |
| [Worcester CL-144](https://www.history.navy.mil/research/histories/ship-histories/danfs/w/worcester-ii.html) | 14,700 tons; DANFS does not state load basis in this entry | A real light cruiser above the native 12,000-ton cap |
| [Des Moines CA-134](https://www.history.navy.mil/content/history/nhhc/research/histories/ship-histories/danfs/d/des-moines-ii.html) | 17,000 tons; load basis not stated in this entry | Heavy-cruiser reference point |
| [Saipan CVL-48](https://www.history.navy.mil/research/histories/ship-histories/danfs/s/saipan-i.html) | 14,500 tons, 50+ aircraft; load basis not stated in this entry | A real light carrier exceeding the native 34-aircraft limit |
| [Montana class](https://www.history.navy.mil/our-collections/photography/us-navy-ships/battleships/montana-class-bb-67-71.html) | 60,500 standard; 70,965 full load | Cancelled battleship design; tests use the standard figure |
| [Tillman design #4, S-584-110](https://www.shipscribe.com/styles/S-584/images/s-file/s584110c.htm) | 80,000 **normal** displacement | Unbuilt maximum-battleship study, not an invented production ship |
| [United States CVA-58](https://history.defense.gov/Portals/70/Documents/acquisition_pub/OSDHO-Acquisition-Series-Vol1.pdf) | 65,000 standard; printed page 354 | Cancelled carrier design and the designer carrier-size ceiling |

Source figures keep their original load basis; standard, normal and full load
are not interchangeable. The Tillman normal figure is a stress-test point,
not a claim that its standard displacement was 80,000 tons. Machine-readable
references are in `Mods/CampaignOverhaul/historical_hulls.json`.
These are benchmarks, not included ship-design files or an exhaustive catalogue.

## Machinery above 90,000 tons

The native machinery lookup ends at 90,000 tons. Merely increasing the input
or removing its guard would read outside that table. This adapter allocates a
larger table in memory and redirects only the verified calculation references.
Native rows through 90,000 tons are preserved byte-for-byte.

For larger hulls, each supported speed column is estimated from the 90,000-ton
row as `HP(D) = HP(90000) * (D / 90000)^(2/3)`. Native interpolation and subsequent
machinery modifiers still run. Unsupported speed combinations stay unsupported
(the native largest-hull row does not support speeds above 33 knots).
This is a disclosed extrapolation, **not an empirically calibrated realism
overhaul** or a guarantee of historically correct machinery/ship weight.

## Verification and recovery

Automated tests emulate the actual native class-gate and machinery instructions.
They reproduce the original Worcester/Saipan rejections and the expanded gates'
acceptance, check upper boundaries and retained minimum rules, and compare native
machinery results through 90,000 tons. Additional tests cover the designer-only
class-suggestion hook, including its ordinary-class fallback and registers.
These checks are not a complete-design build, battle or campaign test.

The centreline torpedo correction is tested by executing the complete native
per-mount validator in isolation: both P and V pass at 10,000 tons on a DD
and fail above the configured limit. Native position predicates and technology
gates execute; Delphi string handling and nation research ownership are supplied
by the test harness. Other classes, earlier technology checks, empty mounts and
non-centreline mounts retain their original verdicts. Allocation bounds,
register/stack preservation and relocated builds are checked separately.

Live attachment, repeated attachment, detach and reattachment are checked against
the normally authenticated local game. Each instruction is signature-checked and
read back. Unsupported builds stop instead of applying guessed offsets.
The executable and source Steam installation are not edited. Closing RTW3 removes
all runtime changes. Keep the mod enabled when reopening oversized designs;
the unmodified game may reject them. Tests do not edit personal campaigns.
