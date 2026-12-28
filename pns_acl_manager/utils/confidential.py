# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Confidential information: what a map hides from whoever lacks one key.

A map lists confidential accounts and confidential contacts. Putting it in
force writes rules for everybody: whoever does not hold *See confidential
information* does not read them. A rule for everybody, not for a group:
Odoo adds up the rules of groups, so a sales or purchase rule would open
them again. Each list keeps its rules under its own name and what Odoo holds
in a system parameter.

Which models get a rule is read from the fields installed, not listed here:
every stored model with a stored field that points at the account or the
contact. A module installed later brings its rule when Odoo starts again
(each list's ``_resync_if_drifted``), without anybody applying the map.
"""

import json
import zlib

GROUP_XMLID = 'pns_acl_manager.group_confidential'
OWN_MODULE = 'pns_acl_manager'
COMPANY_MODEL = 'res.company'

PERMS = {
    'perm_read': True, 'perm_write': True,
    'perm_create': True, 'perm_unlink': True,
}


def hidden_from_others(leaf, keep_empty=None):
    """What somebody without the key reads: everything but ``leaf``. Rows
    whose ``keep_empty`` field is empty stay (a negation in SQL would drop
    them too)."""
    shown = ['!'] + list(leaf)
    if keep_empty:
        shown = ['|', (keep_empty, '=', False)] + shown
    return shown


def _all_of(parts):
    return ['&'] * (len(parts) - 1) + [term for part in parts for term in part]


def _any_of(parts):
    return ['|'] * (len(parts) - 1) + [term for part in parts for term in part]


def rule_domain(shown):
    """The rule's ``domain_force``: all for the key, ``shown`` for the rest."""
    return '[] if user.has_group(%r) else %r' % (GROUP_XMLID, shown)


def plan(env, comodel, self_path, suffix='', through=()):
    """``[(model, legs)]``: the models that hold ``comodel``, each with the
    ``(path, field whose empty rows stay)`` legs that reach it.

    - ``comodel`` itself, by ``self_path``.
    - Every other stored model with a stored many2one or many2many to
      ``comodel``: the field, plus ``suffix`` (``.code`` for an account).
      Wizards, abstract models, the link a model inherits by (a user's
      contact) and this module's own lists are left out.
    - ``through``: ``(model, path)`` reaching it through other records, which
      a field cannot say (an entry through its lines).
    """
    if comodel not in env:
        return []
    found = {comodel: [(self_path, None)]}
    for model_name in sorted(env.registry.models):
        if model_name == comodel:
            continue
        Model = env[model_name]
        if (Model._abstract or Model._transient
                or Model._original_module == OWN_MODULE):
            continue
        delegates = set(Model._inherits.values())
        for name, field in Model._fields.items():
            if (field.type in ('many2one', 'many2many')
                    and field.comodel_name == comodel
                    and field.store and name not in delegates):
                keep = name if field.type == 'many2one' else None
                found.setdefault(model_name, []).append((name + suffix, keep))
    for model_name, path in through:
        if model_name in env and path.split('.')[0] in env[model_name]._fields:
            found.setdefault(model_name, []).append((path, None))
    return [(name, sorted(set(legs))) for name, legs in sorted(found.items())]


def shown_domain(legs, values, leaf_for):
    """What somebody without the key reads of one model."""
    return _all_of([
        hidden_from_others(leaf_for(path, values), keep) for path, keep in legs
    ])


def hidden_domain(legs, values, leaf_for):
    """The rows of one model the rule hides."""
    return _any_of([leaf_for(path, values) for path, _keep in legs])


def rule_name(prefix, model_name):
    return '%s: %s' % (prefix, model_name)


def expected(prefix, targets, values, leaf_for):
    """``{rule name: (model, domain_force)}`` Odoo should hold for
    ``values``. The company gets none: no list may hide one
    (``hidden_companies``), and Odoo reads it all the time."""
    if not values:
        return {}
    return {
        rule_name(prefix, model_name): (
            model_name, rule_domain(shown_domain(legs, values, leaf_for)),
        )
        for model_name, legs in targets if model_name != COMPANY_MODEL
    }


def rules(env, prefix):
    return env['ir.rule'].sudo().with_context(active_test=False).search(
        [('name', '=like', prefix + ':%')],
    )


def held(env, param):
    """What Odoo holds now, as kept in ``param``."""
    raw = env['ir.config_parameter'].sudo().get_param(param) or '[]'
    try:
        values = json.loads(raw)
    except ValueError:
        return []
    return values if isinstance(values, list) else []


def _wanted(env, prefix, targets, values, leaf_for):
    if not env.ref(GROUP_XMLID, raise_if_not_found=False):
        return {}
    return expected(prefix, targets, values, leaf_for)


def write_rules(env, prefix, param, targets, values, leaf_for):
    """Replace the rules under ``prefix`` with one per target for ``values``
    (none: no rule), and keep ``values`` in ``param``.

    :param leaf_for: ``(path, values) -> domain`` of what is hidden.
    """
    rules(env, prefix).unlink()
    Rule = env['ir.rule'].sudo()
    Model = env['ir.model'].sudo()
    for name, (model_name, domain) in _wanted(env, prefix, targets, values, leaf_for).items():
        Rule.create(dict(
            PERMS,
            name=name,
            model_id=Model.search([('model', '=', model_name)], limit=1).id,
            domain_force=domain,
        ))
    env['ir.config_parameter'].sudo().set_param(param, json.dumps(values))


def in_place(env, prefix, targets, values, leaf_for):
    """Odoo holds exactly the rules ``values`` asks for on the models
    installed now: same names, same filters, active, for everything."""
    want = {
        name: domain
        for name, (_model, domain) in _wanted(env, prefix, targets, values, leaf_for).items()
    }
    found = rules(env, prefix)
    have = {
        rule.name: rule.domain_force for rule in found
        if rule.active and all(rule[perm] for perm in PERMS)
    }
    return have == want and len(found) == len(want)


def hidden_counts(env, targets, values, leaf_for):
    """``[(model, rows hidden)]`` for ``values``, most first; models where
    nothing is hidden are left out. A model that cannot be counted (a view
    whose table is gone) is skipped."""
    counts = []
    if not values:
        return counts
    for model_name, legs in targets:
        if model_name == COMPANY_MODEL:
            continue
        Model = env[model_name].sudo().with_context(active_test=False)
        # Only reads: a failed count rolls back without clearing the cache
        # of the map being put in force.
        try:
            with env.cr.savepoint(flush=False):
                count = Model.search_count(hidden_domain(legs, values, leaf_for))
        except Exception:
            continue
        if count:
            counts.append((model_name, count))
    return sorted(counts, key=lambda item: (-item[1], item[0]))


def hidden_companies(env, targets, values, leaf_for):
    """The companies of this database the rules would hide: none may be."""
    Company = env[COMPANY_MODEL].sudo().with_context(active_test=False)
    for model_name, legs in targets:
        if model_name == COMPANY_MODEL and values:
            return Company.search(hidden_domain(legs, values, leaf_for))
    return Company.browse()


def try_lock(env, prefix):
    """One worker rewrites; the others leave it."""
    env.cr.execute(
        'SELECT pg_try_advisory_xact_lock(%s)',
        (zlib.crc32(prefix.encode('utf-8')) & 0x7FFFFFFF,),
    )
    return env.cr.fetchone()[0]
