# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Confidential accounts: accounting that only some people read.

A map lists account codes, or how codes start (``629`` covers ``6290005``),
as it lists its profiles, safeguards and confidential contacts. Putting it in
force writes one rule for everybody per model that holds an account:
whoever does not hold *See confidential information* does not read those
accounts in the chart, nor any record that points at one (journal items,
analytic lines, journals, payments, budgets, a module installed later), nor
the entries that have one. For them the account is not there. The models are
read from the fields installed (``confidential.plan``); a rule that would
hide a company of this database is refused.

The rules name the account code, not a field of the account: ACL Manager
does not depend on accounting. Without it, no rule is written.
"""

import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..utils import confidential

_logger = logging.getLogger(__name__)

RULE_PREFIX = 'ACL Confidential accounts'
ICP_CODES = 'pns_acl_manager.confidential_codes'
ACCOUNT_MODEL = 'account.account'

# ``(model, path to the account code)`` a field cannot say: through other
# records. Every field pointing at an account is read from the models
# installed (``confidential.plan``).
THROUGH = (
    ('account.move', 'line_ids.account_id.code'),
    ('res.partner.bank', 'journal_id.default_account_id.code'),
)


def targets(env):
    """``[(model, legs)]`` that hold an account, on the models installed."""
    return confidential.plan(env, ACCOUNT_MODEL, 'code', '.code', THROUGH)

# Letters, digits, dot and dash: ``%`` and ``_`` would be wildcards.
CODE_FORMAT = re.compile(r'^[0-9A-Za-z.\-]+$')


def code_leaf(path, codes):
    """The rows whose account code starts with one of ``codes``. ``=like``
    keeps a negation outside the path: on a one2many path a negated operator
    would read "some line is not", not "no line is"."""
    leaves = [(path, '=like', '%s%%' % code) for code in codes]
    return ['|'] * (len(leaves) - 1) + leaves


class AclConfidentialAccount(models.Model):
    _name = 'acl.confidential.account'
    _description = 'Confidential account'
    _order = 'code'
    _rec_name = 'code'

    map_id = fields.Many2one(
        'acl.map', string='Map', required=True, ondelete='cascade',
    )
    code = fields.Char(
        string='Account code', required=True,
        help='An account code, or how codes start: 629 covers 6290000 and '
             '6291000, also those made later.',
    )
    note = fields.Char(string='Why')
    account_names = fields.Text(
        string='Accounts', compute='_compute_accounts',
        help='The accounts of this instance whose code starts so.',
    )
    account_count = fields.Integer(
        string='Number of accounts', compute='_compute_accounts',
    )

    _sql_constraints = [
        ('map_code_uniq', 'unique(map_id, code)',
         'A code is listed once per map.'),
    ]

    @api.constrains('code')
    def _check_code(self):
        for row in self:
            if not CODE_FORMAT.match(row.code or ''):
                raise ValidationError(_(
                    'An account code has letters, digits, dots and dashes '
                    'only: %s') % (row.code or ''))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code'):
                vals['code'] = vals['code'].strip()
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('code'):
            vals['code'] = vals['code'].strip()
        return super().write(vals)

    def _accounts(self):
        """The accounts of this instance the code covers; none without
        accounting."""
        self.ensure_one()
        if ACCOUNT_MODEL not in self.env or not CODE_FORMAT.match(self.code or ''):
            return []
        return self.env[ACCOUNT_MODEL].sudo().search(
            [('code', '=like', '%s%%' % self.code)], order='code',
        )

    @api.depends('code')
    def _compute_accounts(self):
        for row in self:
            accounts = row._accounts()
            row.account_count = len(accounts)
            shown = ['%s %s' % (account.code, account.name) for account in accounts[:20]]
            if len(accounts) > 20:
                shown.append('…')
            row.account_names = '\n'.join(shown) or False

    # ── What Odoo holds ─────────────────────────────────────────────────

    @api.model
    def _rules(self):
        return confidential.rules(self.env, RULE_PREFIX)

    @api.model
    def _held_codes(self):
        """The codes whose rules Odoo holds now."""
        return sorted(
            code for code in confidential.held(self.env, ICP_CODES)
            if isinstance(code, str)
        )

    @api.model
    def _in_place(self, codes):
        return confidential.in_place(
            self.env, RULE_PREFIX, targets(self.env), codes, code_leaf,
        )

    @api.model
    def _hidden_counts(self, codes):
        """``[(model, rows hidden)]`` if ``codes`` were in force."""
        return confidential.hidden_counts(self.env, targets(self.env), codes, code_leaf)

    @api.model
    def _check_companies(self, codes, plan=None):
        """No company of this database may be hidden: everybody's documents
        hang from it."""
        plan = plan if plan is not None else targets(self.env)
        companies = confidential.hidden_companies(self.env, plan, codes, code_leaf)
        if companies:
            raise UserError(_(
                'These confidential accounts would hide the company %s: one '
                'of its default accounts starts so. List the account codes '
                'more precisely.') % ', '.join(companies.mapped('name')))

    @api.model
    def _apply(self, codes):
        """Write the rules for ``codes``; none, no rule. Refused when they
        would hide a company of this database."""
        codes = sorted(set(codes or ()))
        plan = targets(self.env)
        self._check_companies(codes, plan)
        confidential.write_rules(
            self.env, RULE_PREFIX, ICP_CODES, plan, codes, code_leaf,
        )
        return codes

    @api.model
    def _resync(self):
        """After an update: the rules of the codes held written again."""
        held = self._held_codes()
        if held or self._rules():
            self._apply(held)

    @api.model
    def _resync_if_drifted(self):
        """When Odoo starts: a module installed or removed since changes the
        models that hold an account. Their rules follow, without anybody
        applying the map. One worker writes."""
        held = self._held_codes()
        if self._in_place(held) or not confidential.try_lock(self.env, RULE_PREFIX):
            return False
        self._apply(held)
        return True

    def _register_hook(self):
        super()._register_hook()
        try:
            with self.env.cr.savepoint():
                self.sudo()._resync_if_drifted()
        except Exception:
            _logger.warning('ACL Manager: confidential accounts not resynced', exc_info=True)

    @api.model
    def _drop_rules(self):
        self._rules().unlink()
        self.env['ir.config_parameter'].sudo().set_param(ICP_CODES, '[]')
