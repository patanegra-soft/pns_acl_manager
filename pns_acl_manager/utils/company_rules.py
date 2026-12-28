# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""A profile per company: the rules that narrow it.

A person may sit in several profiles of one map, each for some of their
companies (``acl.profile.member.company_ids``): Sales in North, Accounting
in South. Odoo gives groups to the person, not to the person in a company,
so they hold the groups of every profile. Putting the map in force writes
one rule for everybody per model that a profile opens in some of the
person's companies only. There, for that operation, the person reaches the
rows of the companies of the profiles that open it, and the rows without a
company. What every internal user has opens a model everywhere.

Only a model with a stored ``company_id`` can be narrowed: what companies
share (contacts, products) is not split. Menus follow groups, so they show
in every company.

The rules are written from what the map left when it was put in force
(``acl.map.applied_split``), never from a map edited since. A module
installed later changes which groups open a model: the rules follow when
Odoo starts.
"""

import zlib

PREFIX = 'ACL Companies'
OWN_MODULE = 'pns_acl_manager'
PERMS = ('perm_read', 'perm_write', 'perm_create', 'perm_unlink')
# The letters of an ``ir.access`` operation (Odoo 20).
LETTERS = {'perm_read': 'r', 'perm_write': 'u', 'perm_create': 'c', 'perm_unlink': 'd'}


def _add(out, model, perm, group_id):
    slot = out.setdefault(model, {})
    if not group_id:
        # A row without a group opens it to everybody.
        slot[perm] = None
    elif slot.get(perm, set()) is not None:
        slot.setdefault(perm, set()).add(group_id)


def openers(env):
    """``{model: {perm: set(group ids)}}`` from the access rows installed;
    ``None`` for a perm a row without group opens to everybody."""
    out = {}
    if 'ir.access' in env:
        Access = env['ir.access'].sudo()
        # Odoo 20: pns_base mirrors the old access rows and rules into
        # ir.access (``pns_legacy``). The old rows are read below; a mirror
        # of a rule (ours too) would read as a row for everybody.
        domain = [('pns_legacy', '=', False)] if 'pns_legacy' in Access._fields else []
        for row in Access.search(domain):
            for perm, letter in LETTERS.items():
                if letter in (row.operation or ''):
                    _add(out, row.model_id.model, perm, row.group_id.id)
    if 'ir.model.access' in env:
        for row in env['ir.model.access'].sudo().search([]):
            for perm in PERMS:
                if row[perm]:
                    _add(out, row.model_id.model, perm, row.group_id.id)
    return out


def narrowable(env, model_name):
    """A stored model of somebody else's with a stored ``company_id``."""
    if model_name not in env:
        return False
    Model = env[model_name]
    if Model._abstract or Model._transient or Model._original_module == OWN_MODULE:
        return False
    field = Model._fields.get('company_id')
    return bool(
        field and field.type == 'many2one' and field.comodel_name == 'res.company'
        and field.store
    )


def domain(narrowed):
    """The rule's ``domain_force`` for ``{user id: company ids}``: those
    people reach the rows of their companies and the rows without one;
    everybody else, all of it."""
    by_companies = {}
    for uid, cids in narrowed.items():
        by_companies.setdefault(tuple(sorted(cids)), []).append(uid)
    expr = '[]'
    for cids, uids in sorted(by_companies.items(), reverse=True):
        expr = (
            "['|', ('company_id', '=', False), ('company_id', 'in', %r)] "
            "if user.id in %r else %s"
        ) % (list(cids), sorted(uids), expr)
    return expr


def wanted(env, split, floor, opened=None):
    """``{rule name: (model, perms, domain_force)}`` for ``split``.

    :param split: ``{user id: [(company ids, group ids)]}``, one pair per
        profile of a person in several; group ids with what they imply.
    :param floor: group ids every internal user holds: they open a model in
        every company.
    :param opened: ``openers(env)``, read when not given.
    """
    if not split:
        return {}
    if opened is None:
        opened = openers(env)
    out = {}
    for model_name in sorted(opened):
        if not narrowable(env, model_name):
            continue
        by_perm = {}
        for perm in PERMS:
            groups = opened[model_name].get(perm)
            if not groups or groups & floor:
                continue
            narrowed = {}
            for uid, parts in split.items():
                every = set().union(*(set(cids) for cids, _gids in parts))
                allowed = set().union(*(
                    set(cids) for cids, gids in parts if set(gids) & groups
                ))
                # Empty: no profile of theirs opens it (a group the map does
                # not manage may): not narrowed here.
                if allowed and allowed != every:
                    narrowed[uid] = tuple(sorted(allowed))
            if narrowed:
                by_perm[perm] = narrowed
        same = {}
        for perm, narrowed in by_perm.items():
            same.setdefault(tuple(sorted(narrowed.items())), []).append(perm)
        for key, perms in same.items():
            name = '%s: %s' % (PREFIX, model_name)
            if len(same) > 1:
                name += ' (%s)' % ', '.join(perm[5:] for perm in perms)
            out[name] = (model_name, tuple(perms), domain(dict(key)))
    return out


def rules(env):
    return env['ir.rule'].sudo().with_context(active_test=False).search(
        [('name', '=like', PREFIX + ':%')],
    )


def write(env, split, floor):
    """Replace the rules with those ``split`` asks for. Returns how many
    models they narrow."""
    rules(env).unlink()
    Rule = env['ir.rule'].sudo()
    Model = env['ir.model'].sudo()
    want = wanted(env, split, floor)
    for name, (model_name, perms, domain_force) in want.items():
        vals = {perm: perm in perms for perm in PERMS}
        vals.update({
            'name': name,
            'model_id': Model.search([('model', '=', model_name)], limit=1).id,
            'domain_force': domain_force,
        })
        Rule.create(vals)
    return len({model for model, _perms, _domain in want.values()})


def in_place(env, split, floor):
    """Odoo holds exactly the rules ``split`` asks for, on the models and
    access rows installed now."""
    want = {
        name: (domain_force, frozenset(perms))
        for name, (_model, perms, domain_force) in wanted(env, split, floor).items()
    }
    found = rules(env)
    have = {
        rule.name: (rule.domain_force, frozenset(p for p in PERMS if rule[p]))
        for rule in found if rule.active
    }
    return have == want and len(found) == len(want)


def try_lock(env):
    """One worker rewrites; the others leave it."""
    env.cr.execute(
        'SELECT pg_try_advisory_xact_lock(%s)',
        (zlib.crc32(PREFIX.encode('utf-8')) & 0x7FFFFFFF,),
    )
    return env.cr.fetchone()[0]
