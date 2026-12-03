# Fixes

## Later

- Concurrent rules runs can store the same fingerprint twice; add a partial unique index on (claim_id, fingerprint) for
  open findings.
