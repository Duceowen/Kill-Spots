# Kill Spots

A PvP hunting plugin for [Elite Dangerous Market Connector](https://github.com/EDCD/EDMarketConnector). It shows which systems other players are flying to, so you know where to go looking for a fight.

![Kill Spots in EDMC](docs/kill-spots.png)

*Pictures use example data.*

## Install

1. Download **Kill-Spots.zip** from the [latest release](https://github.com/Duceowen/Kill-Spots/releases/latest).
2. In EDMC, open **File > Settings > Plugins** and click **Open** to find your plugins folder.
3. Unzip it there, so you end up with `plugins/KillSpots/load.py`.
4. Restart EDMC.

Made on Windows with EDMC 6.1.2. The panel is also [tested on Linux](https://github.com/Duceowen/Kill-Spots/actions/workflows/linux.yml) with every change, though not yet inside a full Linux EDMC. There is nothing else to install.

## Using it

Press **SCAN**. The whole bubble takes about a minute and a half, smaller ranges are quicker. Scanning again within half an hour only takes a few seconds, as long as the range and trade filters are the same.

| Tab | What it shows | Sorted by |
|---|---|---|
| **All** | The busiest systems overall | Ships today |
| **Popular** | Busy systems, leaving out engineers | Ships today |
| **Trade** | Both ends of the best paying trade loops | Traders today |
| **Engineers** | Every engineer's system, on foot and Colonia included | Ships today |
| **Live** | Where ships arrived in the last 15 minutes | Most arrivals, then most recent |

- **Click a system** to copy its name and open the details: security, what people are flying, ships lost today and, on the Trade tab, which station to watch and what they carry.
- **Click the range** under the title to pick the whole bubble or 50 to 300 ly around you.
- **Live** fills up while EDMC is open, so give it a few minutes. It needs no scan.
- **Playing now** is how many people have the game open through Steam, updated every 10 minutes. Epic and Frontier's own launcher publish no count, so the real number is higher.
- **Closed or crashed?** The last scan is saved and comes back when EDMC starts, for up to a day. The line under the title says how old it is.
- The trade filters, and a system to search around instead of yourself, are in **File > Settings > Kill Spots**.

## Good to know

- **It counts ships, it does not follow people.** The live feed scrambles player IDs on purpose and changes them every 3 minutes. The plugin only uses them to catch the same arrival being reported twice, and never shows or saves them.
- **"1 hour" and Live count arrivals, not different people.** Someone who leaves and comes back counts again.
- **It cannot see Open, Solo or Private Group.** A busy system can still look empty to you.
- **Counts run low.** Only players running tools like EDMC show up. Compare systems with each other rather than reading the numbers as totals.
- **Not every system is checked.** It looks at engineers, a few known hubs, the best trade loops and wherever the live feed is busiest.
- "Traders" means Type-6 to Type-9, Panther Clipper and Imperial Cutter, whatever they are really up to.

## What it sends

A scan asks [Ardent](https://ardent-insight.com) for market prices around the system you are searching from (Sol for the whole bubble) and [EDSM](https://www.edsm.net) for traffic in the systems it is checking. It also asks Steam how many people are playing. The live feed only listens. Your commander name is never sent by this plugin.

Results are saved on your own computer only, as `killspots-saved.json` in EDMC's data folder. The file holds system names, counts and trade loops, with no player IDs. You can delete it at any time while EDMC is closed.

## Thanks

Data comes from [Ardent Insight](https://ardent-insight.com), [EDSM](https://www.edsm.net), [EDDN](https://github.com/EDCD/EDDN) and Steam, and from every commander who shares theirs.

Kill Spots is a fan project, not affiliated with or endorsed by Frontier Developments. MIT licensed.
