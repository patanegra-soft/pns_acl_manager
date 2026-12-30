# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
# Odoo 15: the owl1 module with this manifest (i.sh, t.sh and install_flat.sh
# install it as __manifest__.py). Assets go here; 15 has no web.assets_backend
# template to inherit. The rest matches __manifest__.py.

{
    'name': 'ACL Manager',
    'version': '15.0.3.0.79',
    'category': 'Patanegra AI/Agents',
    'summary': 'Permission maps of profiles; history before each put in force; agentic advice.',
    'description': """
Part of Patanegra Soft Suite (pns_suite).

Agentic access-control manager (Apache-2.0). It does not replace Odoo
security: it says who holds which Odoo groups, and writes it.

- acl.map: a permission map, the profiles that apply at one time. One map
  is in force; the others wait.
- acl.profile: what some people share. A person is in one profile of a
  map, plus their own extras. A group may be in several profiles.
- Users and Groups boards: move people and groups between profiles.
- acl.selector: pick records of a model without its menus or form.
- Snapshot: a map made from what Odoo holds now. It takes nothing away
  from anybody.
- Put in force: first a copy of what Odoo holds goes to the history, then
  the map is written all at once. Changes made by hand in Odoo are asked
  about first; the module agent words each question in the user's language.
- acl.history: never changed nor deleted. Copy it onto a map, put it in
  force or export it.
- Copy, export and import maps as JSON. Importing writes no access rows.
- acl.event: the log of what happened, with a chip per kind.

Settings-only (base.group_system). Wire providers on the ACL Manager agent
under AI -> Agents.

See static/description/index.html for the English Apps description.
""",
    'author': 'PATANEGRA Soft',
    'website': 'https://github.com/patanegra-soft/pns_acl_manager',
    # Apache License 2.0 — see LICENSE file
    'license': 'Other OSI approved licence',
    'depends': [
        'base',
        'pns_base',
        'pns_ai_mcp',
    ],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/ai_agent_data.xml',
        'data/user_groups_view.xml',
        'views/acl_map_views.xml',
        'views/acl_profile_views.xml',
        'views/acl_profile_member_views.xml',
        'views/acl_profile_group_views.xml',
        'views/acl_history_views.xml',
        'views/acl_event_views.xml',
        'views/acl_safeguard_views.xml',
        'wizard/acl_snapshot_wizard_views.xml',
        'wizard/acl_force_wizard_views.xml',
        'wizard/acl_copy_wizard_views.xml',
        'wizard/acl_map_import_wizard_views.xml',
        'wizard/acl_original_wizard_views.xml',
        'wizard/acl_restrictions_wizard_views.xml',
        'wizard/acl_tools_wizard_views.xml',
        'wizard/acl_exempt_report_views.xml',
        'views/res_users_views.xml',
        'views/res_groups_views.xml',
        'views/acl_menus.xml',
        'views/res_config_settings_mcp_agents_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'pns_acl_manager/static/src/css/acl_board.css',
            'pns_acl_manager/static/src/js/acl_tools_v14.js',
            'pns_acl_manager/static/src/js/acl_board_v14.js',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
    'post_init_hook': 'post_init_hook',
    'uninstall_hook': 'uninstall_hook',
}
