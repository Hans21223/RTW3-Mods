# Super-Superfiring Turrets (BB/BBB/XX/XXX)

Enable **Super-Superfiring Turrets (BB/BBB/XX/XXX)** and restart through **Play with mods**. In the ship designer,
once your nation has researched **5+ centreline turrets** (`0x263`) and the ship permits `B`/`X` positions, adding a
main turret at `B` offers **BB - Forward super-superfiring**, and once `BB` is on the ship, **BBB**. `X` works the
same way: `XX`, then `XXX`. A ship can have up to three raised turrets forward and three aft.

## What they are

`BB` and `BBB` are copies of `B`; `XX` and `XXX` are copies of `X`. In every native rule they are `B` and `X` turrets
(same firing arcs, nominal bearing, and raised level, saved as `B` and `X`), while the runtime adapter enforces full
top-weight, stability, barbette tonnage, progression, and AI adoption rules:

- **Progression & legality.** `BB`/`BBB` and `XX`/`XXX` only appear in the Add turret list once the nation has
  researched **5+ centreline turrets** (`0x263`) and `IsGunPosOKForShip` permits `B`/`X` for the hull.
- **Placement.** A new `BB` is placed one turret spacing (the distance from `A` to `B`) further towards midships than
  `B`, and `BBB` two. `XX` and `XXX` step forward from `X` by the `X`-to-`Y` spacing. Move them as you would any turret.
- **Labels.** The main gun list names the second and third `B` on the ship `BB` and `BBB`, in list order (`XX` and
  `XXX` likewise). Delete the first `B` and the old `BB` becomes `B`.
- **Superlinear barbette weight (`GetTurretWeight`).** Native raised turrets weigh `B x1.10` and `X x1.05` plus
  `2*Guns + 1`. Each extra tier adds steeper barbette structure and another `2*Guns + 1`:
  - `BB`: **1.28x** base + `2*(2*Guns + 1)`
  - `BBB`: **1.55x** base + `3*(2*Guns + 1)`
  - `XX`: **1.18x** base + `2*(2*Guns + 1)`
  - `XXX`: **1.38x** base + `3*(2*Guns + 1)`
- **Topside Load (`GetTopsideLoad`).** Native `GetTopsideLoad` does not read turret weight, so the adapter directly
  adds calibre-scaled top-weight points and appends explicit breakdown labels (` (BB super-superfiring)`, etc.):
  - Rank 1 (`BB`/`XX`): `extra = base_pts + cal_tier`, where `cal_tier` is `+1` (`<=5"`), `+2` (`6"`), `+4` (`7-9"`),
    `+6` (`10-13"`), `+8` (`14-16"`), `+10` (`>=17"`).
  - Rank 2 (`BBB`/`XXX`): `extra = Round(2.5 * rank1_extra)` (steep 4th-deck stability penalty).
- **Topside Capacity (`GetTopsidePoints`).** Mirrors native `V` turret's global stability penalty:
  - Per `BB`/`XX`: **-5%** topside capacity (**-3%** for `<=6"` guns so DP CLs like *Atlanta*/*Dido* remain viable).
  - Per `BBB`/`XXX`: **-10%** topside capacity (**-6%** for `<=6"` guns).
  - Total reduction is capped at 50%.
- **Crowding.** On ships over 1,200 t the native designer allows 7 centreline gun and torpedo mounts (crowded, ROF -2,
  at the limit). This mod allows one more mount for every full 15,000 t above 10,000 t (8 from 25,000 t, 9 from
  40,000 t, 10 from 55,000 t), up to 12. Smaller ships keep native limits.
- **AI Ship-Design Adoption (`AIDesignShip`).** Eligible AI designs can adopt rank-1 `BB` and/or `XX` (AI never builds
  4-high `BBB`/`XXX` pagodas):
  - **Classes & eras:** CL (`1934-1958`, `<=6"`, `>=5,500 t`), CA (`1930-1956`, `<=10"`, `>=12,000 t`), BB/BC
    (`1922-1962`, `>=35,000 t` for 1 copy, `>=55,000 t` for both `BB`+`XX`). Never DD/KE/CV/CVL/AV/AMC.
  - **Tech & layout:** requires `0x263` (`5+ centreline turrets`), `B`/`X` and class superimposed tech, existing `A+B`
    or `Y+X`, non-Nelson/Richelieu layout, no `V` turret when adding `XX`, clear midships spacing, and headroom below
    the centreline crowding limit.
  - **Variety & safety:** ~25% adoption roll (~40% for DP CLs and `>=50,000 t` BBs). After `RecomputeValues`, if
    `WeightLeft < 0` or `TopsideLoad > 95% TopsidePoints`, the turret is atomically removed, freed, and recomputed.

## Limits

- Battle reports and the ship information screen name a copy `B` or `X`, as the game does for any `B` or `X` turret.
- The native 3D height model has one raised level, so `BB`/`BBB` render at `B`'s height.

## How it works

The runtime adapter (`Mods/CampaignOverhaul/super_superfiring.py`) installs 9 hooks in `RTW3.exe`:
- `list_B` (`0x5B92CC`) and `list_X` (`0x5B958E`) — Add turret list with `0x263` + `IsGunPosOKForShip` gates.
- `place` (`0x5CCA32`) — midships placement offset for `BB`/`BBB`/`XX`/`XXX`.
- `label` (`0x5CCC27`) — main gun list labels (`BB`/`BBB`/`XX`/`XXX`).
- `weight` (`0x950C7D`) — superlinear barbette weight in `GetTurretWeight`.
- `crowd` (`0x94897A`) — displacement-scaled centreline mount limit in `CheckCentrelineMounts`.
- `topside_load` (`0x94A127`) — calibre-scaled extra points and breakdown labels in `GetTopsideLoad`.
- `topside_cap` (`0x94C597`) — global topside capacity penalty in `GetTopsidePoints`.
- `ai_adopt` (`0x7B6AAD`) — AI ship-design adoption with atomic rollback in `AIDesignShip`.

Closing RTW3 removes all hooks.
