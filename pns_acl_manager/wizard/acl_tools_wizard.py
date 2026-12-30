# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Tools of ACL Manager: one wizard, no selector inside.

From the maps list: what is general (snapshot, import). From a form: what
acts on that record (a map or a history record), which comes as
``active_model`` / ``active_id``. Forms keep no buttons in their header:
everything special lives here, in Python and XML; the Tools button that
opens it is the only JavaScript of the module."""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# The record a form passes, and the field of this wizard that holds it.
RECORD_FIELDS = {
    'acl.map': 'map_id',
    'acl.history': 'history_id',
}


class AclToolsWizard(models.TransientModel):
    _name = 'acl.tools.wizard'
    _description = 'ACL tools'

    map_id = fields.Many2one(
        'acl.map', string='Permission map', ondelete='cascade',
        help='The map of the form Tools was opened from.',
    )
    history_id = fields.Many2one(
        'acl.history', string='History', ondelete='cascade',
        help='The history record of the form Tools was opened from.',
    )
    map_in_force = fields.Boolean(related='map_id.in_force')
    map_changes = fields.Integer(
        string='Changes not yet in Odoo', compute='_compute_map_changes',
    )

    map_edits = fields.Integer(
        string='Changes since the original', compute='_compute_map_edits',
    )
    map_has_original = fields.Boolean(
        string='Has an original', compute='_compute_map_edits',
    )

    @api.depends('map_id')
    def _compute_map_edits(self):
        for wizard in self:
            acl_map = wizard.map_id
            wizard.map_has_original = bool(acl_map and acl_map._original())
            wizard.map_edits = len(acl_map._original_changes()) if acl_map else 0

    @api.depends('map_id')
    def _compute_map_changes(self):
        for wizard in self:
            wizard.map_changes = (
                wizard.map_id.pending_count + wizard.map_id.hand_count
                + wizard.map_id.outside_count
                + wizard.map_id.safeguard_pending_count
                + wizard.map_id.confidential_pending_count
            )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        ctx = self.env.context
        field = RECORD_FIELDS.get(ctx.get('active_model'))
        if field and field in fields_list and ctx.get('active_id'):
            record = self.env[ctx['active_model']].browse(ctx['active_id']).exists()
            res[field] = record.id or False
        return res

    def _record(self, field):
        self.ensure_one()
        record = self[field]
        if not record:
            raise UserError(_('Open Tools from the record this acts on.'))
        return record

    # ── From the maps list ──────────────────────────────────────────────

    def action_snapshot(self):
        return self.env['acl.snapshot.wizard'].action_open()

    def action_open_import(self):
        self.env['acl.map']._check_admin()
        return self.env['ir.actions.actions']._for_xml_id(
            'pns_acl_manager.action_acl_map_import_wizard',
        )

    # ── From a map ──────────────────────────────────────────────────────

    def action_map_put_in_force(self):
        return self._record('map_id').action_put_in_force()

    def action_map_discard(self):
        return self.env['acl.original.wizard']._open(self._record('map_id'), 'discard')

    def action_map_accept(self):
        return self.env['acl.original.wizard']._open(self._record('map_id'), 'accept')

    def action_map_copy(self):
        return self._record('map_id').action_copy()

    def action_map_export(self):
        return self._record('map_id').action_export()

    def action_map_export_restrictions(self):
        return self._record('map_id').action_export_restrictions()

    def action_map_import_restrictions(self):
        return self.env['acl.restrictions.wizard']._open(self._record('map_id'))

    def action_map_propose(self):
        """The agent can take a while: it runs in the background and the
        progress dialog follows it."""
        acl_map = self._record('map_id')
        acl_map._check_admin()
        return self.env['pns.progress.job']._launch(
            _('Propose names and descriptions: %s') % acl_map.name,
            'acl.map', '_propose_job',
            args=[acl_map.id],
            key=acl_map.JOB_KEY % ('propose', acl_map.id),
            done_action='pns_acl_manager.action_acl_map_back',
            done_label=_('Back to the map'),
        )

    def action_map_count(self):
        """Count what the confidential lists hide: it reads every model that
        points at an account or a contact, in the background."""
        acl_map = self._record('map_id')
        acl_map._check_admin()
        return self.env['pns.progress.job']._launch(
            _('Count what it hides: %s') % acl_map.name,
            'acl.map', '_count_job',
            args=[acl_map.id],
            key=acl_map.JOB_KEY % ('count', acl_map.id),
            done_action='pns_acl_manager.action_acl_map_back',
            done_label=_('Back to the map'),
        )

    # ── From a history record ───────────────────────────────────────────

    def action_history_copy(self):
        return self._record('history_id').action_copy_onto_map()

    def action_history_export(self):
        return self._record('history_id').action_export()
