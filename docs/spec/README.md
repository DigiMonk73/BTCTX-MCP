# docs/spec: the 2.0 spec, kept as written

The plans BitcoinTX 2.0 was built from, which the code and its tests cite
("2.0 spec 5.8", "decision 17", "B5b"; the legend is in
`docs/ARCHITECTURE.md`, "The 2.0 spec and its codes"):

- `2.0-accounts.md`: multiple wallets, exchanges and banks (#251).
- `2.0-coin-choice.md`: choosing which coins leave a wallet (#711).

They are history: read them for why 2.0 is the way it is, not for how it
works now. Their line numbers, file paths, commands and test counts are of
their day, and they aren't edited to follow the code. For how things work
now: `docs/ARCHITECTURE.md`, `docs/TAX-INVARIANTS.md` and `docs/USING.md`.
The tests that hold the docs to the code leave this folder out, as they do
`docs/archive/` and the CHANGELOG.
