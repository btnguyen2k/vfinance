import asyncio
import json
import logging
import string
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

from vfinance import _dnse as dnse


async def main() -> None:
    members = await dnse.get_index_members("HOSE")
    multi_info = await dnse.get_info_multi(members)
    print(f"Number of members retrieved: {len(members)}")
    sector_map: dict[str, str] = {}
    for info in multi_info.values():
        if info is not None and info.industry_group and info.industry_group_slug:
            # Replace punctuation without removing Vietnamese letters or accents.
            industry_group = "".join(
                " "
                if char in string.punctuation
                or unicodedata.category(char).startswith("P")
                else char
                for char in info.industry_group.upper()
            )
            industry_group = " ".join(industry_group.split())
            if industry_group:
                sector_map[industry_group] = info.industry_group_slug
    print(f"Sector map: {len(sector_map)} entries")
    for industry_group, industry_group_slug in sector_map.items():
        print(f"{industry_group}: {industry_group_slug}")

    resource_path = (
        Path(__file__)
        .resolve()
        .parents[1]
        .joinpath("src", "vfinance", "resources", "dnse_gics_sectors.json")
    )
    resource_data = {
        "desc": "Mapping industry group name to industry group slug",
        "timestamp": datetime.now(
            timezone(timedelta(hours=7), "Asia/Ho_Chi_Minh")
        ).isoformat(),
        "data": dict(sorted(sector_map.items())),
    }
    resource_path.write_text(
        json.dumps(resource_data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"Saved sector map to {resource_path}")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(main())
