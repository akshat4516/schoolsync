# What I would change in openapi.yaml

1. **Activation should return `202` with a job ID.** It can wait for a full build, and long HTTP requests get cut off by proxies.
2. **IDs should be compared after conversion.** `id_unique` compares trimmed text, so integer IDs `7` and `+7` count as different but load as the same number.
3. **`other` can be used only once.** Two columns can't share a `meaning`, so a table with two unrecognised columns can't be described.
4. **Some responses are missing.** `401` applies everywhere but is listed on one path. `422` applies to `rows`, `rejected` and `builds` but isn't listed there.
5. **Say what `value` holds for rejected values.** I return it exactly as received, before trimming.
6. **Say how cursors behave.** Mine carry the version, so paging through the default version stays on one version even if the default changes.
