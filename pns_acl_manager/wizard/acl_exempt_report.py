# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Exempt users: who no map touches, and why. Read only."""

from odoo import api, fields, models


class AclExemptReport(models.TransientModel):
    _name = 'acl.exempt.report'
    _description = 'Exempt users'

    user_ids = fields.Many2many(
        'res.users',
        string='Exempt users',
        compute='_compute_exempt',
    )
    external_count = fields.Integer(
        string='Portal and public users',
        compute='_compute_exempt',
    )

    @api.depends_context('uid')
    def _compute_exempt(self):
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        exempt = Users.search([('share', '=', False)]).filtered(
            lambda u: u._acl_is_exempt(),
        )
        external = Users.search_count([('share', '=', True), ('active', '=', True)])
        for report in self:
            report.user_ids = exempt
            report.external_count = external
