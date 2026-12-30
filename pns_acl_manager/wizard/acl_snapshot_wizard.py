# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Snapshot: what Odoo holds now, ordered into a few profiles, saved as a new
map that is not in force. Nobody's permissions change."""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.pns_base.utils.compat import USER_GROUPS_FIELD

from ..models.acl_profile import NAME_SOURCES, _sign_name, proposal_vals

# Differences allowed on a fresh snapshot. A starting point, not a rule.
STARTING_DIFFERENCES = 8


class AclSnapshotWizard(models.TransientModel):
    _name = 'acl.snapshot.wizard'
    _description = 'Snapshot'

    name = fields.Char(
        string='Map name',
        default=lambda self: self.env['acl.map']._default_name(),
    )
    description = fields.Text(string='Description')
    max_differences = fields.Integer(
        string='Differences allowed',
        default=STARTING_DIFFERENCES,
        help='Two people share a profile when what they hold differs in at '
             'most this many groups. 0 makes one profile per exact set. What '
             'a person holds beyond the profile stays with them as extra '
             'groups.',
    )
    line_ids = fields.One2many(
        'acl.snapshot.wizard.line', 'wizard_id', string='Profiles',
    )
    user_count = fields.Integer(string='Users', readonly=True)
    profile_count = fields.Integer(string='Profiles', readonly=True)
    exempt_count = fields.Integer(string='Exempt users left out', readonly=True)
    summary = fields.Text(string='Summary', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        """A new draft reads Odoo, unless the caller brings its own rows.
        Administrators only, and checked before reading anybody."""
        self.env['acl.map']._check_admin()
        for vals in vals_list:
            if 'line_ids' not in vals:
                vals.update(self._draft(
                    vals.get('max_differences', STARTING_DIFFERENCES),
                ))
        return super().create(vals_list)

    @api.model
    def _draft(self, max_differences):
        Map = self.env['acl.map']
        Users = self.env['res.users'].sudo()
        Naming = self.env['acl.naming.service']
        drafts = Map._draft_profiles(Map._live_picks(), max_differences)
        exempt = Users.search([('share', '=', False)]).filtered(
            lambda u: u._acl_is_exempt(),
        )
        people = sum(len(draft['user_ids']) for draft in drafts)
        lines = []
        for index, draft in enumerate(drafts, start=1):
            lines.append((0, 0, {
                'sequence': index,
                'name': Naming._name_for_groups(self.env['res.groups'].browse(draft['group_ids'])),
                'name_source': 'heuristic',
                'group_ids': [(6, 0, draft['group_ids'])],
                'user_ids': [(6, 0, draft['user_ids'])],
            }))
        return {
            'profile_count': len(drafts),
            'user_count': people,
            'exempt_count': len(exempt),
            'summary': _(
                '%(profiles)s profiles from %(users)s people. A profile is what '
                'its people share; what one of them holds beyond it stays with '
                'that person. Saving makes a map that is not in force.'
            ) % {'profiles': len(drafts), 'users': people},
            'line_ids': lines,
        }

    @api.model
    def action_open(self):
        self.env['acl.map']._check_admin()
        return self.create({})._reopen()

    def action_regroup(self):
        """Group the same people again with another number of differences."""
        self.ensure_one()
        self.env['acl.map']._check_admin()
        self.line_ids.unlink()
        self.write(self._draft(self.max_differences))
        return self._reopen()

    def _reopen(self):
        """Show this draft again: a button that returns nothing closes the
        dialog, and the draft (names included) goes with it."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Snapshot'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    def action_propose(self):
        """Ask the ACL Manager agent in the background; the progress dialog
        follows it and comes back to this draft."""
        self.ensure_one()
        self.env['acl.map']._check_admin()
        return self.env['pns.progress.job']._launch(
            _('Propose names and descriptions'),
            self._name, '_propose_job',
            args=[self.id],
            key='pns_acl_manager.propose.snapshot.%s' % self.id,
            done_action='pns_acl_manager.action_acl_snapshot_reopen',
            done_label=_('Back to the snapshot'),
        )

    @api.model
    def _reopen_last(self):
        """The caller's latest draft again (where the progress dialog goes
        back to); a new one if it is gone."""
        draft = self.search([('create_uid', '=', self.env.uid)], order='id desc', limit=1)
        return draft._reopen() if draft else self.action_open()

    @api.model
    def _propose_job(self, job, wizard_id):
        """Worker of ``pns.progress.job``: name and description of the rows
        of a draft."""
        draft = self.browse(wizard_id).exists()
        if not draft:
            raise UserError(_('The snapshot is gone. Take it again.'))
        asked = draft._lines_to_propose()
        job.step(10, _('Asking the ACL Manager agent'))
        draft._propose_lines()
        return {
            'message': _('Names and descriptions proposed. A name a person wrote and a description already written stay. Go back to the snapshot.'),
            'tiles': [
                {'label': _('Profiles'), 'value': len(draft.line_ids), 'tone': 'info'},
                {'label': _('Asked'), 'value': len(asked), 'tone': 'success'},
            ],
            'table': {
                'columns': [_('Name'), _('Description')],
                'rows': [[line.name or '', line.description or ''] for line in asked],
            },
        }

    def _lines_to_propose(self):
        self.ensure_one()
        return self.line_ids.filtered(lambda line: line.name_source != 'person'
                                      or not (line.description or '').strip())

    def _propose_lines(self):
        """Name and description of each row from the ACL Manager agent. A
        name a person wrote and a description already written stay."""
        self.ensure_one()
        asked = self._lines_to_propose()
        if not asked:
            return True
        mapping, source = self.env['acl.naming.service']._propose_for_packages([
            {
                'id': line.id,
                'name': line.name if line.name_source == 'person' else '',
                'user_count': len(line.user_ids),
                'groups': line.group_ids,
            }
            for line in asked
        ])
        for line in asked:
            vals = proposal_vals(line, mapping.get(line.id), source)
            if vals:
                line.write(vals)
        return True

    def action_save(self):
        self.ensure_one()
        self.env['acl.map']._check_admin()
        name = (self.name or '').strip()
        if not name:
            raise UserError(_('Give the map a name before saving.'))
        if self.line_ids.filtered(lambda l: not (l.name or '').strip()):
            raise UserError(_('Every profile needs a name before saving.'))
        acl_map = self.env['acl.map'].with_context(acl_event=True).create({
            'name': name,
            'description': self.description or self.summary,
        })
        picks = {
            user.id: set(user.sudo()[USER_GROUPS_FIELD].ids)
            for user in self.line_ids.mapped('user_ids')
        }
        acl_map._fill([
            {
                'name': line.name.strip(),
                'name_source': line.name_source or 'person',
                'description': (line.description or '').strip() or False,
                'group_ids': line.group_ids.ids,
                'user_ids': line.user_ids.ids,
            }
            for line in self.line_ids.sorted('sequence')
        ], picks, {
            # The companies each person enters today.
            user.id: user.sudo().company_ids.ids
            for user in self.line_ids.mapped('user_ids')
        })
        acl_map._keep_original()
        self.env['acl.event']._log(
            'snapshot',
            _('Snapshot saved as "%(name)s" (%(profiles)s profiles, %(users)s '
              'people)') % {
                'name': acl_map.name,
                'profiles': len(acl_map.profile_ids),
                'users': len(acl_map.member_ids),
            },
            acl_map=acl_map,
        )
        return acl_map._open_form()


class AclSnapshotWizardLine(models.TransientModel):
    _name = 'acl.snapshot.wizard.line'
    _description = 'Snapshot: one profile'
    _order = 'sequence, id'

    wizard_id = fields.Many2one(
        'acl.snapshot.wizard', required=True, ondelete='cascade',
    )
    sequence = fields.Integer(string='Sequence', default=10)
    name = fields.Char(
        string='Profile name',
        help='The job of these people. Propose names and descriptions '
             'renames only the profiles a machine named; write or correct it '
             'as you like.',
    )
    name_source = fields.Selection(
        NAME_SOURCES, string='Named by', default='person', readonly=True,
    )
    description = fields.Char(
        string='Description',
        help='What this profile lets its people do, and what not, in one '
             'sentence. Propose names and descriptions fills it only where '
             'it is empty; write or correct it as you like.',
    )
    group_ids = fields.Many2many(
        'res.groups',
        string='Shared groups',
        help='What every person of this profile holds. Groups that come along '
             'with another one are left out.',
    )
    user_ids = fields.Many2many(
        'res.users', string='Users', domain=[('share', '=', False)],
    )
    user_count = fields.Integer(string='Number of users', compute='_compute_counts')
    extra_count = fields.Integer(
        string='Extra groups',
        compute='_compute_counts',
        help='Groups these people hold beyond the profile, added up. Fewer '
             'differences allowed means fewer extra groups and more profiles.',
    )

    @api.depends('group_ids', 'user_ids')
    def _compute_counts(self):
        Map = self.env['acl.map']
        for line in self:
            line.user_count = len(line.user_ids)
            line.extra_count = sum(
                len(Map._own_extras(
                    user.sudo()[USER_GROUPS_FIELD].ids, line.group_ids.ids,
                ))
                for user in line.user_ids
            )

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([_sign_name(dict(vals)) for vals in vals_list])

    def write(self, vals):
        return super().write(_sign_name(dict(vals)))
