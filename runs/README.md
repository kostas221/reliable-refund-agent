# Evaluation Trace Archive (`runs/`)

Raw evaluation transcripts and model request logs (`27,877` files across the v1.0–v1.4 pilot, stress, and held-out runs) are distributed as a GitHub Release archive rather than tracked directly in Git so cloning and navigating the repository stays fast.

## Restoring the archive locally

Download `runs-archive-v1.4.tar.gz` from the [`v1.4.0` GitHub Release](https://github.com/kostas221/reliable-refund-agent/releases/tag/v1.4.0), verify its SHA-256 checksum, and extract it from the repository root:

```bash
gh release download v1.4.0 -p runs-archive-v1.4.tar.gz
sha256sum runs-archive-v1.4.tar.gz
# Expected: 7c76e44c5246c0a06a503435b123141f24a3a02a5eeb332ff7962e6ef31d4a91
tar -xzf runs-archive-v1.4.tar.gz
```

Published summary reports and audit notes remain tracked directly in [`docs/held-out-v1.4/results.md`](../docs/held-out-v1.4/results.md) and [`docs/`](../docs/).
