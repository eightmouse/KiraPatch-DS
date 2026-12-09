# ROM revisions

I name dumps with their No-Intro names. That way I can line up what I have
against the No-Intro list and see which revisions are still missing. The tool
itself never relies on file names: it identifies every ROM by checksum.

Two things to keep in mind:

- The English European Diamond and Pearl carts use the same `ADAE` / `APAE`
  serials as the US carts. An `E` in the serial does not mean a dump is a US one.
- The header version byte (`0x1E`) does not match No-Intro's revision number.
  For example, Diamond (Europe) (Rev 5) has `13` in that byte. Only the
  checksum identifies a revision.

## Dumps I have

| No-Intro name | Serial | Header `0x1E` | CRC32 | MD5 | SHA-1 | No-Intro check | Patch support |
|---|---|---|---|---|---|---|---|
| Pokemon - Diamond Version (Europe) (Rev 5) | ADAE | 13 | `DCF7050B` | `ca7620b92665a2565b5c1831f5f66ec0` | `66d2fbfb0dbc1f86a3d726971196989b950092bc` | CRC32 and MD5 match | preview |
| Pokemon - Pearl Version (Europe) (Rev 5) | APAE | 13 | `BA6D0397` | `a80caf9df272106fd36c56efefb3eb98` | `b5652db288c75417de159d93d297689c885dbbd1` | not yet | preview |
| Pokemon - Platinum Version (Europe) | CPUE | 10 | `71ACA63A` | `5159324028bff42bf5efdb03ebc8b051` | `8d15cd443d4e83e20493c79d3f9dc408c4f51ae0` | not yet | preview |
| Pokemon - HeartGold Version (Europe) | IPKE | 10 | `B64A5EFB` | `80c1024a03aa2c1e3d66ba168db97739` | `eb47ab4ba0326ae842135f62c7ec68cf85c9785f` | CRC32 matches | preview |
| Pokemon - SoulSilver Version (Europe) | IPGE | 10 | `968CDE08` | `706a77bb5183a22b8436a46e38f2dd32` | `27a25c23aa1c0ecabe48a30a004b96c9dbc97730` | not yet | preview |

All five files are the decrypted No-Intro size: 64 MiB for Diamond and Pearl,
128 MiB for the others.

## Revisions I know of but don't have

These came up while I was checking the dumps above, and I haven't confirmed
them against the DAT yet:

- Pokemon - Diamond Version (Europe): other revisions besides Rev 5. One
  database lists a "Rev 13" variant.
- Every USA release and the other-language European ones (English EU and USA
  share the game code, e.g. `IPKE`; the revision byte tells them apart).

To fill this in properly, I need the No-Intro Nintendo DS (Decrypted) DAT. When
I get a new dump, I add a row above after checking its checksum against the DAT.
A game profile only goes into `GAMES` in `src/kirapatch_ds/diamond_wild.py` once that exact
checksum has been traced against its own unpatched game.
