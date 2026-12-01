"""Photo selection for each month's collage.

`pinned` asset ids are always kept (first, in order) and the rest of the
collage is filled around them. With no pins the behaviour, including the
sequence of random-number calls, is identical to the original script.
"""

from .dates import MONTHS


def find_album_for_month(albums, prefix, month_idx):
    if not prefix:
        return None
    month = MONTHS[month_idx - 1].lower()
    short = month[:3]
    p = prefix.lower().strip()
    for a in albums:
        name = (a.get("albumName") or "").lower().strip()
        if not name.startswith(p):
            continue
        rest = name[len(p):].strip(" -–:_")
        if rest in (month, short, str(month_idx), f"{month_idx:02d}"):
            return a
    return None


def pick_month_photos(api, people, n, rng, favourites_first=True, pinned=(), exclude=()):
    """Choose up to n asset ids featuring the given people, never one in `exclude`."""
    chosen, seen = list(pinned), set(pinned) | set(exclude)
    if len(chosen) >= n:
        return chosen

    def take(items, k):
        k = min(k, n - len(chosen))
        got = 0
        for a in items:
            if got >= k:
                break
            if a["id"] in seen:
                continue
            seen.add(a["id"])
            chosen.append(a["id"])
            got += 1
        return got

    def pool(person_ids):
        favs = api.search(personIds=person_ids, isFavorite=True) if favourites_first else []
        rest = api.search(personIds=person_ids)
        rng.shuffle(favs)
        rng.shuffle(rest)
        return favs + rest

    ids = [p["id"] for p in people]

    # 1) Group shots of everyone celebrating this month together.
    if len(ids) >= 2:
        group = pool(ids)
        take(group, max(1, n // 3))

    # 2) Then round-robin each person so everyone is featured.
    pools = {pid: pool([pid]) for pid in ids}
    progress = True
    while len(chosen) < n and progress:
        progress = False
        for pid in ids:
            if len(chosen) >= n:
                break
            if take(pools[pid], 1):
                progress = True
    return chosen


def pick_filler_photos(api, n, rng, pinned=(), exclude=()):
    pinned = list(pinned)
    if len(pinned) >= n:
        return pinned
    exclude = set(exclude)
    size = n * 3 + len(exclude)  # ask for enough that excluded photos don't leave the month short
    items = api.random(size=size, isFavorite=True) or api.random(size=size)
    rng.shuffle(items)
    keep = set(pinned) | exclude
    items = [a for a in items if a["id"] not in keep]
    if exclude and len(pinned) + len(items) < n:  # favourites used up elsewhere: any photo will do
        more = api.random(size=size)
        rng.shuffle(more)
        seen = keep | {a["id"] for a in items}
        items += [a for a in more if a["id"] not in seen]
    return pinned + [a["id"] for a in items[: n - len(pinned)]]


def pick_album_photos(assets, n, rng, pinned=()):
    pinned = list(pinned)
    assets = list(assets)
    rng.shuffle(assets)
    keep = set(pinned)
    rest = [x["id"] for x in assets if x["id"] not in keep]
    return (pinned + rest)[: max(n, len(pinned))]


def deal(items, k, rng):
    """Shuffle items and deal them round-robin into k hands, so each hand gets a fair share.
    With fewer items than hands, items are dealt again (each hand gets at least one)."""
    items = list(items)
    rng.shuffle(items)
    hands = [[] for _ in range(k)]
    if not items:
        return hands
    for j in range(max(len(items), k)):
        hands[j % k].append(items[j % len(items)])
    return hands


def pick_featured_photos(api, people, n, rng, favourites_first=True, pinned=(), exclude=()):
    """Photos of a month's featured people (no birthday that month), topped up with favourites
    if they don't have enough. `exclude` (photos other months use) is never picked."""
    ids = pick_month_photos(api, people, n, rng, favourites_first, pinned, exclude)
    if len(ids) < n:
        ids = pick_filler_photos(api, n, rng, pinned=ids, exclude=exclude)
    return ids


def pick_shared_album_photos(assets, n, rng, slot, slots, album_rng, pinned=(), exclude=()):
    """One filler month's photos from an album shared by all `slots` filler months: this month
    gets its own share of the album first (so months don't repeat), then the rest."""
    assets = [a["id"] for a in assets]
    album_rng.shuffle(assets)
    mine = assets[slot::slots] if slots else assets
    taken = set(mine)
    rest = [a for a in assets if a not in taken]
    rng.shuffle(mine)
    rng.shuffle(rest)
    keep = set(pinned) | set(exclude)
    ordered = [a for a in mine + rest if a not in keep]
    return list(pinned) + ordered[: max(0, n - len(pinned))]
