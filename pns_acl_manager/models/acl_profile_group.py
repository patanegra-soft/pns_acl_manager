# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Profile group: one Odoo group in one profile. The same group may be in
several profiles of a map: full isolation of groups per profile does not
exist in a real company."""

from odoo import _, api, fields, models

from odoo.addons.pns_base.utils.compat import GROUP_CATEGORY_FIELD

from .acl_map import board_action, expand_profiles


class AclProfileGroup(models.Model):
    _name = 'acl.profile.group'
    _description = 'Profile group'
    # Cards read "Application / Group": in a column they go in that order.
    _order = 'profile_id, group_category_id, group_id'
    _rec_name = 'group_id'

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
    group_id = fields.Many2one(
        'res.groups',
        string='Group',
        required=True,
        ondelete='cascade',
        index=True,
    )
    group_category_id = fields.Many2one(
        related='group_id.%s' % GROUP_CATEGORY_FIELD,
        string='Application',
        store=True,
        readonly=True,
    )
    color = fields.Integer(related='profile_id.color', readonly=True)
    member_count = fields.Integer(
        related='profile_id.member_count', string='Members',
    )
    other_profile_ids = fields.Many2many(
        'acl.profile',
        string='Also in profiles',
        compute='_compute_other_profile_ids',
        help='Other profiles of this map that give the same group.',
    )
    is_selector = fields.Boolean(
        string='Selector group',
        compute='_compute_is_selector',
        help='Made by a selector of this profile; the selector keeps it.',
    )
    is_pending = fields.Boolean(
        string='Pending',
        compute='_compute_is_pending',
        help='The map in force was edited: people of this profile get this '
             'group when its pending changes are applied.',
    )

    _sql_constraints = [
        (
            'profile_group_uniq',
            'unique(profile_id, group_id)',
            'A group is once in a profile.',
        ),
    ]

    def _compute_other_profile_ids(self):
        for row in self:
            row.other_profile_ids = self.search([
                ('map_id', '=', row.map_id.id),
                ('group_id', '=', row.group_id.id),
                ('id', '!=', row.id),
            ]).mapped('profile_id')

    def _compute_is_selector(self):
        selector_groups = set(self.env['acl.selector'].sudo().with_context(
            active_test=False,
        ).search([]).mapped('selector_group_id').ids)
        for row in self:
            row.is_selector = row.group_id.id in selector_groups

    def _compute_is_pending(self):
        pending = {}
        applied = {}
        for row in self:
            acl_map = row.map_id
            if acl_map.id not in pending:
                pending[acl_map.id] = acl_map._pending_user_ids() if acl_map else set()
                applied[acl_map.id] = acl_map._applied() if pending[acl_map.id] else {}
            users = row.profile_id.member_ids.mapped('user_id').filtered(
                lambda u, ids=pending[acl_map.id]: u.id in ids
            )
            row.is_pending = any(
                row.group_id.id not in applied[acl_map.id].get(user.id, set())
                for user in users
            )

    @api.model_create_multi
    def create(self, vals_list):
        """A group already in that profile is not doubled. The + of a board
        column gives the profile in the context, not in the values."""
        to_create = []
        found = self.browse()
        for vals in vals_list:
            profile_id = vals.get('profile_id') or self.env.context.get('default_profile_id')
            existing = self.search([
                ('profile_id', '=', profile_id),
                ('group_id', '=', vals.get('group_id')),
            ], limit=1) if profile_id and vals.get('group_id') else self
            if existing:
                found |= existing
                continue
            to_create.append(vals)
        created = super().create(to_create) if to_create else self.browse()
        return created | found

    def write(self, vals):
        """Dragging a card moves the group to the other profile. If that
        profile already has it, the dragged card takes the place of the one
        there: the board reads the card it moved once it is saved."""
        if 'profile_id' not in vals:
            return super().write(vals)
        target = self.env['acl.profile'].browse(vals['profile_id'])
        moving = self.browse()
        for row in self:
            if row.group_id not in moving.mapped('group_id'):
                moving |= row
        doubled = (self | self.search([
            ('profile_id', '=', target.id),
            ('group_id', 'in', moving.mapped('group_id').ids),
        ])) - moving
        for row in self:
            if row.profile_id != target:
                self.env['acl.event']._log(
                    'group_move',
                    _('%(group)s moved: %(old)s → %(new)s') % {
                        'group': row.group_id.display_name,
                        'old': row.profile_id.name,
                        'new': target.name,
                    },
                    acl_map=row.map_id,
                    group=row.group_id,
                )
        doubled.unlink()
        return super(AclProfileGroup, moving).write(vals)

    @api.model
    def _expand_profiles(self, profiles, domain, order=None):
        return expand_profiles(self, profiles, domain, order)

    @api.model
    def _board_action(self, acl_map, profile=None):
        title = _('Groups · %s') % acl_map.name
        return board_action(
            self, acl_map, title,
            _('No groups in this map yet'),
            _('Add a group with the + of a profile column, or drag a card '
              'to move it. The same group may be in several profiles.'),
            profile=profile,
        )
