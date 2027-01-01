# Kill Spots

A PvP hunting plugin for [Elite Dangerous Market Connector](https://github.com/EDCD/EDMarketConnector). It shows which systems other players are flying to, so you know where to go looking for a fight.

![Kill Spots](docs/thumbnail.png)

## Screenshots

| Busiest systems | Trade loops | Servers down |
|:---:|:---:|:---:|
| <img src="docs/all.png" width="270" alt="All tab with one system opened"> | <img src="docs/trade.png" width="270" alt="Trade tab with a trade loop opened"> | <img src="docs/servers-down.png" width="270" alt="Gloomy panel while the game servers are down"> |
| **Starting up** | **Live arrivals** | **Matches your EDMC colours** |
| <img src="docs/startup.png" width="270" alt="Startup screen saying INITIALIZING"> | <img src="docs/live.png" width="270" alt="Live tab"> | <img src="docs/green.png" width="270" alt="Popular tab in green"> |

*Pictures use example data.*

## Install

1. Download **Kill-Spots.zip** from the [latest release](https://github.com/Duceowen/Kill-Spots/releases/latest).
2. In EDMC, open **File > Settings > Plugins** and click **Open** to find your plugins folder.
3. Unzip it there, so you end up with `plugins/KillSpots/load.py`.
4. Restart EDMC.

After that, Kill Spots looks for a newer release when EDMC starts. If one is there, it shows the notes and asks before installing. Saying no leaves this version alone. After a successful install it asks EDMC to close so the new files can load.

Made on Windows with EDMC 6.1.2. The panel is also [tested on Linux](https://github.com/Duceowen/Kill-Spots/actions/workflows/linux.yml) with every change, though not yet inside a full Linux EDMC. There is nothing else to install.

Want everything at once? Get the **[EDMC Megapack](https://github.com/Duceowen/EDMC-Megapack)**: this plugin and four more in one download.

## Using it

It scans by itself when EDMC starts, unless the last scan is less than half an hour old. You can turn that off in the settings. Press **SCAN** any time for fresh results. The whole bubble takes about a minute and a half, smaller ranges are quicker. Scanning again within half an hour only takes a few seconds, as long as the range and trade filters are the same.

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
- **On Steam Launcher** is how many people have the game open through Steam, updated every 10 minutes. That includes anyone sitting at the menu, so it does not drop to zero when the servers are down. Epic and Frontier's own launcher publish no count, so the real number is higher.
- **Servers down?** The whole panel goes gloomy, with a big banner, a sad face and a hamster that did its best, until Frontier says the game is back. It checks every 2 minutes. After that it says **Servers recovering** until most pilots are flying again, because logins often still fail for a while.
- **Pilots heard live** is how many different pilots the live feed hears in a minute, from every launcher. These people are really in the game, but it only hears those running tools like EDMC, so it is far below the true number. It appears a minute or two after EDMC starts.
- **Closed or crashed?** The last scan is saved and comes back when EDMC starts, for up to a day. The line under the title says how old it is.
- The trade filters, and a system to search around instead of yourself, are in **File > Settings > Kill Spots**.

<details>
<summary><b>Good to know</b></summary>

- **It counts ships, it does not follow people.** The live feed scrambles player IDs on purpose and changes them every 3 minutes. The plugin only uses them to catch the same arrival being reported twice and to count how many pilots it hears in a minute. It never shows or saves them.
- **"1 hour" and Live count arrivals, not different people.** Someone who leaves and comes back counts again.
- **It cannot see Open, Solo or Private Group.** A busy system can still look empty to you.
- **Counts run low.** Only players running tools like EDMC show up. Compare systems with each other rather than reading the numbers as totals.
- **Not every system is checked.** It looks at engineers, a few known hubs, the best trade loops and wherever the live feed is busiest.
- "Traders" means Type-6 to Type-9, Panther Clipper and Imperial Cutter, whatever they are really up to.

</details>

<details>
<summary><b>What it sends</b></summary>

A scan asks [Ardent](https://ardent-insight.com) for market prices around the system you are searching from (Sol for the whole bubble) and [EDSM](https://www.edsm.net) for traffic in the systems it is checking. It also asks Steam how many people are playing and Frontier's status page whether the game servers are up. When EDMC starts it asks GitHub for the latest Kill Spots release. The live feed only listens. Your commander name is never sent by this plugin.

Results are saved on your own computer only, as `killspots-saved.json` in EDMC's data folder. The file holds system names, counts and trade loops, with no player IDs. You can delete it at any time while EDMC is closed.

</details>

## Thanks

Data comes from [Ardent Insight](https://ardent-insight.com), [EDSM](https://www.edsm.net), [EDDN](https://github.com/EDCD/EDDN) and Steam, and from every commander who shares theirs.

Kill Spots is a fan project, not affiliated with or endorsed by Frontier Developments. [MIT](LICENSE) licensed.
