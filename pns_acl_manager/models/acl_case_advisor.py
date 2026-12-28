# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""The agent's word on what was changed by hand.

The code decides which options a case has. The agent picks one of them and
writes the question and the reason in the language of whoever uses Odoo. If
it does not answer, or answers with an option the case does not have, the
case keeps what the code proposed.
"""

import json
import logging

from odoo import _, api, models
from odoo.exceptions import UserError

from ..utils import agent_reply
from .acl_naming_service import ACL_AGENT_CODE

_logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    'You help an Odoo administrator decide about permission changes that '
    'somebody made by hand, outside the permission map that is about to be '
    'put in force. For each case, pick exactly one key from its "options". '
    'Prefer keeping what people hold now unless the facts show it is a '
    'mistake. Write "question" (one or two plain sentences to the '
    'administrator, naming the person and the group) and "why" (one '
    'sentence) in the language of the locale. Reply with JSON only, no '
    'markdown: {"cases":[{"id": <int>, "choice": "<key>", "question": "...", '
    '"why": "..."}]}.'
)


class AclCaseAdvisor(models.AbstractModel):
    _name = 'acl.case.advisor'
    _description = 'Advice on changes made by hand'

    @api.model
    def _advise(self, cases):
        """Fill question, reason and choice of ``acl.force.case`` records.

        Returns the number of cases the agent answered. Administrators only:
        it spends the agent.
        """
        self.env['acl.map']._check_admin()
        if not cases:
            return 0
        if 'ai.execution.engine' not in self.env:
            raise UserError(_('The AI engine is not installed.'))
        payload = []
        for case in cases:
            payload.append({
                'id': case.id,
                'kind': case.kind,
                'person': ', '.join((case.user_id | case.user_ids).mapped('name')),
                'group': case.group_id.display_name or '',
                'profile': case.profile_id.name or '',
                'facts': case.reason or '',
                'proposed': case.choice_id.key or '',
                'options': [
                    {'key': option.key, 'label': option.label}
                    for option in case.option_ids
                ],
            })
        locale = self.env.context.get('lang') or self.env.user.lang or 'en_US'
        messages = [
            {'role': 'system', 'content': _SYSTEM_PROMPT},
            {'role': 'user', 'content': 'Locale: %s\nCases:\n%s' % (
                locale, json.dumps(payload, ensure_ascii=False, indent=2),
            )},
        ]
        response = self.env['ai.execution.engine']._chat_completion(
            ACL_AGENT_CODE, messages,
        )
        data = agent_reply.parse_json(agent_reply.read_text(response))
        by_id = {case.id: case for case in cases}
        answered = 0
        for item in agent_reply.items(data, 'cases'):
            try:
                case = by_id.get(int(item.get('id')))
            except (AttributeError, TypeError, ValueError):
                continue
            if not case:
                continue
            option = case.option_ids.filtered(
                lambda o, key=item.get('choice'): o.key == key
            )[:1]
            if not option:
                continue
            case.write({
                'choice_id': option.id,
                'question': str(item.get('question') or case.question)[:1000],
                'reason': str(item.get('why') or case.reason)[:1000],
                'proposed_by': 'ai',
            })
            answered += 1
        return answered
