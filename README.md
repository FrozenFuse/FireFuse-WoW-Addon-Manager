# FireFuse

A personal Windows command-line project for World of Warcraft Retail. FireFuse reads a character's saved AddOns.txt and uses [instawow](https://github.com/layday/instawow) to stage package downloads. The default run previews changes.

## Setup

Use Python 3.11+ with uv and instawow (developed against 7.3.1). In PowerShell, from this directory, run the following. Configure the retail profile to use your actual _retail_\\Interface\\AddOns folder. Skip configuration if already set.

```powershell
uv tool install instawow
uv tool update-shell
# Reopen PowerShell before continuing
instawow -p retail configure
```

Close WoW. Replace the three sample values and run a preview.

```powershell
$target = @('--retail','D:\Games\WoW\_retail_','--realm','Example Realm','--character','Example')
uv run --no-project firefuse.py @target
```

Review NEWER entries. To apply a specific package, replace Plumber with an enabled folder name. Repeat --only for additional packages. Omitting --only in apply mode updates all eligible packages.

```powershell
uv run --no-project firefuse.py @target --apply --only Plumber
```

## Boundaries and recovery

- Only explicitly enabled, existing folders are eligible. Blizzard-prefixed folders are excluded. Installed files are shared across characters. The updater does not edit WTF.
- Preview downloads files into temporary storage. Applying runs a fresh scan. Sources depend on instawow credentials and availability. UNMATCHED means unverified. Never publish credentials, local configuration, backups or game files.
- Selection is package-based. Mixed packages are skipped, except for a supported Raider.IO EU subset. A newer package may replace locally customized files. Version comparisons are conservative and cannot guarantee compatibility.
- Before replacement, changed folders are copied under FireFuse-Backups next to _retail_. To restore, close WoW, move affected folders out of Interface\\AddOns and copy their matching backups back. Keep an independent backup.
- Experimental Windows project. No affiliation with Blizzard, CurseForge or instawow.
