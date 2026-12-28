# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""The name of a profile (the job of its people) and its description (what
it lets them do, and what not), from the ACL Manager agent. When the agent
does not answer, the name comes from the group categories and the
description stays empty."""

import json
import logging
import re

from odoo import _, api, models
from odoo.exceptions import UserError

from odoo.addons.pns_base.utils.compat import GROUP_CATEGORY_FIELD

from ..utils import agent_reply

_logger = logging.getLogger(__name__)

ACL_AGENT_CODE = 'pns_acl_manager'

# Most used group categories that make a name when the agent does not answer.
HEURISTIC_CATEGORIES = 3

_SYSTEM_PROMPT = (
    'You name and describe Odoo access profiles. Each profile is a set of '
    'Odoo groups that some people share. For each one give: "name", the job '
    'of its people as a person in the company would say it, one to four '
    'words, like a job title or a department (for example Sales, '
    'Technician, Management and accounting); and "description", one plain '
    'sentence with what they can do, and what they cannot that a reader '
    'would expect to check (accounting, invoicing, purchases, sales, '
    'settings), without repeating the name. When a profile brings a name '
    'that a person wrote, keep it and describe that job. Two profiles of '
    'the list never get the same name. A profile without groups only logs '
    'in. Reply with JSON only, no markdown, no commentary. Shape: '
    '{"profiles":[{"id": <int>, "name": "<job>", "description": '
    '"<sentence>"}]}. No technical ids. Write in the language of the locale.'
)


class AclNamingService(models.AbstractModel):
    _name = 'acl.naming.service'
    _description = 'Profile names and descriptions'

    @api.model
    def _propose_for_profiles(self, profiles):
        """``({profile_id: {'name', 'description'}}, 'ai' | 'heuristic')``."""
        profiles = profiles.exists()
        return self._propose_for_packages([
            {
                'id': profile.id,
                'name': profile.name if profile.name_source == 'person' else '',
                'user_count': len(profile.member_ids),
                'groups': profile.group_ids,
            }
            for profile in profiles
        ])

    @api.model
    def _propose_for_packages(self, packages):
        """For packages ``{id, name, user_count, groups}`` (``name``: one a
        person wrote, or empty): ``({id: {'name', 'description'}},
        'ai' | 'heuristic')``. Administrators only: it spends the agent."""
        self.env['acl.map']._check_admin()
        if not packages:
            return {}, 'heuristic'
        try:
            mapping = self._propose_via_ai(packages)
            if mapping:
                return mapping, 'ai'
        except UserError as exc:
            _logger.info('ACL naming: no AI answer, group names: %s', exc)
        except Exception:
            _logger.warning('ACL naming: AI failed, group names', exc_info=True)
        return self._propose_via_heuristic(packages), 'heuristic'

    @api.model
    def _name_for_groups(self, groups):
        """The most used categories of the groups (no AI)."""
        votes = {}
        for group in groups or ():
            category = group[GROUP_CATEGORY_FIELD] if GROUP_CATEGORY_FIELD in group._fields else False
            label = category.display_name if category else (group.display_name or group.name)
            votes[label] = votes.get(label, 0) + 1
        if not votes:
            return _('Logs in only, no groups')
        ranked = sorted(votes.items(), key=lambda item: (-item[1], item[0]))
        return ', '.join(label for label, _count in ranked[:HEURISTIC_CATEGORIES])

    @api.model
    def _propose_via_heuristic(self, packages):
        return {
            package['id']: {
                'name': self._name_for_groups(package.get('groups')),
                'description': '',
            }
            for package in packages
        }

    @api.model
    def _propose_via_ai(self, packages):
        if 'ai.execution.engine' not in self.env:
            raise UserError(_('The AI engine is not installed.'))
        payload = [
            {
                'id': package['id'],
                'name': package.get('name') or '',
                'user_count': package.get('user_count') or 0,
                'groups': [
                    group.display_name or group.name
                    for group in (package.get('groups') or [])[:40]
                ],
            }
            for package in packages
        ]
        locale = self.env.context.get('lang') or self.env.user.lang or 'en_US'
        messages = [
            {'role': 'system', 'content': _SYSTEM_PROMPT},
            {'role': 'user', 'content': 'Locale: %s\nName and describe each profile:\n%s' % (
                locale, json.dumps(payload, ensure_ascii=False, indent=2),
            )},
        ]
        response = self.env['ai.execution.engine']._chat_completion(
            ACL_AGENT_CODE, messages,
        )
        data = agent_reply.parse_json(agent_reply.read_text(response))
        allowed = {package['id'] for package in packages}
        out = {}
        for item in agent_reply.items(data, 'profiles'):
            try:
                pid = int(item.get('id'))
            except (AttributeError, TypeError, ValueError):
                continue
            name = re.sub(r'\s+', ' ', str(item.get('name') or '')).strip()
            description = re.sub(r'\s+', ' ', str(item.get('description') or '')).strip()
            if pid in allowed and (name or description):
                out[pid] = {'name': name, 'description': description}
        if not out:
            raise UserError(_('The ACL Manager agent returned no usable names.'))
        return out
