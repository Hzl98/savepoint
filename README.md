# savepoint
Cloud saves for emulator games across Windows and Android.

## Run

```
pip install -r requirements.txt
python main.py
```

## Connect Cloudflare R2

1. In the Cloudflare dashboard, create an R2 bucket.
2. Under **R2 → Manage API tokens**, create a token with **Object Read & Write**
   permission for that bucket only.
3. In Savepoint, open **Settings → Storage & sync**, choose **Cloudflare R2**, fill in
   the account ID, bucket, access key ID and secret access key, then press
   **Test connection** and **Save**. The secret is kept in Windows Credential Manager.

A game's folder in the bucket is `saves/{platform}/{game file name}/`, so the game file
needs the same name on every device.

## Save settings per emulator

| Emulator | Save folder | Save file name |
|---|---|---|
| RetroArch | `...\RetroArch\saves` | `{rom_name}.srm` (or `**/{rom_name}.srm` if sorted by core) |
| melonDS | your saves folder | `{rom_name}.sav` |
| PPSSPP | `...\memstick\PSP\SAVEDATA` | `{game_id}*` |
| Eden | `%APPDATA%\eden\nand\user\save\0000000000000000\*` | `{title_id}` (read from the `.nsp`/`.nsz` or its name; otherwise enter it in Add game) |

## Tests

```
python -m unittest discover tests
```
