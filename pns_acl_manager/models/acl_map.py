# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Permission map: the profiles that apply together. One map is in force.

A map says which groups each person belongs to and, with several
companies, which companies they work in. What a group lets people do (the
access rows modules bring) is never written here. A person in several
profiles, one per company, gets rules that narrow each profile to its
companies (``utils/company_rules.py``).
"""

import json
import logging

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.pns_base.utils.compat import USER_GROUPS_FIELD

from ..utils import acl_state, clustering, company_rules, confidential, map_original

_logger = logging.getLogger(__name__)


class AclMap(models.Model):
    _name = 'acl.map'
    _description = 'Permission map'
    _order = 'in_force desc, id desc'

    @api.model
    def _default_name(self):
        """``2026-12-22_10-30_<database>``: when, and where it was made."""
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        return '%s_%s' % (now.strftime('%Y-%m-%d_%H-%M'), self.env.cr.dbname)

    name = fields.Char(string='Name', required=True, default=_default_name)
    description = fields.Text(string='Description')
    in_force = fields.Boolean(
        string='In force',
        readonly=True,
        copy=False,
        help='The map Odoo follows. Only one map is in force; it changes '
             'when another one is put in force.',
    )
    force_state = fields.Selection(
        [('in_force', 'In force'), ('not_in_force', 'Not in force')],
        string='Status',
        compute='_compute_force_state',
        store=True,
        help='In force or not, as a chip in the list.',
    )
    pending_state = fields.Selection(
        [('pending', 'Pending changes')],
        string='Pending',
        compute='_compute_pending_state',
        help='In force, and Odoo does not hold yet what the map says: '
             'Tools → Apply pending changes.',
    )
    put_in_force_at = fields.Datetime(
        string='Last put in force', readonly=True, copy=False,
    )
    history_id = fields.Many2one(
        'acl.history',
        string='Made from history',
        readonly=True,
        copy=False,
        ondelete='set null',
    )
    profile_ids = fields.One2many('acl.profile', 'map_id', string='Profiles')
    member_ids = fields.One2many(
        'acl.profile.member', 'map_id', string='Members',
    )
    profile_group_ids = fields.One2many(
        'acl.profile.group', 'map_id', string='Profile groups',
    )
    applied_group_ids = fields.Many2many(
        'res.groups',
        'acl_map_applied_group_rel',
        'map_id',
        'group_id',
        string='Managed when last put in force',
        readonly=True,
        copy=False,
    )
    applied_state = fields.Text(
        string='Held after the last put in force',
        readonly=True,
        copy=False,
        help='What each managed person held right after this map was last '
             'put in force. Against it the map tells what was changed by '
             'hand since.',
    )
    applied_companies = fields.Text(
        string='Companies after the last put in force',
        readonly=True,
        copy=False,
        help='The companies of each person whose companies the map writes, '
             'right after it was last put in force.',
    )
    applied_split = fields.Text(
        string='Profiles per company after the last put in force',
        readonly=True,
        copy=False,
        help='For each person in several profiles of the map, the companies '
             'and groups of each profile when the map was last put in force. '
             'The rules by company are written from it.',
    )
    original_json = fields.Text(
        string='Original',
        readonly=True,
        copy=False,
        help='What the map held when it was last put in force or accepted. '
             'Against it the map tells what changed since, and goes back.',
    )
    copied_json = fields.Text(
        string='Last copied', readonly=True, copy=False,
        help='What the map held right after something was copied onto it. If '
             'it still holds that, there is nothing of anybody to save before '
             'the next copy.',
    )
    original_at = fields.Datetime(
        string='Original from', readonly=True, copy=False,
    )
    safeguard_ids = fields.Many2many(
        'acl.safeguard', 'acl_map_safeguard_rel', 'map_id', 'safeguard_id',
        string='Safeguards',
        help='The safeguards this map turns on. Putting it in force turns '
             'these on and every other one off.',
    )
    safeguard_pending_count = fields.Integer(
        string='Safeguards to turn on or off',
        compute='_compute_pending_count',
        help='Safeguards of this map, in force, that Odoo does not hold yet, '
             'or that Odoo holds and the map no longer has.',
    )
    confidential_account_ids = fields.One2many(
        'acl.confidential.account', 'map_id', string='Confidential accounts',
        help='Accounts only those holding See confidential information read. '
             'Putting the map in force writes their rules; a map without '
             'any takes them away.',
    )
    confidential_partner_ids = fields.One2many(
        'acl.confidential.partner', 'map_id', string='Confidential contacts',
        help='Contacts only those holding See confidential information read, '
             'with everything that names them. Putting the map in force '
             'writes their rules; a map without any takes them away.',
    )
    confidential_strict = fields.Boolean(
        string='Strict with exempt users',
        help='Off: an exempt person (Settings administrator) in no profile '
             'of the map keeps See confidential information. On: only a '
             'profile of the map gives it.',
    )
    confidential_count = fields.Integer(
        string='Confidential information listed', compute='_compute_counts',
        help='Confidential accounts and contacts of this map.',
    )
    confidential_pending_count = fields.Integer(
        string='Confidential information to change',
        compute='_compute_pending_count',
        help='Confidential accounts and contacts of this map, in force, '
             'whose rules Odoo does not hold yet, or that Odoo holds and the '
             'map no longer lists.',
    )
    confidential_viewer_count = fields.Integer(
        string='People who see confidential information',
        compute='_compute_confidential_viewer_count',
        help='People of this map whose profile or extra groups give See '
             'confidential information.',
    )
    profile_count = fields.Integer(
        string='Profiles', compute='_compute_counts',
    )
    member_count = fields.Integer(string='Members', compute='_compute_counts')
    pending_count = fields.Integer(
        string='People with pending changes',
        compute='_compute_pending_count',
        help='People whose groups change when this map, in force, is put in '
             'force again: the map was edited since.',
    )
    outside_count = fields.Integer(
        string='Users with groups outside the map',
        compute='_compute_pending_count',
        help='People of this map holding groups that no profile and no extra '
             'group of the map gives. Putting in force asks about each one: '
             'keep it as an extra group or take it away.',
    )
    hand_count = fields.Integer(
        string='Users changed by hand',
        compute='_compute_pending_count',
        help='People whose groups in Odoo are not what this map left the last '
             'time it was put in force: somebody changed them outside ACL '
             'Manager.',
    )

    @api.depends('profile_ids', 'member_ids', 'confidential_account_ids',
                 'confidential_partner_ids')
    def _compute_counts(self):
        for acl_map in self:
            acl_map.profile_count = len(acl_map.profile_ids)
            acl_map.member_count = len(acl_map.member_ids)
            acl_map.confidential_count = (
                len(acl_map.confidential_account_ids)
                + len(acl_map.confidential_partner_ids)
            )

    def _compute_pending_count(self):
        for acl_map in self:
            acl_map.pending_count = len(acl_map._pending_user_ids())
            acl_map.hand_count = len(acl_map._hand_user_ids())
            acl_map.outside_count = len(set().union(*acl_map._outside().values()))
            if acl_map.in_force:
                on, off = acl_map._safeguard_changes()
                acl_map.safeguard_pending_count = len(on | off)
                added, removed = acl_map._confidential_changes()
                partners_added, partners_removed = acl_map._confidential_partner_changes()
                acl_map.confidential_pending_count = (
                    len(added) + len(removed)
                    + len(partners_added) + len(partners_removed)
                )
            else:
                acl_map.safeguard_pending_count = 0
                acl_map.confidential_pending_count = 0

    def _compute_pending_state(self):
        for acl_map in self:
            pending = acl_map.in_force and any((
                acl_map.pending_count, acl_map.hand_count,
                acl_map.outside_count, acl_map.safeguard_pending_count,
                acl_map.confidential_pending_count,
            ))
            acl_map.pending_state = 'pending' if pending else False

    def _compute_confidential_viewer_count(self):
        group = self.env.ref(
            'pns_acl_manager.group_confidential', raise_if_not_found=False,
        )
        closure = self.env['res.users']._acl_groups_closure
        for acl_map in self:
            acl_map.confidential_viewer_count = len([
                member for member in acl_map.member_ids
                if group and group.id in closure(
                    (member.profile_id.group_ids | member.extra_group_ids).ids,
                )
            ])

    @api.constrains('in_force')
    def _check_one_in_force(self):
        if self.search_count([('in_force', '=', True)]) > 1:
            raise ValidationError(_('Only one map can be in force.'))

    # ── Who may ─────────────────────────────────────────────────────────

    @api.model
    @api.depends('in_force')
    def _compute_force_state(self):
        for acl_map in self:
            acl_map.force_state = 'in_force' if acl_map.in_force else 'not_in_force'

    @api.model
    def board_header(self, map_id):
        """The map a board shows, for the first column of the board: its
        name and whether it is in force."""
        self._check_admin()
        acl_map = self.browse(map_id).exists() if map_id else self.browse()
        if not acl_map:
            return False
        return {
            'id': acl_map.id,
            'name': acl_map.name,
            'in_force': acl_map.in_force,
            'state': dict(
                self._fields['force_state']._description_selection(self.env)
            )[acl_map.force_state],
        }

    def _check_admin(self):
        if not self.env.su and not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Only administrators change permissions.'))

    # ── Life ─────────────────────────────────────────────────────────────

    @api.model_create_multi
    def create(self, vals_list):
        maps = super().create(vals_list)
        if not self.env.context.get('acl_event'):
            for acl_map in maps:
                self.env['acl.event']._log(
                    'create',
                    _('Map "%s" created') % acl_map.name,
                    acl_map=acl_map,
                )
        maps._keep_original()
        return maps

    def copy(self, default=None):
        """Odoo's Duplicate is Copy: the whole map (profiles, groups,
        selectors, people and their extras, safeguards, confidential
        accounts and contacts) onto a new map, not
        in force."""
        self.ensure_one()
        self._check_admin()
        default = default or {}
        target = self.with_context(acl_event=True).create({
            'name': default.get('name') or _('%s (copy)') % self.name,
            'description': default.get('description', self.description) or False,
        })
        self._copy_onto(target)
        target._keep_original()
        self.env['acl.event']._log(
            'copy',
            _('"%(source)s" copied onto "%(target)s"') % {
                'source': self.name, 'target': target.name,
            },
            acl_map=target,
        )
        return target

    def unlink(self):
        if any(self.mapped('in_force')):
            raise UserError(_(
                'The map in force cannot be deleted. Put another map in force '
                'first.'
            ))
        for acl_map in self:
            self.env['acl.event']._log(
                'delete', _('Map "%s" deleted') % acl_map.name, acl_map=acl_map,
            )
            # Selectors take their own groups and rules away with them.
            acl_map.profile_ids.unlink()
        return super().unlink()

    def _label(self):
        self.ensure_one()
        if self.in_force:
            return _('%s (in force)') % self.name
        return self.name

    def name_get(self):
        return [(acl_map.id, acl_map._label()) for acl_map in self]

    @api.depends('name', 'in_force')
    def _compute_display_name(self):
        for acl_map in self:
            acl_map.display_name = acl_map._label()

    # ── The original, and what changed since ────────────────────────────

    def _keep_original(self):
        """What the map holds now becomes its original."""
        now = fields.Datetime.now()
        for acl_map in self:
            acl_map.sudo().write({
                'original_json': json.dumps(map_original.take(acl_map)),
                'original_at': now,
            })

    def _original(self):
        """The original as a dict, or None: a map edited before originals
        were kept has none until it is applied."""
        self.ensure_one()
        try:
            return json.loads(self.sudo().original_json or 'null')
        except ValueError:
            return None

    def _original_changes(self):
        """What undoing the changes would do, one sentence each."""
        self.ensure_one()
        original = self._original()
        return map_original.changes(self, original) if original else []

    def _save_before_copy(self):
        """Another map with what this one holds, before something is copied
        onto it. None when nothing would be lost: it is empty, it is as its
        original (undoing goes back there), or it is a copy nobody edited."""
        self.ensure_one()
        held = map_original.take(self)
        if not any(held.values()):
            return self.browse()
        kept = [self.sudo().original_json, self.sudo().copied_json]
        if held in [json.loads(text) for text in kept if text]:
            return self.browse()
        when = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        return self.copy({
            'name': _('%(map)s (before copying, %(when)s)') % {
                'map': self.name, 'when': when.strftime('%Y-%m-%d %H:%M'),
            },
        })

    def _keep_copied(self):
        self.ensure_one()
        self.sudo().copied_json = json.dumps(map_original.take(self))

    def _discard_changes(self):
        """The map holds its original again. Only the map is written."""
        self.ensure_one()
        self._check_admin()
        original = self._original()
        if not original:
            raise UserError(_('This map has no original to go back to.'))
        count = len(map_original.changes(self, original))
        map_original.restore(self, original)
        # A profile made again is another record: the original names it anew.
        self.sudo().original_json = json.dumps(map_original.take(self))
        self.env['acl.event']._log(
            'discard',
            _('Changes of "%(map)s" undone (%(count)s)') % {
                'map': self.name, 'count': count,
            },
            acl_map=self,
        )

    def _accept_changes(self):
        """A map that is not in force: what it holds is its original. One in
        force is settled by applying it."""
        self.ensure_one()
        self._check_admin()
        if self.in_force:
            raise UserError(_('The map in force is accepted by applying its pending changes.'))
        self._keep_original()
        self.env['acl.event']._log(
            'accept', _('Changes of "%s" accepted') % self.name, acl_map=self,
        )

    def _join_original(self, profile, user):
        """A person Odoo put in a profile by itself: not an edit."""
        self.ensure_one()
        original = self._original()
        if original:
            map_original.add_member(original, profile.id, user.id)
            self.sudo().original_json = json.dumps(original)

    @api.model
    def _keep_missing_originals(self):
        """Maps made before originals were kept: what they hold now is their
        original, unless it is the map in force with changes waiting (nobody
        knows what it held before them)."""
        for acl_map in self.search([('original_json', '=', False)]):
            if acl_map.in_force and any((
                acl_map._pending_user_ids(),
                *acl_map._safeguard_changes(),
                *acl_map._confidential_changes(),
                *acl_map._confidential_partner_changes(),
            )):
                continue
            acl_map._keep_original()

    # ── Groups and people ───────────────────────────────────────────────

    @api.model
    def _floor_group_ids(self):
        """What Odoo gives every internal user, never added or removed here.

        ACL Manager decides what an internal user may do, not whether they
        are one: a person left without a profile keeps the internal group.
        """
        internal = self.env.ref('base.group_user')
        return self.env['res.users']._acl_groups_closure([internal.id])

    @api.model
    def _users_to_manage(self):
        """Everybody a map may rewrite: active internal users, not exempt."""
        Users = self.env['res.users'].sudo()
        users = Users.search([
            ('share', '=', False),
            ('id', '!=', SUPERUSER_ID),
        ])
        return users.filtered(lambda u: not u._acl_is_exempt())

    def _planned_key(self):
        """``[(user, current ids, new ids)]`` for the exempt people whose key
        (*See confidential information*) is not what this map says. Nothing
        else of theirs is touched: the key alone follows the map, so the map
        is the one place that says who reads the confidential information.
        In no profile of the map they keep what they hold, unless the map is
        strict with them: then nobody gives them the key and they lose it.
        Nothing is written."""
        self.ensure_one()
        key = self.env.ref(confidential.GROUP_XMLID, raise_if_not_found=False)
        if not key:
            return []
        Users = self.env['res.users']
        wanted = self._wanted()
        plan = []
        domain = [('share', '=', False), ('id', '!=', SUPERUSER_ID)]
        if not self.confidential_strict:
            domain.append(('id', 'in', self.member_ids.mapped('user_id').ids))
        for user in Users.sudo().search(domain).filtered(lambda u: u._acl_is_exempt()):
            current = set(user[USER_GROUPS_FIELD].ids)
            wants = key.id in wanted.get(user.id, set())
            if wants == (key.id in Users._acl_groups_closure(current)):
                continue
            new_ids = current | {key.id} if wants else current - {key.id}
            plan.append((user, current, new_ids))
        return plan

    @api.model
    def _held(self, user):
        """Every group this user holds now, implied ones included, without
        what every internal user has."""
        Users = self.env['res.users']
        held = Users._acl_groups_closure(user.sudo()[USER_GROUPS_FIELD].ids)
        return held - self._floor_group_ids()

    def _managed_group_ids(self):
        """Groups this map may add or remove: what its profiles and the extra
        groups of its people give, with everything those imply."""
        gids = set(self.mapped('profile_group_ids.group_id').ids)
        gids.update(self.mapped('member_ids.extra_group_ids').ids)
        closure = self.env['res.users']._acl_groups_closure(gids)
        return closure - self._floor_group_ids()

    def _managed_before(self):
        """What Odoo holds because of this map: what it managed the last time
        it was put in force, and what it manages now."""
        return set(self.applied_group_ids.ids) | self._managed_group_ids()

    def _wanted(self):
        """``{user_id: set(group ids)}``: what this map gives each member."""
        self.ensure_one()
        Users = self.env['res.users']
        floor = self._floor_group_ids()
        out = {}
        for member in self.member_ids:
            gids = (
                member.profile_id.profile_group_ids.group_id.ids
                + member.extra_group_ids.ids
            )
            # A person in several profiles (one per company) holds them all.
            out.setdefault(member.user_id.id, set()).update(
                Users._acl_groups_closure(gids) - floor,
            )
        return out

    def _applied(self):
        """``{user_id: set(group ids)}`` held right after the last put in
        force of this map."""
        self.ensure_one()
        try:
            data = json.loads(self.applied_state or '{}')
        except ValueError:
            return {}
        return {int(uid): set(gids) for uid, gids in data.items()}

    def _wanted_companies(self):
        """``{user_id: set(company ids)}`` for the members whose companies
        this map says. A member without companies keeps theirs."""
        self.ensure_one()
        out = {}
        for member in self.member_ids.filtered('company_ids'):
            # A profile per company: the person works in all of them.
            out.setdefault(member.user_id.id, set()).update(member.company_ids.ids)
        return out

    def _wanted_split(self):
        """``{user_id: [(company ids, group ids)]}`` for the people in
        several profiles of this map: per profile, its companies and what it
        gives (profile and extra groups, with what they imply)."""
        self.ensure_one()
        Users = self.env['res.users']
        parts = {}
        for member in self.member_ids:
            gids = (
                member.profile_id.profile_group_ids.group_id.ids
                + member.extra_group_ids.ids
            )
            parts.setdefault(member.user_id.id, []).append((
                sorted(member.company_ids.ids),
                sorted(Users._acl_groups_closure(gids)),
            ))
        return {uid: sorted(pairs) for uid, pairs in parts.items() if len(pairs) > 1}

    def _applied_split(self):
        """``_wanted_split`` as it was when this map was last put in force."""
        self.ensure_one()
        try:
            data = json.loads(self.applied_split or '{}')
        except ValueError:
            return {}
        return {
            int(uid): sorted((sorted(cids), sorted(gids)) for cids, gids in pairs)
            for uid, pairs in data.items()
        }

    def _applied_companies(self):
        """``{user_id: set(company ids)}`` right after the last put in force,
        for the people whose companies it wrote."""
        self.ensure_one()
        try:
            data = json.loads(self.applied_companies or '{}')
        except ValueError:
            return {}
        return {int(uid): set(cids) for uid, cids in data.items()}

    def _pending_user_ids(self):
        """People the map, in force, would change if put in force again,
        counted from what it left last time (not from Odoo now)."""
        self.ensure_one()
        if not self.in_force:
            return set()
        wanted_companies = self._wanted_companies()
        applied_companies = self._applied_companies()
        pending = set(self._pending_groups())
        for user in self._users_to_manage():
            companies = wanted_companies.get(user.id)
            if companies and companies != applied_companies.get(
                user.id, set(user.company_ids.ids),
            ):
                pending.add(user.id)
        # A profile per company changed: the rules by company change.
        wanted_split = self._wanted_split()
        applied_split = self._applied_split()
        for uid in set(wanted_split) | set(applied_split):
            if wanted_split.get(uid) != applied_split.get(uid):
                pending.add(uid)
        # An exempt person whose key is not what the map says.
        pending.update(user.id for user, _cur, _new in self._planned_key())
        return pending

    def _pending_groups(self):
        """``{user_id: (group ids to get, group ids to lose)}`` if this map
        were put in force again, from what it left last time."""
        self.ensure_one()
        Users = self.env['res.users']
        floor = self._floor_group_ids()
        applied = self._applied()
        managed = self._managed_before()
        wanted = self._wanted()
        out = {}
        for user in self._users_to_manage():
            base = applied.get(user.id, set())
            # What stays brings back what it implies, as Odoo does on write:
            # the same count as the plan of Put in force.
            after = Users._acl_groups_closure(
                (base - managed) | wanted.get(user.id, set()),
            ) - floor
            if after != base:
                out[user.id] = (after - base, base - after)
        return out

    def _pending_lines(self):
        """What is pending on the map in force, one sentence each."""
        self.ensure_one()
        if not self.in_force:
            return []
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        closure = Users._acl_groups_closure
        groups = self._pending_groups()
        for user, current, new_ids in self._planned_key():
            before, after = closure(current), closure(new_ids)
            groups[user.id] = (after - before, before - after)
        lines = []

        def names(ids):
            picks = self.env['res.groups'].sudo().browse(sorted(Users._acl_groups_choices(ids)))
            return ', '.join(picks.mapped('full_name'))

        for user in Users.browse(sorted(self._pending_user_ids())).sorted('name'):
            gets, loses = groups.get(user.id, (set(), set()))
            if gets:
                lines.append(_('%(user)s would get: %(groups)s') % {
                    'user': user.name, 'groups': names(gets),
                })
            if loses:
                lines.append(_('%(user)s would lose: %(groups)s') % {
                    'user': user.name, 'groups': names(loses),
                })
            if not gets and not loses:
                lines.append(_('%s would work in other companies') % user.name)
        turned_on, turned_off = self._safeguard_changes()
        lines += [_('Safeguard "%s" would be turned on') % s.name for s in turned_on]
        lines += [_('Safeguard "%s" would be turned off') % s.name for s in turned_off]
        codes, gone_codes = self._confidential_changes()
        partners, gone_partners = self._confidential_partner_changes()
        hidden = [_('Account %s') % code for code in codes]
        hidden += [_('Contact %s') % p.sudo().display_name for p in partners]
        shown = [_('Account %s') % code for code in gone_codes]
        shown += [_('Contact %s') % p.sudo().display_name for p in gone_partners]
        lines += [_('%s would become confidential') % name for name in hidden]
        lines += [_('%s would stop being confidential') % name for name in shown]
        return lines

    def _outside(self, managed=None):
        """``{group_id: set(user ids)}``: groups members hold that no profile
        and no extra group of this map gives, and the map never managed. As
        picks: a group another one of them implies is left out."""
        self.ensure_one()
        Users = self.env['res.users']
        if managed is None:
            managed = self._managed_before()
        wanted = self._wanted()
        out = {}
        for member in self.member_ids:
            user = member.user_id
            if not user.active or user.share or user._acl_is_exempt():
                continue
            loose = self._held(user) - managed - wanted.get(user.id, set())
            for gid in Users._acl_groups_choices(loose):
                out.setdefault(gid, set()).add(user.id)
        return out

    def _hand_user_ids(self):
        """People whose groups in Odoo are not what this map, in force, left."""
        self.ensure_one()
        if not self.in_force or not self.applied_state:
            return set()
        applied = self._applied()
        companies = self._applied_companies()
        return {
            user.id for user in self._users_to_manage()
            if (user.id in applied and self._held(user) != applied[user.id])
            or (user.id in companies
                and set(user.company_ids.ids) != companies[user.id])
        }

    # ── What putting in force writes ────────────────────────────────────

    def _planned_groups(self, previous_managed=None, force_remove=None):
        """``[(user, current_ids, new_ids)]`` for the people this map changes.

        ``force_remove``: ``{user_id: set(group ids)}`` taken away on top of
        what the map says (an answer to a change made by hand). Nothing is
        written.
        """
        self.ensure_one()
        Users = self.env['res.users']
        managed = set(previous_managed or ()) | self._managed_group_ids()
        wanted = self._wanted()
        force_remove = force_remove or {}
        plan = []
        for user in self._users_to_manage():
            want = wanted.get(user.id, set())
            current = set(user[USER_GROUPS_FIELD].ids)
            # Write what is picked; Odoo brings what those groups imply. A
            # person changes only if what they end up holding changes (Odoo 19
            # keeps direct groups only in the field, Odoo 14 all of them).
            new_ids = (current - managed) | Users._acl_groups_choices(want)
            new_ids -= set(force_remove.get(user.id, ())) - want
            if Users._acl_groups_closure(new_ids) != Users._acl_groups_closure(current):
                plan.append((user, current, new_ids))
        return plan + self._planned_key()

    def _apply_to_odoo(self, previous_managed=None, force_remove=None, job=None):
        """Write each person's groups. ``[(user, added, removed)]`` as read
        after writing (Odoo 14 adds implied groups on its own). ``job`` is a
        ``pns.progress.job`` reporter, or None."""
        self.ensure_one()
        diffs = []
        plan = self._planned_groups(previous_managed, force_remove)
        total = len(plan) or 1
        every = max(1, total // 20)
        for index, (user, before, new_ids) in enumerate(plan):
            if job and index % every == 0:
                job.step(10 + 80 * index // total, _('Writing %(user)s (%(n)s of %(total)s)') % {
                    'user': user.name, 'n': index + 1, 'total': len(plan),
                })
            user = user.sudo()
            user.write({USER_GROUPS_FIELD: [(6, 0, sorted(new_ids))]})
            closure = self.env['res.users']._acl_groups_closure
            before_all = closure(before)
            after_all = closure(user[USER_GROUPS_FIELD].ids)
            if after_all != before_all:
                diffs.append((user, after_all - before_all, before_all - after_all))
        return diffs

    def _planned_companies(self):
        """``[(user, current ids, new ids)]`` for the people whose companies
        this map changes. Nothing is written."""
        self.ensure_one()
        wanted = self._wanted_companies()
        plan = []
        for user in self._users_to_manage():
            want = wanted.get(user.id)
            current = set(user.company_ids.ids)
            if want and want != current:
                plan.append((user, current, want))
        return plan

    def _apply_companies(self, job=None):
        """Write the companies each person may enter; Odoo's own
        multi-company rules hide the rest. The company they work in now
        stays if it is still theirs. ``[(user, added, removed)]``."""
        self.ensure_one()
        if job:
            job.step(90, _('Writing the companies of each person'))
        Company = self.env['res.company'].sudo()
        diffs = []
        for user, before, want in self._planned_companies():
            user = user.sudo()
            current = user.company_id
            if current.id not in want:
                current = Company.browse(min(want))
            user.write({
                'company_ids': [(6, 0, sorted(want))],
                'company_id': current.id,
            })
            diffs.append((user, want - before, before - want))
        return diffs

    def _store_applied(self):
        """Keep what each managed person holds now, after writing."""
        self.ensure_one()
        users = self._users_to_manage()
        held = {str(user.id): sorted(self._held(user)) for user in users}
        wanted = self._wanted_companies()
        companies = {
            str(user.id): sorted(user.company_ids.ids)
            for user in users if user.id in wanted
        }
        self.sudo().write({
            'applied_split': json.dumps(self._wanted_split()),
            'applied_companies': json.dumps(companies),
            'applied_state': json.dumps(held),
            'applied_group_ids': [(6, 0, sorted(self._managed_group_ids()))],
        })

    def _apply_company_rules(self, job=None):
        """Write the rules of a profile per company from what this map left
        when put in force. Returns how many models they narrow."""
        self.ensure_one()
        if job:
            job.step(93, _('Writing the rules of a profile per company'))
        return company_rules.write(
            self.env, self._applied_split(), self._floor_group_ids(),
        )

    @api.model
    def _resync_company_rules(self):
        """When Odoo starts: a module installed or removed since changes
        which groups open a model. The rules follow what the map in force
        left, without anybody putting it in force. One worker writes."""
        acl_map = self.search([('in_force', '=', True)], limit=1)
        split = acl_map._applied_split() if acl_map else {}
        floor = self._floor_group_ids()
        if company_rules.in_place(self.env, split, floor) or not company_rules.try_lock(self.env):
            return False
        company_rules.write(self.env, split, floor)
        return True

    def _register_hook(self):
        super()._register_hook()
        try:
            with self.env.cr.savepoint():
                self.sudo()._resync_company_rules()
        except Exception:
            _logger.warning('ACL Manager: rules by company not resynced', exc_info=True)

    def _safeguard_changes(self):
        """``(to turn on, to turn off)`` when this map is put in force. One
        whose model or group is not installed is never turned on."""
        self.ensure_one()
        every = self.env['acl.safeguard'].sudo().search([])
        held = every.filtered('enabled')
        want = self.safeguard_ids.sudo().filtered('available')
        return want - held, held - want

    def _apply_safeguards(self):
        """Turn on this map's safeguards and off the others."""
        self.ensure_one()
        on, off = self._safeguard_changes()
        Safeguard = self.env['acl.safeguard'].with_context(acl_safeguard_from_map=True)
        Safeguard.browse(off.ids).write({'enabled': False})
        Safeguard.browse(on.ids).write({'enabled': True})
        return on, off

    def _confidential_codes(self):
        self.ensure_one()
        return sorted(set(self.confidential_account_ids.mapped('code')))

    def _confidential_changes(self):
        """``(codes to add, codes to take away)`` when this map is put in
        force. Rules missing for a code held count as to add."""
        self.ensure_one()
        Confidential = self.env['acl.confidential.account']
        want = set(self._confidential_codes())
        held = set(Confidential._held_codes())
        added, removed = want - held, held - want
        if not added and not removed and not Confidential._in_place(sorted(want)):
            added = want
        return sorted(added), sorted(removed)

    def _confidential_partners(self):
        self.ensure_one()
        return sorted(set(self.confidential_partner_ids.mapped('partner_id').ids))

    def _confidential_partner_changes(self):
        """``(contacts to add, contacts to take away)`` as records, when
        this map is put in force. Rules missing count as to add."""
        self.ensure_one()
        Confidential = self.env['acl.confidential.partner']
        Partner = self.env['res.partner'].sudo().with_context(active_test=False)
        want = set(self._confidential_partners())
        held = set(Confidential._held_ids())
        added, removed = want - held, held - want
        if not added and not removed and not Confidential._in_place(sorted(want)):
            added = want
        return (
            Partner.browse(sorted(added)).exists(),
            Partner.browse(sorted(removed)).exists(),
        )

    def _apply_confidential(self):
        """Write the rules of this map's confidential accounts and
        contacts."""
        self.ensure_one()
        self.env['acl.confidential.account']._apply(self._confidential_codes())
        self.env['acl.confidential.partner']._apply(self._confidential_partners())

    def _check_confidential(self):
        """Before anything is written: no confidential list may hide a
        company of this database."""
        self.ensure_one()
        self.env['acl.confidential.account']._check_companies(self._confidential_codes())
        self.env['acl.confidential.partner']._check_companies(self._confidential_partners())

    def _hidden_rows(self, job=None):
        """What this map's confidential lists would hide from whoever lacks
        See confidential information: ``[{'kind', 'model', 'name',
        'count'}]``, accounts first, most rows first. It reads every model
        that points at an account or a contact, so it runs in the
        background (Tools, and the plan of putting in force)."""
        self.ensure_one()
        lists = [
            ('account', 10, _('Counting what the confidential accounts hide'),
             self.env['acl.confidential.account'], self._confidential_codes()),
            ('partner', 50, _('Counting what the confidential contacts hide'),
             self.env['acl.confidential.partner'], self._confidential_partners()),
        ]
        counted = []
        for kind, progress, step, Model, values in lists:
            if not values:
                continue
            if job:
                job.step(progress, step)
            counted += [(kind, name, count) for name, count in Model._hidden_counts(values)]
        names = {
            row.model: row.name
            for row in self.env['ir.model'].sudo().search(
                [('model', 'in', [name for _kind, name, _count in counted])],
            )
        }
        return [
            {'kind': kind, 'model': name, 'name': names.get(name, name), 'count': count}
            for kind, name, count in counted
        ]

    def _lists_confidential(self):
        self.ensure_one()
        return bool(self._confidential_codes() or self._confidential_partners())

    @api.model
    def _hidden_summary(self, rows, message):
        """The end of a count, for the progress dialog."""
        kinds = dict(self.env['acl.force.hidden']._fields['kind']._description_selection(self.env))
        total = {'account': 0, 'partner': 0}
        for row in rows:
            total[row['kind']] += row['count']
        return {
            'message': message,
            'tiles': [
                {'label': kinds['account'], 'value': total['account'], 'tone': 'warning'},
                {'label': kinds['partner'], 'value': total['partner'], 'tone': 'warning'},
            ],
            'table': {
                'columns': [_('List'), _('Model'), _('Rows hidden')],
                'rows': [
                    [kinds[row['kind']], '%s (%s)' % (row['name'], row['model']), row['count']]
                    for row in rows
                ],
            },
        }

    @api.model
    def _count_job(self, job, map_id):
        """Worker of ``pns.progress.job``: what a map's confidential lists
        would hide, model by model. Nothing is kept: a count asked again is
        never stale."""
        acl_map = self.browse(map_id).exists()
        if not acl_map:
            raise UserError(_('The map is gone.'))
        if not acl_map._lists_confidential():
            return {'message': _('"%s" lists no confidential information: it hides nothing.') % acl_map.name}
        rows = acl_map._hidden_rows(job)
        return self._hidden_summary(rows, _(
            'What "%s" would hide from whoever lacks See confidential '
            'information. Look for configuration (taxes, fiscal positions, '
            'stock locations): Odoo computes with the rows the person reads.'
        ) % acl_map.name)

    def _put_in_force(self, force_remove=None, job=None):
        """Copy Odoo to the history, write this map, point at it.

        One transaction: if anything fails, nobody changes and no history is
        kept. Returns ``(history, diffs)``; ``diffs`` as ``_apply_to_odoo``.
        """
        self.ensure_one()
        self._check_admin()
        acl_state.forget(self.env)
        self._check_confidential()
        previous = self.search([('in_force', '=', True)], limit=1)
        if job:
            job.step(2, _('Copying what Odoo holds to the history'))
        history = self.env['acl.history']._capture(self, previous)
        managed_before = previous._managed_before() if previous else set()
        diffs = self._apply_to_odoo(managed_before, force_remove, job=job)
        self._apply_companies(job=job)
        if job:
            job.step(92, _('Keeping what each person holds now'))
        self._store_applied()
        self._keep_original()
        self._apply_company_rules(job=job)
        if job:
            job.step(95, _('Turning safeguards on and off'))
        self._apply_safeguards()
        if job:
            job.step(97, _('Writing the rules of confidential information'))
        self._apply_confidential()
        acl_state.rules_now(self.env)
        now = fields.Datetime.now()
        if previous and previous != self:
            previous.sudo().write({'in_force': False})
        self.sudo().write({'in_force': True, 'put_in_force_at': now})
        if previous == self:
            self.env['acl.event']._log(
                'apply',
                _('Pending changes of "%s" applied') % self.name,
                acl_map=self, history=history,
            )
        else:
            self.env['acl.event']._log(
                'put_in_force',
                _('"%(map)s" put in force (before: %(before)s)') % {
                    'map': self.name,
                    'before': previous.name if previous else _('none'),
                },
                acl_map=self, history=history,
            )
        return history, diffs

    @api.model
    def _put_in_force_job(self, job, map_id, force_remove):
        """Worker of ``pns.progress.job``: put a map in force, in a cursor of
        its own that is committed only at the end. Returns the summary."""
        acl_map = self.browse(map_id).exists()
        if not acl_map:
            raise UserError(_('The map is gone.'))
        turned_on, turned_off = acl_map._safeguard_changes()
        codes_added, codes_removed = acl_map._confidential_changes()
        partners_added, partners_removed = acl_map._confidential_partner_changes()
        narrowed = len({
            model for model, _perms, _domain in company_rules.wanted(
                self.env, acl_map._wanted_split(), self._floor_group_ids(),
            ).values()
        })
        # Putting in force writes exactly this plan.
        companies = {
            user.id: (want - current, current - want)
            for user, current, want in acl_map._planned_companies()
        }
        _history, diffs = acl_map._put_in_force(force_remove, job=job)
        # A request tells the other workers to drop their access caches when
        # it ends; this runs in a thread of its own, so it says it on commit.
        acl_state.tell_other_workers(self.env)
        Users = self.env['res.users']
        Groups = self.env['res.groups']

        def names(ids):
            return ', '.join(Groups.browse(sorted(Users._acl_groups_choices(ids))).mapped('full_name'))

        Company = self.env['res.company'].sudo()

        def company_names(ids):
            return ', '.join(Company.browse(sorted(ids)).mapped('name'))

        people = {user.id: [user, set(), set(), set(), set()] for user, _a, _r in diffs}
        for user, added, removed in diffs:
            people[user.id][1:3] = [added, removed]
        for uid, (gained, lost) in companies.items():
            row = people.setdefault(uid, [Users.sudo().browse(uid), set(), set(), set(), set()])
            row[3:5] = [gained, lost]
        rows = sorted(people.values(), key=lambda row: row[0].name or '')
        columns = [_('User'), _('Groups gained'), _('Groups lost')]
        tiles = []
        if narrowed or acl_map.applied_split not in (False, '{}'):
            tiles.append({
                'label': _('Models narrowed by company'), 'value': narrowed, 'tone': 'info',
            })
        if companies:
            columns += [_('Companies gained'), _('Companies lost')]
        return {
            'message': _('"%s" is in force.') % acl_map.name,
            'tiles': [
                {'label': _('People changed'), 'value': len(rows), 'tone': 'info'},
                {'label': _('Gain something'), 'value': len([r for r in rows if r[1] or r[3]]), 'tone': 'success'},
                {'label': _('Lose something'), 'value': len([r for r in rows if r[2] or r[4]]), 'tone': 'warning'},
                {'label': _('Safeguards turned on'), 'value': len(turned_on), 'tone': 'success'},
                {'label': _('Safeguards turned off'), 'value': len(turned_off), 'tone': 'warning'},
                {'label': _('Confidential accounts added'), 'value': len(codes_added), 'tone': 'success'},
                {'label': _('Confidential accounts taken away'), 'value': len(codes_removed), 'tone': 'warning'},
                {'label': _('Confidential contacts added'), 'value': len(partners_added), 'tone': 'success'},
                {'label': _('Confidential contacts taken away'), 'value': len(partners_removed), 'tone': 'warning'},
            ] + tiles,
            'table': {
                'columns': columns,
                'rows': [
                    [user.name, names(added), names(removed)] + (
                        [company_names(gained), company_names(lost)] if companies else []
                    )
                    for user, added, removed, gained, lost in rows
                ],
            },
        }

    @api.model
    def _propose_job(self, job, map_id):
        """Worker of ``pns.progress.job``: name and description of the
        profiles of a map. A name a person wrote and a description already
        written are never replaced."""
        acl_map = self.browse(map_id).exists()
        if not acl_map:
            raise UserError(_('The map is gone.'))
        profiles = acl_map.profile_ids
        asked = profiles._to_propose()
        job.step(10, _('Asking the ACL Manager agent'))
        asked.action_propose()
        return {
            'message': _('Names and descriptions proposed for "%s". A name a person wrote and a description already written stay.') % acl_map.name,
            'tiles': [
                {'label': _('Profiles'), 'value': len(profiles), 'tone': 'info'},
                {'label': _('Asked'), 'value': len(asked), 'tone': 'success'},
            ],
            'table': {
                'columns': [_('Name'), _('Description')],
                'rows': [[profile.name or '', profile.description or ''] for profile in asked],
            },
        }

    # ── Make profiles from what people hold ─────────────────────────────

    @api.model
    def _live_picks(self):
        """``{user_id: set(group ids)}`` held now by everybody a map manages."""
        return {
            user.id: set(user[USER_GROUPS_FIELD].ids)
            for user in self._users_to_manage()
        }

    @api.model
    def _draft_profiles(self, picks, max_differences):
        """Join people who hold nearly the same into profiles.

        :param picks: ``{user_id: set(group ids)}``
        :returns: ``[{'group_ids', 'user_ids'}]``; a
            profile is what its people share, as picks.
        """
        Users = self.env['res.users']
        floor = self._floor_group_ids()
        held = {
            uid: Users._acl_groups_closure(gids) - floor
            for uid, gids in picks.items()
        }
        chosen = {uid: Users._acl_groups_choices(held[uid]) for uid in held}
        drafts = []
        for members in clustering.merge_alike(chosen, max_differences):
            shared = set.intersection(*(held[uid] for uid in members))
            drafts.append({
                'group_ids': sorted(Users._acl_groups_choices(shared)),
                'user_ids': members,
            })
        return drafts

    @api.model
    def _own_extras(self, picks, profile_group_ids):
        """Group ids held beyond the profile, as picks."""
        Users = self.env['res.users']
        covered = Users._acl_groups_closure(profile_group_ids)
        covered |= self._floor_group_ids()
        held = Users._acl_groups_closure(picks)
        return Users._acl_groups_choices(held - covered)

    def _fill(self, drafts, picks, companies=None):
        """Profiles and members of this map from drafts (named rows or
        ``_draft_profiles`` output). Nobody loses anything: what a person
        holds beyond the profile stays as extra groups, and ``companies``
        (``{user_id: company ids}``) are the companies they work in. A draft
        without a name is named from its groups; Propose names and
        descriptions gives it its job."""
        companies = companies or {}
        self.ensure_one()
        Profile = self.env['acl.profile']
        Member = self.env['acl.profile.member']
        Naming = self.env['acl.naming.service']
        Groups = self.env['res.groups']
        for index, draft in enumerate(drafts, start=1):
            name = draft.get('name')
            source = draft.get('name_source') or 'person'
            if not name:
                name = Naming._name_for_groups(Groups.browse(draft['group_ids']))
                source = 'heuristic'
            profile = Profile.create({
                'map_id': self.id,
                'name': name,
                'name_source': source,
                'description': draft.get('description') or False,
                'sequence': index,
                'group_ids': [(6, 0, draft['group_ids'])],
            })
            for uid in draft['user_ids']:
                Member.create({
                    'profile_id': profile.id,
                    'user_id': uid,
                    'extra_group_ids': [(6, 0, sorted(self._own_extras(
                        picks.get(uid, ()), draft['group_ids'],
                    )))],
                    'company_ids': [(6, 0, sorted(companies.get(uid, ())))],
                })

    def _clear(self):
        """Take every profile out of this map (before it is copied onto)."""
        self.ensure_one()
        self.profile_ids.unlink()

    def _copy_onto(self, target):
        """Make ``target`` hold what this map holds: profiles, groups,
        selectors, people with their extras and companies, its safeguards and its
        confidential accounts and contacts."""
        self.ensure_one()
        target.ensure_one()
        if target == self:
            raise UserError(_('A map cannot be copied onto itself.'))
        target._clear()
        target.safeguard_ids = [(6, 0, self.safeguard_ids.ids)]
        target.confidential_strict = self.confidential_strict
        target.confidential_account_ids = [(5, 0, 0)] + [
            (0, 0, {'code': row.code, 'note': row.note})
            for row in self.confidential_account_ids
        ]
        target.confidential_partner_ids = [(5, 0, 0)] + [
            (0, 0, {'partner_id': row.partner_id.id, 'note': row.note})
            for row in self.confidential_partner_ids
        ]
        Profile = self.env['acl.profile']
        Member = self.env['acl.profile.member']
        Selector = self.env['acl.selector']
        for profile in self.profile_ids:
            selector_groups = profile.selector_ids.mapped('selector_group_id')
            twin = Profile.create({
                'map_id': target.id,
                'name': profile.name,
                'code': profile.code,
                'sequence': profile.sequence,
                'color': profile.color,
                'is_default': profile.is_default,
                'description': profile.description,
                'name_source': profile.name_source,
                'group_ids': [(6, 0, (profile.group_ids - selector_groups).ids)],
            })
            for selector in profile.with_context(active_test=False).selector_ids:
                Selector.create({
                    'profile_id': twin.id,
                    'model_id': selector.model_id.id,
                    'active': selector.active,
                    'block_master_ui': selector.block_master_ui,
                    'field_whitelist': selector.field_whitelist,
                    'domain_override': selector.domain_override,
                })
            for member in profile.member_ids:
                Member.create({
                    'profile_id': twin.id,
                    'user_id': member.user_id.id,
                    'extra_group_ids': [(6, 0, member.extra_group_ids.ids)],
                    'company_ids': [(6, 0, member.company_ids.ids)],
                })

    # ── Buttons ─────────────────────────────────────────────────────────

    def action_put_in_force(self):
        """Review what was changed by hand and who gains and loses what.
        Nothing is written until the last button."""
        self.ensure_one()
        self._check_admin()
        wizard = self.env['acl.force.wizard'].create({'map_id': self.id})
        return wizard._show_plan()

    def action_copy(self):
        """Copy this map onto a new one or onto another map."""
        self.ensure_one()
        self._check_admin()
        wizard = self.env['acl.copy.wizard'].create({
            'source_map_id': self.id,
        })
        return wizard._reopen()

    def action_export(self):
        """Download this map as JSON."""
        self.ensure_one()
        self._check_admin()
        from odoo.addons.pns_acl_manager.utils import map_io
        return self._download(
            'acl_map', map_io.export_map(self), _('Export a map'),
            _('Map "%s" exported.') % self.name, _('Map "%s" exported') % self.name,
        )

    def action_export_restrictions(self):
        """Download its safeguards and confidential lists, without its
        profiles."""
        self.ensure_one()
        self._check_admin()
        from odoo.addons.pns_acl_manager.utils import map_io
        said = _('Restrictions of "%s" exported') % self.name
        return self._download(
            'acl_restrictions', map_io.export_restrictions(self),
            _('Export restrictions'), said, said,
        )

    def _download(self, kind, data, title, summary, event):
        from odoo.addons.pns_base.utils import portable_io
        filename = portable_io.build_export_filename(
            self.env, kind, 'json', tag=self.name,
        )
        attachment = portable_io.write_json_attachment(self.env, filename, data)
        self.env['acl.event']._log('export', event, acl_map=self)
        return portable_io.open_export_wizard(
            self.env,
            dialog_title=title,
            summary_text=summary,
            count=1,
            attachment=attachment,
        )

    def action_open_members(self):
        self.ensure_one()
        return self.env['acl.profile.member']._board_action(self)

    def action_open_groups(self):
        self.ensure_one()
        return self.env['acl.profile.group']._board_action(self)

    def action_open_history(self):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id(
            'pns_acl_manager.action_acl_history',
        )
        action['domain'] = [
            '|', ('map_id', '=', self.id), ('previous_map_id', '=', self.id),
        ]
        return action

    # Key of the background work started from a map: its kind, then the map.
    JOB_KEY = 'pns_acl_manager.map.%s.%s'

    @api.model
    def _back_to_map(self):
        """The map of the caller's latest background work from a map
        (Propose names and descriptions, Count what it hides), opened again
        so the form shows it fresh (where the progress dialog goes back
        to)."""
        job = self.env['pns.progress.job'].sudo().search([
            ('user_id', '=', self.env.uid),
            ('key', '=like', self.JOB_KEY.split('%')[0] + '%'),
        ], order='id desc', limit=1)
        map_id = (job.key or '').rsplit('.', 1)[-1]
        acl_map = self.browse(int(map_id)).exists() if map_id.isdigit() else self.browse()
        if not acl_map:
            return {'type': 'ir.actions.act_window_close'}
        return acl_map._open_form()

    def _open_form(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }


