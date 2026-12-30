# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Member: one person in one profile of a map, plus their extra groups and
the companies they work in.

A person sits in one profile of a map. With several companies they may sit
in one profile per company (Sales in North, Accounting in South): each of
those profiles says its companies, and no company is in two of them.
Putting the map in force narrows each profile to its companies
(``utils/company_rules.py``).
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


def command_ids(value):
    """The ids a many2many ends with after ``value`` (commands or ids)."""
    ids = set()
    for command in value or ():
        if isinstance(command, int):
            ids.add(command)
        elif command[0] == 6:
            ids = set(command[2])
        elif command[0] == 4:
            ids.add(command[1])
        elif command[0] == 3:
            ids.discard(command[1])
        elif command[0] == 5:
            ids = set()
    return ids

from .acl_map import board_action, expand_profiles


class AclProfileMember(models.Model):
    _name = 'acl.profile.member'
    _description = 'Member'
    _order = 'profile_id, user_id'
    _rec_name = 'user_id'

    profile_id = fields.Many2one(
        'acl.profile',
        string='Profile',
        required=True,
        ondelete='cascade',
        index=True,
        group_expand='_expand_profiles',
    )
    map_id = fields.Many2one(
        'acl.map',
        string='Permission map',
        related='profile_id.map_id',
        store=True,
        index=True,
    )
    map_in_force = fields.Boolean(
        related='map_id.in_force', string='Map in force',
    )
    user_id = fields.Many2one(
        'res.users',
        string='User',
        required=True,
        ondelete='cascade',
        index=True,
        domain=[('share', '=', False)],
    )
    color = fields.Integer(related='profile_id.color', readonly=True)
    extra_group_ids = fields.Many2many(
        'res.groups',
        'acl_profile_member_extra_group_rel',
        'member_id',
        'group_id',
        string='Extra groups',
        help='Groups this person keeps on top of the profile. A difference of '
             'one or two groups stays here, on the person; it does not make a '
             'new profile.',
    )
    company_ids = fields.Many2many(
        'res.company',
        'acl_profile_member_company_rel',
        'member_id',
        'company_id',
        string='Companies',
        help='Companies this person works in. Putting the map in force writes '
             'them as the companies the user may enter, and Odoo hides the '
             'rest. Empty: their companies stay as they are.',
    )
    extra_count = fields.Integer(
        string='Number of extra groups', compute='_compute_extra_count',
    )
    is_exempt = fields.Boolean(
        string='Exempt',
        compute='_compute_flags',
        help='No map changes this person\'s groups (Settings administrator, '
             'portal or public), except See confidential information, which '
             'follows the profile here.',
    )
    is_pending = fields.Boolean(
        string='Pending',
        compute='_compute_flags',
        search='_search_is_pending',
        help='The map in force was edited and this person changes when it is '
             'put in force again.',
    )
    is_hand_changed = fields.Boolean(
        string='Changed by hand',
        compute='_compute_flags',
        search='_search_is_hand_changed',
        help='This person\'s groups in Odoo are not what the map in force left '
             'them: somebody changed them outside ACL Manager.',
    )

    def init(self):
        """One profile per person was a database constraint until a profile
        per company came: drop it where it is left."""
        self.env.cr.execute(
            'ALTER TABLE acl_profile_member DROP CONSTRAINT IF EXISTS '
            'acl_profile_member_map_user_uniq'
        )
        self.env.cr.execute(
            "DELETE FROM ir_model_constraint WHERE name = "
            "'acl_profile_member_map_user_uniq'"
        )

    @api.constrains('profile_id', 'user_id', 'company_ids')
    def _check_one_profile_per_company(self):
        """A person sits in one profile of a map; in several only one per
        company, each with its companies."""
        for member in self:
            others = self.search([
                ('map_id', '=', member.map_id.id),
                ('user_id', '=', member.user_id.id),
                ('id', '!=', member.id),
            ])
            if not others:
                continue
            if not member.company_ids or others.filtered(lambda m: not m.company_ids):
                raise ValidationError(_(
                    '%s is in more than one profile of this map: each of them '
                    'needs the companies it is for.') % member.user_id.name)
            shared = member.company_ids & others.mapped('company_ids')
            if shared:
                raise ValidationError(_(
                    '%(user)s is in two profiles of this map for the same '
                    'company: %(companies)s.') % {
                    'user': member.user_id.name,
                    'companies': ', '.join(shared.mapped('name')),
                })

    @api.depends('extra_group_ids')
    def _compute_extra_count(self):
        for member in self:
            member.extra_count = len(member.extra_group_ids)

    def _search_flag(self, operator, value, users_of):
        """Members of the map in force whose user ``users_of(map)`` names."""
        if operator not in ('=', '!='):
            raise UserError(_('This filter only takes = or !='))
        ids = []
        for acl_map in self.env['acl.map'].search([('in_force', '=', True)]):
            user_ids = users_of(acl_map)
            ids += acl_map.member_ids.filtered(
                lambda m, user_ids=user_ids: m.user_id.id in user_ids
            ).ids
        positive = (operator == '=') == bool(value)
        return [('id', 'in' if positive else 'not in', ids)]

    def _search_is_pending(self, operator, value):
        return self._search_flag(operator, value, lambda m: m._pending_user_ids())

    def _search_is_hand_changed(self, operator, value):
        return self._search_flag(operator, value, lambda m: m._hand_user_ids())

    def _compute_flags(self):
        pending = {}
        hand = {}
        for member in self:
            acl_map = member.map_id
            if acl_map.id not in pending:
                pending[acl_map.id] = acl_map._pending_user_ids() if acl_map else set()
                hand[acl_map.id] = acl_map._hand_user_ids() if acl_map else set()
            member.is_exempt = bool(member.user_id) and member.user_id._acl_is_exempt()
            member.is_pending = member.user_id.id in pending[acl_map.id]
            member.is_hand_changed = member.user_id.id in hand[acl_map.id]

    @api.model_create_multi
    def create(self, vals_list):
        """A person already in this map is moved, not doubled, unless the new
        profile is for other companies than theirs there (a profile per
        company). The + of a board column gives the profile in the context,
        not in the values."""
        to_create = []
        moved = self.browse()
        another = self.env.context.get('acl_another_profile')
        for vals in vals_list:
            profile = self.env['acl.profile'].browse(
                vals.get('profile_id') or self.env.context.get('default_profile_id'),
            )
            user_id = vals.get('user_id') or self.env.context.get('default_user_id')
            found = self.search([
                ('map_id', '=', profile.map_id.id),
                ('user_id', '=', user_id),
            ]) if profile.map_id and user_id else self
            companies = command_ids(vals.get('company_ids'))
            if found and companies and all(
                m.company_ids and not (set(m.company_ids.ids) & companies) for m in found
            ):
                to_create.append(vals)
                continue
            bare = found.filtered(lambda m: not m.company_ids)
            if bare and another:
                raise UserError(_(
                    'First say the companies of their profile %s in this map: '
                    'a person in several profiles needs the companies of each.'
                ) % bare[0].profile_id.name)
            if found and another:
                raise UserError(_(
                    'Say the companies of this profile: none of them may be in '
                    'another profile of this person in the map.'))
            existing = (found.filtered(lambda m: m.profile_id == profile) or found)[:1]
            if existing:
                changes = {}
                if existing.profile_id != profile:
                    changes['profile_id'] = profile.id
                for name in ('extra_group_ids', 'company_ids'):
                    if name in vals:
                        changes[name] = vals[name]
                if changes:
                    existing.write(changes)
                moved |= existing
                continue
            to_create.append(vals)
        created = super().create(to_create) if to_create else self.browse()
        return created | moved

    def write(self, vals):
        before = {member.id: member.profile_id for member in self}
        res = super().write(vals)
        if 'profile_id' in vals:
            for member in self:
                old = before.get(member.id)
                if old and old != member.profile_id:
                    self.env['acl.event']._log(
                        'member_move',
                        _('%(user)s moved: %(old)s → %(new)s') % {
                            'user': member.user_id.display_name,
                            'old': old.name,
                            'new': member.profile_id.name,
                        },
                        acl_map=member.map_id,
                        user=member.user_id,
                    )
        return res

    @api.model
    def _expand_profiles(self, profiles, domain, order=None):
        return expand_profiles(self, profiles, domain, order)

    # ── Board ───────────────────────────────────────────────────────────

    @api.model
    def board_exempt_users(self):
        """Who no map touches, for the read-only column of the Users board.

        Odoo decides it (Administration: Settings, or the user type); this
        only shows it.
        """
        self.env['acl.map']._check_admin()
        users = self.env['res.users'].search([('share', '=', False)])
        field = users._fields['acl_exempt_reason']
        labels = dict(field._description_selection(self.env))
        return [
            {
                'id': user.id,
                'name': user.display_name,
                'reason': labels.get(user.acl_exempt_reason, ''),
            }
            for user in users
            if user.acl_exempt_reason
        ]

    def action_another_profile(self):
        """Put this person in one more profile of the map, for other
        companies than those of the profiles they already have here."""
        self.ensure_one()
        self.env['acl.map']._check_admin()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Another profile for %s') % self.user_id.name,
            'res_model': self._name,
            'view_mode': 'form',
            'views': [(self.env.ref(
                'pns_acl_manager.view_acl_profile_member_another',
            ).id, 'form')],
            'target': 'new',
            'context': {
                'default_user_id': self.user_id.id,
                'acl_another_profile': True,
                'acl_map_id': self.map_id.id,
            },
        }

    @api.model
    def _board_action(self, acl_map, profile=None):
        title = _('Users · %s') % acl_map.name
        return board_action(
            self, acl_map, title,
            _('Nobody in this map yet'),
            _('Add a person with the + of a profile column, or drag a card '
              'to move it. One profile per person inside the map.'),
            profile=profile,
        )
