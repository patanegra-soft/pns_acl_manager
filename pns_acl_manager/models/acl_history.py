# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""History: what Odoo held right before a map was put in force, and that map.

A record is made only then, and nobody changes or deletes it. What Odoo held
is read from Odoo, not from the map: what somebody changed by hand is in it
too. The map goes along with its profiles, as it was put in force.
"""

import json

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape as escape

from ..utils import acl_state, map_original


class AclHistory(models.Model):
    _name = 'acl.history'
    _description = 'History'
    _order = 'date desc, id desc'

    name = fields.Char(string='Name', readonly=True)
    date = fields.Datetime(string='Date', readonly=True, index=True)
    author_id = fields.Many2one(
        'res.users', string='By', readonly=True, ondelete='set null',
    )
    database = fields.Char(string='Database', readonly=True)
    map_id = fields.Many2one(
        'acl.map', string='Put in force', readonly=True, ondelete='set null',
        index=True,
        help='The map put in force right after this copy was taken.',
    )
    map_name = fields.Char(string='Map put in force', readonly=True)
    previous_map_id = fields.Many2one(
        'acl.map', string='In force before', readonly=True,
        ondelete='set null', index=True,
    )
    previous_map_name = fields.Char(string='Map in force before', readonly=True)
    state_json = fields.Text(string='State', readonly=True)
    map_json = fields.Text(
        string='The map', readonly=True,
        help='The map put in force, with its profiles, as it was then. '
             'Records from before 3.0.70 do not have it.',
    )
    user_count = fields.Integer(string='Internal users', readonly=True)
    handmade_group_count = fields.Integer(
        string='Groups made by hand', readonly=True,
    )
    access_count = fields.Integer(string='Access rows', readonly=True)
    rule_count = fields.Integer(string='Record rules', readonly=True)
    people_html = fields.Html(
        string='Users', compute='_compute_people_html', sanitize=False,
    )

    def _state(self):
        self.ensure_one()
        try:
            return json.loads(self.state_json or '{}')
        except ValueError:
            return {}

    @api.depends('state_json')
    @api.depends_context('lang')
    def _compute_people_html(self):
        reasons = dict(
            self.env['res.users']._fields['acl_exempt_reason']._description_selection(
                self.env,
            )
        )
        for record in self:
            rows = []
            for person in record._state().get('users') or ():
                groups = ', '.join(
                    acl_state.ref_label(ref) for ref in person.get('groups') or ()
                )
                rows.append(
                    '<tr%s><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
                        '' if person.get('active', True) else ' class="text-muted"',
                        escape(person.get('name') or ''),
                        escape(person.get('login') or ''),
                        escape(reasons.get(person.get('exempt'), '')),
                        escape(', '.join(person.get('companies') or ())),
                        escape(groups),
                    )
                )
            record.people_html = (
                '<table class="table table-sm o_acl_history_people"><thead><tr>'
                '<th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th>'
                '</tr></thead><tbody>%s</tbody></table>'
            ) % (
                escape(_('Name')), escape(_('Login')), escape(_('Exempt')),
                escape(_('Companies')), escape(_('Groups')), ''.join(rows),
            )

    @api.model
    def _capture(self, acl_map, previous):
        """Read Odoo and keep it, before ``acl_map`` is written."""
        state = acl_state.capture(self.env)
        now = fields.Datetime.now()
        stamp = fields.Datetime.context_timestamp(self, now).strftime('%Y-%m-%d %H:%M')
        # For whoever reads the exported file; here it is copied by id.
        from ..utils import map_io
        state['applied_map'] = map_io.export_map(acl_map)
        return self.sudo().create({
            'map_json': json.dumps(map_original.take(acl_map)),
            'name': '%s · %s' % (stamp, acl_map.name),
            'date': now,
            'author_id': self.env.user.id,
            'database': state['database'],
            'map_id': acl_map.id,
            'map_name': acl_map.name,
            'previous_map_id': previous.id if previous else False,
            'previous_map_name': previous.name if previous else False,
            'state_json': json.dumps(state, ensure_ascii=False),
            'user_count': len(state['users']),
            'handmade_group_count': len(state['groups']),
            'access_count': len(state['access']),
            'rule_count': len(state['rules']),
        })

    def write(self, vals):
        raise UserError(_('The history is never changed.'))

    def unlink(self):
        raise UserError(_('The history is never deleted.'))

    # ── Buttons: read it, never change it ───────────────────────────────

    def action_copy_onto_map(self):
        """Make a map, or replace one, from the map put in force then or
        from what Odoo held right before."""
        self.ensure_one()
        self.env['acl.map']._check_admin()
        wizard = self.env['acl.copy.wizard'].create({
            'source_history_id': self.id,
        })
        return wizard._reopen()

    def action_export(self):
        """Download what Odoo held then, as JSON."""
        self.ensure_one()
        self.env['acl.map']._check_admin()
        from odoo.addons.pns_base.utils import portable_io
        state = self._state()
        state['map_name'] = self.map_name or ''
        state['previous_map_name'] = self.previous_map_name or ''
        filename = portable_io.build_export_filename(
            self.env, 'acl_history', 'json', tag=self.map_name,
        )
        attachment = portable_io.write_json_attachment(self.env, filename, state)
        self.env['acl.event']._log(
            'export', _('History "%s" exported') % self.name, history=self,
        )
        return portable_io.open_export_wizard(
            self.env,
            dialog_title=_('Export a history record'),
            summary_text=_('History "%s" exported.') % self.name,
            count=1,
            attachment=attachment,
        )
