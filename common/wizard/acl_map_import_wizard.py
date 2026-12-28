# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Import a map, or a history file, as a new map that is not in force."""

import base64
import json

from odoo import _, fields, models
from odoo.exceptions import UserError

from odoo.addons.pns_acl_manager.utils import map_io


class AclMapImportWizard(models.TransientModel):
    _name = 'acl.map.import.wizard'
    _description = 'Import a map'
    _inherit = ['pns.operation.report.wizard']

    json_file = fields.Binary(string='JSON file', required=True, attachment=False)
    json_filename = fields.Char(string='File name')
    map_id = fields.Many2one(
        'acl.map', string='Imported map', readonly=True, ondelete='set null',
    )

    def action_import(self):
        self.ensure_one()
        self.env['acl.map']._check_admin()
        if not self.json_file:
            raise UserError(_('Choose the JSON file of a map.'))
        try:
            data = json.loads(base64.b64decode(self.json_file).decode('utf-8'))
        except (ValueError, UnicodeDecodeError) as exc:
            raise UserError(_('The file is not JSON: %s') % exc) from exc
        result = map_io.import_file(self.env, data)
        self.map_id = result.acl_map
        return self._apply_operation_result(
            view_xmlid='pns_acl_manager.view_acl_map_import_wizard_result_form',
            created=len(result.created),
            skipped=len(result.skipped),
            created_names=result.created,
            skipped_names=result.skipped,
            warnings=result.warnings,
        )

    def action_open_map(self):
        self.ensure_one()
        return self.map_id._open_form()
