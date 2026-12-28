# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Groups: which ACL profiles give them."""

from odoo import api, fields, models


class ResGroups(models.Model):
    _inherit = 'res.groups'

    acl_profile_group_ids = fields.One2many(
        'acl.profile.group',
        'group_id',
        string='In ACL profiles',
        groups='base.group_system',
    )

    @api.model
    def _acl_refresh_user_groups_view(self):
        """Rebuild the groups tab of the user form before this module adds
        its own view to that form.

        Odoo rebuilds it whenever a group is created or changed. When it is
        out of step (a group drawn as a checkbox that Odoo now offers in a
        list), any view added to the user form fails validation on install.
        Odoo 18 and later have no such generated tab: nothing to do.
        """
        if hasattr(self, '_update_user_groups_view'):
            self._update_user_groups_view()
