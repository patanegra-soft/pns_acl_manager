# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Import restrictions onto a map: safeguards, confidential accounts and
confidential contacts, from a file, without touching its profiles."""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..utils import blocks, map_io


class AclRestrictionsWizard(models.TransientModel):
    _name = 'acl.restrictions.wizard'
    _description = 'Import restrictions onto a map'

    map_id = fields.Many2one(
        'acl.map', string='Permission map', required=True, readonly=True,
        ondelete='cascade',
    )
    map_in_force = fields.Boolean(related='map_id.in_force')
    json_file = fields.Binary(string='JSON file', attachment=False)
    json_filename = fields.Char(string='File name')
    replace = fields.Boolean(
        string='Take out what the file does not have',
        help='Off: what the file has is added to the map and nothing is '
             'taken out. On: the map ends with the restrictions of the file '
             'and no other.',
    )
    done = fields.Boolean(string='Imported', readonly=True)
    result_text = fields.Text(string='Result', readonly=True)
    result_html = fields.Html(
        string='Details', compute='_compute_result_html', sanitize=False,
    )

    @api.model
    def _open(self, acl_map):
        acl_map._check_admin()
        return self.create({'map_id': acl_map.id})._reopen()

    def _reopen(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Import restrictions'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    @api.depends('result_text')
    def _compute_result_html(self):
        for wizard in self:
            wizard.result_html = blocks.html(wizard.result_text)

    def action_import(self):
        self.ensure_one()
        self.map_id._check_admin()
        if not self.json_file:
            raise UserError(_('Choose the JSON file.'))
        importer, added, removed = map_io.import_restrictions(
            self.map_id, map_io.load(self.json_file), replace=self.replace,
        )
        said = [(title, names) for title, names in (
            (_('Added to the map'), added),
            (_('Taken out of the map'), removed),
            (_('Safeguards made in this database'), importer.created),
            (_('Left out'), importer.skipped),
            (_('Warnings'), importer.warnings),
        ) if names]
        if not added and not removed:
            said.insert(0, (_('The map already had it: nothing changed.'), []))
        self.write({
            'done': True, 'json_file': False, 'result_text': blocks.text(said),
        })
        return self._reopen()

    def action_open_map(self):
        self.ensure_one()
        return self.map_id._open_form()
