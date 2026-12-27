# Deutschlandticket rules

Providers do not say whether the Deutschlandticket is valid. TransitCore derives it from the official document: [Tarifbedingungen für das Deutschland-Ticket](https://www.deutschlandtarifverbund.de/wp-content/uploads/2026/12/20261207_TB-DTX_V17.Dez_2026.pdf) of Deutschlandtarifverbund GmbH, edition of 8 December 2026, read on 27 December 2026.

**The verdict is guidance, not a guarantee.** It is about one adult in second class with a valid ticket. Bicycles, dogs and first class cost extra.

| Leg | Verdict | Basis in the tariff |
|---|---|---|
| Regional train, S-Bahn, U-Bahn, tram, bus | eligible | 1.2: regional and local public transport |
| IC between two stops of a released section | eligible | 3.1: list for DB Fernverkehr AG |
| ICE on a released section | unknown | 3.1 allows single trains by number. The last permission ended on 12 December 2026 |
| Any other long-distance train, FlixTrain | not eligible | 1.2: long-distance trains are excluded in principle |
| DB Fernverkehr or Flix under a name such as "RE" | like a long-distance train | 3.3, footnote 2: "regardless of the category" |
| Bus or taxi on demand | unknown | 1.4: a surcharge may apply |
| Ferry, cable car | unknown | 3.3, footnote 1: local rules decide |
| Train that leaves Germany | unknown | 3.2 covers some sections. We do not check which |
| Rail replacement, community bus, other | unknown | Not mentioned |
| Regional train without a category | unknown | Could be a long-distance train |
| Flight | not eligible | Not public local transport |

## Released sections

The list is in [`tariff.toml`](../src/transitcore/tickets/tariff.toml).

| Section in the tariff | Verdict for IC trains |
|---|---|
| Dortmund Hbf to Dillenburg | eligible as far as Siegen, unknown in Hesse |
| Stuttgart Hbf to Singen/Konstanz | eligible |
| Bremen Hbf to Norddeich Mole/Emden Außenhafen | eligible |
| Rostock Hbf to Stralsund Hbf | eligible |
| Rostock Hbf to Hamburg Hbf | eligible; unknown from or to Schwerin and Lübeck |
| Erfurt to Gera | eligible |
| Dresden Hbf to Chemnitz Hbf | unknown |

**Why "unknown" on listed sections?** The document contradicts itself. Section 3.1 lists them. Footnote 2 in section 3.3 excludes long-distance trains in some local networks, among them those of Hesse (RMV), Dresden (VVO), Chemnitz (VMS) and Schleswig-Holstein. Schwerin is unknown for another reason: only ICE trains stopped there in our data.

**Which stops belong to a section?** The tariff names only the end points. We took the stops of real IC trains in April and May 2026 from [open Deutsche Bahn data](https://huggingface.co/datasets/piebro/deutsche-bahn-data) (CC BY 4.0).

**Which dates?** From 8 December 2026, the date of the edition, to 11 December 2027, the last day before the next timetable change. The end is our choice, not part of the tariff. Outside these dates, the released sections are unknown. The general rules have no end date.

## Limits

- Trains and buses run mainly for tourists or as heritage services are excluded (1.2). Providers do not mark them, so TransitCore can wrongly say "eligible".
- The company of a regional train is not compared with the list in 3.1.
- `deutschlandticket_only` asks VRR to leave out all long-distance trains. Released IC trains are then missing.
- Early versions used press reports. They said that Dortmund to Dillenburg ended on 13 December 2026. The tariff still lists it.

## Updating

Read the new edition at [deutschlandtarifverbund.de](https://www.deutschlandtarifverbund.de). Then change the sections and all dates in `tariff.toml`, and the tests in `test_tickets.py`.
