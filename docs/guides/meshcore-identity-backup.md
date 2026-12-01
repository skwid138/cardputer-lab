# MeshCore identity backup, verification and restore (Cardputer ADV)

> **Status: DRAFT, NOT VALIDATED ON HARDWARE.** Desk research on 2026-11-30, independently reviewed (see [Review history](#review-history)). Nothing here has been run against a device yet.
>
> Steps that read the device are non-destructive. Steps that **write** to the device are marked **WRITE** and need an explicit owner decision every time.
>
> Expected outputs come from tool documentation and source code; exact wording may differ.

This runbook protects the existing MeshCore identity on the Cardputer: its private key, contacts and private channel. Complete it **before** any firmware change, M5Launcher migration, factory reset, or web-installer "erase".

**Lab status (2026-11-30):** the owner has a full 8 MiB image (esptool 5.7.0, single read, sha256 recorded) stored outside the repository, plus MeshCore app and config exports for both devices. It has not yet been verified offline (L2), and no MAC has been recorded. See [Adopting an existing backup](#adopting-an-existing-backup-taken-another-way).

Labels: **[V]** verified against a cited source · **[I]** inference · **[HW]** needs physical validation · **[?]** unresolved.

## Why this matters

The Cardputer runs **zbruceli/meshcore_cardputer v0.5.0** ("Bruce's MeshCore"; MIT licensed; unrelated to the Bruce security firmware). It embeds upstream MeshCore companion 1.18.0 [V] [1][2].

- **All MeshCore state lives in one SPIFFS partition** at `0x670000`, size `0x180000` (Arduino `default_8MB.csv`) [V] [1][3]. That partition holds:
  - the identity: `/identity/_main.id`, a 32-byte public key followed by a 64-byte expanded Ed25519 private key;
  - contacts: `/contacts3`;
  - channels with their secrets: `/channels2`;
  - node prefs, including the BLE PIN: `/prefs.json`;
  - UI prefs;
  - plaintext message history: `/msgs`.
- **NVS** (`0x9000`) holds BLE bonds. The **SD card** holds only wardrive CSV logs, which are location history [V] [1].
- **There is no way to export the private key.** The firmware has no on-device export, and the companion-protocol key export and import commands are compiled out of this build [V] [1][2].
- **Lost storage means a silent new identity.** If SPIFFS cannot be mounted, the firmware formats it and MeshCore generates a new keypair at boot. The only visible symptom is the first-run **onboarding screen**. Nothing is transmitted until onboarding is completed [V] [1][2].
- **An M5Launcher migration will almost certainly lose the identity.** Launcher rewrites the partition table and gives a newly installed firmware an empty data partition at a different offset, 448 KB by default [V] [4]. This SPIFFS is built with `SPIFFS_USE_MAGIC_LENGTH`, so even a raw copy only mounts in a partition of **exactly the same size** [V config; I consequence] [3].
- **Other identity-destroying paths:** the web installer's "erase" option, either factory reset, `esptool erase-flash`, and installing another firmware (Meshtastic or Bruce) that formats the same partition [V] [1].

So the **full flash image is the only complete backup**. Everything else is partial.

## Ground rules

- **A flash image contains every secret in plaintext:** the private key, channel secrets, messages and BLE bond keys. Keep images only inside the encrypted container described below. Never put them in Git, issues, chat, screenshots, or unencrypted or cloud-synced folders.
- **Never write an image, or `_main.id`, to any other device.** That clones the identity: both devices would ACK the same DMs, routes would flap, and one leak would compromise both. Restores are same-device only and gated on a scripted MAC check.
- **The Heltec T114 (nRF52840) is out of scope.** ESP32 tools and procedures do not apply to it. Back it up with nRF/MeshCore tooling, and never import its key into the Cardputer.
- **If the onboarding screen appears after any change, do not complete setup.** Power off and restore.

## Layers of protection

| Layer | What | Captures | Gaps |
|---|---|---|---|
| L0 | Record non-secret baseline values on the device | Reference values for comparison | — |
| L1 | Full 8 MB flash image, read twice, byte-identical | **Everything** | Plaintext secrets; same-device restore only |
| L2 | Offline parse and inventory of the image (hashes only) | Proof that the image holds a valid identity | SPIFFS unpack is [HW] |
| L3 | Optional: `meshcore-cli` pull over BLE (**WRITE**: adds a BLE bond) | Contacts, channel names, public key | No private key; channel secrets truncated to 16 bytes |
| L4 | Out of band | The private channel secret also lives on the Heltec | Cannot recover the identity |

## How to run the command blocks

- **Use one Terminal window, opened in your clone of this repository.** The blocks work in both zsh (the macOS default) and bash.
- **Blocks contain no comments.** Interactive zsh does not treat `#` as a comment by default, so a pasted comment becomes command arguments. All explanation is in the surrounding text.
- **Paste a block, then compare its output with the "Expect" notes before continuing.** Placeholders look like `XXXX` or `YYYYMMDD-HHMMSS`. Replace them before pressing Enter.

### Session setup (every session, including restores)

```sh
cd "$(git rev-parse --show-toplevel)"
REPO="$PWD"
T="$REPO/private/tools/idf-v5.5.6"
MKSPIFFS="$REPO/private/tools/mkspiffs/mkspiffs-0.2.3-arduino-esp32-osx/mkspiffs"
VOL=/Volumes/cardputer-backups
et() { uvx --python 3.12 --exclude-newer 2026-11-30 --from esptool==5.7.0 esptool "$@"; }
esp() { et --chip esp32s3 -p "$PORT" --after no-reset "$@"; }
et version
```

Expect `5.7.0` as the last line. `et` runs offline esptool commands. `esp` talks to the device on `$PORT` and leaves the chip in download mode afterwards. Everything is pinned (esptool, Python 3.12, and dependencies resolved as of 2026-11-30) and runs through `uvx` with no global install [V].

## One-time preparation (host only)

**1. Encrypted container.** `hdiutil` prompts for a passphrase, so it never appears in shell history. **Store the passphrase in your password manager.** Without it the backups are unrecoverable.

```sh
hdiutil create -size 512m -type SPARSEBUNDLE -fs APFS -encryption AES-256 -volname cardputer-backups "$REPO/private/cardputer-backups.sparsebundle"
```

**2. Offline parsers from ESP-IDF v5.5.6**, fetched by commit `880a203a…` and checked against pinned SHA-256 values [V] [5]:

```sh
mkdir -p "$T"
for f in partition_table/gen_esp32part.py nvs_flash/nvs_partition_tool/nvs_tool.py nvs_flash/nvs_partition_tool/nvs_parser.py nvs_flash/nvs_partition_tool/nvs_logger.py nvs_flash/nvs_partition_tool/nvs_check.py; do curl -fsSL -o "$T/${f##*/}" "https://raw.githubusercontent.com/espressif/esp-idf/880a203ae603d08a94d06aa01e0d6761958e5e9e/components/$f" || break; done
(cd "$T" && shasum -a 256 -c) <<'EOF'
02f6c1c5f012393d47987ee64bc50ba319a2eda48cbcec754d8cfaf780cce529  gen_esp32part.py
86207c465021e8f68b7a9b951926943c3980f5aecdca6f2f30638d7d6d68bea7  nvs_tool.py
621bdbf0ac60e34ae190f63be10f0f1a4dd4d18c25ebab0cf56ff53a6f2b6c2c  nvs_parser.py
04ef6dc555f8a467e1bfc8adf43a03394bdb170e7150f8f6d7201745080691ec  nvs_logger.py
8e427b0245c4dff41e8923cbab09c2d6618d953636c51cb6add722500c50b66a  nvs_check.py
EOF
```

Expect five `OK` lines. **On any `FAILED`, delete `$T` and stop.**

**3. Optional: SPIFFS unpacker.** mkspiffs 0.2.3, arduino-esp32 build, checked against upstream's published SHA-256. Its build options (page 256, object name length 32, meta length 4, magic and magic-length on) match this firmware's Arduino 2.0.17 SPIFFS configuration [V] [3][6]. It is an x86_64 binary, so it needs Rosetta 2 on Apple silicon. Installing Rosetta is a system change; that is your call.

```sh
mkdir -p "$REPO/private/tools/mkspiffs"
curl -fsSL -o "$REPO/private/tools/mkspiffs/mkspiffs.tar.gz" https://github.com/igrr/mkspiffs/releases/download/0.2.3/mkspiffs-0.2.3-arduino-esp32-osx.tar.gz
echo "9f43fc74a858cf564966b5035322c3e5e61c31a647c5a1d71b388ed6efc48423  $REPO/private/tools/mkspiffs/mkspiffs.tar.gz" | shasum -a 256 -c && tar -xzf "$REPO/private/tools/mkspiffs/mkspiffs.tar.gz" -C "$REPO/private/tools/mkspiffs"
```

Expect `…/mkspiffs.tar.gz: OK`.

## L0: Baseline (on the device, no tools)

Record these in a private note inside the encrypted volume, never in tracked docs:

1. From the settings screen: **My ID**, node name, firmware version (expect `0.5.0`), region/frequency/BW/SF/CR/TX power, path hash mode, and whether Bluetooth is on.
2. The contact count and the channel list (index → name).
3. On the **Heltec**: the Cardputer contact's public-key prefix.

Before starting L1: charge the battery, use a known data-capable USB-C cable connected directly (no hub), close any serial monitor, and disconnect the phone app.

## L1: Full flash image (read-only)

**1. Enter ROM download mode manually** [V] [7].
- Manual entry means the firmware cannot run between reads.
- Switch the Cardputer **off**, hold **G0**, connect USB-C, then release G0. The display should stay dark.
- Find the new port with `ls /dev/cu.usbmodem*`.
- *Failure:* no new port appears. Try another cable or port and repeat.
- Pin analysis suggests the Cap does not touch the strapping pins (G0, G45, G46), but M5's Mesh Kit guide says to remove the Cap before flashing, without giving a reason [HW].

**2. Open the container, create the backup directory, and identify the chip:**

```sh
PORT=/dev/cu.usbmodemXXXX
hdiutil attach "$REPO/private/cardputer-backups.sparsebundle"
B="$VOL/$(date +%Y%m%d-%H%M%S)"
mkdir "$B"
{ date; sw_vers; uv --version; et version; } > "$B/versions.txt" 2>&1
esp flash-id > "$B/flash-id.txt" 2>&1
esp get-security-info > "$B/security-info.txt" 2>&1
esp read-mac > "$B/read-mac.txt" 2>&1
grep '^MAC:' "$B/read-mac.txt" > "$B/mac.txt"
cat "$B/flash-id.txt" "$B/security-info.txt" "$B/mac.txt"
```

Every output path is absolute under `$B`. If the volume is not mounted, the commands fail instead of writing secrets into whatever directory you happen to be in.

- *Expect:* "ESP32-S3", "Detected flash size: 8MB", flash encryption and secure boot disabled, and exactly one `MAC:` line.
- *STOP* if flash encryption or Secure Download Mode is enabled, if the flash size is not 8 MB, or if `mac.txt` is empty.
- **Never run any other `espefuse` or eFuse command.** eFuse burns are irreversible.

**3. Read the whole flash twice and compare:**

```sh
esp read-flash 0 ALL "$B/flash-read1.bin"
esp read-flash 0 ALL "$B/flash-read2.bin"
cmp "$B/flash-read1.bin" "$B/flash-read2.bin" && echo IDENTICAL
stat -f%z "$B/flash-read1.bin"
(cd "$B" && shasum -a 256 flash-read1.bin flash-read2.bin > SHA256SUMS)
IMG="$B/flash-read1.bin"
```

- *Expect:* `IDENTICAL` and `8388608`.
- *Failure:* `cmp` reports a difference (the chip reset and the firmware ran between the reads, or the link is flaky), a short file, or a timeout. Power-cycle back into manual download mode and repeat step 3.

**4. Leave download mode with a power cycle:** switch off, unplug, then power on normally. MeshCore should boot straight to its inbox as before [HW].

### Adopting an existing backup taken another way

If you already have a full image (for example a single `read-flash` made before this runbook existed), it is still valuable, but it lacks three things this procedure provides:

1. **A MAC record for the restore gate.** The MAC lives in eFuse, not in the image. Capture it now with L1 steps 1–2. Only `read-mac.txt` and `mac.txt` are needed, and the device's MAC never changes.
2. **Proof the read was clean.** A single read has no second copy to compare against. A new read will legitimately differ in SPIFFS and NVS, because MeshCore has run since. So rely on L2's structural checks instead: partition-table MD5, a valid app image hash, SPIFFS unpacking, and `_main.id` matching My ID.
3. **Encrypted storage and a second copy.** Move the image and its `SHA256SUMS` into the encrypted container. Note that a folder included in Time Machine copies plaintext key material into every backup, unless the Time Machine destination itself is encrypted.

Then point the variables at it and continue with L2:

```sh
hdiutil attach "$REPO/private/cardputer-backups.sparsebundle"
B="$VOL/YYYYMMDD-existing"
IMG="$B/IMAGE_FILE_NAME.bin"
(cd "$B" && shasum -a 256 -c SHA256SUMS)
```

## L2: Offline verification (host only; stays inside the encrypted volume)

**1. Partition table and partitions:**

```sh
xxd -s 0x8000 -l 2 "$IMG"
dd if="$IMG" of="$B/ptable.bin" bs=4096 skip=8 count=1 2>/dev/null
python3 -E -s "$T/gen_esp32part.py" "$B/ptable.bin" > "$B/ptable.csv"
cat "$B/ptable.csv"
```

- *Expect:* `xxd` shows `aa50`. Anything else means the image is encrypted or corrupt: **STOP**.
- *Expect:* `ptable.csv` shows the `default_8MB` layout: `nvs 0x9000/0x5000`, `otadata 0xe000/0x2000`, `app0 0x10000/0x330000`, `app1 0x340000/0x330000`, `spiffs 0x670000/0x180000`, `coredump 0x7f0000/0x10000`.
- **If the table differs, stop here and record it.** Every offset below assumes `default_8MB`. The device's actual install method is unknown [HW].

```sh
dd if="$IMG" of="$B/nvs.bin" bs=4096 skip=$((0x9000/4096)) count=$((0x5000/4096)) 2>/dev/null
dd if="$IMG" of="$B/otadata.bin" bs=4096 skip=$((0xE000/4096)) count=$((0x2000/4096)) 2>/dev/null
dd if="$IMG" of="$B/app0.bin" bs=4096 skip=$((0x10000/4096)) count=$((0x330000/4096)) 2>/dev/null
dd if="$IMG" of="$B/spiffs.bin" bs=4096 skip=$((0x670000/4096)) count=$((0x180000/4096)) 2>/dev/null
(cd "$B" && shasum -a 256 ptable.bin nvs.bin otadata.bin app0.bin spiffs.bin >> SHA256SUMS)
python3 -I -c 'import struct,sys; d=open(sys.argv[1],"rb").read(); print([hex(struct.unpack_from("<I",d,o)[0]) for o in (0,4096)])' "$B/otadata.bin"
et image-info "$B/app0.bin"
python3 -E -s "$T/nvs_tool.py" -i -d namespaces "$B/nvs.bin"
```

- *otadata:* two sequence numbers. `0xffffffff` means empty. If both are empty, or the highest valid value is odd, app0 is active; if it is even, app1 is active. In that case also extract and inspect `app1` at `0x340000` [I].
- *image-info:* a valid image. Record the project name and version (expect MeshCore Cardputer v0.5.0).
- *nvs_tool:* a clean integrity check and a namespace list. **Never use the default `-d all`**: it prints BLE bond keys and any stored credentials.

**2. SPIFFS inventory (optional, needs mkspiffs and Rosetta).** Whether mkspiffs unpacks this image is [HW]:

```sh
mkdir "$B/spiffs-files"
"$MKSPIFFS" -u "$B/spiffs-files" -b 4096 -p 256 -s $((0x180000)) "$B/spiffs.bin"
find "$B/spiffs-files" -type f -exec stat -f '%z %N' {} +
xxd -p -l 32 "$B/spiffs-files/identity/_main.id"
find "$B/spiffs-files" -type f -exec shasum -a 256 {} + > "$B/spiffs-files.sha256"
```

- *Expect:* `_main.id` is **96** bytes. `/contacts3` is a multiple of 152 bytes and `/channels2` a multiple of 68 bytes.
- The `xxd` line prints **only the public key**: the file starts with the public key, so the first 32 bytes are safe to display. Its first 4 bytes must match **My ID** from L0.
- **Never `cat` or `xxd` the full key, channel or message files.**
- *Failure indicators:* partition-table parse errors, an invalid app image, NVS integrity errors, or SPIFFS that will not unpack. Any of these means **no migration** until resolved.

**3. Close and duplicate.** Everything, including extracted partitions and the coredump (which can contain RAM contents), stays inside the encrypted volume. Then detach it and make a second copy of the **detached** bundle on an offline drive:

```sh
cd "$REPO"
hdiutil detach "$VOL"
```

To check a copy later: attach it, `cd` into the backup directory, and run `shasum -a 256 -c SHA256SUMS`. Every line should say `OK`.

## L3 (optional, WRITE): protocol pull over BLE

- **Run L3 only after L1 printed `IDENTICAL`, and only with explicit owner approval.** Pairing writes a new BLE bond into the device's NVS.
- The companion link on this firmware is **BLE only**; USB carries debug logs [V] [1].
- Whether `meshcore-cli` 1.6.11 pairs and connects on macOS is [HW]. Its flags (`-S` scan, `-a` address, `-j` JSON) come from its help output.

```sh
mc() { uvx --python 3.12 --exclude-newer 2026-11-30 --from meshcore-cli==1.6.11 meshcore-cli "$@"; }
hdiutil attach "$REPO/private/cardputer-backups.sparsebundle"
mc -S
mc -j -a "DEVICE_NAME" infos > "$B/infos.json"
mc -j -a "DEVICE_NAME" contacts > "$B/contacts.json"
```

- `infos.json` contains the public key, and possibly location. Keep it private.
- Do not run `get_channels` to a terminal: it **prints channel secrets in hex**, truncated to 16 bytes. If you want it at all, redirect it into the backup directory. The Heltec holds the channel secret anyway (L4).
- `get private_key` is expected to answer "disabled" on this build [I].
- If `~/.config/meshcore/` exists, interactive mode keeps history and message logs there. Check it and clean it afterwards.

## Restore (every option is a WRITE and needs explicit owner approval)

**Preamble (new session):** run [Session setup](#session-setup-every-session-including-restores) first, then:

```sh
hdiutil attach "$REPO/private/cardputer-backups.sparsebundle"
ls "$VOL"
B="$VOL/YYYYMMDD-HHMMSS"
IMG="$B/flash-read1.bin"
(cd "$B" && shasum -a 256 -c SHA256SUMS)
```

Every line must say `OK`. Then enter download mode (L1 step 1) and take a **safety read of the current flash** before writing anything. That preserves anything newer than the backup, and it is the MAC gate:

```sh
PORT=/dev/cu.usbmodemXXXX
P="$VOL/pre-restore-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$P"
esp read-mac > "$P/read-mac.txt" 2>&1
grep '^MAC:' "$P/read-mac.txt" > "$P/mac.txt"
test -s "$B/mac.txt" && cmp "$B/mac.txt" "$P/mac.txt" && echo MAC-MATCH
esp read-flash 0 ALL "$P/flash-current.bin"
```

**Continue only if `MAC-MATCH` was printed.** Otherwise this is a different device: stop.

**R1: full restore.** Use this when anything has gone wrong. It restores everything, including BLE bonds. Anything newer than the backup is lost from the device, but it is kept in `$P`.

```sh
esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$IMG"
```

**R2: SPIFFS only.** Use this only when both checks below pass: the device's current partition table is byte-identical to the backup's, and the installed app is the same build.

```sh
dd if="$P/flash-current.bin" of="$P/ptable.bin" bs=4096 skip=8 count=1 2>/dev/null
cmp "$P/ptable.bin" "$B/ptable.bin" && echo TABLE-MATCH
dd if="$P/flash-current.bin" of="$P/app0.bin" bs=4096 skip=$((0x10000/4096)) count=$((0x330000/4096)) 2>/dev/null
et image-info "$P/app0.bin"
et image-info "$B/app0.bin"
```

Proceed only if `TABLE-MATCH` was printed **and** both `image-info` outputs show the same project, version and validation hash:

```sh
esp write-flash 0x670000 "$B/spiffs.bin"
```

**R3: into an M5Launcher layout.** A hypothesis only [HW]: resize Launcher's `spiffs` partition to exactly `0x180000`, then write `spiffs.bin` at its new offset. **Untested. Validate it on a throwaway identity first.**

**After any restore:**
- esptool v5 verifies every write automatically [V] [8].
- `esp` leaves the chip in download mode, so power-cycle to boot.
- Run the verification checklist below, then `cd "$REPO" && hdiutil detach "$VOL"`.
- Never use `--encrypt`, `--force` or `erase-flash` as part of a restore.
- An interrupted write is recoverable: the ROM is unaffected, so re-enter download mode and rerun the write.

## Verification checklist (after any restore or migration)

1. The device boots **straight to the inbox, not onboarding**. If onboarding appears: **stop, power off, do not complete setup**, and restore.
2. **My ID** equals the baseline. If L3 works, `infos` → `public_key` equals the stored public key.
3. Name, region, frequency/BW/SF/CR/TX power and path hash mode equal the baseline.
4. The contact count equals the baseline, and the private channel is at the same index with the same name.
5. **Functional identity proof:**
   - A DM from the Heltec to the Cardputer arrives, and the Heltec shows it as delivered. The Heltec encrypts to the stored Cardputer public key, so only the original private key can decrypt it.
   - A DM from the Cardputer to the Heltec shows as delivered.
6. **Channel proof:** one short message each way on the private channel. Keep test traffic minimal; this is normal use of the existing configuration, not experimental RF.
7. **Negative check:** after the Cardputer sends an advert, the Heltec shows **no new or duplicate contact** with the same name and a different key.
8. **Hygiene:**
   - No secrets in terminal scrollback, shell history, `~/.config/meshcore/`, screenshots or issue text.
   - The container is detached.
   - The second copy is up to date.

## What survives what

This table comes from Launcher 3.0.0 source and file inspection [V], with physical survival inferred [I]. **Every cell is [HW] until validated.**

| Data | Launcher first install (web flasher / esptool, no erase) | Same, with erase | Firmware switch via Launcher | `esptool erase-flash` | Full restore of own image |
|---|---|---|---|---|---|
| Partition table | replaced | replaced | kept (Launcher-managed) | erased | restored |
| NVS (BLE bonds, Wi-Fi) | **erased** (0xFF fill in the merged image) | erased | shared; unknown BLE bonds wiped | erased | restored |
| MeshCore app | partially overwritten | erased | n/a | erased | restored |
| MeshCore SPIFFS (identity) | **orphaned**: intact until Launcher allocates over it | **erased** | n/a | erased | restored |
| SD card | untouched | untouched | Launcher writes `/config.conf`, `/downloads`, `/bkp` | untouched | untouched |

Under Launcher, firmwares share one `spiffs` data partition by label. **MeshCore (SPIFFS) and Bruce or Meshtastic (LittleFS) would format each other's data** on boot. This is derived from each project's source and not yet reported in the wild [I from V] [4]. Do not co-install them on a device whose MeshCore identity matters.

## Open questions (the first real backup resolves most of them)

- The actual partition table and install method of the installed firmware.
- Whether mkspiffs unpacks this SPIFFS image (its build options match; [HW]).
- Whether the private channel uses a 128-bit or 256-bit secret. A 256-bit secret makes the protocol pull lossy.
- Whether `meshcore-cli` connects over macOS BLE.
- Whether a raw SPIFFS image restored into an identically sized partition at a different offset keeps the identity (relevant only to a Launcher migration).

## Review history

- **2026-11-30:** two independent reviews of the first draft, one for embedded correctness and recovery safety and one for security, privacy and reproducibility. Both found the same critical defect: the blocks broke in interactive zsh (no word splitting of a command-string variable, and trailing comments became arguments, writing the MAC into stray files in the repo root). That was reproduced and fixed by using functions and removing comments from blocks.
- **Also fixed:**
  - `python3 -I` breaking `nvs_tool`'s sibling imports, and the missing `-i` integrity check;
  - the plaintext fallback location (removed);
  - no detach, second copy or passphrase custody;
  - unpinned transitive dependencies, meshcore-cli and mkspiffs;
  - a fail-open script hash check;
  - a restore that could not be reproduced in a fresh shell (no checksum, MAC or safety-read gates);
  - an unverifiable R2 precondition;
  - L3 not being labelled as a write.
- **Corrected:** the mkspiffs configuration match (from unknown to [V]).
- **Post-fix check:**
  - All blocks were pasted into a stock `zsh -f -i` from a stand-in repo root, with device, network and downloaded-code commands stubbed.
  - Result: no syntax errors, no stray files, no comment or redirection hazards.
  - That test exposed one further hazard: a failed `cd "$B"` would have left outputs, including an unpacked `identity/_main.id` that `*.bin` rules don't ignore, in the current directory. Fixed by making every output path absolute under `$B`.
- **Also 2026-11-30:**
  - esptool pin moved to 5.7.0 to match the owner's backup.
  - Added a path for adopting an existing single-read backup.
- **Remaining:** the whole procedure still needs hardware validation.

## Sources

Accessed 2026-11-30. Full research notes, with file:line citations, are kept locally in `.project-plans/research/2026-11-30_m5launcher-flash-layout-and-recovery.md` and `2026-11-30_meshcore-cardputer-storage-and-identity.md`.

1. zbruceli/meshcore_cardputer, tag v0.5.0 (`a06ed3ac10977ea53f1c337c759d14ec924903c6`), release asset `meshcore-cardputer-v0.5.0.bin` sha256 `f84e4a48c1a098c7f5faed84ce1638a961a649790c4fcda75d8c55256b70e676`. https://github.com/zbruceli/meshcore_cardputer
2. meshcore-dev/MeshCore @ `81dbae592ffad40b4212bc0b37e82b38da08f4bc` (companion-v1.18.0): `examples/companion_radio/{MyMesh,DataStore}.cpp`, `src/helpers/IdentityStore.cpp`. https://github.com/meshcore-dev/MeshCore
3. arduino-esp32 2.0.17 (the framework this firmware builds with, via `espressif32@6.11.0`): `tools/partitions/default_8MB.csv` and `tools/sdk/esp32s3/sdkconfig` (SPIFFS page 256, object name length 32, meta length 4, magic and magic-length enabled; coredump-to-flash enabled). https://github.com/espressif/arduino-esp32/tree/2.0.17
4. bmorcelli/Launcher 3.0.0 (`4b06de691df15b0fe6a9f09f56d1d107bbf32b12`): `src/partition_table_model.cpp`, `src/sd_functions.cpp`, `src/ble_bonds.cpp`, README. https://github.com/bmorcelli/Launcher
5. ESP-IDF v5.5.6 (`880a203ae603d08a94d06aa01e0d6761958e5e9e`): `components/partition_table/gen_esp32part.py`, `components/nvs_flash/nvs_partition_tool/`. https://github.com/espressif/esp-idf/tree/v5.5.6
6. igrr/mkspiffs 0.2.3: release asset `mkspiffs-0.2.3-arduino-esp32-osx.tar.gz` and its published `.sha256.txt`; `build_all_configs.sh`, `include/spiffs_config.h`. https://github.com/igrr/mkspiffs/releases/tag/0.2.3
7. M5Stack docs, Cardputer-Adv (download mode). https://docs.m5stack.com/en/core/Cardputer-Adv
8. esptool v5 migration guide and commands (5.7.0, the latest on 2026-11-30, is pinned here). https://docs.espressif.com/projects/esptool/en/latest/esp32s3/migration-guide.html
