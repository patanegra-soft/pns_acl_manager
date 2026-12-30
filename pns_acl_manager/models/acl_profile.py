# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Profile: the permissions a set of people share, inside one map."""

import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Who wrote a profile's name. A person who writes it, or corrects it, is the
# last word: Propose names and descriptions only renames the ones a machine
# wrote.
NAME_SOURCES = [
    ('ai', 'AI'),
    ('heuristic', 'Group names (no AI answer)'),
    ('person', 'Person'),
]


def proposal_vals(record, proposal, source):
    """What a proposal ``{'name', 'description'}`` changes on a profile or a
    snapshot row: the name if a machine wrote it, the description if it is
    empty."""
    vals = {}
    if not proposal:
        return vals
    if record.name_source != 'person' and proposal.get('name'):
        vals.update(name=proposal['name'], name_source=source)
    if not (record.description or '').strip() and proposal.get('description'):
        vals['description'] = proposal['description']
    return vals


def _sign_name(vals):
    """A name written without saying who wrote it was written by a person."""
    if 'name' in vals and 'name_source' not in vals:
        vals['name_source'] = 'person'
    return vals


class AclProfile(models.Model):
    _name = 'acl.profile'
    _description = 'Profile'
    _order = 'sequence, name'

    name = fields.Char(
        string='Name',
        required=True,
        help='The job of the people in this profile. Propose names and '
             'descriptions renames only the profiles a machine named; one a '
             'person wrote stays.',
    )
    name_source = fields.Selection(
        NAME_SOURCES,
        string='Named by',
        default='person',
        readonly=True,
    )
    code = fields.Char(
        string='Code',
        required=True,
        index=True,
        help='Stable technical code inside the map (e.g. office).',
    )
    sequence = fields.Integer(string='Sequence', default=10)
    color = fields.Integer(string='Card colour')
    is_default = fields.Boolean(
        string='Join new users',
        default=False,
        help='New internal users join this profile when its map is in force. '
             'Their groups change on the next put in force. At most one per '
             'map.',
    )
    description = fields.Text(
        string='Description',
        help='What this profile lets its people do, and what not, in one '
             'sentence. Propose names and descriptions fills it only where '
             'it is empty; anybody may write or correct it.',
    )
    map_id = fields.Many2one(
        'acl.map',
        string='Permission map',
        required=True,
        ondelete='cascade',
        index=True,
    )
    map_in_force = fields.Boolean(
        related='map_id.in_force', string='Map in force',
    )
    profile_group_ids = fields.One2many(
        'acl.profile.group', 'profile_id', string='Profile groups',
    )
    group_ids = fields.Many2many(
        'res.groups',
        string='Groups',
        compute='_compute_group_ids',
        inverse='_inverse_group_ids',
        help='Odoo groups every member of this profile gets when its map is '
             'put in force.',
    )
    member_ids = fields.One2many(
        'acl.profile.member', 'profile_id', string='Members',
    )
    user_ids = fields.Many2many(
        'res.users',
        string='Users',
        compute='_compute_user_ids',
        inverse='_inverse_user_ids',
        domain=[('share', '=', False)],
        help='People in this profile. A person sits in one profile of the '
             'map: adding them here moves them from any other.',
    )
    selector_ids = fields.One2many(
        'acl.selector', 'profile_id', string='Selectors',
    )
    member_count = fields.Integer(string='Members', compute='_compute_counts')
    group_count = fields.Integer(string='Groups', compute='_compute_counts')
    selector_count = fields.Integer(
        string='Selectors', compute='_compute_counts',
    )
    extra_count = fields.Integer(
        string='Extra groups',
        compute='_compute_counts',
        help='Groups its members hold beyond the profile, added up.',
    )

    pending_count = fields.Integer(
        string='Pending people',
        compute='_compute_pending_count',
        help='People of this profile whose groups in Odoo are not yet what '
             'the map in force says.',
    )

    _sql_constraints = [
        (
            'map_code_uniq',
            'unique(map_id, code)',
            'A profile code is unique inside its map.',
        ),
    ]

    def init(self):
        """Up to 3.0.57 a profile kept its description in a field called
        function: it moves to the description, where it was empty."""
        super().init()
        cr = self.env.cr
        cr.execute("""
            SELECT 1 FROM information_schema.columns
             WHERE table_name = 'acl_profile' AND column_name = 'function'
        """)
        if not cr.fetchone():
            return
        cr.execute("""
            UPDATE acl_profile
               SET description = "function"
             WHERE COALESCE(TRIM("function"), '') != ''
               AND COALESCE(TRIM(description), '') = ''
        """)
        # Up to 3.0.57 a snapshot named each profile after one of its
        # people: a machine wrote that name, so Propose may replace it.
        cr.execute("""
            UPDATE acl_profile profile
               SET name_source = 'heuristic'
              FROM acl_profile_member member
              JOIN res_users users ON users.id = member.user_id
              JOIN res_partner partner ON partner.id = users.partner_id
             WHERE member.profile_id = profile.id
               AND COALESCE(partner.name, '') != ''
               AND POSITION(partner.name IN profile.name) > 0
        """)
        cr.execute('ALTER TABLE acl_profile DROP COLUMN IF EXISTS "function"')
        cr.execute('ALTER TABLE acl_profile DROP COLUMN IF EXISTS function_source')

    @api.depends('profile_group_ids.group_id')
    def _compute_group_ids(self):
        for profile in self:
            profile.group_ids = profile.profile_group_ids.mapped('group_id')

    def _inverse_group_ids(self):
        Row = self.env['acl.profile.group']
        for profile in self:
            wanted = set(profile.group_ids.ids)
            current = {row.group_id.id: row for row in profile.profile_group_ids}
            Row.browse([
                row.id for gid, row in current.items() if gid not in wanted
            ]).unlink()
            for gid in sorted(wanted - set(current)):
                Row.create({'profile_id': profile.id, 'group_id': gid})

    @api.depends('member_ids.user_id')
    def _compute_user_ids(self):
        for profile in self:
            profile.user_ids = profile.member_ids.mapped('user_id')

    def _inverse_user_ids(self):
        Member = self.env['acl.profile.member']
        for profile in self:
            current = {m.user_id.id: m for m in profile.member_ids}
            wanted = set(profile.user_ids.ids)
            Member.browse([
                m.id for uid, m in current.items() if uid not in wanted
            ]).unlink()
            for uid in sorted(wanted - set(current)):
                Member.create({'profile_id': profile.id, 'user_id': uid})

    def _compute_pending_count(self):
        for profile in self:
            profile.pending_count = len(profile.member_ids.filtered('is_pending'))

    @api.depends('member_ids.extra_group_ids', 'profile_group_ids', 'selector_ids')
    def _compute_counts(self):
        for profile in self:
            profile.member_count = len(profile.member_ids)
            profile.group_count = len(profile.profile_group_ids)
            profile.selector_count = len(profile.selector_ids)
            profile.extra_count = sum(
                len(member.extra_group_ids) for member in profile.member_ids
            )

    @api.constrains('is_default', 'map_id')
    def _check_one_default(self):
        for profile in self.filtered('is_default'):
            if self.search_count([
                ('map_id', '=', profile.map_id.id),
                ('is_default', '=', True),
                ('id', '!=', profile.id),
            ]):
                raise ValidationError(_(
                    'Only one profile of a map can take new users.'
                ))

    @api.model
    def _unique_code(self, acl_map, base, taken=None):
        slug = re.sub(r'[^a-z0-9_]+', '_', (base or 'profile').lower()).strip('_')
        slug = slug or 'profile'
        taken = set(taken or ())
        code = slug
        n = 1
        while code in taken or self.search_count([
            ('map_id', '=', acl_map.id), ('code', '=', code),
        ]):
            n += 1
            code = '%s_%s' % (slug, n)
        return code

    @api.model_create_multi
    def create(self, vals_list):
        taken = {}
        for vals in vals_list:
            if not vals.get('code') and vals.get('map_id'):
                acl_map = self.env['acl.map'].browse(vals['map_id'])
                used = taken.setdefault(acl_map.id, set())
                vals['code'] = self._unique_code(acl_map, vals.get('name'), used)
                used.add(vals['code'])
            _sign_name(vals)
        return super().create(vals_list)

    def write(self, vals):
        return super().write(_sign_name(dict(vals)))

    def _close_force_windows(self):
        """Put in force windows asking about these profiles go with them:
        their questions no longer stand, and the database refuses to empty
        a question and its answers at once."""
        cases = self.env['acl.force.case'].sudo().search([
            '|', '|', ('profile_id', 'in', self.ids),
            ('member_id.profile_id', 'in', self.ids),
            ('option_ids.profile_id', 'in', self.ids),
        ])
        cases.mapped('wizard_id').unlink()

    def unlink(self):
        self._close_force_windows()
        # A selector's group and rule are its own: they go with it.
        self.mapped('selector_ids').unlink()
        return super().unlink()

    # ── Board ───────────────────────────────────────────────────────────

    @api.model
    def board_resequence(self, profile_ids):
        """Keep the order a person gave the profiles of a map by dragging, in
        the columns of a board or in its left panel. Those the screen did not
        show (filtered out, or empty in the panel) stay in their place."""
        self.env['acl.map']._check_admin()
        # exists() does not keep the order on every Odoo.
        there = set(self.browse(profile_ids).exists().ids)
        shown = self.browse([pid for pid in dict.fromkeys(profile_ids) if pid in there])
        if len(shown.mapped('map_id')) != 1:
            return False
        moved = iter(shown)
        ordered = [
            next(moved) if profile in shown else profile
            for profile in self.search([('map_id', '=', shown.mapped('map_id').id)])
        ]
        for sequence, profile in enumerate(ordered, start=1):
            if profile.sequence != sequence:
                profile.sequence = sequence
        return True

    # ── Menus and buttons ───────────────────────────────────────────────

    def action_open_members(self):
        """The Users board of this profile's map, on this profile."""
        self.ensure_one()
        return self.env['acl.profile.member']._board_action(
            self.map_id, profile=self,
        )

    def action_open_groups(self):
        """The Groups board of this profile's map, on this profile."""
        self.ensure_one()
        return self.env['acl.profile.group']._board_action(
            self.map_id, profile=self,
        )

    def _to_propose(self):
        """The profiles a machine named or without a description."""
        return self.filtered(lambda profile: profile.name_source != 'person'
                             or not (profile.description or '').strip())

    def action_propose(self):
        """Ask the agent for the name and the description. A name a person
        wrote and a description already written are never replaced."""
        asked = self._to_propose()
        if not asked:
            return True
        mapping, source = self.env['acl.naming.service']._propose_for_profiles(asked)
        for profile in asked:
            vals = proposal_vals(profile, mapping.get(profile.id), source)
            if vals:
                profile.write(vals)
        return True
