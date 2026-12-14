# MeshCore identity backup, verification and restore (Cardputer ADV)

> **Status:**
> - **L1 (read, MAC capture, security check) and L2 (offline verification) are validated** on the lab device (2026-11-30).
> - **R1 (full restore) is validated once** on the lab device (2026-12-02, migration rehearsal Stage 7): behind `rgate`, the device became byte-identical to the backup, and the restored identity passed the [verification checklist](#verification-checklist-after-any-restore-or-migration) with the peer node ([record](../research/m5launcher-rehearsal-attempt-2.md)). R2 has not been run. R3's procedure (the migration guide's repack and partition write) ran once with the real identity in Stage 8 (2026-12-10).
>
> Steps that read the device are non-destructive. Steps that **write** to the device are marked **WRITE** and need an explicit owner decision every time.

This runbook protects the MeshCore identity on the Cardputer: its private key, contacts and private channel. Complete L0–L2 **before** any firmware change, M5Launcher migration, factory reset, or web-installer "erase".

**Lab status (2026-11-30):**
- **Image:** the owner's full 8 MiB image passes `cardlab image verify`:
  - bootloader, partition table (`default_8MB`) and app are valid, and byte-identical to the official v0.5.0 release;
  - the identity is present and its key pair is self-consistent;
  - contacts and channels are well formed.
- **Export:** the owner's app config export carries the same public key, channels and contacts.
- **Device:** the MAC is recorded. A fresh, `verify-flash`-checked pre-migration read (2026-11-30) passes `verify` and `compare` against the original image: identity identical, only messages and contacts changed.

Labels: **[V]** verified against a cited source or the real image · **[I]** inference · **[HW]** needs physical validation · **[?]** unresolved.

## Why this matters

The Cardputer runs **zbruceli/meshcore_cardputer v0.5.0**, which embeds upstream MeshCore companion 1.18.0 [V] [1][2]. The owner calls it "Bruce's MeshCore"; it is MIT licensed and unrelated to the Bruce security firmware.

- **All MeshCore state lives in one SPIFFS partition** at `0x670000`, size `0x180000` (Arduino `default_8MB.csv`) [V] [1][3]. The partition holds:
  - the identity: `/identity/_main.id`, a 32-byte public key followed by a 64-byte expanded Ed25519 private key;
  - contacts (`/contacts3`);
  - channels with their 16-byte secrets (`/channels2`);
  - node prefs, including the BLE PIN (`/prefs.json`);
  - UI prefs;
  - plaintext message history (`/msgs`).
- **Other locations:**
  - **NVS** (`0x9000`) holds BLE bonds.
  - The **SD card** holds only wardrive CSV logs, which are location history [V] [1].
- **The firmware cannot export the private key.** There is no on-device export, and the companion-protocol key export and import commands are compiled out of this build [V] [1][2].
- **Lost storage means a silent new identity.**
  - If SPIFFS cannot be mounted, the firmware formats it and MeshCore generates a new key pair at boot.
  - The only visible symptom is the first-run **onboarding screen**. Nothing is transmitted until onboarding is completed [V] [1][2].
- **A default M5Launcher migration loses the identity.**
  - Launcher rewrites the partition table. It gives a newly installed firmware an empty data partition at a different offset, 448 KB by default [V] [4].
  - This SPIFFS stores its own size in every block's magic, so even a raw copy only mounts in a partition of **exactly the same size** [V config and image; I consequence] [3].
- **Other identity-destroying paths:**
  - the web installer's "erase" option;
  - either factory reset;
  - `esptool erase-flash`;
  - installing another firmware (Meshtastic or Bruce) that formats the same partition [V] [1].

So the **full flash image is the only complete backup**. Everything else is partial.

Losing this identity is recoverable in this lab: create a new identity, re-favourite the node on the peer, and rejoin the private channel from the config export. So this runbook aims to be careful, not elaborate.

## Ground rules

- **A flash image contains every secret in plaintext:** the private key, channel secrets, messages and BLE bond keys.
  - Keep images outside this repository, in a directory only you can read (mode 700; files 600 or read-only 400).
  - Never put them in Git, issues, chat, screenshots, or cloud-synced folders.
  - An encrypted volume is a good idea but optional.
- **Never write an image, or `_main.id`, to any other device.** That clones the identity: both devices would ACK the same DMs, routes would flap, and one leak would compromise both. Restores are same-device only and gated on a scripted MAC check.
- **The Heltec T114 (nRF52840) is out of scope.**
  - ESP32 tools and procedures do not apply to it.
  - Its app config export **contains its private key**. Treat that file like a flash image, and never import it into another device.
- **If the onboarding screen appears after any change, do not complete setup.** Power off and restore.

## Layers of protection

| Layer | What | Captures | Gaps |
|---|---|---|---|
| L0 | Record non-secret baseline values on the device | Reference values for comparison | — |
| L1 | Full 8 MiB flash image (one digest-verified read) plus the device MAC | **Everything** | Plaintext secrets; same-device restore only |
| L2 | Offline verification with `cardlab image verify` (redacted output) | Proof the image is complete and holds a valid identity | NVS is not parsed |
| L3 | MeshCore app config export (phone app; no device write) | Public key, name, radio and position, channels **with full secrets**, contacts [V on the lab's export] | **No private key** on this firmware |
| L4 | Out of band | The private channel secret also lives on the Heltec | Cannot recover the identity |

## How to run the command blocks

- **Use one Terminal window, opened in your clone of this repository.** The blocks work in both zsh (the macOS default) and bash.
- **Blocks contain no comments.** Interactive zsh does not treat `#` as a comment by default, so a pasted comment would become command arguments. All explanation is in the surrounding text.
- **Paste a block, then compare its output with the "Expect" notes before continuing.**
  - Placeholders are UPPERCASE words such as `XXXX`, `XXXXXXXX` or `BACKUP_DIR_NAME`. Replace them before pressing Enter.
  - Every output path is absolute, so a missing directory makes a command fail instead of writing secrets into whatever directory you happen to be in.

### Session setup (every session, including restores)

```sh
cd "$(git rev-parse --show-toplevel)"
REPO="$PWD"
BK="$HOME/cardputer-backups"
. "$REPO/tools/recovery/recovery.sh"
et version
cardlab image verify --help > /dev/null && echo CARDLAB-OK
```

- *Expect:* `5.7.0` and `CARDLAB-OK`.
- **`BK`** is your private backup directory. Change it if you keep backups elsewhere, for example on a mounted encrypted volume.
- **What the sourced helpers do** ([tools/recovery/recovery.sh](../../tools/recovery/recovery.sh), with failure-path tests in `tools/recovery/tests/`):
  - `et` runs esptool offline.
  - `esp` talks to the device on `$PORT` and leaves the chip in download mode afterwards.
  - `cardlab` runs this repository's read-only inspector ([tools/cardlab](../../tools/cardlab/README.md)).
  - `macrec FILE` records the device's MAC. It fails, leaving no file, unless esptool succeeds and prints exactly one valid address. esptool prints the MAC twice (connect banner and `read-mac`); duplicates are collapsed.
  - `security_ok FILE` succeeds only if secure boot and flash encryption are both disabled.
  - `rbind` writes the **recovery session**, `$BK/recovery-session.json` (0600, never in the repository). It binds the one rollback image that `rgate` will accept: this device (the backup's `mac.txt`), the backup folder and image with its SHA-256, the phase (`--phase`, e.g. `restore` or `migration`), and the image's layout (`--standalone`, or a Launcher layout's `--resident … --guest … --guest-filesystem …`). It runs offline and binds nothing unless the image passes `cardlab image verify` with that layout. An existing session is replaced only with `--replaces` naming its phase; the old one moves to `$BK/recovery-session-history/`.
    - **Not for this device's images:** `rbind --baseline` binds a development unit's factory or as-found image, which holds no MeshCore identity, in its own backup root ([#9](https://github.com/skwid138/cardputer-lab/issues/9)). It is verified with `cardlab image verify --baseline`, which fails when any data-type partition holds the name of MeshCore's identity file (`_main.id`, as SPIFFS or LittleFS store it). Every image of this device keeps its identity on SPIFFS in such a partition, so none of them can be bound that way. App partitions and unpartitioned flash aren't searched, so a baseline image is still kept private ([details](../../tools/cardlab/README.md)).
      - Of the gates, only `rgate` accepts such a binding. Like any `rgate` pass, it guards whatever full-flash write follows, with that image as the rollback point. Its restore is [R1 for a baseline image](#r1-for-a-baseline-image-dev-unit).
      - `fgate`, `egate`, R2 and `pgate`'s migration mode refuse it. (`pgate`'s rehearsal mode never reads the session.)
      - A baseline binding never replaces another device's session, or the reverse. That is checked against the session being replaced only; every gate still refuses any device but the bound one, by its MAC.
      - Helpers from before this mode treat it as invalid.
  - `rgate` is the **restore gate**. Every restore write below runs `rgate` first in its `&&` chain, so nothing is written unless all of these hold:
    - the backup has a MAC record;
    - the safety read is a complete 8 MiB image;
    - **the recovery session is valid and binds exactly this phase (`RPHASE`), backup folder (`B`), image (`IMG`, unchanged since binding) and device.** Checked before the device is touched, and checked again after the device checks (below): the recorded session (`$P/session-now.json`) unchanged, and the image still the bound file, with the bound SHA-256. The write reopens `IMG` by path, so this keeps a change during the minutes of device checks from reaching it;
    - the connected device's MAC, read again just before the write, equals the backup's and the session's;
    - secure boot and flash encryption are disabled;
    - the safety read still matches the device's flash (`verify-flash` compares an on-chip MD5 digest with the file's), and is the same file after the device checks as before them. `rgate` then records its SHA-256 in `$P/safety-read.sha256`, which R2 requires;
    - the backup still passes `cardlab image verify` with the session's layout. A standalone image must also have exactly one SPIFFS partition, named `spiffs`. A baseline binding is verified with `--baseline` only, and its report must say so.
  - The session guards against operator mistakes, such as selecting an older backup while a newer one is authoritative, a binding left from an earlier phase, or the wrong layout. **It is not an authorization mechanism or a security boundary:** anyone who can run these helpers can rebind.
  - **`RPHASE` is set literally on the first line of every block that runs `rgate`, `fgate` or `egate`, or `pgate` with a backup as its source** (for example `RPHASE=restore && rgate && …`). Never leave it from an earlier block or read it from the session: the phase check would then check nothing.
  - `fgate` (one app slot) makes every `rgate` check. `pgate` (the migration's partition write) makes the same session check when its source is a backup's `flash.bin`, so the migration writes only the identity in the bound image ([migration guide](m5launcher-migration.md), 8f).
  - `r2check` and `r2extract` add the SPIFFS-only restore's own preconditions (see R2).
  - `egate` and `echeck` ([#50](https://github.com/skwid138/cardputer-lab/issues/50)) gate the migration's one-time erase of reclaimed flash (owner decision B6, migration guide 8e2). `egate` makes every `rgate` check, copies the guest's pinned firmware (`GUESTFW`, digest `GUESTFWSHA`) read-only into `$P`, plans the range on files with `cardlab region plan` (from the bound standalone image, the pre-erase read, the guest app `GUESTAPP` and that copy), and records the one range the chained `esp erase-region` may use; `echeck` checks a new read afterwards against the same plan and copy: the range all `0xFF`, every other byte unchanged. The checks read the flash as it is now; that the guest hasn't used its storage is established by the procedure. It removes stale data once; it is not isolation.
  - `fgate` and `fcheck` ([#48](https://github.com/skwid138/cardputer-lab/issues/48)) gate a write of **one application slot**: one app image into one app partition, for example a MeshCore build into the Launcher layout's `meshco` slot (`ota_0` at 0x170000). The migration guide's 8e3 uses them to deploy the exact resident build that passed the disposable session's S3, from its private build folder (provenance `"deployment_candidate": true`). Every other firmware is installed through Launcher from SD.
    - `fgate` needs `rgate`'s variables (`$P/flash-current.bin` is the fresh pre-write read; `RPHASE` literal) plus `FW` and its pinned `FWSHA`, and the exact target `SLOT`, `SLOTSUB`, `SLOTOFF` and `SLOTSIZE`. It makes every `rgate` check, copies `FW` read-only to `$P/slot-artifact.bin`, and has `cardlab slot plan` check on the files that the target, the artifact and the sectors the write erases are as stated (inside the slot, clear of the bootloader, the table and every other partition).
    - The write is `fgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep "$(cat "$P/slot-offset.txt")" "$P/slot-artifact.bin"`: the checked copy, never `$FW`. Never add `--diff-with` or `--trust-flash-content`.
    - A block that runs `fgate` sets `FW` literally to the artifact, never inherited. The migration guide names its firmware cache `FWCACHE`, so the two can't be confused.
    - Then, before any boot and without a reset: a new full read into a new folder, confirmed by `verify-flash`, and `fcheck` on it. It passes only if the slot holds exactly the artifact, the rest of the erased sectors are `0xFF`, and every other byte is unchanged.
    - **If `fcheck` fails, don't boot.** Keep the evidence, and recover with a full `rgate` restore of the bound image, its own approval.
  - Unset `B`, `P`, `IMG`, `BK` or `RPHASE` stop the command.
- **Pinning:** esptool, Python 3.12 and their dependencies (resolved as of 2026-11-30) are pinned and run through `uvx`/`uv` with no global install [V].

## One-time preparation (host only)

Create the private backup directory and check whether Time Machine is configured:

```sh
mkdir -p -m 700 "$BK"
chmod 700 "$BK"
tmutil destinationinfo
```

- *Expect:* no output from `mkdir`.
- *If `tmutil` lists a destination:* files under `$BK` are copied into those backups, so make sure the destination is encrypted, or exclude `$BK` (a system setting; your call).
- *If it prints "No destinations configured":* nothing is being backed up.

**Second copy (recommended, not required).** Copy the backup directory to a drive you keep offline, and verify the copy with `shasum -a 256 -c SHA256SUMS` inside it.

## L0: Baseline (on the device, no tools)

Record these in a private note next to your images, never in tracked docs:

1. From the settings screen:
   - **My ID** (its first 8 hex characters are enough for L2);
   - node name, and firmware version (expect `0.5.0`);
   - region, frequency, BW, SF, CR and TX power;
   - path hash mode, and whether Bluetooth is on.
2. The contact count and the channel list (index → name).
3. On the **Heltec**: the Cardputer contact's public-key prefix.

Before starting L1:
- charge the battery;
- use a known data-capable USB-C cable connected directly (no hub);
- close any serial monitor, and disconnect the phone app.

## L1: Full flash image (read-only)

**1. Enter ROM download mode manually** [V] [7]. Manual entry means the firmware cannot run during the read.
- Switch the Cardputer **off**, hold **G0**, connect USB-C, then release G0. The display should stay dark.
- Find the new port with `ls /dev/cu.usbmodem*`.
- *Failure:* no new port appears. Try another cable or port and repeat.
- Pin analysis suggests the Cap does not touch the strapping pins (G0, G45, G46), but M5's Mesh Kit guide says to remove the Cap before flashing, without giving a reason [HW].

**2. Create the backup directory, identify the chip, and record the MAC:**

```sh
PORT=/dev/cu.usbmodemXXXX
B="$BK/$(date +%Y%m%d-%H%M%S)"
mkdir -m 700 "$B"
{ date; sw_vers; uv --version; et version; } > "$B/versions.txt" 2>&1
esp flash-id > "$B/flash-id.txt" 2>&1
security_ok "$B/security-info.txt" && echo SECURITY-OK
macrec "$B/mac.txt" && cat "$B/mac.txt"
cat "$B/flash-id.txt"
```

- *Expect:* `SECURITY-OK`, one MAC address, then "ESP32-S3" and "Detected flash size: 8MB".
- *STOP* if `SECURITY-OK` or the MAC is missing, or if the flash size is not 8 MB.
- **Never run any other `espefuse` or eFuse command.** eFuse burns are irreversible.

**3. Read the whole flash, protect it, and verify it:**

```sh
esp read-flash 0 ALL "$B/flash.bin"
esp verify-flash 0x0 "$B/flash.bin"
(cd "${B:?}" && shasum -a 256 flash.bin > SHA256SUMS)
chmod 400 "$B/flash.bin" "$B/SHA256SUMS"
IMG="$B/flash.bin"
cardlab image verify "$IMG" --sha256sums "$B/SHA256SUMS" --expect-pubkey-prefix XXXXXXXX > "$B/verify.json"
```

- **Replace `XXXXXXXX`** with the first 8 hex characters of **My ID** from L0.
- *Expect:* `verify-flash` reports that the flash matches the file. The `cardlab` lines end with `passed`.
- **One read plus `verify-flash` is enough.**
  - By default esptool reads through its flasher stub, which checks an MD5 computed on the device against the bytes received over USB. A corrupted transfer fails with "Digest mismatch" [V] [8]. Never add `--no-stub`: the ROM read path has no digest.
  - `verify-flash` then has the chip compute an MD5 digest of its own flash and compares it with the digest of the saved file. Only the digest crosses USB, not the contents. A match shows the saved file equals the flash, which catches a bad read as well as a bad transfer [V] [8]. Never add `--diff`, which reads and prints differing bytes, and those can be secrets.
  - If either step fails or times out, power-cycle back into download mode and repeat this step.
- **What `cardlab` cannot check:** the content of contacts, channels, messages and NVS, beyond their sizes. Those rely on the read checks above.
- **Keep `verify.json` with the backup, not in public places.** It holds the image digest, the partition layout and the public-key prefix. It never holds per-file digests or secrets. The PASS/FAIL summary is safe to share.
- *Failure indicators* (any of these means **no migration** until resolved):
  - any `FAIL` line;
  - `partition_table_valid` failing;
  - `identity_keypair_consistent` failing;
  - `identity_matches_expected_prefix` failing.

**4. Leave download mode with a power cycle:** switch off, unplug, then power on normally. MeshCore should boot straight to its inbox as before [HW].

### Adopting an existing backup

If you already have a full image (for example a single `read-flash` made before this runbook existed), verify it and add the MAC record. The MAC lives in eFuse, not in the image.

**1. Verify the image offline** (no device needed):

```sh
B="$BK/BACKUP_DIR_NAME"
IMG="$B/IMAGE_FILE_NAME.bin"
(cd "${B:?}" && shasum -a 256 -c SHA256SUMS)
cardlab image verify "$IMG" --sha256sums "$B/SHA256SUMS" --expect-pubkey-prefix XXXXXXXX > "$B/verify.json"
chmod 700 "$B" && chmod 400 "$IMG" "$B/SHA256SUMS"
jq -r '.meshcore.identity.public_key_prefix' "$B/verify.json"
```

**2. Make sure this backup belongs to the connected device.** The last line above prints the backup's public-key prefix. It must equal **My ID** on the device you are about to connect. If it doesn't, stop: the MAC you record next would bind the backup to the wrong board.

**3. Record the MAC** (device in download mode, L1 step 1):

```sh
PORT=/dev/cu.usbmodemXXXX
macrec "$B/mac.txt" && cat "$B/mac.txt"
```

*Expect:* exactly one MAC address. Then power-cycle (L1 step 4).

## L2: What `cardlab image verify` checks

`cardlab image verify` replaces the manual extraction steps of earlier drafts. It parses the formats documented by ESP-IDF and SPIFFS [5][6]. It runs entirely offline and prints only derived facts: sizes, counts, verdicts, the image digest and a 4-byte public-key prefix. It never prints key material, channel names or secrets, contacts or messages ([tools/cardlab](../../tools/cardlab/README.md)).

| Check | Meaning |
|---|---|
| `image_size_8mib`, `image_sha256_matches_sums` | The file is a complete 8 MiB read and has not changed since its checksum was recorded |
| `bootloader_valid`, `bootloader_chip_esp32s3` | The bootloader's checksum and SHA-256 are valid, and it targets ESP32-S3 |
| `partition_table_valid` | The table's MD5 is valid with no overlaps or misalignment, and nothing but erased bytes follows the MD5 entry. The JSON lists the layout; expect `default_8MB` |
| `boot_app_valid` | The app the bootloader would boot (otadata's selection, else the factory app or `ota_0`) has a valid checksum, and a valid SHA-256 when one is appended. Which app that is, is cardlab's inference from a model of ESP-IDF v4.4.7's bootloader, not proof of what the device boots. Fails if the image leaves that app open or would boot nothing; `boot_selection.detail` says why |
| `boot_app_chip_esp32s3` | That app is built for the ESP32-S3 |
| `data_partition_spiffs_magic` | The SPIFFS block magic matches the partition size, so the firmware would mount it rather than reformat it. One block with an odd magic (an interrupted erase, which SPIFFS erases at mount) is only a warning |
| `data_partition_spiffs_consistent` | No damaged files and no duplicate live pages in the data partition. A file with a page in that odd-magic block is damaged: the next mount erases it |
| `meshcore_identity_present`, `identity_size_valid`, `identity_keypair_consistent` | `_main.id` is 96 bytes and undamaged (a file in the block erased at mount counts as damaged), and its private half derives its public half |
| `identity_matches_expected_prefix` | The identity is the one shown as **My ID** on the device |
| `contacts_size_valid`, `channels_size_valid` | The record files are whole numbers of records |

**Optional cross-check against an app config export.** This prints only the first 8 hex characters of a *public* key, which must equal `public_key_prefix` in `verify.json`:

```sh
jq -r '.public_key[0:8]' "$BK/EXPORT_FILE_NAME.json"
```

To compare two reads of the same device (for example, an older backup and a fresh read before a migration):

```sh
cardlab image compare "$BK/OLDER_DIR/OLDER.bin" "$BK/NEWER_DIR/NEWER.bin"
```

- It passes only on positive evidence:
  - both reads pass `verify` on their own;
  - both are complete 8 MiB images;
  - the bootloader, partition table, apps and boot slot are identical;
  - the MeshCore identity is present in both and identical.
- An identity that couldn't be compared counts as a failure, and so do two identically broken images.
- Messages, contacts and prefs may legitimately differ, and are listed as differences.

## L3: App config export (no device write)

The MeshCore phone app's config export, checked on the lab's own export (2026-11-30):
- **Contains:** the node's public key, name, radio settings and position, all channels with their **full 16-byte secrets**, and contacts.
- **Does not contain:** the private key, because this firmware compiles key export out.

So it can rebuild channels and contacts on a *new* identity, but it cannot restore this one [V]. Keep exports with the same care as images. The app's `.db` export holds message history and channel secrets.

## Restore (every option is a WRITE and needs explicit owner approval)

**Preamble (new session):** run [Session setup](#session-setup-every-session-including-restores) first, then:

```sh
umask 077 && B="$BK/BACKUP_DIR_NAME" && IMG="$B/IMAGE_FILE_NAME.bin" &&
P="$BK/pre-restore-$(date +%Y%m%d-%H%M%S)" && mkdir -m 700 "$P" && echo "$P" &&
(cd "${B:?}" && shasum -a 256 -c SHA256SUMS) &&
cardlab image verify "$IMG" --sha256sums "$B/SHA256SUMS" > "$P/backup-verify.json" &&
jq '{phase, backup_dir, image, layout}' "$BK/recovery-session.json"
```

The checksum line must say `OK`, and the summary must end with `passed`.

This preamble, the `rbind` below and R1–R2 are for a **standalone** backup, in the stock layout (one SPIFFS partition, named `spiffs`). A development unit's baseline image has its own variant: [R1 for a baseline image](#r1-for-a-baseline-image-dev-unit). A Launcher-layout image needs its layout context: without the roles, `verify` and `compare` can't establish which partition holds the identity ([#44](https://github.com/skwid138/cardputer-lab/issues/44)). Such an image is restored only through the migration guide's [emergency rollback](m5launcher-migration.md#emergency-rollback-write), with the context its binding records.

The last line shows the current recovery session. Its `phase`, `backup_dir` and `image` must be the restore you mean. If there is none (`jq` can't open the file), bind this backup (offline; ends with `RBIND-OK`):

```sh
umask 077 && rbind --phase restore --standalone
```

- **During and after the M5Launcher migration** the session binds `P0` for phase `rehearsal`, `P1` for `migration`, or, once the operational recovery point is bound, `O1` for `operational` (a Launcher-layout image of the migrated configuration). So this section's `RPHASE=restore` is refused. Use the migration guide's [emergency rollback](m5launcher-migration.md#emergency-rollback-write) instead: it selects its source, image and phase explicitly, and its post-restore checks (7c–7e, with Launcher variants) use the image's layout.

- **A session for another phase or backup** is replaced only deliberately, with `rbind --phase restore --replaces OLD_PHASE --standalone`. `rbind` then names the binding it replaced.
  - **This backup, bound for another phase:** rebinding it is enough.
  - **Another backup:** find out why it is bound first. It may be the authoritative one (for example `P1` during the migration). Restoring an older backup while a newer one is authoritative (a historical restore) is this same step, **with its own approval**.
  - No gate option skips the session.
- `rbind` refuses a backup that doesn't verify, an image that isn't a complete 8 MiB image in `B`, a `mac.txt` without exactly one line, and a `BK` inside a git work tree.

Then enter download mode (L1 step 1) and take a **safety read of the current flash** before writing anything. That preserves anything newer than the backup:

```sh
umask 077 && RPHASE=restore && PORT=/dev/cu.usbmodemXXXX &&
[ ! -e "$P/flash-current.bin" ] &&
esp read-flash 0 ALL "$P/flash-current.bin" &&
rgate
cardlab image compare "$IMG" "$P/flash-current.bin" > "$P/compare.json"
```

- *Expect:* `GATE-OK` as the gate's last line, then `compare`'s summary.
- The `compare` line is deliberately not chained: it fails when the identity was lost or replaced, which is the reason to restore. It writes nothing.
- **One safety read per folder.** The block stops if `$P` already holds one, so a repeated paste can never replace the pre-restore state (everything newer than the backup) with a later read. For another attempt, start again from the preamble, which makes a new `P`.
- **No `GATE-OK`** means one of:
  - a missing or invalid recovery session, or one that binds another backup, image, device or phase (`rgate` stopped before contacting the device);
  - a different device;
  - a backup without a MAC record;
  - secure boot or flash encryption enabled (another firmware may have turned it on, and esptool would write plaintext that cannot boot);
  - an incomplete safety read, one that no longer matches the device, or one that changed during the checks;
  - a backup that no longer verifies with the session's layout.
  
  Look for `GATE-OK` above `compare`'s summary; without it, the last `rgate:` line (or the helper's message just before `compare`'s output) names the reason. The writes below would then do nothing.
- **The `compare` summary lists what the restore will change.**
  - `DIFF spiffs`, for example, means newer messages or contacts that the restore will roll back. They stay in `$P`.
  - `compare` ending with `FAILED` is expected when the identity was lost or replaced. That is the reason to restore.
- **Each gate run's records stay separate.**
  - `rgate`, `r2check`, `pgate`, `fgate`, `fcheck`, `egate` and `echeck` write their records under fixed names in `$P`: MAC, security info, the `verify-flash` log, the recorded session (`session-now.json`), the safety read's digest (`safety-read.sha256`), reports, plans with their recorded digest, and `part-offset.txt`, `slot-offset.txt` or `erase-offset.txt` and `erase-length.txt`. Those names always hold the latest run.
  - Before a run writes anything, the files an earlier run left are moved into a new folder, `$P/gate-history/<UTC time>-before-<gate>/`. A `-N` suffix is added when two runs land in the same second. That includes the `backup-verify.json` and `compare.json` written above. Re-running a gate therefore never overwrites earlier evidence.
  - If those files can't be moved, the gate stops before it touches the device. `pgate`, `fgate` and `egate` then also delete an earlier offset or range (and `fgate` and `egate` their plan digest), and `rgate` an earlier safety-read digest, so no stale offset, range or digest is left for a write or an erase. An offset or range is written last, only by a run in which every check passed. `r2extract` likewise leaves `backup-spiffs.bin` only when its own checks passed.

**R1: full restore.** Use this when anything has gone wrong. It restores everything, including BLE bonds.

```sh
umask 077 && RPHASE=restore && rgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$IMG"
```

**R2: SPIFFS only.** Use this only when the device still has the backup's partition table and the same firmware build, and only the data needs to go back. **Standalone layout only:** `r2check` refuses a Launcher-layout session, and the migrated layout has no partial restore here. Before writing:
- `rgate` proves the safety read matches the device right now, and records its SHA-256.
- `r2check` **recomputes** the comparison against that safety read, so an old report can't authorise the write. It requires:
  - the safety read to be the one `rgate` verified (the recorded SHA-256), checked before and after the comparison;
  - identical bootloader, table and app, and the same boot slot;
  - a complete read;
  - the backup's table to have `spiffs` at `0x670000`, size `0x180000`.
- `r2extract` cuts exactly 1,572,864 bytes, and keeps the cut only if the safety read is still the one `rgate` verified.

```sh
umask 077 && RPHASE=restore && rgate && r2check && r2extract && esp write-flash 0x670000 "$P/backup-spiffs.bin"
```

**R3: into an M5Launcher layout.** Superseded by the [M5Launcher migration guide](m5launcher-migration.md): the identity is repacked into a dedicated 0x70000 `mcdata` partition with Espressif's `spiffsgen.py`, then written behind `pgate`. **Rehearsed with a disposable identity** (migration guide Stage 6, 2026-12-02), then **run once with the real identity** (migration guide 8b and 8f, Stage 8, 2026-12-10), on one device with the pinned versions.

**After any restore:**
- esptool v5 verifies every write automatically [V] [9].
- `esp` leaves the chip in download mode. For a standalone image, power-cycle to boot, then run the verification checklist below.
- **For a baseline image, don't power-cycle yet:** its read-back comes first ([below](#r1-for-a-baseline-image-dev-unit)).
- **For a Launcher-layout image, don't power-cycle yet.** First the migration guide's 7c Launcher variant, the exact restoration before boot; only after it prints `RESTORE-OK`, 7d's Launcher variant (the boot checks, with the checklist), then 7e's (a final read that accounts for every change after boot).
- Never use `--encrypt`, `--force` or `erase-flash` as part of a restore.
- An interrupted write is recoverable: the ROM is unaffected. Don't boot. Re-enter download mode and start again from the preamble, in a new folder: its new safety read becomes evidence of the partly written state, and the first folder keeps the pre-restore read. Another attempt is a new write with its own approval.

### R1 for a baseline image (dev unit)

A development unit's factory or as-found image, bound with `rbind --baseline` in that unit's own `BK` ([#9](https://github.com/skwid138/cardputer-lab/issues/9)). It holds no MeshCore identity, so its restore is proven by bytes alone. Implemented and stub-tested (`tools/recovery/tests/baseline.bats`); not run on hardware.
- **Preamble:** as above, with `--baseline` at the end of its `cardlab image verify` line. With no session bound, bind with `rbind --phase restore --baseline`.
- **Safety read and `rgate`:** the block above, unchanged. Its unchained `compare` line fails on any image without a MeshCore identity and writes nothing; ignore it. `rgate` prints a `baseline image:` line before `GATE-OK`.
- **The write:** R1's block, unchanged. R2 and R3 don't apply (`r2check` refuses a baseline binding).
- **Before the device boots** (`esp` left it in download mode): take a new full read, confirm it with `verify-flash`, and compare it byte for byte with the image. Once its firmware runs, it may write NVS and its data partition, and the comparison would no longer show that the restore was exact.

```sh
umask 077 && RV="$P/post-restore-$(date +%Y%m%d-%H%M%S)" && mkdir -m 700 "$RV" && echo "$RV" && macrec "$RV/mac.txt" && cmp -s "$B/mac.txt" "$RV/mac.txt" && esp read-flash 0 ALL "$RV/flash-restored.bin" && esp verify-flash 0x0 "$RV/flash-restored.bin" && cmp "$IMG" "$RV/flash-restored.bin" && echo BASELINE-RESTORE-OK | tee "$RV/restore-ok.txt"
```

- *Expect:* the folder path, `Verification successful (digest matched)`, then `BASELINE-RESTORE-OK` (also in `$RV/restore-ok.txt`, written only when every step before it passed).
- **No `BASELINE-RESTORE-OK`: don't boot.** Keep the device in download mode and report. `cmp` names the first differing byte. A new attempt starts again from the preamble, in a new folder, and its write needs its own approval.
- Then power-cycle. The unit should start its factory or as-found firmware [HW]. The verification checklist below is for MeshCore images; it doesn't apply.

## Verification checklist (after any restore or migration)

1. The device boots **straight to the inbox, not onboarding**. If onboarding appears: **stop, power off, do not complete setup**, and restore.
2. **My ID** equals the baseline (and the `public_key_prefix` from `verify.json`).
3. Name, region, frequency/BW/SF/CR/TX power and path hash mode equal the baseline.
4. The contact count equals the baseline, and the private channel is at the same index with the same name.
5. **Functional identity proof:**
   - A DM from the Heltec to the Cardputer arrives, and the Heltec shows it as delivered. The Heltec encrypts to the stored Cardputer public key, so only the original private key can decrypt it.
   - A DM from the Cardputer to the Heltec shows as delivered.
6. **Channel proof:** one short message each way on the private channel. Keep test traffic minimal; this is normal use of the existing configuration, not experimental RF.
7. **Negative check:** after the Cardputer sends an advert, the Heltec shows **no new or duplicate contact** with the same name and a different key.
8. **Hygiene:** no secrets in terminal scrollback, shell history, screenshots or issue text.

## What survives what

This table comes from Launcher 3.0.0 source and file inspection [V], with physical survival inferred [I]. **Every cell is [HW] until validated.**

| Data | Launcher first install (web flasher / esptool, no erase) | Same, with erase | Firmware switch via Launcher | `esptool erase-flash` | Full restore of own image |
|---|---|---|---|---|---|
| Partition table | replaced | replaced | kept (Launcher-managed) | erased | restored |
| NVS (BLE bonds, Wi-Fi) | **erased** (0xFF fill in the merged image) | erased | shared; unknown BLE bonds wiped | erased | restored |
| MeshCore app | partially overwritten | erased | n/a | erased | restored |
| MeshCore SPIFFS (identity) | **orphaned**: intact until Launcher allocates over it | **erased** | n/a | erased | restored |
| SD card | untouched | untouched | Launcher writes `/config.conf`, `/downloads`, `/bkp` | untouched | untouched |

**Shared data partition under Launcher.** Firmwares share one `spiffs` data partition by label, so MeshCore (SPIFFS) and Bruce or Meshtastic (LittleFS) would format each other's data on boot [I from V] [4]. This is derived from each project's source and not yet reported in the wild. Do not co-install them until issue [#9](https://github.com/skwid138/cardputer-lab/issues/9) finds a safe arrangement.

## Open questions

**Resolved 2026-11-30 from the owner's image** [V]:
- the installed partition table is `default_8MB`;
- the firmware is the unmodified v0.5.0 release;
- SPIFFS parses cleanly;
- channel secrets are 16 bytes.

**Still open:**
- The device MAC (owner step).
- Whether download mode works reliably with the Cap attached [HW].
- Whether a raw SPIFFS image restored into an identically sized partition at a different offset keeps the identity. This matters only for a Launcher migration [HW].

## Review history

- **2026-11-30, first draft:** two independent reviews, one for embedded correctness and recovery safety, one for security, privacy and reproducibility.
  - Both found the blocks broke in interactive zsh: comments became arguments, and command-string variables did not word-split.
  - Fixed with functions, comment-free blocks and absolute output paths.
  - Verified by pasting every block into `zsh -f -i` with device and network commands stubbed.
- **2026-11-30, revision 2 review** (recovery safety and privacy lens). Fixed:
  - **Critical:** restore writes were not actually gated. They are now `rgate && …`: MAC re-read at write time, safety read present, backup re-verified.
- **2026-11-30, owner review of PR #12.** Fixed:
  - **Safety read:** `rgate` now requires an exact 8 MiB safety read, and proves it still matches the device (`verify-flash`, which compares an on-chip digest).
  - **`macrec`:** fails on any esptool error and on anything but exactly one valid MAC, leaving no file.
  - **Security state:** `rgate` now enforces secure boot and flash encryption being disabled, instead of only documenting it.
  - **R2:** recomputes `compare` rather than trusting an earlier report.
  - **Structure:** the helpers moved into `tools/recovery/recovery.sh`, with 22 bats failure-path tests (including a zsh run). Mutation checks confirmed that removing any gate condition fails a test.
  - **`cardlab image compare`:** now requires both images to verify, and the identity to be positively present and equal.
  - esptool prints the MAC twice (`macrec` now prints it once).
  - The single-read argument overstated the digest check. `verify-flash` was added, `--no-stub` is warned against, and the citation is corrected.
  - Adopting a backup now checks My ID first.
  - Smaller fixes: a security check before restores, R2 asserting its offsets and extracted size, `verify.json` handling, the `$BK` permissions tightened, and fail-fast variable references.
  - The parallel `cardlab` review was fixed in the same change. Fixes:
    - **Critical:** `compare` passing when the second read's SPIFFS was erased or formatted for another size;
    - crash paths on malformed input;
    - a false FAIL for a never-written file;
    - single-block magic handling;
    - a data-consistency check;
    - full-key prefix matching;
    - `compare` checking the boot slot and image size;
    - per-file digests removed from output.
- **2026-11-30, revision 2:**
  - Following the owner's direction (low-risk lab; redacting tooling preferred; no elaborate encryption prerequisite), `cardlab image verify`/`compare` replaced the IDF scripts and mkspiffs.
  - L1 now uses a single digest-verified read.
  - The phone app's config export became L3, replacing an untested BLE pull that wrote a bond.
  - The encrypted container became optional, with Time Machine checked rather than assumed.
  - L2 was validated against the owner's real image.
- **2026-11-30, hardware:** L1 and the MAC capture ran as written on the lab device:
  - `macrec` captured exactly one MAC;
  - `security_ok` passed;
  - the full read took 28 s and `verify-flash` matched its digest;
  - `verify` passed;
  - `compare` against the original image passed (identity identical; only SPIFFS data changed).
- **Remaining:** the restores still need hardware validation; the rollback is exercised in the #5 rehearsal.

## Sources

Accessed 2026-11-30. Full research notes, with file:line citations, are kept locally in `.project-plans/research/2026-11-30_m5launcher-flash-layout-and-recovery.md` and `2026-11-30_meshcore-cardputer-storage-and-identity.md`.

1. zbruceli/meshcore_cardputer, tag v0.5.0 (`a06ed3ac10977ea53f1c337c759d14ec924903c6`), release asset `meshcore-cardputer-v0.5.0.bin` sha256 `f84e4a48c1a098c7f5faed84ce1638a961a649790c4fcda75d8c55256b70e676`. https://github.com/zbruceli/meshcore_cardputer
2. meshcore-dev/MeshCore @ `81dbae592ffad40b4212bc0b37e82b38da08f4bc` (companion-v1.18.0): `examples/companion_radio/{MyMesh,DataStore}.cpp`, `src/helpers/IdentityStore.cpp`. https://github.com/meshcore-dev/MeshCore
3. arduino-esp32 2.0.17 (the framework this firmware builds with, via `espressif32@6.11.0`): `tools/partitions/default_8MB.csv` and `tools/sdk/esp32s3/sdkconfig` (SPIFFS page 256, object name length 32, meta length 4, magic and magic-length enabled). ESP-IDF v4.4.7 `components/spiffs/include/spiffs_config.h` (unaligned object index tables). https://github.com/espressif/arduino-esp32/tree/2.0.17
4. bmorcelli/Launcher 3.0.0 (`4b06de691df15b0fe6a9f09f56d1d107bbf32b12`): `src/partition_table_model.cpp`, `src/sd_functions.cpp`, `src/ble_bonds.cpp`, README. https://github.com/bmorcelli/Launcher
5. ESP-IDF partition tables, app image format and OTA data: `gen_esp32part.py`, `esp_image_format.h`, `otatool.py`. https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32s3/api-guides/partition-tables.html
6. SPIFFS 0.3.7 on-disk format, `src/spiffs_nucleus.h` @ `0dbb3f71c5f6fae3747a9d935372773762baf852`. https://github.com/pellepl/spiffs
7. M5Stack docs, Cardputer-Adv (download mode). https://docs.m5stack.com/en/core/Cardputer-Adv
8. esptool v5.7.0 (commit `9873d4ea12a887fdbe9e769b43c5a121401ba3c4`).
   - `esptool/loader.py` `read_flash` (lines 1679–1716) checks the stub's MD5 digest. It takes the ROM path only without the stub.
   - `ESP32S3ROM` inherits ESP32's ROM `read_flash_slow`, which has no digest and is reachable only with `--no-stub`.
   - The connect banner and `read-mac` each print the MAC (`__init__.py:582`, `cmds.py:1977-1986`).
   - `verify-flash` compares the chip's MD5 of each region with the local file's digest, and reads contents back only with `--diff` (`cmds.py` `verify_flash`, line 2577 onward).
   - https://github.com/espressif/esptool/tree/v5.7.0
9. esptool v5 migration guide and commands (5.7.0 is pinned here). https://docs.espressif.com/projects/esptool/en/latest/esp32s3/migration-guide.html
