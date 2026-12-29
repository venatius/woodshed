# Woodshed demo

**[Open the demo](https://venatius.github.io/woodshed/)**

Woodshed listens to a song and writes one playable guitar part, with tab, chords, strumming and picking in time with the music. This is a demo: it plays 4 recordings that Woodshed has already listened to, in the real player. Adding your own songs needs the [full version](https://github.com/venatius/woodshed), which runs on a computer.

These files are made by a build step, so changes made here by hand are replaced by the next build.

## Recordings

They come from [GuitarSet](https://guitarset.weebly.com/) by Xi, Bittner, Pauwels, Ye and Bello, used under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

- Funk: `05_Funk1-97-C_comp` and `05_Funk1-97-C_solo`
- Singer-songwriter: `04_SS2-88-F_comp` and `04_SS2-88-F_solo`
- Bossa nova: `05_BN2-131-B_comp` and `05_BN2-131-B_solo`
- Rock: `04_Rock1-130-A_comp` and `04_Rock1-130-A_solo`

Changes made: each player's chords and solo were mixed together, cut to the same length, and passed through Woodshed's instrument separation. The tab was worked out by Woodshed and has mistakes.

## Other licences

The Instrument Sans font (OFL), Lucide icons (ISC) and Signalsmith Stretch (MIT) are in `licenses/`. There is no licence for reusing the rest of the code.
