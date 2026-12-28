# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Re-pin ``@pns_acl_manager`` when suite agents appear after this module."""
from odoo import api, models

from ..hooks import maybe_offer_knowledge, pin_pack_on_suite_agents


class AIAgent(models.Model):
    _inherit = 'ai.agent'

    def _register_hook(self):
        super()._register_hook()
        maybe_offer_knowledge(self.env, reason='registry_hook')

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if any(rec.code in ('pns_ai_mcp', 'pns_ai_chatboo') for rec in records):
            pin_pack_on_suite_agents(self.env)
        return records
