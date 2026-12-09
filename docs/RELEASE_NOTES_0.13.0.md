# KiraPatch DS 0.13.0

**The US versions work too.** Diamond, Pearl, Platinum, HeartGold and SoulSilver (USA) get the same shiny odds as the European ones.

## What's new

- **All five US releases:** Diamond and Pearl (Rev 5), Platinum, HeartGold and SoulSilver.
- **Same coverage as the European ones:** wild Pokemon, legendaries, starters, gifts and eggs; Poke Radar and honey trees in Sinnoh; the Safari Zone, the Bug-Catching Contest and roamers in Johto.
- **The app recognises them:** it shows the region and revision of your dump, and the supported games now read "EU, US".

## Why it was quick

The US and English European releases run the same program: every byte of the code the patch uses is identical between them. Only the revision number and a few data files differ (the title demo, the game's text, and in Platinum some scripts and map data). So each US dump uses its European twin's profile under its own checksum. KiraPatch DS still checks every piece of code it touches against your own dump before patching, and still refuses any dump it doesn't know.

## How it was checked

- **Test bench, all five US dumps:** every kind of encounter, plus gifts, eggs, the starter scene and roamers. Each Pokemon is byte for byte what the unpatched game makes from the chosen point.
- **In melonDS:** the patched US Platinum and HeartGold start normally.

## Coming next

1.0: the full legality pass across all five games, a standalone .exe, and user docs. The other European languages (French, German, Italian, Spanish) can follow when there are dumps to check them against.
