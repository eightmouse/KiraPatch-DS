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

Since 1.1, a dump that isn't listed here is still patched when its program
(the ARM9 binary and every overlay, decompressed) is byte for byte that of a
listed dump: `PROGRAMS` in `src/kirapatch_ds/diamond_wild.py` holds those
fingerprints. The US Diamond, Pearl, HeartGold and SoulSilver dumps share their
program with the European ones; the US Platinum differs in overlay 94 (the
intro) and is listed by its own checksum. `tools/add_dump.py` tells which case a
new dump is.

## Dumps I have

| No-Intro name | Serial | Header `0x1E` | CRC32 | MD5 | SHA-1 | No-Intro check | Patch support |
|---|---|---|---|---|---|---|---|
| Pokemon - Diamond Version (Europe) (Rev 5) | ADAE | 13 | `DCF7050B` | `ca7620b92665a2565b5c1831f5f66ec0` | `66d2fbfb0dbc1f86a3d726971196989b950092bc` | CRC32 and MD5 match | preview |
| Pokemon - Pearl Version (Europe) (Rev 5) | APAE | 13 | `BA6D0397` | `a80caf9df272106fd36c56efefb3eb98` | `b5652db288c75417de159d93d297689c885dbbd1` | not yet | preview |
| Pokemon - Platinum Version (Europe) | CPUE | 10 | `71ACA63A` | `5159324028bff42bf5efdb03ebc8b051` | `8d15cd443d4e83e20493c79d3f9dc408c4f51ae0` | not yet | preview |
| Pokemon - HeartGold Version (Europe) | IPKE | 10 | `B64A5EFB` | `80c1024a03aa2c1e3d66ba168db97739` | `eb47ab4ba0326ae842135f62c7ec68cf85c9785f` | CRC32 matches | preview |
| Pokemon - SoulSilver Version (Europe) | IPGE | 10 | `968CDE08` | `706a77bb5183a22b8436a46e38f2dd32` | `27a25c23aa1c0ecabe48a30a004b96c9dbc97730` | not yet | preview |
| Pokemon - Diamond Version (USA) (Rev 5) | ADAE | 5 | `84427823` | `02a1af2a677d101394b1d99164a8c249` | `a46233d8b79a69ea87aa295a0efad5237d02841e` | not yet | preview |
| Pokemon - Pearl Version (USA) (Rev 5) | APAE | 5 | `E2D87EBF` | `e5da92c8cfabedd0d037ff33a2f2b6ba` | `99083bf15ec7c6b81b4ba241ee10abd9e80999ac` | not yet | preview |
| Pokemon - Platinum Version (USA) | CPUE | 0 | `9253921D` | `d66ad7a2a0068b5d46e0781ca4953ae9` | `ce81046eda7d232513069519cb2085349896dec7` | not yet | preview |
| Pokemon - HeartGold Version (USA) | IPKE | 0 | `C180A0E9` | `258cea3a62ac0d6eb04b5a0fd764d788` | `4fcded0e2713dc03929845de631d0932ea2b5a37` | matches pret's pokeheartgold build | preview |
| Pokemon - SoulSilver Version (USA) | IPGE | 0 | `D8EA6090` | `8a6c8888bed9e1dce952f840351b73f2` | `f8dc38ea20c17541a43b58c5e6d18c1732c7e582` | not yet | preview |

All ten files are the decrypted No-Intro size: 64 MiB for Diamond and Pearl,
128 MiB for the others. Each US dump's code (ARM9 and every overlay the patch
uses) is byte for byte its EU counterpart's; only the header's revision byte and
a few data files differ (title demo, text, and in Platinum some scripts and map
data), so the US profiles are the EU ones under their own checksums.

## Revisions I know of but don't have

These came up while I was checking the dumps above, and I haven't confirmed
them against the DAT yet:

- Pokemon - Diamond Version (Europe): other revisions besides Rev 5. One
  database lists a "Rev 13" variant.
- Other revisions of the USA and English European releases, if any exist.
- The other-language European releases (French, German, Italian, Spanish).

To fill this in properly, I need the No-Intro Nintendo DS (Decrypted) DAT. When
I get a new dump, I add a row above after checking its checksum against the DAT.
A game profile only goes into `GAMES` in `src/kirapatch_ds/diamond_wild.py` once that exact
checksum has been traced against its own unpatched game.
