# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""What changed in a map since its original: undo it all, or accept it.

It says first, one by one, what would be undone. It writes the map only:
nobody's groups in Odoo change here.
"""

import json

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape as escape

from ..utils import map_original


class AclOriginalWizard(models.TransientModel):
    _name = 'acl.original.wizard'
    _description = 'Changes of a map since its original'

    map_id = fields.Many2one(
        'acl.map', string='Permission map', required=True, readonly=True,
        ondelete='cascade',
    )
    map_in_force = fields.Boolean(related='map_id.in_force')
    mode = fields.Selection(
        [('discard', 'Undo the changes'), ('accept', 'Accept the changes')],
        string='What to do', required=True, readonly=True, default='discard',
    )
    original_at = fields.Datetime(related='map_id.original_at')
    seen = fields.Text(
        string='Map when the list was shown', readonly=True,
        help='If somebody edits the map meanwhile, nothing is done: the list '
             'shown would not be what is undone.',
    )
    changes_html = fields.Html(
        string='Changes', compute='_compute_changes_html', sanitize=False,
    )

    @api.model
    def _open(self, acl_map, mode):
        acl_map._check_admin()
        if not acl_map._original_changes():
            raise UserError(_('This map has no changes to undo.'))
        wizard = self.create({
            'map_id': acl_map.id,
            'mode': mode,
            'seen': json.dumps(map_original.take(acl_map)),
        })
        if mode == 'accept':
            title = _('Accept changes')
        elif acl_map.in_force:
            title = _('Cancel pending changes')
        else:
            title = _('Discard changes')
        return {
            'type': 'ir.actions.act_window',
            'name': title,
            'res_model': self._name,
            'res_id': wizard.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    @api.depends('map_id')
    @api.depends_context('lang')
    def _compute_changes_html(self):
        for wizard in self:
            wizard.changes_html = '<ul class="mb-0">%s</ul>' % ''.join(
                '<li>%s</li>' % escape(text)
                for text in wizard.map_id._original_changes()
            )

    def action_confirm(self):
        self.ensure_one()
        acl_map = self.map_id
        acl_map._check_admin()
        if json.loads(self.seen or '{}') != map_original.take(acl_map):
            raise UserError(_(
                'The map was edited after this list was shown. Close it and '
                'open it again to see what would be undone now.'
            ))
        if self.mode == 'accept':
            acl_map._accept_changes()
        else:
            acl_map._discard_changes()
        return acl_map._open_form()
