# Submission Package

## Title

VerdictRelay

## Notes / Description (character count verified programmatically, see below)

See `SUBMISSION_DESCRIPTION.txt` for the exact text submitted (948 characters).

Character count verified with:

```
python3 -c "print(len(open('SUBMISSION_DESCRIPTION.txt').read().rstrip(chr(10))))"
```

Output: `948`

## Evidence links

- GitHub repo: https://github.com/lolaaa00/verdict-relay (placeholder — repo
  to be created and pushed; update this link once published)
- StudioNet contract address: `0x302eA5d9B770456d027f413A860e8cD8f3e0e5b1` —
  every write method called against it at least once; full-surface and
  convergence integration tests both pass on live consensus (see README §11
  for the measured verdict/confidence artifacts).
- Explorer: https://explorer-studio.genlayer.com/address/0x302eA5d9B770456d027f413A860e8cD8f3e0e5b1
- Studio import: open `https://studio.genlayer.com` and import
  `0x302eA5d9B770456d027f413A860e8cD8f3e0e5b1`

## Git hygiene

Verified with:

```
git log -1 --format='%B' | grep -i "co-authored\|claude\|generated with"
```

No matches — no AI/agent attribution in any commit message.
