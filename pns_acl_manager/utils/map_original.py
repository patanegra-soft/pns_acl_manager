# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""The original of a map: what it held the last time it was settled.

A map is edited in place: moving a card is saved at once and waits there.
Its original is kept beside it, whole, so that what changed since is read by
comparing the two (no list of changes to keep in step) and can be undone.

It goes by id, inside one database: renaming a group, a company or a person
changes nothing here. ``map_io`` is the one that travels. Names, colours and
descriptions of profiles are not permissions: they are kept only to make a
deleted profile again, never compared.
"""

from odoo import _

SELECTOR_FIELDS = ('active', 'block_master_ui', 'field_whitelist', 'domain_override')


def take(acl_map):
    """What the map holds now, as a dict that JSON keeps as it is."""
    acl_map.ensure_one()
    acl_map = acl_map.sudo()
    # A selector makes its own group: the selector is what is kept.
    selector_groups = acl_map.env['acl.selector']._selector_group_ids()
    return {
        # Only when on: an original kept before this existed reads the same.
        **({'strict': True} if acl_map.confidential_strict else {}),
        'profiles': [
            {
                'id': profile.id,
                'name': profile.name,
                'code': profile.code,
                'sequence': profile.sequence,
                'color': profile.color,
                'description': profile.description or False,
                'name_source': profile.name_source or 'person',
                'is_default': profile.is_default,
                'groups': sorted(
                    set(profile.profile_group_ids.mapped('group_id').ids) - selector_groups
                ),
                'selectors': [
                    dict(
                        {name: selector[name] for name in SELECTOR_FIELDS},
                        model_id=selector.model_id.id,
                    )
                    for selector in profile.with_context(active_test=False)
                    .selector_ids.sorted(lambda s: s.model_id.id)
                ],
                'members': [
                    {
                        'user_id': member.user_id.id,
                        'extras': sorted(member.extra_group_ids.ids),
                        'companies': sorted(member.company_ids.ids),
                    }
                    for member in profile.member_ids.sorted(lambda m: (m.user_id.id, m.id))
                ],
            }
            for profile in acl_map.profile_ids.sorted('id')
        ],
        'safeguards': sorted(acl_map.safeguard_ids.ids),
        'accounts': [
            {'code': row.code, 'note': row.note or False}
            for row in acl_map.confidential_account_ids.sorted('code')
        ],
        'partners': [
            {'partner_id': row.partner_id.id, 'note': row.note or False}
            for row in acl_map.confidential_partner_ids.sorted(lambda r: r.partner_id.id)
        ],
    }


def add_member(original, profile_id, user_id):
    """A person Odoo puts in a profile by itself (a new user) is no edit of
    the map: the original gets them too, so undoing never drops them."""
    for profile in original['profiles']:
        if profile['id'] == profile_id:
            profile['members'].append(
                {'user_id': user_id, 'extras': [], 'companies': []},
            )


def _alive(env, original):
    """The original without what is no longer in Odoo (a person deleted, a
    group of a module uninstalled): it cannot come back."""
    def ids(model, wanted):
        found = env[model].sudo().with_context(active_test=False)
        return set(found.browse(sorted(set(wanted))).exists().ids)

    profiles = original['profiles']
    members = [m for p in profiles for m in p['members']]
    users = ids('res.users', [m['user_id'] for m in members])
    groups = ids('res.groups', [
        g for p in profiles for g in p['groups']
    ] + [g for m in members for g in m['extras']])
    companies = ids('res.company', [c for m in members for c in m['companies']])
    models = ids('ir.model', [s['model_id'] for p in profiles for s in p['selectors']])
    safeguards = ids('acl.safeguard', original['safeguards'])
    partners = ids('res.partner', [row['partner_id'] for row in original['partners']])
    return {
        'strict': bool(original.get('strict')),
        'profiles': [
            dict(
                profile,
                groups=[g for g in profile['groups'] if g in groups],
                selectors=[s for s in profile['selectors'] if s['model_id'] in models],
                members=[
                    dict(
                        member,
                        extras=[g for g in member['extras'] if g in groups],
                        companies=[c for c in member['companies'] if c in companies],
                    )
                    for member in profile['members'] if member['user_id'] in users
                ],
            )
            for profile in profiles
        ],
        'safeguards': [s for s in original['safeguards'] if s in safeguards],
        'accounts': original['accounts'],
        'partners': [r for r in original['partners'] if r['partner_id'] in partners],
    }


# ── Say it ──────────────────────────────────────────────────────────────


def _people(state):
    """``{user_id: {profile_id: member}}``."""
    people = {}
    for profile in state['profiles']:
        for member in profile['members']:
            people.setdefault(member['user_id'], {})[profile['id']] = member
    return people


def changes(acl_map, original):
    """What undoing would do, one sentence each: profiles, then people, then
    safeguards and confidential information. Empty: the map is as it was."""
    env = acl_map.env
    now, before = take(acl_map), _alive(env, original)
    said = []
    now_profiles = {p['id']: p for p in now['profiles']}
    old_profiles = {p['id']: p for p in before['profiles']}
    # A profile is called as it is called now; one deleted, as it was.
    names = {pid: p['name'] for pid, p in old_profiles.items()}
    names.update({pid: p['name'] for pid, p in now_profiles.items()})

    def group_names(ids):
        return ', '.join(env['res.groups'].sudo().browse(sorted(ids)).mapped('full_name'))

    for pid, old in old_profiles.items():
        if pid not in now_profiles:
            said.append(_('Profile "%s" comes back, with its groups') % names[pid])
            continue
        new = now_profiles[pid]
        back = set(old['groups']) - set(new['groups'])
        gone = set(new['groups']) - set(old['groups'])
        if back:
            said.append(_('Profile "%(profile)s" gives again: %(groups)s') % {
                'profile': names[pid], 'groups': group_names(back),
            })
        if gone:
            said.append(_('Profile "%(profile)s" no longer gives: %(groups)s') % {
                'profile': names[pid], 'groups': group_names(gone),
            })
        if old['is_default'] and not new['is_default']:
            said.append(_('New users join profile "%s" again') % names[pid])
        elif new['is_default'] and not old['is_default']:
            said.append(_('New users no longer join profile "%s"') % names[pid])
        old_selectors = {s['model_id']: s for s in old['selectors']}
        new_selectors = {s['model_id']: s for s in new['selectors']}
        for model_id in sorted(set(old_selectors) | set(new_selectors)):
            if old_selectors.get(model_id) == new_selectors.get(model_id):
                continue
            if model_id not in new_selectors:
                text = _('Selector of %(model)s comes back to profile "%(profile)s"')
            elif model_id not in old_selectors:
                text = _('Selector of %(model)s leaves profile "%(profile)s"')
            else:
                text = _('Selector of %(model)s in profile "%(profile)s" goes back to how it was')
            said.append(text % {
                'model': env['ir.model'].sudo().browse(model_id).name,
                'profile': names[pid],
            })
    for pid in now_profiles:
        if pid not in old_profiles:
            said.append(_('Profile "%s" goes away: it was added') % names[pid])

    said += _people_changes(env, _people(now), _people(before), names, group_names)

    Safeguard = env['acl.safeguard'].sudo()
    for safeguard in Safeguard.browse(sorted(set(before['safeguards']) - set(now['safeguards']))):
        said.append(_('Safeguard "%s" is on again in the map') % safeguard.name)
    for safeguard in Safeguard.browse(sorted(set(now['safeguards']) - set(before['safeguards']))):
        said.append(_('Safeguard "%s" is off again in the map') % safeguard.name)

    if before['strict'] and not now.get('strict'):
        said.append(_('The map is strict with exempt users again'))
    elif now.get('strict') and not before['strict']:
        said.append(_('The map is no longer strict with exempt users'))

    old_codes = {row['code'] for row in before['accounts']}
    new_codes = {row['code'] for row in now['accounts']}
    listed = [(_('Account %s'), code, code in old_codes) for code in sorted(old_codes ^ new_codes)]
    old_partners = {row['partner_id'] for row in before['partners']}
    new_partners = {row['partner_id'] for row in now['partners']}
    listed += [
        (_('Contact %s'), partner.display_name, partner.id in old_partners)
        for partner in env['res.partner'].sudo().browse(sorted(old_partners ^ new_partners))
    ]
    for label, name, was in listed:
        text = _('%s is confidential again') if was else _('%s is no longer confidential')
        said.append(text % (label % name))
    return said


def _people_changes(env, now, before, names, group_names):
    said = []

    def where(places):
        return ' + '.join(sorted(names[pid] for pid in places))

    def extras(places):
        return {gid for member in places.values() for gid in member['extras']}

    def companies(places):
        return {pid: member['companies'] for pid, member in places.items()}

    users = env['res.users'].sudo().with_context(active_test=False).browse(
        sorted(set(now) | set(before)),
    )
    for user in users.sorted(lambda u: (u.name or '').lower()):
        new, old = now.get(user.id, {}), before.get(user.id, {})
        if new == old:
            continue
        if not old:
            said.append(_('%(user)s leaves the map: they were added to %(profile)s') % {
                'user': user.name, 'profile': where(new),
            })
            continue
        if not new:
            said.append(_('%(user)s comes back to the map, in %(profile)s') % {
                'user': user.name, 'profile': where(old),
            })
        elif set(new) != set(old):
            said.append(_('%(user)s goes back from %(now)s to %(before)s') % {
                'user': user.name, 'now': where(new), 'before': where(old),
            })
        back, gone = extras(old) - extras(new), extras(new) - extras(old)
        if back:
            said.append(_('%(user)s has these extra groups again: %(groups)s') % {
                'user': user.name, 'groups': group_names(back),
            })
        if gone:
            said.append(_('%(user)s no longer has these extra groups: %(groups)s') % {
                'user': user.name, 'groups': group_names(gone),
            })
        if set(new) == set(old) and companies(new) != companies(old):
            said.append(_('%(user)s works again in: %(companies)s') % {
                'user': user.name,
                'companies': '; '.join(
                    '%s: %s' % (names[pid], ', '.join(
                        env['res.company'].sudo().browse(ids).mapped('name'),
                    ) or _('as Odoo has them'))
                    for pid, ids in sorted(companies(old).items())
                ),
            })
        elif set(new) == set(old) and extras(new) == extras(old):
            # In several profiles: the same extras, in another of them.
            said.append(_('%s has their extra groups in the profile they were in') % user.name)
    return said


# ── Do it ───────────────────────────────────────────────────────────────


def restore(acl_map, original):
    """Make ``acl_map`` hold ``original``. Only what differs is written, so a
    profile that is still there stays the same record. ``original`` may be
    of another map (the history): then everything is made here.

    People go first and come last: at no point is somebody in two profiles.
    """
    acl_map.ensure_one()
    acl_map = acl_map.sudo()
    env = acl_map.env
    want = _alive(env, original)
    wanted = {p['id']: p for p in want['profiles']}
    people = {
        (p['id'], m['user_id']): (m['extras'], m['companies'])
        for p in want['profiles'] for m in p['members']
    }

    for member in acl_map.member_ids:
        key = (member.profile_id.id, member.user_id.id)
        held = (sorted(member.extra_group_ids.ids), sorted(member.company_ids.ids))
        if people.get(key) == held:
            del people[key]
        else:
            member.unlink()
    acl_map.profile_ids.filtered(lambda p: p.id not in wanted).unlink()

    kept = {profile.id: profile for profile in acl_map.profile_ids}
    for pid, profile in kept.items():
        if profile.is_default and not wanted[pid]['is_default']:
            profile.is_default = False
    Profile = env['acl.profile']
    for pid, entry in wanted.items():
        profile = kept.get(pid)
        if not profile:
            taken = set(acl_map.profile_ids.mapped('code'))
            profile = kept[pid] = Profile.create({
                'map_id': acl_map.id,
                'name': entry['name'],
                # Empty: made from the name, free in this map.
                'code': entry['code'] if entry['code'] not in taken else False,
                'sequence': entry['sequence'],
                'color': entry['color'],
                'description': entry['description'],
                'name_source': entry['name_source'],
            })
        _restore_groups(profile, entry)
        _restore_selectors(profile, entry)
    for pid, entry in wanted.items():
        if entry['is_default'] and not kept[pid].is_default:
            kept[pid].is_default = True

    Member = env['acl.profile.member']
    for (pid, user_id), (extras, companies) in people.items():
        Member.create({
            'profile_id': kept[pid].id,
            'user_id': user_id,
            'extra_group_ids': [(6, 0, extras)],
            'company_ids': [(6, 0, companies)],
        })

    acl_map.safeguard_ids = [(6, 0, want['safeguards'])]
    if acl_map.confidential_strict != want['strict']:
        acl_map.confidential_strict = want['strict']
    _restore_rows(acl_map, 'confidential_account_ids', 'code', want['accounts'],
                  lambda row: row.code)
    _restore_rows(acl_map, 'confidential_partner_ids', 'partner_id', want['partners'],
                  lambda row: row.partner_id.id)


def _restore_groups(profile, entry):
    selector_groups = profile.env['acl.selector']._selector_group_ids()
    want = set(entry['groups'])
    rows = profile.profile_group_ids.filtered(
        lambda row: row.group_id.id not in selector_groups)
    held = set(rows.mapped('group_id').ids)
    rows.filtered(lambda row: row.group_id.id not in want).unlink()
    for gid in sorted(want - held):
        profile.env['acl.profile.group'].create({'profile_id': profile.id, 'group_id': gid})


def _restore_selectors(profile, entry):
    want = {s['model_id']: s for s in entry['selectors']}
    held = {
        s.model_id.id: s
        for s in profile.with_context(active_test=False).selector_ids
    }
    for model_id, selector in held.items():
        if model_id not in want:
            selector.unlink()
            continue
        changed = {
            name: want[model_id][name] for name in SELECTOR_FIELDS
            if selector[name] != want[model_id][name]
        }
        if changed:
            selector.write(changed)
    for model_id, values in want.items():
        if model_id not in held:
            profile.env['acl.selector'].create(dict(values, profile_id=profile.id))


def _restore_rows(acl_map, field, key, want, key_of):
    """The rows of a confidential list: the missing ones made, the added
    ones taken out."""
    rows = acl_map[field]
    held = {key_of(row) for row in rows}
    keep = {row[key] for row in want}
    rows.filtered(lambda row: key_of(row) not in keep).unlink()
    for row in want:
        if row[key] not in held:
            rows.create(dict(row, map_id=acl_map.id))
