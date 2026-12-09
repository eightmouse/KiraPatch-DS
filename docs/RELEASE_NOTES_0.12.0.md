# KiraPatch DS 0.12.0

**HeartGold and SoulSilver work too.** All five Gen 4 games are now supported (EU), with the same rule as always: every shiny is made by the game's own code, from a point it could reach itself.

## What's new

- **HeartGold and SoulSilver (EU).** Their shiny odds cover:
  - wild Pokemon: grass, surfing, all three rods, Headbutt, Rock Smash, the Safari Zone and the Bug-Catching Contest
  - legendaries and story battles, and the roaming Raikou, Entei and Latios/Latias
  - the starters (all three in the choice scene), Eevee and other gifts
  - the Togepi egg and daycare eggs, with the Everstone and the Masuda method
- **Left exactly as the game makes them:** the Red Gyarados (already shiny), the Manaphy egg, Pal Park, the Pokewalker, in-game trades and Mystery Gift.
- **The app knows them.** HeartGold and SoulSilver show as supported, and the switches follow the game you load: there's no Poke Radar or honey tree in Johto, so those two show as "Not in this game".
- **The app window keeps a 16:9 shape** when you resize it, and everything in it scales along.

## How it works in Johto

HeartGold and SoulSilver store their code compressed, and their encounter code was rewritten since Platinum. KiraPatch DS now unpacks the code (the game runs it the same way), and found each place where a Pokemon is made using pret's HeartGold decompilation, whose rebuilt code matches these dumps byte for byte. The Safari Zone and the Bug-Catching Contest roll a Pokemon up to four times until it has a perfect IV; the try-ahead does exactly the same.

## How it was checked

- **Test bench, both games:** every kind of encounter above, plus Synchronize, Cute Charm, Static, Hustle, Intimidate and Repel leads: each Pokemon, egg and roamer is byte for byte what the unpatched game makes from the chosen point. Diamond, Pearl and Platinum patch exactly as before.
- **In melonDS (HeartGold, at 1-in-2 test odds):** shiny starters, wild Pokemon in grass, surfing and fishing, the Safari Zone and daycare eggs from a Japanese Ditto with an Everstone. No freezes.
- **In PKHeX:** all of them legal: Totodile, Pidgey, Sentret, Kingler, Tentacruel, Raticate, Girafarig, Kadabra, Smeargle and three shiny Charmander eggs.

Good to know: at very high odds (1-in-2), the Safari Zone can pause for a moment before an encounter. The game makes up to four Pokemon per Safari encounter, so the try-ahead does up to four times the work. At 1-in-8 and rarer it isn't noticeable.

## Coming next

1.0: the full legality pass across all five games, a standalone .exe, then the US versions.
