# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Selector: pick records of a model without its menus or forms.

Each selector makes its own Odoo pieces, and takes them away when it goes:

- a group, which joins the selector's profile;
- a read-only access row on the model for that group;
- a record rule with the selector's domain.

Nobody holds the group until the map is put in force. At runtime, a person
who may only select hides the model's menus, cannot open its form and reads
only the listed fields.
"""

import json
import logging
from ast import literal_eval

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.pns_base.utils.compat import USER_GROUPS_FIELD

from ..utils import readable

_logger = logging.getLogger(__name__)

SELECTOR_COMMENT_PREFIX = 'ACL selector:'
_ALWAYS_FIELDS = frozenset({'id', 'display_name'})


class AclSelector(models.Model):
    _name = 'acl.selector'
    _description = 'Selector'
    _order = 'profile_id, model_id'

    name = fields.Char(string='Name', compute='_compute_name', store=True)
    profile_id = fields.Many2one(
        'acl.profile',
        string='Profile',
        required=True,
        ondelete='cascade',
        index=True,
    )
    model_id = fields.Many2one(
        'ir.model',
        string='Model',
        required=True,
        ondelete='cascade',
        index=True,
        domain=[('transient', '=', False)],
    )
    model_name = fields.Char(
        string='Model name', related='model_id.model', store=True, readonly=True,
    )
    active = fields.Boolean(string='Active', default=True)
    block_master_ui = fields.Boolean(
        string='Hide menus and form',
        default=True,
        help='Hide the menus and the form of this model. Pickers in other '
             'forms still work.',
    )
    field_whitelist = fields.Char(
        string='Readable fields',
        default='id,display_name',
        help='Comma-separated fields a person who may only select can read, '
             'group by and export (id and display_name always). Filtering by '
             'another field still works: pickers need the domains of the '
             'forms.',
    )
    domain_override = fields.Char(
        string='Domain',
        help='Which records can be picked, as an Odoo domain. Empty: no '
             'limit of its own; a limit the person has through another group '
             'stays.',
    )
    selector_group_id = fields.Many2one(
        'res.groups',
        string='Selector group',
        readonly=True,
        copy=False,
        ondelete='set null',
    )
    selector_rule_id = fields.Many2one(
        'ir.rule',
        string='Selector rule',
        readonly=True,
        copy=False,
        ondelete='set null',
    )

    _sql_constraints = [
        (
            'profile_model_uniq',
            'unique(profile_id, model_id)',
            'A profile has one selector per model.',
        ),
    ]

    @api.depends('profile_id', 'model_id')
    def _compute_name(self):
        for selector in self:
            profile = selector.profile_id.name or '?'
            model = selector.model_id.name or selector.model_name or '?'
            selector.name = '%s → %s' % (profile, model)

    def _parse_domain_override(self):
        self.ensure_one()
        raw = (self.domain_override or '').strip()
        if not raw:
            return None
        try:
            domain = json.loads(raw.replace("'", '"'))
        except Exception:
            try:
                domain = literal_eval(raw)
            except Exception as exc:
                raise ValidationError(_('Invalid domain: %s') % exc) from exc
        if not isinstance(domain, list):
            raise ValidationError(_('The domain must be a list.'))
        return domain

    def _parse_field_whitelist(self):
        self.ensure_one()
        names = {
            part.strip()
            for part in (self.field_whitelist or '').split(',')
            if part.strip()
        }
        return names | set(_ALWAYS_FIELDS)

    @api.constrains('domain_override')
    def _check_domain_override(self):
        for selector in self:
            selector._parse_domain_override()

    @api.constrains('field_whitelist', 'model_id')
    def _check_field_whitelist(self):
        for selector in self:
            if not selector.model_name or selector.model_name not in self.env:
                continue
            Model = self.env[selector.model_name]
            unknown = sorted(
                name for name in selector._parse_field_whitelist()
                if name not in Model._fields and name != 'display_name'
            )
            if unknown:
                raise ValidationError(_(
                    'Unknown fields on %(model)s: %(fields)s'
                ) % {'model': selector.model_name, 'fields': ', '.join(unknown)})

    @api.model_create_multi
    def create(self, vals_list):
        selectors = super().create(vals_list)
        selectors._sync_pieces()
        return selectors

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get('acl_selector_sync'):
            return res
        keys = (
            'active', 'model_id', 'profile_id', 'field_whitelist',
            'domain_override', 'block_master_ui',
        )
        if any(key in vals for key in keys):
            self._sync_pieces()
        return res

    def unlink(self):
        groups = self.mapped('selector_group_id')
        rules = self.mapped('selector_rule_id')
        res = super().unlink()
        rules.exists().sudo().unlink()
        for group in groups.exists().sudo():
            if not (group.comment or '').startswith(SELECTOR_COMMENT_PREFIX):
                continue
            try:
                self.env['ir.model.access'].sudo().search([
                    ('group_id', '=', group.id),
                ]).unlink()
                group.unlink()
            except Exception:
                _logger.warning(
                    'ACL: could not delete selector group %s', group.id,
                    exc_info=True,
                )
        return res

    def _sync_pieces(self):
        """Make or update this selector's group, access row and rule (only
        with a domain), and keep the group in the profile while the selector
        is active."""
        Access = self.env['ir.model.access'].sudo()
        Group = self.env['res.groups'].sudo()
        Row = self.env['acl.profile.group'].sudo()
        for selector in self:
            if not selector.model_id:
                continue
            # The id keeps the name unique: two maps may share a name.
            label = '%s / %s / %s #%s' % (
                selector.profile_id.map_id.name,
                selector.profile_id.code,
                selector.model_name,
                selector.id,
            )
            group = selector.selector_group_id
            if not group:
                group = Group.create({
                    'name': 'ACL Select: %s' % label,
                    'comment': '%s %s' % (SELECTOR_COMMENT_PREFIX, label),
                })
                selector.with_context(acl_selector_sync=True).write({
                    'selector_group_id': group.id,
                })
            access_name = 'acl.selector.%s' % selector.id
            access_vals = {
                'name': access_name,
                'model_id': selector.model_id.id,
                'group_id': group.id,
                'perm_read': bool(selector.active),
                'perm_write': False,
                'perm_create': False,
                'perm_unlink': False,
            }
            access = Access.search([
                ('name', '=', access_name), ('group_id', '=', group.id),
            ], limit=1)
            if access:
                access.write(access_vals)
            else:
                Access.create(access_vals)
            domain = selector._parse_domain_override() if selector.active else None
            if domain is None and selector.selector_rule_id:
                # No domain, no rule: a rule "all of it" for this group would
                # join with OR the limit a person has through another group,
                # and undo it on Odoo 14 to 19.
                rule = selector.selector_rule_id
                selector.with_context(acl_selector_sync=True).write({
                    'selector_rule_id': False,
                })
                rule.sudo().unlink()
            if selector.active:
                if domain is not None:
                    selector._write_rule(label, group, domain)
                Row.create({
                    'profile_id': selector.profile_id.id,
                    'group_id': group.id,
                })
            else:
                Row.search([
                    ('profile_id', '=', selector.profile_id.id),
                    ('group_id', '=', group.id),
                ]).unlink()

    def _write_rule(self, label, group, domain):
        """The rule that says which rows the selector's group can pick."""
        self.ensure_one()
        vals = {
            'name': 'ACL Select: %s' % label,
            'model_id': self.model_id.id,
            'domain_force': repr(domain),
            'groups': [(6, 0, [group.id])],
            'perm_read': True,
            'perm_write': False,
            'perm_create': False,
            'perm_unlink': False,
            'active': True,
        }
        if self.selector_rule_id:
            self.selector_rule_id.sudo().write(vals)
        else:
            rule = self.env['ir.rule'].sudo().create(vals)
            self.with_context(acl_selector_sync=True).write({
                'selector_rule_id': rule.id,
            })

    # ── Runtime (base and menu overrides) ───────────────────────────────

    @api.model
    def _selector_group_ids(self):
        return set(self.sudo().with_context(active_test=False).search([
            ('selector_group_id', '!=', False),
        ]).mapped('selector_group_id').ids)

    @api.model
    def _user_group_ids(self):
        return set(self.env.user[USER_GROUPS_FIELD].ids)

    @api.model
    def _selectors_for_user_model(self, model_name):
        if not model_name:
            return self.browse()
        gids = self._user_group_ids()
        if not gids:
            return self.browse()
        return self.sudo().search([
            ('active', '=', True),
            ('model_name', '=', model_name),
            ('selector_group_id', 'in', list(gids)),
        ])

    @api.model
    def _user_has_other_write_access(self, model_name):
        """Write, create or delete through a group that is not a selector's."""
        model = self.env['ir.model'].sudo().search(
            [('model', '=', model_name)], limit=1,
        )
        if not model:
            return False
        return bool(self.env['ir.model.access'].sudo().search([
            ('model_id', '=', model.id),
            ('group_id', 'in', list(self._user_group_ids())),
            ('group_id', 'not in', list(self._selector_group_ids())),
            '|', '|',
            ('perm_write', '=', True),
            ('perm_create', '=', True),
            ('perm_unlink', '=', True),
        ], limit=1))

    @api.model
    def _user_is_selector_only(self, model_name):
        """True when the person may pick records but not manage the model."""
        if self.env.su:
            return False
        user = self.env.user
        if user._is_superuser() or user.has_group('base.group_system'):
            return False
        selectors = self._selectors_for_user_model(model_name)
        if not selectors or not any(selectors.mapped('block_master_ui')):
            return False
        return not self._user_has_other_write_access(model_name)

    @api.model
    def _readable_for_user(self, model_name):
        """What the person may read of ``model_name``: everything, or only
        the fields every selector of theirs on it lists."""
        if not self._user_is_selector_only(model_name):
            return readable.Everything()
        lists = [
            selector._parse_field_whitelist()
            for selector in self._selectors_for_user_model(model_name)
        ]
        return readable.Only(set.intersection(*lists) | _ALWAYS_FIELDS)

    @api.model
    def _check_readable(self, model, names):
        """Refuse when ``names`` holds fields the person may not read."""
        hidden = self._readable_for_user(model._name).hidden(names, model)
        if hidden:
            raise AccessError(_(
                'Selector: you may pick records of %(model)s, but not read '
                '%(fields)s.'
            ) % {'model': model._name, 'fields': ', '.join(sorted(hidden))})

    @api.model
    def _models_selector_only_for_user(self):
        gids = self._user_group_ids()
        if not gids:
            return set()
        selectors = self.sudo().search([
            ('active', '=', True),
            ('block_master_ui', '=', True),
            ('selector_group_id', 'in', list(gids)),
        ])
        return {
            name for name in set(selectors.mapped('model_name'))
            if self._user_is_selector_only(name)
        }

    @api.model
    def _assert_master_form_allowed(self, model_name):
        if self._user_is_selector_only(model_name):
            raise AccessError(_(
                'Selector: you may pick records of %(model)s, but you cannot '
                'open its form.'
            ) % {'model': model_name})
