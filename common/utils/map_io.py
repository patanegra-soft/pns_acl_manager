# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""A permission map as JSON: try it on a test instance, take it to production.

What travels: the profiles, their groups and selectors, their people (by
login), each person's extra groups and the companies they work in (by
name). A group a module brings goes by its XML
id; one made by hand, by its name. Nothing made by hand travels as such:
groups, access rows and rules are the instance's, made in Odoo as always.

Importing makes a new map that is not in force and writes nothing else.
What cannot be found here is left out and said.

A history file (``what: acl.history``) imports too: it makes a map from
what Odoo held then, the way a snapshot does, and another one from the map
put in force then, when the file has it. It never becomes history.

The restrictions (safeguards, confidential accounts and contacts) also travel
alone (``what: acl.restrictions``), onto a map that is here. Any of the three
files gives them; the profiles of that map are not touched.
"""

import json

from odoo import _
from odoo.exceptions import UserError, ValidationError

from odoo.addons.pns_base.utils.compat import binary_bytes

from ..models import acl_confidential_account as confidential
from . import acl_state, map_original

WHAT_MAP = 'acl.map'
WHAT_RESTRICTIONS = 'acl.restrictions'
RESTRICTIONS = ('safeguards', 'confidential_accounts', 'confidential_partners')
STARTING_DIFFERENCES = 8


def _name_source(entry):
    """Who wrote the name, as the file says; without it, a person."""
    from ..models.acl_profile import NAME_SOURCES
    source = entry.get('name_source')
    return {'name_source': source if source in dict(NAME_SOURCES) else 'person'}


def _description(entry):
    """The description; a file from 3.0.57 or before may bring it in a key
    called function."""
    return entry.get('description') or entry.get('function') or False


def load(content):
    """The dict of a JSON file, as a binary field reads on this Odoo."""
    try:
        return json.loads(binary_bytes(content).decode('utf-8'))
    except (ValueError, UnicodeDecodeError) as exc:
        raise UserError(_('The file is not JSON: %s') % exc) from exc


def export_map(acl_map):
    """The map as a dict."""
    acl_map.ensure_one()
    env = acl_map.env
    refs = acl_state.GroupRefs(env)
    selector_groups = env['acl.selector']._selector_group_ids()

    def group_refs(groups):
        return [refs.ref(g) for g in groups if g.id not in selector_groups]

    profiles = []
    for profile in acl_map.sudo().profile_ids:
        profiles.append({
            'code': profile.code,
            'name': profile.name,
            'sequence': profile.sequence,
            'color': profile.color,
            'is_default': profile.is_default,
            'description': profile.description or '',
            'name_source': profile.name_source or 'person',
            'groups': group_refs(profile.group_ids),
            'selectors': [
                {
                    'model': selector.model_name,
                    'active': selector.active,
                    'block_master_ui': selector.block_master_ui,
                    'field_whitelist': selector.field_whitelist or '',
                    'domain_override': selector.domain_override or '',
                }
                for selector in profile.with_context(active_test=False).selector_ids
            ],
            'members': [
                {
                    'login': member.user_id.login,
                    'extras': group_refs(member.extra_group_ids),
                    # By name, as the history keeps them.
                    'companies': sorted(member.company_ids.mapped('name')),
                }
                for member in profile.member_ids
            ],
        })
    return {
        'what': WHAT_MAP,
        'map': {
            'name': acl_map.name,
            'description': acl_map.description or '',
            'confidential_strict': acl_map.confidential_strict,
        },
        'profiles': profiles,
        **_restrictions(acl_map),
    }


def _restrictions(acl_map):
    """What a map hides whatever the profiles: safeguards, confidential
    accounts and confidential contacts."""
    return {
        # Every safeguard, on or off in this map, so the reader sees both,
        # with all it is: a database that lacks one makes it from the file.
        'safeguards': [
            {
                'code': safeguard.code,
                'enabled': safeguard in acl_map.safeguard_ids,
                'name': safeguard.name or '',
                'description': safeguard.description or '',
                'factory': bool(safeguard.factory),
                'model': safeguard.model_name or '',
                'group': (safeguard._entry() or {}).get('group') or '',
                'except': safeguard._except_list(),
                'domain': safeguard.domain or '',
            }
            for safeguard in acl_map.env['acl.safeguard'].search([]).sorted('code')
        ],
        # The accounts each code covers here go along for the reader;
        # importing takes the code and the note.
        'confidential_accounts': [
            {
                'code': row.code,
                'note': row.note or '',
                'accounts': [
                    '%s %s' % (account.code, account.name)
                    for account in row._accounts()
                ],
            }
            for row in acl_map.confidential_account_ids.sorted('code')
        ],
        # A contact has no technical id: its name, tax id and reference say
        # who it is in another database.
        'confidential_partners': [
            row._entry() for row in acl_map.confidential_partner_ids
        ],
    }


def export_restrictions(acl_map):
    """Only the restrictions of the map: no profile, group nor person."""
    acl_map.ensure_one()
    return {
        'what': WHAT_RESTRICTIONS,
        'map': {'name': acl_map.name},
        **_restrictions(acl_map),
    }


class Importer:
    """Read one file into a new map, or its restrictions onto a map that is
    here. Collects what it made and what it left."""

    def __init__(self, env):
        self.env = env
        # Onto a map with restrictions: take out what the file does not say.
        self.replace = False
        self.acl_map = env['acl.map']
        self.created = []
        self.skipped = []
        self.warnings = []
        self.resolver = acl_state.GroupResolver(env)

    def run(self, data):
        what = data.get('what') if isinstance(data, dict) else None
        if what == WHAT_MAP:
            self._map(data)
        elif what == acl_state.WHAT_HISTORY:
            self._history(data)
        elif what == WHAT_RESTRICTIONS:
            raise UserError(_(
                'This file has restrictions only, no profiles. Open the map '
                'that gets them: Tools, Import restrictions.'
            ))
        else:
            raise UserError(_(
                'This file is neither a permission map nor a history record.'
            ))
        for name in self.resolver.missing:
            self.warnings.append(
                _('Group %s is not in this instance; it was left out') % name,
            )
        return self

    def _new_map(self, name, description):
        Map = self.env['acl.map'].with_context(acl_event=True)
        name = (name or '').strip() or Map._default_name()
        if Map.search_count([('name', '=', name)]):
            name = _('%s (imported)') % name
        self.acl_map = Map.create({'name': name, 'description': description or False})
        self.created.append(_('Map "%s"') % name)

    def _map(self, data):
        head = data.get('map') or {}
        self._new_map(head.get('name'), head.get('description'))
        self.acl_map.confidential_strict = bool(head.get('confidential_strict'))
        for entry in data.get('profiles') or ():
            self._profile(entry)
        self._safeguards(data.get('safeguards'))
        self._confidential(data.get('confidential_accounts'))
        self._confidential_partners(data.get('confidential_partners'))

    def _confidential_partners(self, entries):
        """``{name, vat, ref, note}`` as exported, or a name. Found by tax
        id, then reference, then exact name; one not found, or found twice,
        is left out and told."""
        Confidential = self.env['acl.confidential.partner']
        rows = self.acl_map.confidential_partner_ids
        listed = set(rows.mapped('partner_id').ids)
        seen = set()
        for entry in entries or ():
            partner, why = Confidential._find(entry)
            label = (entry.get('name') if isinstance(entry, dict) else entry) or '?'
            if not partner:
                self.skipped.append(_('Confidential contact %s') % label)
                self.warnings.append(_('Confidential contact %(name)s: %(why)s') % {
                    'name': label, 'why': why,
                })
                continue
            if partner.id in seen:
                continue
            seen.add(partner.id)
            if partner.id in listed:
                continue
            note = entry.get('note') if isinstance(entry, dict) else None
            try:
                with self.env.cr.savepoint():
                    Confidential.create({
                        'map_id': self.acl_map.id,
                        'partner_id': partner.id,
                        'note': note if isinstance(note, str) and note else False,
                    })
            except ValidationError as error:
                self.skipped.append(_('Confidential contact %s') % label)
                self.warnings.append(str(error.args[0] if error.args else error))
        if self.replace:
            rows.filtered(lambda row: row.partner_id.id not in seen).unlink()

    def _confidential(self, entries):
        """Codes, or ``{code, note, ...}`` as exported. A code that is not
        one is left out and told; one that covers no account here is kept
        and told: the account may come later."""
        Confidential = self.env['acl.confidential.account']
        has_accounts = confidential.ACCOUNT_MODEL in self.env
        if entries and not has_accounts:
            self.warnings.append(_(
                'Accounting is not installed here: the confidential accounts '
                'are kept on the map but write no rule.'
            ))
        rows = self.acl_map.confidential_account_ids
        listed = set(rows.mapped('code'))
        seen = set()
        for entry in entries or ():
            if isinstance(entry, dict):
                code, note = entry.get('code'), entry.get('note')
            else:
                code, note = entry, None
            code = code.strip() if isinstance(code, str) else ''
            if not code or code in seen:
                continue
            if not confidential.CODE_FORMAT.match(code):
                self.skipped.append(_('Confidential account %s') % code)
                self.warnings.append(
                    _('%s is not an account code; it was left out') % code,
                )
                continue
            seen.add(code)
            if code in listed:
                continue
            row = Confidential.create({
                'map_id': self.acl_map.id,
                'code': code,
                'note': note if isinstance(note, str) and note else False,
            })
            if has_accounts and not row.account_count:
                self.warnings.append(
                    _('No account of this instance starts with %s') % code,
                )
        if self.replace:
            rows.filtered(lambda row: row.code not in seen).unlink()

    def _safeguards(self, entries):
        """Codes, or ``{code, enabled, domain, ...}`` as exported. A code alone,
        or an entry without ``enabled`` (older files), is on. A safeguard this
        database has keeps its own rule; a file that filters otherwise is
        told, not used. One it lacks is made from the file when the file
        says its model, group and filter."""
        said = {}
        off = {}
        full = {}
        for entry in entries or ():
            if isinstance(entry, dict) and isinstance(entry.get('code'), str):
                full[entry['code']] = entry
                if entry.get('enabled', True) is False:
                    off[entry['code']] = entry.get('domain')
                else:
                    said[entry['code']] = entry.get('domain')
            elif isinstance(entry, str):
                said[entry] = None
        Safeguard = self.env['acl.safeguard']
        _found, missing = Safeguard._by_codes(list(said) + list(off))
        for code in missing:
            self._safeguard_from_file(code, full.get(code))
        found, gone = Safeguard._by_codes(list(said))
        held = self.acl_map.safeguard_ids.browse() if self.replace else self.acl_map.safeguard_ids
        self.acl_map.safeguard_ids = [(6, 0, (held | found).ids)]
        known_off, _gone_off = Safeguard._by_codes(list(off))
        said.update(off)
        found |= known_off
        for code in gone:
            self.skipped.append(_('Safeguard %s') % code)
            self.warnings.append(_('Safeguard %s is not in this instance') % code)
        for safeguard in self.acl_map.safeguard_ids.filtered(lambda s: not s.available):
            self.warnings.append(_(
                'Safeguard %s needs a model or a group that is not installed '
                'here: it stays off.'
            ) % safeguard.code)
        for safeguard in found:
            domain = said.get(safeguard.code)
            if domain and domain != (safeguard.domain or ''):
                self.warnings.append(_(
                    'Safeguard %(code)s filters otherwise here: %(here)s '
                    '(the file says %(file)s). The rule of this instance is '
                    'the one used.'
                ) % {
                    'code': safeguard.code,
                    'here': safeguard.domain or '',
                    'file': domain,
                })

    def _safeguard_from_file(self, code, entry):
        """Make a safeguard this database lacks, as the file says it. One the
        file does not describe, or that does not fit here, is left out (the
        caller tells it)."""
        if not isinstance(entry, dict):
            return
        model, group = entry.get('model'), entry.get('group')
        if not (isinstance(model, str) and model and isinstance(group, str) and group):
            return
        left_out = entry.get('except')
        left_out = left_out if isinstance(left_out, list) else []
        vals = {
            'code': code,
            'except_refs': ','.join(ref for ref in left_out if isinstance(ref, str)) or False,
            'title': entry.get('name') or code,
            'note': entry.get('description') or False,
            'model_name': model,
            'group_ref': group,
            'domain': entry.get('domain') or '[]',
        }
        try:
            with self.env.cr.savepoint():
                self.env['acl.safeguard'].create(vals)
        except (ValidationError, UserError) as error:
            self.warnings.append(_('Safeguard %(code)s was not made here: %(why)s') % {
                'code': code, 'why': error.args[0] if error.args else error,
            })
            return
        self.created.append(_('Safeguard %s') % code)

    def _profile(self, entry):
        name = entry.get('name') or entry.get('code') or _('Profile')
        # 0 is a place too: the first one.
        sequence = entry.get('sequence')
        profile = self.env['acl.profile'].create({
            'map_id': self.acl_map.id,
            'name': name,
            'code': entry.get('code') or False,
            'sequence': sequence if isinstance(sequence, int) else 10,
            'color': entry.get('color') or 0,
            'is_default': bool(entry.get('is_default')),
            'description': _description(entry),
            **_name_source(entry),
            'group_ids': [(6, 0, self.resolver.groups(entry.get('groups')).ids)],
        })
        self.created.append(_('Profile "%s"') % name)
        for selector in entry.get('selectors') or ():
            self._selector(profile, selector)
        for member in entry.get('members') or ():
            self._member(profile, member)

    def _selector(self, profile, entry):
        model = self.env['ir.model'].search([('model', '=', entry.get('model'))], limit=1)
        label = _('Selector %(profile)s / %(model)s') % {
            'profile': profile.name, 'model': entry.get('model'),
        }
        if not model:
            self.skipped.append(label)
            self.warnings.append(_('%(what)s: model %(model)s is not installed') % {
                'what': label, 'model': entry.get('model'),
            })
            return
        self.env['acl.selector'].create({
            'profile_id': profile.id,
            'model_id': model.id,
            'active': entry.get('active', True),
            'block_master_ui': entry.get('block_master_ui', True),
            'field_whitelist': entry.get('field_whitelist') or 'id,display_name',
            'domain_override': entry.get('domain_override') or False,
        })

    def _member(self, profile, entry):
        login = entry.get('login')
        user = self.env['res.users'].search([
            ('login', '=', login), ('share', '=', False),
        ], limit=1) if login else self.env['res.users']
        if not user:
            self.skipped.append(_('Person %s') % login)
            self.warnings.append(_('Nobody logs in as %s in this instance') % login)
            return
        self.env['acl.profile.member'].create({
            'profile_id': profile.id,
            'user_id': user.id,
            'extra_group_ids': [(6, 0, self.resolver.groups(entry.get('extras')).ids)],
            'company_ids': [(6, 0, self._companies(entry.get('companies')))],
        })

    def _companies(self, names):
        """Company ids by name; one not here is said and left out."""
        Company = self.env['res.company'].sudo()
        ids = []
        for name in names or ():
            company = Company.search([('name', '=', name)], limit=1)
            if company:
                ids.append(company.id)
            else:
                warning = _('No company is called %s in this instance') % name
                if warning not in self.warnings:
                    self.warnings.append(warning)
        return sorted(ids)

    def _history(self, data):
        name = data.get('map_name') or ''
        self._new_map(
            None,
            _('From the history of %(when)s in %(db)s (%(map)s)') % {
                'when': data.get('taken_at') or '?',
                'db': data.get('database') or '?',
                'map': name or '?',
            },
        )
        picks, warnings = acl_state.picks_by_user(self.env, data, self.resolver)
        self.warnings.extend(warnings)
        companies, warnings = acl_state.companies_by_user(self.env, data)
        self.warnings.extend(warnings)
        Map = self.env['acl.map']
        drafts = Map._draft_profiles(picks, STARTING_DIFFERENCES)
        self.acl_map._fill(drafts, picks, companies)
        if 'safeguards' in data:
            self._safeguards(data.get('safeguards'))
        if 'confidential_accounts' in data:
            self._confidential(data.get('confidential_accounts'))
        if 'confidential_partners' in data:
            self._confidential_partners(data.get('confidential_partners'))
        self.created.append(_('%s profiles') % len(drafts))
        if isinstance(data.get('applied_map'), dict):
            # The map put in force then comes too, as a map of its own.
            applied = import_file(self.env, data['applied_map'])
            self.created += applied.created
            self.skipped += applied.skipped
            self.warnings += [w for w in applied.warnings if w not in self.warnings]


def import_file(env, data):
    """Make a new map from ``data``. Returns the importer (map, created,
    skipped, warnings)."""
    importer = Importer(env).run(data)
    importer.acl_map._keep_original()
    env['acl.event']._log(
        'import',
        _('Map "%s" imported') % importer.acl_map.name,
        acl_map=importer.acl_map,
    )
    return importer


def import_restrictions(acl_map, data, replace=False):
    """The restrictions of ``data`` onto ``acl_map``. They are added; with
    ``replace`` the map ends with those of the file and no other. A list the
    file does not have is left alone. Only the map is written, as when
    somebody edits it: on the map in force the changes wait to be applied.

    Returns ``(importer, added, removed)``, the last two as names."""
    acl_map.ensure_one()
    env = acl_map.env
    lists = {}
    if isinstance(data, dict) and data.get('what') in (
        WHAT_RESTRICTIONS, WHAT_MAP, acl_state.WHAT_HISTORY,
    ):
        lists = {key: data[key] for key in RESTRICTIONS if isinstance(data.get(key), list)}
    if not lists:
        raise UserError(_(
            'This file has no restrictions: choose one exported with Export '
            'restrictions, a map or a history record.'
        ))
    before = _restriction_names(acl_map)
    importer = Importer(env)
    importer.acl_map = acl_map
    importer.replace = replace
    if 'safeguards' in lists:
        importer._safeguards(lists['safeguards'])
    if 'confidential_accounts' in lists:
        importer._confidential(lists['confidential_accounts'])
    if 'confidential_partners' in lists:
        importer._confidential_partners(lists['confidential_partners'])
    after = _restriction_names(acl_map)
    env['acl.event']._log(
        'import', _('Restrictions imported onto "%s"') % acl_map.name, acl_map=acl_map,
    )
    return (
        importer,
        [name for key, name in after.items() if key not in before],
        [name for key, name in before.items() if key not in after],
    )


def _restriction_names(acl_map):
    """``{(list, id): name}`` of what the map restricts now."""
    held = map_original.take(acl_map)
    env = acl_map.env
    names = {}
    for safeguard in env['acl.safeguard'].sudo().browse(held['safeguards']):
        names['safeguard', safeguard.id] = _('Safeguard %s') % safeguard.name
    for row in held['accounts']:
        names['account', row['code']] = _('Account %s') % row['code']
    for partner in env['res.partner'].sudo().browse([r['partner_id'] for r in held['partners']]):
        names['partner', partner.id] = _('Contact %s') % partner.display_name
    return names
