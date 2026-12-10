# Naval Staff Briefings: event decisions and unified readouts

The active table contains 100 event groups: the game's original campaign
events plus the modern (1950-2050) and Cold War (1947-1990) additions. Each
group presents three balanced responses.

## Unified runtime readouts (`event_readouts.py`)

Previously, `Events.dat` appended verbose `" Effects: (1)...(2)...(3)..."`
summaries onto question prompts. That left the 102 hardcoded engine events
(`TdlgEventAnswer.ExecuteGeneral`) without matching readouts and caused prompt
clipping on high-DPI displays because `TdlgEventAnswer.FormShow` overwrote
`lbEventCaption.Width` with an unscaled `729` pixels.

Version 2.0.0 removes all inline `" Effects: ..."` clutter from `Events.dat`
(preserving Slot 16's trailing `"in the X2 possession of "` concatenation) and
delivers unified readouts at runtime via `Mods/CampaignOverhaul/event_readouts.py`:

- **`BuildHint` hook (`0x6dd524`):** Fixes both native engine bugs (dead
  `selected nation` check and wrong Prestige/Tension negative branch) and
  formats exact hover tooltips for every `Events.dat` option:
  - Distinguishes `Base Resources +/-N` (`Abs(Budget) > 10`, with global
    boom/recession note when all three options cross `+/-10`) from
    `Budget +/-N`.
  - Displays `Prestige +/-N` and `Tension +/-N` with target scope (`all powers`,
    `most tense`, `selected nation`, or target nation).
  - Translates every engine special condition `1..74`, including `1`
    (36-month tech-sharing), `3/5/7` vs `4/6/8` (large vs small build
    requirements), `14` (`Tech gain, Funds -500`), `26/27` (support/suppress
    rebels), `54` (peace on defeat terms), and `73/74` (`Corruption +5/-5`).
- **`FormShow` hook (`0x6e1dbc`):** Scales `lbEventCaption.Width` to
  `Panel1.Width` (fixing high-DPI clipping) and creates a docked readout bar
  between `View all relations` and `OK` that displays the hovered or selected
  option's exact hint for **both** `Events.dat` and all 102 hardcoded
  `ExecuteGeneral` events.

## Bug fixes and balance pass

- **Fixed all 8 `Illegal nation index! Index = 0` crashes** (`29#3`, `45#2`,
  `46#2`, `51#3`, `60#3`, `61#3`, `75#1`, `75#3`), fixed `88#3` targeting
  literal Nation #7 (`A_nat=7 -> 11`, most tense power), and filled `42#1`'s
  empty Prestige column (`"" -> "0"`).
- **Fixed 6 Cold War / modern operational crises** (`82#2`, `87#1`, `94#1`,
  `96#1`, `97#1`, `98#1`) that previously wired operational actions to ship
  build-quota conditions (`4/6/8`); replaced with cruiser deployments (`30`),
  intelligence/tech gain (`14` on `98#1`), or clean Prestige/Tension trade-offs.
- **Rebalanced 14 dominated, pure-downside, or contradictory choices**
  (`12#3`, `20#3`, `25#3`, `26#3`, `29#3`, `32#3`, `42#3`, `60#3`, `61#3`,
  `67#3`, `72#3`, `79#3`, `84#2`, `95#3`) so every option represents a real
  trade-off.
- **Shortened 5 long answer captions** (`0#3`, `5#1`, `26#1`, `44#1`, `71#3`)
  so zero `RadioButton` captions clip at 100% DPI even under `People's Republic
  of China`.

All mechanical overrides and added choices are declared in
`Mods/CampaignOverhaul/event_outcomes.json` against
`Mods/CampaignOverhaul/event_mechanics_base.dat`. Rebuild the packaged table
with:

```powershell
python Mods/CampaignOverhaul/campaign_mod.py build-package
```
