# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Confidential contacts: customers or suppliers only some people read.

Special financial operations, not the ordinary cycle. A map lists contacts,
as it lists its confidential accounts: a company covers its contacts, also
those added later. Putting it in force writes one rule for everybody per
model that names a contact: whoever does not hold *See confidential
information* does not read the contact nor any record that points at it
(bank accounts, entries, invoices, payments, orders, opportunities,
deliveries, tasks, a module installed later). For them the contact is not
there. The models are read from the fields installed
(``confidential.plan``).
"""

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..utils import confidential

_logger = logging.getLogger(__name__)

RULE_PREFIX = 'ACL Confidential contacts'
ICP_PARTNERS = 'pns_acl_manager.confidential_partners'

PARTNER_MODEL = 'res.partner'

# ``(model, path to the contact)`` a field cannot say: through other records.
# Every field pointing at a contact is read from the models installed
# (``confidential.plan``).
THROUGH = (
    ('account.move', 'line_ids.partner_id'),
)


def targets(env):
    """``[(model, legs)]`` that name a contact, on the models installed."""
    return confidential.plan(env, PARTNER_MODEL, 'id', '', THROUGH)


def partner_leaf(path, partner_ids):
    """The rows of those contacts or any contact under them. ``child_of``
    keeps a negation outside the path, and covers the contacts added
    later."""
    return [(path, 'child_of', list(partner_ids))]


class AclConfidentialPartner(models.Model):
    _name = 'acl.confidential.partner'
    _description = 'Confidential contact'
    _order = 'id'
    _rec_name = 'partner_id'

    map_id = fields.Many2one(
        'acl.map', string='Map', required=True, ondelete='cascade',
    )
    partner_id = fields.Many2one(
        'res.partner', string='Contact', required=True, ondelete='cascade',
        domain=[('parent_id', '=', False)],
        help='A company or a person without company; a company covers its '
             'contacts, also those added later.',
    )
    note = fields.Char(string='Why')
    contact_count = fields.Integer(
        string='Contacts covered', compute='_compute_contact_count',
    )

    _sql_constraints = [
        ('map_partner_uniq', 'unique(map_id, partner_id)',
         'A contact is listed once per map.'),
    ]

    def _compute_contact_count(self):
        Partner = self.env['res.partner'].sudo().with_context(active_test=False)
        for row in self:
            row.contact_count = Partner.search_count(
                [('id', 'child_of', row.partner_id.id)],
            ) if row.partner_id else 0

    @api.constrains('partner_id')
    def _check_partner(self):
        Partner = self.env['res.partner'].sudo().with_context(active_test=False)
        companies = self.env['res.company'].sudo().search([]).mapped('partner_id')
        users = self.env['res.users'].sudo().with_context(active_test=False).search(
            [('share', '=', False)],
        ).mapped('partner_id')
        for row in self:
            covered = Partner.search([('id', 'child_of', row.partner_id.id)])
            if covered & companies:
                raise ValidationError(_(
                    '%s is a company of this database: hiding it would hide '
                    'its own documents.') % row.partner_id.display_name)
            if covered & users:
                raise ValidationError(_(
                    '%s is, or has, a person who logs in: hiding it would '
                    'hide that person.') % row.partner_id.display_name)

    # ── What Odoo holds ─────────────────────────────────────────────────

    @api.model
    def _rules(self):
        return confidential.rules(self.env, RULE_PREFIX)

    @api.model
    def _held_ids(self):
        """The contacts whose rules Odoo holds now."""
        return sorted(
            pid for pid in confidential.held(self.env, ICP_PARTNERS)
            if isinstance(pid, int)
        )

    @api.model
    def _in_place(self, partner_ids):
        return confidential.in_place(
            self.env, RULE_PREFIX, targets(self.env), partner_ids, partner_leaf,
        )

    @api.model
    def _hidden_counts(self, partner_ids):
        """``[(model, rows hidden)]`` if ``partner_ids`` were in force."""
        return confidential.hidden_counts(
            self.env, targets(self.env), partner_ids, partner_leaf,
        )

    @api.model
    def _check_companies(self, partner_ids, plan=None):
        """No company of this database may be hidden: everybody's documents
        hang from it."""
        plan = plan if plan is not None else targets(self.env)
        companies = confidential.hidden_companies(self.env, plan, partner_ids, partner_leaf)
        if companies:
            raise UserError(_(
                'These confidential contacts would hide the company %s of '
                'this database.') % ', '.join(companies.mapped('name')))

    @api.model
    def _apply(self, partner_ids):
        """Write the rules for ``partner_ids``; none, no rule. A contact gone
        from the database is left out. Refused when they would hide a
        company of this database."""
        partner_ids = sorted(set(
            self.env['res.partner'].sudo().with_context(active_test=False)
            .browse(partner_ids or ()).exists().ids
        ))
        plan = targets(self.env)
        self._check_companies(partner_ids, plan)
        confidential.write_rules(
            self.env, RULE_PREFIX, ICP_PARTNERS, plan, partner_ids, partner_leaf,
        )
        return partner_ids

    @api.model
    def _resync(self):
        held = self._held_ids()
        if held or self._rules():
            self._apply(held)

    @api.model
    def _resync_if_drifted(self):
        """When Odoo starts: a module installed or removed since changes the
        models that name a contact. Their rules follow, without anybody
        applying the map. One worker writes."""
        held = self._held_ids()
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
            _logger.warning('ACL Manager: confidential contacts not resynced', exc_info=True)

    @api.model
    def _drop_rules(self):
        self._rules().unlink()
        self.env['ir.config_parameter'].sudo().set_param(ICP_PARTNERS, '[]')

    # ── In a file ───────────────────────────────────────────────────────

    def _entry(self):
        """How the contact travels: name and tax id say who it is.

        Whoever reads this row administers the maps (its access is
        Settings only) and may not hold the key that the rule of this very
        contact asks for: the contact is read as the system."""
        self.ensure_one()
        partner = self.partner_id.sudo()
        return {
            'name': partner.name or '',
            'vat': partner.vat or '',
            'ref': partner.ref or '',
            'note': self.note or '',
        }

    @api.model
    def _find(self, entry):
        """``(contact, why not)`` for a file entry: by tax id, then by
        reference, then by exact name; only contacts without company. When
        two share a tax id or a reference, the name picks one."""
        Partner = self.env['res.partner'].sudo().with_context(active_test=False)
        top = [('parent_id', '=', False)]
        if not isinstance(entry, dict):
            entry = {'name': entry} if isinstance(entry, str) else {}
        if isinstance(entry.get('id'), int):
            found = Partner.browse(entry['id']).exists()
            if found and not found.parent_id and found.name == entry.get('name'):
                return found, None
        for key in ('vat', 'ref', 'name'):
            value = entry.get(key)
            if not isinstance(value, str) or not value.strip():
                continue
            found = Partner.search(top + [(key, '=', value.strip())], limit=2)
            name = entry.get('name')
            if len(found) > 1 and key != 'name' and isinstance(name, str) and name.strip():
                # Two share the reference: the name says which one.
                found = Partner.search(top + [
                    (key, '=', value.strip()), ('name', '=', name.strip()),
                ], limit=2) or found
            if len(found) == 1:
                return found, None
            if len(found) > 1:
                return Partner, _('more than one contact has %(key)s %(value)s') % {
                    'key': key, 'value': value,
                }
        return Partner, _('no contact here matches it')
