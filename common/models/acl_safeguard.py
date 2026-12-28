# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Safeguards: optional record rules for holes Odoo leaves open.

Each safeguard comes off. Turned on, it narrows what one group reads in one
model; every other group that reads that model keeps all of it (read from the
access rows installed, not named here). Turned off, or when ACL Manager is
uninstalled, its rules go.

A safeguard is a row: its model, the group it narrows and its filter. ACL
Manager brings some (``CATALOG``, their words translated in ``_texts``);
anybody who administers the maps adds more, by hand or asking the AI, and a
map file brings those it names. A map says which safeguards it turns on,
like it says its profiles: putting the map in force, or applying its pending
changes, turns them on and off. Nothing else does.
"""

import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.safe_eval import safe_eval

from odoo.addons.pns_base.utils.compat import USER_ALL_GROUPS_FIELD

from ..utils import acl_state

_logger = logging.getLogger(__name__)

RULE_PREFIX = 'ACL Safeguard'
CODE_FORMAT = re.compile(r'^[a-z0-9_]+$')
# What a rule is: changing it on one turned on would leave its rules behind.
RULE_FIELDS = ('code', 'model_name', 'group_ref', 'domain')


# ``{code: entry}``: what ACL Manager brings. ``model`` and ``group`` name
# things of other modules; a safeguard whose model or group is not installed
# is not available. The words people read are in ``AclSafeguard._texts``:
# they are translated when a screen asks, never while Odoo starts.
CATALOG = {
    'sales_customer_payments': {
        'model': 'account.payment',
        'group': 'sales_team.group_sale_salesman',
        'domain': "[('partner_type', '=', 'customer')]",
    },
}


class AclSafeguard(models.Model):
    _name = 'acl.safeguard'
    _description = 'Safeguard'
    _order = 'factory desc, code'
    _rec_name = 'code'

    code = fields.Char(
        string='Code', required=True,
        help='Lowercase letters, digits and underscores. It names the '
             'safeguard in a map file.',
    )
    factory = fields.Boolean(
        string='Brought by ACL Manager', readonly=True,
        help='ACL Manager brings it and updates it; it cannot be changed nor '
             'deleted here.',
    )
    title = fields.Char(
        string='Name given',
        help='What it is called, for a safeguard made here.',
    )
    note = fields.Text(
        string='Why',
        help='What it does and why, for a safeguard made here.',
    )
    enabled = fields.Boolean(
        string='On', readonly=True,
        help='Whether its rules are in Odoo now. The map in force decides: '
             'change it on the map (Safeguards tab), then put it in force or '
             'apply the pending changes.',
    )
    name = fields.Char(string='Safeguard', compute='_compute_entry')
    description = fields.Text(string='What it does', compute='_compute_entry')
    model_name = fields.Char(
        string='Technical model',
        help='The model whose rows the group reads narrowed, such as '
             'account.payment.',
    )
    model_label = fields.Char(string='Model', compute='_compute_entry')
    group_ref = fields.Char(
        string='Group external id',
        help='The group whose reading the rule narrows, by the id its module '
             'gives it (sales_team.group_sale_salesman): a map file names it '
             'so in any database.',
    )
    group_id = fields.Many2one(
        'res.groups', string='Group narrowed',
        compute='_compute_group_id', inverse='_inverse_group_id',
        help='The group whose reading the rule narrows. Only a group a '
             'module brings: a map file must be able to name it.',
    )
    group_name = fields.Char(
        string='Group', compute='_compute_entry',
        help='The group whose reading the rule narrows.',
    )
    domain = fields.Char(
        string='Filter', required=True, default='[]',
        help='What that group still reads, as an Odoo domain.',
    )
    available = fields.Boolean(
        string='Available', compute='_compute_entry',
        help='Its model and its group are installed.',
    )
    rule_ids = fields.Many2many(
        'ir.rule', 'acl_safeguard_rule_rel', 'safeguard_id', 'rule_id',
        string='Rules', readonly=True, copy=False,
    )

    _sql_constraints = [
        ('code_uniq', 'unique(code)', 'One row per safeguard.'),
    ]

    def _entry(self):
        """``{model, group, domain}``: what its rule is."""
        self.ensure_one()
        return {
            'model': self.model_name or '',
            'group': self.group_ref or '',
            'domain': self.domain or '[]',
        }

    def _texts(self):
        """``(name, description)`` in the reader's language: the words of a
        safeguard ACL Manager brings, or those given here."""
        self.ensure_one()
        texts = {
            'sales_customer_payments': (
                _('Sales read only customer payments'),
                _(
                    'By default anybody who sells reads every payment, also '
                    'those to suppliers, banks and employees. Turned on, sales '
                    'users read only customer payments. Whoever reads payments '
                    'through another group (accounting) keeps all of them.'
                ),
            ),
        }
        if self.factory and self.code in texts:
            return texts[self.code]
        return (self.title or self.code, self.note or False)

    def _target_group(self):
        if not self.group_ref or '.' not in self.group_ref:
            return None
        return self.env.ref(self.group_ref, raise_if_not_found=False)

    @api.depends('group_ref')
    def _compute_group_id(self):
        for safeguard in self:
            group = safeguard._target_group()
            safeguard.group_id = group if group and group._name == 'res.groups' else False

    def _ref_of(self, group):
        """The external id a module gives ``group``; empty if none."""
        data = self.env['ir.model.data'].sudo().search(
            [('model', '=', 'res.groups'), ('res_id', '=', group.id)],
            order='id', limit=1,
        )
        return '%s.%s' % (data.module, data.name) if data else ''

    def _group_vals(self, vals):
        """``group_id`` said as the external id it is kept as."""
        if 'group_id' not in vals:
            return vals
        vals = dict(vals)
        group = self.env['res.groups'].browse(vals.pop('group_id') or [])
        if group:
            ref = self._ref_of(group)
            if not ref:
                raise ValidationError(_(
                    '%s has no external id: pick a group a module brings, so '
                    'that a map file can name it.') % group.full_name)
            vals['group_ref'] = ref
        else:
            vals['group_ref'] = False
        return vals

    def _inverse_group_id(self):
        for safeguard in self:
            vals = safeguard._group_vals({'group_id': safeguard.group_id.id})
            if vals.get('group_ref') != safeguard.group_ref:
                super(AclSafeguard, safeguard).write(vals)

    def _compute_entry(self):
        Model = self.env['ir.model'].sudo()
        for safeguard in self:
            safeguard.name, safeguard.description = safeguard._texts()
            model = Model.search([('model', '=', safeguard.model_name or '')], limit=1)
            safeguard.model_label = model.name or safeguard.model_name
            group = safeguard._target_group()
            safeguard.group_name = (
                group.sudo().full_name if group else safeguard.group_ref or False
            )
            safeguard.available = bool(
                safeguard.model_name and safeguard.model_name in self.env and group
            )

    # ── Checks ──────────────────────────────────────────────────────────

    def _parsed_domain(self):
        """The filter as a list, read as a rule reads it."""
        self.ensure_one()
        try:
            value = safe_eval(self.domain or '[]', acl_state.rule_eval_context(self.env))
        except Exception as error:
            raise ValidationError(_(
                'The filter of %(code)s is not an Odoo domain: %(error)s') % {
                'code': self.code, 'error': error,
            })
        if not isinstance(value, (list, tuple)):
            raise ValidationError(_(
                'The filter of %s is not an Odoo domain: it must be a list.')
                % self.code)
        return list(value)

    @api.constrains('code', 'model_name', 'group_ref', 'domain', 'title', 'factory')
    def _check_safeguard(self):
        for safeguard in self:
            if not CODE_FORMAT.match(safeguard.code or ''):
                raise ValidationError(_(
                    'A safeguard code has lowercase letters, digits and '
                    'underscores only: %s') % (safeguard.code or ''))
            if not safeguard.factory and not (safeguard.title or '').strip():
                raise ValidationError(_('Give the safeguard %s a name.') % safeguard.code)
            if not (safeguard.model_name or '').strip():
                raise ValidationError(_(
                    'Say which model the safeguard %s narrows.') % safeguard.code)
            if not safeguard.group_ref:
                raise ValidationError(_(
                    'Say which group the safeguard %s narrows.') % safeguard.code)
            domain = safeguard._parsed_domain()
            # Installed here: the filter must read fields the model has.
            # A savepoint that neither flushes nor clears the cache: this runs
            # inside a create, whose records are only half written yet.
            if safeguard.model_name in self.env:
                Model = self.env[safeguard.model_name].sudo()
                try:
                    with self.env.cr.savepoint(flush=False):
                        Model.search_count(domain)
                except Exception as error:
                    raise ValidationError(_(
                        'The filter of %(code)s does not fit %(model)s: '
                        '%(error)s') % {
                        'code': safeguard.code, 'model': safeguard.model_name,
                        'error': error,
                    })

    # ── Life ─────────────────────────────────────────────────────────────

    def _from_catalog(self):
        """The catalog sync may change the rows ACL Manager brings. It only
        lifts those limits, never the administrator check."""
        return self.env.context.get('acl_safeguard_catalog')

    @api.model_create_multi
    def create(self, vals_list):
        self.env['acl.map']._check_admin()
        vals_list = [self._group_vals(vals) for vals in vals_list]
        if not self._from_catalog():
            for vals in vals_list:
                vals.pop('factory', None)
                vals.pop('enabled', None)
        return super().create(vals_list)

    def write(self, vals):
        self.env['acl.map']._check_admin()
        vals = self._group_vals(vals)
        if 'factory' in vals and not self._from_catalog():
            vals.pop('factory')
        changes_rule = set(RULE_FIELDS) & set(vals)
        if changes_rule or 'title' in vals or 'note' in vals:
            if not self._from_catalog():
                if self.filtered('factory'):
                    raise UserError(_(
                        'A safeguard ACL Manager brings cannot be changed: it '
                        'comes back with each update. Make another one.'))
                if changes_rule and self.filtered('enabled'):
                    raise UserError(_(
                        'Turn the safeguard off first: take it away from the '
                        'map in force and apply the pending changes.'))
        if 'enabled' in vals:
            if not self.env.context.get('acl_safeguard_from_map'):
                raise UserError(_(
                    'Safeguards are turned on and off in a map: its Safeguards '
                    'tab, then Put in force or Apply pending changes.'
                ))
        res = super().write(vals)
        if 'enabled' in vals:
            for safeguard in self:
                if safeguard.enabled:
                    if not safeguard.available:
                        raise UserError(_(
                            '"%s" needs a model or a group that is not '
                            'installed.') % safeguard.name)
                    safeguard._write_rules()
                else:
                    safeguard.rule_ids.sudo().unlink()
        return res

    def unlink(self):
        self.env['acl.map']._check_admin()
        if not self._from_catalog():
            if self.filtered('factory'):
                raise UserError(_(
                    'A safeguard ACL Manager brings cannot be deleted: it '
                    'comes back with each update.'))
            if self.filtered('enabled'):
                raise UserError(_(
                    'Turn the safeguard off first: take it away from the map '
                    'in force and apply the pending changes.'))
        self.mapped('rule_ids').sudo().unlink()
        return super().unlink()

    @api.model
    def _sync_catalog(self):
        """One row per safeguard ACL Manager brings, as the code says; rows
        (and rules) of those it no longer brings are removed. Those made
        here are left as they are. Turned-on rows get their rules written
        again: the groups that read the model may have changed with an
        update."""
        Safeguard = self.sudo().with_context(
            active_test=False, acl_safeguard_catalog=True,
        )
        rows = Safeguard.search([])
        by_code = {row.code: row for row in rows}
        rows.filtered(lambda r: r.factory and r.code not in CATALOG).unlink()
        for code, entry in sorted(CATALOG.items()):
            vals = {
                'factory': True,
                'model_name': entry['model'],
                'group_ref': entry['group'],
                'domain': entry['domain'],
            }
            row = by_code.get(code)
            if row:
                if any(row[key] != value for key, value in vals.items()):
                    row.write(vals)
            else:
                Safeguard.create(dict(vals, code=code))
        for row in Safeguard.search([('enabled', '=', True)]):
            if row.available:
                row._write_rules()
            else:
                row.rule_ids.unlink()

    def _drop(self):
        self.mapped('rule_ids').sudo().unlink()
        self.sudo().with_context(acl_safeguard_catalog=True).unlink()

    @api.model
    def _by_codes(self, codes):
        """``(safeguards, codes not in this instance)``."""
        codes = [code for code in (codes or ()) if isinstance(code, str)]
        found = self.sudo().search([('code', 'in', codes)])
        return found, sorted(set(codes) - set(found.mapped('code')))

    def _readers(self, model):
        """Groups that read ``model`` through an access row of their own."""
        if 'ir.access' in self.env:
            rows = self.env['ir.access'].sudo().search([
                ('model_id', '=', model.id), ('group_id', '!=', False),
            ])
            return rows.filtered(lambda row: 'r' in (row.operation or '')).mapped('group_id')
        return self.env['ir.model.access'].sudo().search([
            ('model_id', '=', model.id),
            ('perm_read', '=', True),
            ('group_id', '!=', False),
        ]).mapped('group_id')

    def _restriction(self, domain, keep):
        """The narrowing as one rule for everybody, on every series.

        A rule of a group does not work: on Odoo 20 it only adds (what
        ``base.group_user`` already reads stays), and on 14 to 19 the rules
        of a person's groups are joined with OR, so a "keep all" rule for
        the other groups would undo a limit they had of their own. A rule
        without group only cuts, so it says who it is for: the people of
        its group who read the model through no other group. Everybody
        else gets ``[]``, which leaves what they had."""
        cond = 'user.has_group(%r)' % self.group_ref
        if keep:
            cond += ' and not (set(user.%s.ids) & set(%r))' % (
                USER_ALL_GROUPS_FIELD, sorted(keep.ids),
            )
        return '(%s) if %s else []' % (domain or '[]', cond)

    def _write_rules(self):
        """One rule for everybody that narrows its group and leaves the
        others as they were. Replaces the rules it had."""
        self.ensure_one()
        entry = self._entry()
        Rule = self.env['ir.rule'].sudo()
        Users = self.env['res.users']
        model = self.env['ir.model'].sudo().search(
            [('model', '=', entry['model'])], limit=1,
        )
        target = self._target_group()
        self.rule_ids.sudo().unlink()
        perms = {
            'perm_read': True, 'perm_write': True,
            'perm_create': True, 'perm_unlink': True,
        }
        # Who reads the model through another group is not narrowed. What
        # every internal user has does not count: it would leave out
        # everybody.
        floor = self.env['acl.map']._floor_group_ids()
        keep = self._readers(model).filtered(
            lambda g: g.id not in floor
            and target.id not in Users._acl_groups_closure([g.id])
        )
        rules = Rule.create(dict(
            perms,
            name='%s: %s' % (RULE_PREFIX, self.code),
            model_id=model.id,
            domain_force=self._restriction(entry['domain'], keep),
        ))
        super(AclSafeguard, self.sudo()).write({'rule_ids': [(6, 0, rules.ids)]})