def ids_of(domain, field):
    """Ids a domain picks for ``field`` with ``=`` or ``in`` (the left panel)."""
    ids = set()
    for leaf in domain or []:
        if (isinstance(leaf, (list, tuple)) and len(leaf) == 3
                and leaf[0] == field and leaf[1] in ('=', 'in')):
            value = leaf[2]
            values = value if isinstance(value, (list, tuple)) else [value]
            ids |= {v for v in values if isinstance(v, int)}
    return ids


def board_action(model, acl_map, title, empty, hint, profile=None):
    """A board (Users or Groups) of one map: its title says which map, and
    whether it is in force, so nobody drags on a map they did not mean."""
    context = {'acl_board_map_id': acl_map.id}
    if profile:
        context['searchpanel_default_profile_id'] = [profile.id]
    return {
        'type': 'ir.actions.act_window',
        'name': title,
        'res_model': model._name,
        'view_mode': 'kanban,form',
        'views': [(False, 'kanban'), (False, 'form')],
        'domain': [('map_id', '=', acl_map.id)],
        'context': context,
        'help': '<p class="o_view_nocontent_smiling_face">%s</p><p>%s</p>' % (
            empty, hint,
        ),
    }


def expand_profiles(records, profiles, domain, order=None):
    """Every profile of the map on a board is a column, even with nobody in it:
    it is where cards are dragged. The left panel picks the map, then may pick
    some of its profiles. Always in the order of the profiles: an empty one
    does not go last."""
    map_ids = set(profiles.mapped('map_id').ids) | ids_of(domain, 'map_id')
    if not map_ids:
        return profiles
    found = profiles.search(
        ['|', ('id', 'in', profiles.ids), ('map_id', 'in', list(map_ids))],
        order=order,
    )
    picked = ids_of(domain, 'profile_id')
    if picked:
        found = found.filtered(lambda profile: profile.id in picked)
    return found
