# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""What Odoo holds now, as a dict that names everything in text.

The history keeps it right before a map is put in force. A map can be made
from it. Everything goes by name, never by database id, so it still reads
after a group or a person is gone:

- a group a module brings, by its XML id (``"sales_team.group_sale_manager"``);
- a group made by hand, by its English name (``{"custom": "Sales light"}``);
- a person, by login.

The envelope says what it is (``what``) and carries no version: a reader
takes what it knows and leaves the rest.
"""

from odoo import _, fields

from odoo.addons.pns_base.utils.compat import (
    GROUP_CATEGORY_FIELD,
    USER_GROUPS_FIELD,
)

WHAT_HISTORY = 'acl.history'
PERMS = ('perm_read', 'perm_write', 'perm_create', 'perm_unlink')
_NOT_MODULES = ('__export__', '__import__')


def forget(env):
    """Write what is pending, then read everything again from the
    database. A member made through its profile does not show in the map's
    members held in memory (Odoo 14 to 20): before the map is read to write
    Odoo, it is read afresh."""
    if hasattr(env, 'invalidate_all'):
        env.invalidate_all()
    else:
        env['base'].flush()
        env['base'].invalidate_cache()


def rule_eval_context(env):
    """What a record rule's domain can name (``user``, ``company_ids``…).

    Odoo 14 to 19 give it on ``ir.rule``; Odoo 20 on ``ir.access``, and the
    ``ir.rule`` pns_base keeps there is only a table. If neither gives it,
    the same names Odoo has always given."""
    for model in ('ir.rule', 'ir.access'):
        if model in env:
            maker = getattr(env[model], '_eval_context', None)
            if callable(maker):
                return maker()
    import time
    return {
        'user': env.user.with_context({}),
        'time': time,
        'company_ids': env.companies.ids,
        'company_id': env.company.id,
    }


def rules_now(env):
    """Make the rules just written count in this same transaction.

    Odoo 20 keeps record rules in ``ir.access``; pns_base rebuilds those
    rows from ``ir.rule`` just before the commit. ``cr.flush()`` runs that
    step now, as the commit would. Below 20 a rule counts as soon as it is
    written, and running the pre-commit steps early changes nothing."""
    flush = getattr(env.cr, 'flush', None)
    if callable(flush):
        flush()


def tell_other_workers(env):
    """When this cursor commits, tell the other workers to drop their
    access caches. Odoo 20 does it on every commit by itself."""
    signal = getattr(env.registry, 'signal_changes', None)
    if callable(signal):
        env.cr.postcommit.add(signal)


def module_xmlids(env, model, ids):
    """``{res_id: 'module.name'}`` for the records a module brings."""
    if not ids:
        return {}
    rows = env['ir.model.data'].sudo().search([
        ('model', '=', model),
        ('res_id', 'in', list(ids)),
        ('module', 'not in', _NOT_MODULES),
    ], order='id')
    out = {}
    for row in rows:
        out.setdefault(row.res_id, '%s.%s' % (row.module, row.name))
    return out


def english_name(group):
    return group.with_context(lang='en_US').name


class GroupRefs:
    """Group → text reference, for one read of the instance."""

    def __init__(self, env):
        self.env = env(su=True)
        Group = self.env['res.groups'].with_context(active_test=False)
        self.xmlids = module_xmlids(self.env, 'res.groups', Group.search([]).ids)

    def is_handmade(self, group):
        return group.id not in self.xmlids

    def ref(self, group):
        if group.id in self.xmlids:
            return self.xmlids[group.id]
        return {'custom': english_name(group)}

    def refs(self, groups):
        return [self.ref(group) for group in groups]


def ref_label(ref):
    """How a reference reads to a person."""
    if isinstance(ref, dict):
        return ref.get('custom') or ''
    return ref or ''


class GroupResolver:
    """Text reference → group of this instance. What is missing is kept."""

    def __init__(self, env):
        self.env = env(su=True)
        self.cache = {}
        self.missing = []

    def group(self, ref):
        key = repr(ref)
        if key in self.cache:
            return self.cache[key]
        Group = self.env['res.groups']
        found = Group
        if isinstance(ref, str):
            record = self.env.ref(ref, raise_if_not_found=False)
            if record and record._name == 'res.groups':
                found = record
        elif isinstance(ref, dict) and ref.get('custom'):
            found = find_handmade(self.env, ref['custom'])
        if not found and ref_label(ref) not in self.missing:
            self.missing.append(ref_label(ref))
        self.cache[key] = found
        return found

    def groups(self, refs):
        out = self.env['res.groups']
        for ref in refs or ():
            out |= self.group(ref)
        return out


def find_handmade(env, name):
    """The group made by hand with that English name; a module's namesake does
    not count."""
    found = env['res.groups'].sudo().with_context(
        lang='en_US', active_test=False,
    ).search([('name', '=', name)])
    known = module_xmlids(env, 'res.groups', found.ids)
    return found.filtered(lambda g: g.id not in known)[:1]


# ── Read the instance ───────────────────────────────────────────────────────


def capture(env):
    """Everything about permissions this instance holds now, as a dict."""
    env = env(su=True)
    refs = GroupRefs(env)
    Users = env['res.users']
    Group = env['res.groups'].with_context(active_test=False)
    people = []
    for user in Users.with_context(active_test=False).search(
        [('share', '=', False)], order='login',
    ):
        held = Users._acl_groups_closure(user[USER_GROUPS_FIELD].ids)
        picks = Group.browse(sorted(Users._acl_groups_choices(held)))
        people.append({
            'login': user.login,
            'name': user.name,
            'active': user.active,
            'exempt': user._acl_exempt_code() or '',
            'groups': refs.refs(picks),
            # By name: a company has no technical id another database knows.
            'companies': sorted(user.company_ids.mapped('name')),
        })
    handmade = []
    for group in Group.search([], order='id'):
        if not refs.is_handmade(group):
            continue
        entry = {
            'key': english_name(group),
            'comment': group.comment or '',
            'implied': refs.refs(group.implied_ids),
        }
        category = group[GROUP_CATEGORY_FIELD] if GROUP_CATEGORY_FIELD in group._fields else False
        if category:
            entry['category'] = module_xmlids(
                env, category._name, [category.id],
            ).get(category.id)
        if 'menu_access' in group._fields:
            menus = module_xmlids(env, 'ir.ui.menu', group.menu_access.ids)
            entry['menus'] = sorted(menus.values())
        handmade.append(entry)
    return {
        'what': WHAT_HISTORY,
        'database': env.cr.dbname,
        'taken_at': fields.Datetime.to_string(fields.Datetime.now()),
        'users': people,
        'groups': handmade,
        'access': _access_rows(env, refs),
        'rules': _rules(env, refs),
        # Safeguards by code: their rules are theirs, not made by hand.
        'safeguards': sorted(
            env['acl.safeguard'].search([('enabled', '=', True)]).mapped('code'),
        ) if 'acl.safeguard' in env else [],
        # Confidential accounts by code: their rules are theirs too.
        'confidential_accounts': env['acl.confidential.account']._held_codes()
        if 'acl.confidential.account' in env else [],
        # Confidential contacts by id, with what says who they are elsewhere.
        'confidential_partners': [
            {'id': partner.id, 'name': partner.name or '',
             'vat': partner.vat or '', 'ref': partner.ref or ''}
            for partner in env['res.partner'].with_context(active_test=False).browse(
                env['acl.confidential.partner']._held_ids(),
            ).exists()
        ] if 'acl.confidential.partner' in env else [],
    }


def _access_rows(env, refs):
    Access = env['ir.model.access'].with_context(active_test=False)
    rows = Access.search([], order='id')
    xmlids = module_xmlids(env, 'ir.model.access', rows.ids)
    out = []
    for row in rows:
        entry = {
            'xmlid': xmlids.get(row.id),
            'name': row.name,
            'model': row.model_id.model,
            'group': refs.ref(row.group_id) if row.group_id else None,
            'active': row.active,
        }
        entry.update({perm: bool(row[perm]) for perm in PERMS})
        out.append(entry)
    return out


def _rules(env, refs):
    Rule = env['ir.rule'].with_context(active_test=False)
    rules = Rule.search([], order='id')
    if 'acl.safeguard' in env:
        rules -= env['acl.safeguard'].search([]).mapped('rule_ids')
    if 'acl.confidential.account' in env:
        rules -= env['acl.confidential.account']._rules()
    if 'acl.confidential.partner' in env:
        rules -= env['acl.confidential.partner']._rules()
    # A profile per company: its rules are the map's too.
    from . import company_rules
    rules -= company_rules.rules(env)
    xmlids = module_xmlids(env, 'ir.rule', rules.ids)
    out = []
    for rule in rules:
        entry = {
            'xmlid': xmlids.get(rule.id),
            'name': rule.name or '',
            'model': rule.model_id.model,
            'domain_force': rule.domain_force or '',
            'groups': refs.refs(rule.groups),
            'active': rule.active,
        }
        entry.update({perm: bool(rule[perm]) for perm in PERMS})
        out.append(entry)
    return out


# ── Use a state ─────────────────────────────────────────────────────────────


def picks_by_user(env, state, resolver):
    """``({user_id: set(group ids)}, warnings)`` for the people of ``state``
    who are internal users here and not exempt now."""
    Users = env['res.users'].sudo()
    picks = {}
    warnings = []
    for entry in state.get('users') or ():
        login = entry.get('login')
        if not login or entry.get('exempt'):
            continue
        user = Users.search([('login', '=', login), ('share', '=', False)], limit=1)
        if not user:
            warnings.append(_('Nobody logs in as %s in this instance') % login)
            continue
        if user._acl_is_exempt():
            continue
        picks[user.id] = set(resolver.groups(entry.get('groups')).ids)
    return picks, warnings


def companies_by_user(env, state):
    """``({user_id: set(company ids)}, warnings)`` for the people of
    ``state``, by company name. An old record without companies, or a person
    none of whose companies is here, gets nothing: they keep theirs."""
    Users = env['res.users'].sudo()
    Company = env['res.company'].sudo()
    found = {}
    out = {}
    warnings = []
    for entry in state.get('users') or ():
        names = entry.get('companies') or ()
        login = entry.get('login')
        if not names or not login or entry.get('exempt'):
            continue
        user = Users.search([('login', '=', login), ('share', '=', False)], limit=1)
        if not user:
            continue
        ids = set()
        for name in names:
            if name not in found:
                found[name] = Company.search([('name', '=', name)], limit=1).id
            if found[name]:
                ids.add(found[name])
            else:
                warnings.append(_('No company is called %s in this instance') % name)
        if ids:
            out[user.id] = ids
    return out, sorted(set(warnings))


def missing_handmade(env, state):
    """Names of the groups made by hand that people held in ``state`` and that
    this instance no longer has."""
    used = set()
    for entry in state.get('users') or ():
        for ref in entry.get('groups') or ():
            if isinstance(ref, dict) and ref.get('custom'):
                used.add(ref['custom'])
    defined = {entry.get('key') for entry in state.get('groups') or ()}
    return sorted(
        name for name in used
        if name in defined and not find_handmade(env, name)
    )


def recreate_handmade(env, names, state):
    """Make again, as they were in ``state``, the hand-made groups named, with
    their hand-made access rows and rules. Nobody is put in them.

    Returns ``(created_names, warnings)``.
    """
    env = env(su=True)
    names = set(names or ())
    entries = [e for e in state.get('groups') or () if e.get('key') in names]
    created = []
    warnings = []
    made = {}
    Group = env['res.groups'].with_context(lang='en_US')
    for entry in entries:
        vals = {'name': entry['key'], 'comment': entry.get('comment') or False}
        category = entry.get('category')
        if category and GROUP_CATEGORY_FIELD in Group._fields:
            record = env.ref(category, raise_if_not_found=False)
            if record:
                vals[GROUP_CATEGORY_FIELD] = record.id
        made[entry['key']] = Group.create(vals)
        created.append(_('Group "%s"') % entry['key'])
    resolver = GroupResolver(env)
    for entry in entries:
        group = made[entry['key']]
        implied = resolver.groups(entry.get('implied'))
        if implied:
            group.write({'implied_ids': [(4, gid) for gid in implied.ids]})
        if 'menu_access' in group._fields:
            menus = env['ir.ui.menu']
            for xmlid in entry.get('menus') or ():
                menu = env.ref(xmlid, raise_if_not_found=False)
                if menu and menu._name == 'ir.ui.menu':
                    menus |= menu
            if menus:
                group.write({'menu_access': [(4, mid) for mid in menus.ids]})
    for row in state.get('access') or ():
        ref = row.get('group')
        if row.get('xmlid') or not isinstance(ref, dict) or ref.get('custom') not in made:
            continue
        model = env['ir.model'].search([('model', '=', row.get('model'))], limit=1)
        if not model:
            warnings.append(_('Access "%(name)s": model %(model)s is not installed') % {
                'name': row.get('name'), 'model': row.get('model'),
            })
            continue
        vals = {
            'name': row.get('name') or '',
            'model_id': model.id,
            'group_id': made[ref['custom']].id,
            'active': row.get('active', True),
        }
        vals.update({perm: bool(row.get(perm)) for perm in PERMS})
        env['ir.model.access'].create(vals)
        created.append(_('Access "%s"') % vals['name'])
    for row in state.get('rules') or ():
        refs = row.get('groups') or []
        mine = [r for r in refs if isinstance(r, dict) and r.get('custom') in made]
        if row.get('xmlid') or not mine:
            continue
        model = env['ir.model'].search([('model', '=', row.get('model'))], limit=1)
        if not model:
            warnings.append(_('Rule "%(name)s": model %(model)s is not installed') % {
                'name': row.get('name'), 'model': row.get('model'),
            })
            continue
        groups = resolver.groups(refs)
        vals = {
            'name': row.get('name') or False,
            'model_id': model.id,
            'domain_force': row.get('domain_force') or False,
            'groups': [(6, 0, groups.ids)],
            'active': row.get('active', True),
        }
        vals.update({perm: bool(row.get(perm)) for perm in PERMS})
        env['ir.rule'].create(vals)
        created.append(_('Rule "%s"') % (vals['name'] or ''))
    return created, warnings
