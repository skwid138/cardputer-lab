# private/

Everything in this directory except this README is ignored by Git. This repository is public, so this is where local-only sensitive material goes.

Belongs here:

- Full flash images and partition dumps. On a MeshCore device these contain the node's private key and channel secrets.
- Firmware configuration exports (MeshCore, Meshtastic, Launcher, and so on).
- Personal infrastructure configuration: real hostnames, IPs, service URLs, inventory.
- Credentials of any kind: Wi-Fi, SSH, VPN, API tokens.
- Personal GPS tracks, message logs, screenshots that show identities or keys.

Suggested layout (create as needed):

```text
private/
├── backups/<device>/<YYYY-MM-DD>-<label>/   # flash images + checksums + notes
├── exports/<device>/                       # app-level config exports
└── config/                                 # real configs matching tracked *.example files
```

Rules:

- Never copy files from here into tracked paths, issues, PRs, or review artifacts. Sanitize or synthesize examples instead.
- Git ignores this directory, but that is not a backup. Keep a second copy of irreplaceable backups (for example on the NAS or encrypted cloud storage), and treat that copy as sensitive too.
- A file that Git already tracks stays tracked even if it is later ignored. Check `git status` and the staged diff before committing.
