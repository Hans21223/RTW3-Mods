# RTW3 Campaign Overhaul

This installation uses Steam build **24739009** (RTW3 `1.01.44`). The official
`RTW3.exe` and Steam libraries are never modified on disk; Steam must be
installed, signed in, and able to authenticate the game normally.

## Play

Open **Mods\ModManager\Mod Manager.exe** (or **RTW3 Mod Manager.exe** in
`D:\Games\RTW3`), select your mods, and choose **Launch** / **Play with mods**.
All runtime adapters load through the unified startup host
(`Mods/CampaignOverhaul/runtime_host.py`) with session-scoped `.text` caching,
batched code writes, and `RTW3Loader` startup coordination. See
`Mods/Manager/MODDING.md` and `Mods/Manager/FRAMEWORK.md` for full details.

- **Events & unified readouts (`campaign-events` v2.0.0):** 100 rebalanced event
  groups (`Events.dat`) with inline `" Effects: ..."` clutter removed and
  replaced by `event_readouts.py` — accurate hover tooltips and a docked readout
  bar covering all 202 events (100 `Events.dat` + 102 hardcoded `ExecuteGeneral`)
  with high-DPI layout fixes. See `Mods/Manager/EVENT_DECISIONS.md`.
- **Historical decolonization (`historical-decolonization`):** Automatic,
  date-led transfers for listed territories on both player and AI sides while
  protecting core regions from random secession. See
  `Mods/Manager/DECOLONIZATION.md`.
- **Weekly calendar prototype (`weekly-calendar`):** Optional seven-day turn
  clock and `Week 1`–`Week 5` display. **Not a balanced weekly simulation** —
  economy, research, construction, and AI still process once per turn. Use a
  separate test campaign.
- **Big Guns + RTW3Loader (`big-guns` + `gunnery_big_guns.py`):** Calibres to
  40 inches, with automatic in-memory extension of `Naval Guns +.dll` v0.8.9
  when RTW3Loader is installed. See `Mods/Manager/BIG_GUNS.md`.

## Manage and restore

Use the Mod Manager to apply, verify, or restore vanilla files. Untracked edits
to managed files are detected before overwriting.

```powershell
python .\Mods\Manager\mod_loader.py verify
python .\Mods\Manager\mod_loader.py runtime-diagnostics
```

Full rollback to this folder's pre-update installation (with mods disabled first):

```powershell
python .\Mods\CampaignOverhaul\campaign_mod.py restore-update
```
