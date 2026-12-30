# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Users: their profile in the map in force, and who is exempt."""

from odoo import SUPERUSER_ID, _, api, fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    acl_member_ids = fields.One2many(
        'acl.profile.member', 'user_id', string='ACL members',
        groups='base.group_system',
    )
    acl_in_map_ids = fields.Many2many(
        'acl.map',
        string='In permission maps',
        compute='_compute_acl_in_map_ids',
        search='_search_acl_in_map_ids',
        groups='base.group_system',
        help='Maps that have this person in a profile. The + of the Users '
             'board offers only who is not in its map yet.',
    )
    acl_profile_id = fields.Many2one(
        'acl.profile',
        string='ACL profile',
        compute='_compute_acl_profile_id',
        inverse='_inverse_acl_profile_id',
        groups='base.group_system',
        help='This person\'s profile in the map in force. Changing it moves '
             'them; their groups change on the next put in force.',
    )
    acl_map_id = fields.Many2one(
        'acl.map',
        string='ACL map in force',
        compute='_compute_acl_profile_id',
        groups='base.group_system',
    )
    acl_exempt_reason = fields.Selection(
        [
            ('superuser', 'Superuser'),
            ('external', 'Portal or public user'),
            ('not_internal', 'Not an internal user'),
            ('settings', 'Settings administrator'),
        ],
        string='Exempt from ACL Manager',
        compute='_compute_acl_exempt_reason',
        groups='base.group_system',
        help='No map changes the groups of an exempt person, except See '
             'confidential information: it follows their profile in the map in '
             'force; in no profile they keep it, unless the map is strict with '
             'exempt users. Odoo decides who is exempt: '
             'Administration: Settings, or the user type.',
    )

    @api.depends('acl_member_ids.map_id')
    def _compute_acl_in_map_ids(self):
        for user in self:
            user.acl_in_map_ids = user.sudo().acl_member_ids.mapped('map_id')

    def _search_acl_in_map_ids(self, operator, value):
        """``=`` / ``in``: people in those maps. ``!=`` / ``not in``: people
        in none of them (also people in no map at all)."""
        if isinstance(value, int):
            values = [value]
        elif not value or isinstance(value, str):
            values = []
        else:
            values = list(value)  # list, tuple, or the set Odoo 19 passes
        map_ids = [v for v in values if isinstance(v, int)]
        members = self.env['acl.profile.member'].sudo().search([
            ('map_id', 'in', map_ids),
        ])
        user_ids = members.mapped('user_id').ids
        if operator in ('!=', 'not in'):
            return [('id', 'not in', user_ids)]
        return [('id', 'in', user_ids)]

    def _compute_acl_exempt_reason(self):
        for user in self:
            user.acl_exempt_reason = user._acl_exempt_code() if user.id else False

    def _acl_map_in_force(self):
        return self.env['acl.map'].sudo().search([('in_force', '=', True)], limit=1)

    @api.depends('acl_member_ids.profile_id')
    def _compute_acl_profile_id(self):
        in_force = self._acl_map_in_force()
        for user in self:
            member = user.sudo().acl_member_ids.filtered(
                lambda m, mid=in_force.id: m.map_id.id == mid
            )[:1] if in_force else self.env['acl.profile.member']
            user.acl_profile_id = member.profile_id
            user.acl_map_id = in_force

    def _inverse_acl_profile_id(self):
        Member = self.env['acl.profile.member']
        in_force = self._acl_map_in_force()
        for user in self:
            if not in_force:
                continue
            if not user.acl_profile_id:
                user.acl_member_ids.filtered(
                    lambda m, mid=in_force.id: m.map_id.id == mid
                ).unlink()
                continue
            Member.create({
                'profile_id': user.acl_profile_id.id,
                'user_id': user.id,
            })

    @api.model_create_multi
    def create(self, vals_list):
        users = super().create(vals_list)
        users._acl_join_default_profile()
        return users

    def _acl_join_default_profile(self):
        """New internal users join the map's default profile (pending until
        the map is put in force again)."""
        in_force = self._acl_map_in_force()
        default = in_force.profile_ids.filtered('is_default')[:1]
        if not default:
            return
        Member = self.env['acl.profile.member'].sudo()
        for user in self:
            if not user._acl_is_exempt():
                Member.create({'profile_id': default.id, 'user_id': user.id})
                in_force._join_original(default, user)

    def _acl_is_exempt(self):
        """Exempt: no map rewrites their groups, except the key of the
        confidential information (``acl.map._planned_key``)."""
        self.ensure_one()
        return bool(self._acl_exempt_code())

    def _acl_exempt_code(self):
        """Why this person is exempt, or False. The one place that says so."""
        self.ensure_one()
        if self.id == SUPERUSER_ID:
            return 'superuser'
        if self.share:
            return 'external'
        if not self.has_group('base.group_user'):
            return 'not_internal'
        if self.has_group('base.group_system'):
            return 'settings'
        return False

    @api.model
    def action_acl_exempt(self):
        """The Exempt users menu: who they are and why."""
        self.env['acl.map']._check_admin()
        report = self.env['acl.exempt.report'].create({})
        return {
            'type': 'ir.actions.act_window',
            'name': _('Exempt users'),
            'res_model': 'acl.exempt.report',
            'res_id': report.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    @api.model
    def _acl_groups_closure(self, group_ids):
        """Group ids with every group they imply, transitively."""
        Group = self.env['res.groups'].sudo()
        closure = set()
        stack = list(group_ids)
        while stack:
            gid = stack.pop()
            if gid in closure:
                continue
            closure.add(gid)
            stack.extend(
                g.id for g in Group.browse(gid).implied_ids if g.id not in closure
            )
        return closure

    @api.model
    def _acl_groups_choices(self, group_ids):
        """Leave out every group that another one of the set already implies:
        what a person actually picked, without what came along with it."""
        Group = self.env['res.groups'].sudo()
        choices = set(group_ids)
        for gid in sorted(choices):
            if gid not in choices:
                continue
            below = self._acl_groups_closure(Group.browse(gid).implied_ids.ids)
            below.discard(gid)
            choices -= below
        return choices
