# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Copy a map, or a history record, onto a new map or onto another map.

From a map: the same profiles, groups, selectors, people and extras.
From the history, one of two: the map put in force then, with its own
profiles; or profiles made from what Odoo held right before, the way a
snapshot does. For the second, a group made by hand that is gone can be made
again as it was, with nobody in it. The history record itself never changes.

A map that is copied onto is saved first as another map, unless what it holds
is kept already. At the end it says what was saved and what is pending.
"""

import json

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..utils import acl_state, blocks, map_original

STARTING_DIFFERENCES = 8


class AclCopyWizard(models.TransientModel):
    _name = 'acl.copy.wizard'
    _description = 'Copy onto a map'

    source_map_id = fields.Many2one(
        'acl.map', string='Copy map', readonly=True, ondelete='cascade',
    )
    source_history_id = fields.Many2one(
        'acl.history', string='Copy history', readonly=True,
        ondelete='cascade',
    )
    has_history_map = fields.Boolean(
        string='The history has the map', compute='_compute_has_history_map',
    )
    history_part = fields.Selection(
        [
            ('map', 'The map put in force, with its profiles'),
            ('odoo', 'What Odoo held right before'),
        ],
        string='What to copy',
        help='The map as it was put in force then; what no longer exists in '
             'Odoo is left out. Or what each person held right before, to '
             'undo that put in force: its profiles are made again by joining '
             'people who held nearly the same.',
    )
    target_map_id = fields.Many2one(
        'acl.map',
        string='Onto map',
        ondelete='cascade',
        help='Empty: a new map. A map chosen here is emptied and gets what is '
             'copied; if it is in force, the copy is pending until it is put '
             'in force again.',
    )
    target_in_force = fields.Boolean(
        related='target_map_id.in_force', string='Target in force',
    )
    name = fields.Char(
        string='New map name',
        default=lambda self: self.env['acl.map']._default_name(),
    )
    description = fields.Text(string='Description')
    max_differences = fields.Integer(
        string='Differences allowed',
        default=STARTING_DIFFERENCES,
        help='From the history, two people share a profile when what they held '
             'differs in at most this many groups.',
    )
    missing_ids = fields.One2many(
        'acl.copy.missing', 'wizard_id', string='Groups made by hand that are gone',
    )
    has_missing = fields.Boolean(
        string='Groups are gone', compute='_compute_has_missing',
    )

    done = fields.Boolean(string='Copied', readonly=True)
    result_text = fields.Text(string='Result', readonly=True)
    result_html = fields.Html(
        string='Details', compute='_compute_result_html', sanitize=False,
    )

    @api.depends('result_text')
    def _compute_result_html(self):
        for wizard in self:
            wizard.result_html = blocks.html(wizard.result_text)

    @api.depends('source_history_id')
    def _compute_has_history_map(self):
        for wizard in self:
            wizard.has_history_map = bool(wizard.source_history_id.map_json)

    @api.depends('missing_ids')
    def _compute_has_missing(self):
        for wizard in self:
            wizard.has_missing = bool(wizard.missing_ids)

    @api.model_create_multi
    def create(self, vals_list):
        wizards = super().create(vals_list)
        for wizard in wizards:
            history = wizard.source_history_id
            if not history:
                continue
            if not wizard.history_part or not history.map_json:
                wizard.history_part = 'map' if history.map_json else 'odoo'
            if not wizard.description:
                wizard.description = _('From the history of %s') % history.name
            names = acl_state.missing_handmade(wizard.env, history._state())
            wizard.missing_ids = [(0, 0, {'name': name}) for name in names]
        return wizards

    def _reopen(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Copy onto a map'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    def action_confirm(self):
        self.ensure_one()
        Map = self.env['acl.map']
        Map._check_admin()
        target = self.target_map_id
        is_new = not target
        if target and target == self.source_map_id:
            raise UserError(_('A map cannot be copied onto itself.'))
        saved = target._save_before_copy() if target else target
        if not target:
            name = (self.name or '').strip() or Map._default_name()
            target = Map.with_context(acl_event=True).create({
                'name': name,
                'description': self.description or False,
            })
        elif self.description:
            target.description = self.description
        if self.source_map_id:
            self.source_map_id._copy_onto(target)
            self.env['acl.event']._log(
                'copy',
                _('"%(source)s" copied onto "%(target)s"') % {
                    'source': self.source_map_id.name, 'target': target.name,
                },
                acl_map=target,
            )
        elif self.source_history_id:
            self._copy_history_onto(target)
        else:
            raise UserError(_('Nothing to copy.'))
        if is_new:
            # Onto a map that was there, the copy is a change it can undo.
            target._keep_original()
            return target._open_form()
        target._keep_copied()
        self.write({'done': True, 'result_text': blocks.text(self._said(target, saved))})
        return self._reopen()

    def action_open_map(self):
        self.ensure_one()
        return self.target_map_id._open_form()

    def _said(self, target, saved):
        """What the last page tells: what was saved, what is pending."""
        said = [(_('Copied onto "%s"') % target.name, [])]
        if saved:
            said.append((_('What this map held is saved in another map'), [saved.name]))
        if target.in_force:
            pending = target._pending_lines()
            if pending:
                said.append((
                    _('Pending: Odoo holds something else now. If you apply it'), pending,
                ))
            else:
                said.append((_('Nothing is pending: Odoo already holds what this map gives.'), []))
        return said

    def _copy_history_onto(self, target):
        history = self.source_history_id
        if self.history_part == 'map' and history.map_json:
            map_original.restore(target, json.loads(history.map_json))
            target.sudo().write({'history_id': history.id})
            self._log_history_copy(target)
            return
        state = history._state()
        recreated, _warnings = acl_state.recreate_handmade(
            self.env,
            self.missing_ids.filtered('recreate').mapped('name'),
            state,
        )
        resolver = acl_state.GroupResolver(self.env)
        picks, _missing_people = acl_state.picks_by_user(self.env, state, resolver)
        companies, _missing = acl_state.companies_by_user(self.env, state)
        Map = self.env['acl.map']
        target._clear()
        target._fill(Map._draft_profiles(picks, self.max_differences), picks, companies)
        target.sudo().write({'history_id': history.id})
        if 'safeguards' in state:
            # An old record does not say which were on: the map keeps its own.
            found, _gone = self.env['acl.safeguard']._by_codes(state['safeguards'])
            target.safeguard_ids = [(6, 0, found.ids)]
        if 'confidential_accounts' in state:
            # An old record does not say which were held: the map keeps its own.
            target.confidential_account_ids = [(5, 0, 0)] + [
                (0, 0, {'code': code})
                for code in state['confidential_accounts'] if isinstance(code, str)
            ]
        if 'confidential_partners' in state:
            # One that is not found here, or may not be hidden now, is left out.
            Confidential = self.env['acl.confidential.partner']
            target.confidential_partner_ids = [(5, 0, 0)]
            seen = set()
            for entry in state['confidential_partners']:
                partner, _why = Confidential._find(entry)
                if not partner or partner.id in seen:
                    continue
                seen.add(partner.id)
                try:
                    with self.env.cr.savepoint():
                        Confidential.create({'map_id': target.id, 'partner_id': partner.id})
                except ValidationError:
                    continue
        self._log_history_copy(target, recreated)

    def _log_history_copy(self, target, recreated=()):
        history = self.source_history_id
        self.env['acl.event']._log(
            'history_copy',
            _('History "%(history)s" copied onto "%(target)s"%(made)s') % {
                'history': history.name,
                'target': target.name,
                'made': (' ' + _('(made again: %s)') % ', '.join(recreated))
                if recreated else '',
            },
            acl_map=target,
            history=history,
        )


class AclCopyMissing(models.TransientModel):
    _name = 'acl.copy.missing'
    _description = 'Copy onto a map: a group made by hand that is gone'

    wizard_id = fields.Many2one(
        'acl.copy.wizard', required=True, ondelete='cascade',
    )
    name = fields.Char(string='Group', readonly=True)
    recreate = fields.Boolean(
        string='Make it again',
        default=True,
        help='Make the group again as it was, with its access rows and rules '
             'made by hand. Nobody is put in it until the map is put in force.',
    )
