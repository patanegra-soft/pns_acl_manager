# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Join people who hold nearly the same groups. No Odoo here: sets of ids in,
lists of ids out, so the snapshot and the history make profiles the same way.
"""


def merge_alike(picked, max_differences):
    """Lists of user ids whose picks differ in at most N groups.

    :param picked: ``{user_id: set(group_ids)}``
    Identical picks always go together. Then the two closest lists are
    joined, again and again, while the two most different people of the
    joined list are still within N. Biggest list first.
    """
    by_pick = {}
    for uid in sorted(picked):
        by_pick.setdefault(frozenset(picked[uid]), []).append(uid)
    picks = list(by_pick)
    members = {index: by_pick[pick] for index, pick in enumerate(picks)}
    apart = {}
    for left in range(len(picks)):
        for right in range(left + 1, len(picks)):
            apart[(left, right)] = len(picks[left] ^ picks[right])
    limit = max(int(max_differences or 0), 0)
    while apart:
        (left, right), distance = min(
            apart.items(), key=lambda item: (item[1], item[0]),
        )
        if distance > limit:
            break
        del apart[(left, right)]
        members[left] = members[left] + members.pop(right)
        for other in members:
            if other == left:
                continue
            gone = apart.pop((min(right, other), max(right, other)))
            kept = (min(left, other), max(left, other))
            apart[kept] = max(apart[kept], gone)
    return sorted(
        (sorted(uids) for uids in members.values()),
        key=lambda uids: (-len(uids), uids[0]),
    )


def closest(pick, candidates):
    """Key of the candidate set nearest to ``pick`` (fewest groups apart).

    :param candidates: ``{key: set(group_ids)}``. Ties go to the smaller key.
    """
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda key: (len(pick ^ candidates[key]), key),
    )
