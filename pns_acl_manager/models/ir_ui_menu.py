# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Hide the menus of models a person may only select (acl.selector)."""

from odoo import api, models


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def _acl_master_menu_ids_to_hide(self):
        """Menus whose window action opens a selector-only model."""
        names = self.env['acl.selector']._models_selector_only_for_user()
        if not names:
            return set()
        actions = self.env['ir.actions.act_window'].sudo().search([
            ('res_model', 'in', list(names)),
        ])
        if not actions:
            return set()
        refs = {'ir.actions.act_window,%s' % i for i in actions.ids}
        return set(self.sudo().search([('action', 'in', list(refs))]).ids)

    @api.model
    def _visible_menu_ids(self, debug=False):
        visible = set(super()._visible_menu_ids(debug=debug))
        return visible - self._acl_master_menu_ids_to_hide()
