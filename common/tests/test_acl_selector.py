# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Selectors: one group, read access row and rule each, kept in the profile;
who reads a model only through them reads, groups and exports its fields."""

import inspect

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged

from odoo.addons.pns_base.utils.compat import USER_GROUPS_FIELD



def _group(model, field):
    """Group by one field without columns, in every series: Odoo 14 to 19
    take ``fields`` before ``groupby`` (none = every stored one); Odoo 20
    takes ``groupby`` first and has no ``fields``."""
    params = inspect.signature(type(model).read_group).parameters
    columns = {name: [] for name in ('fields',) if name in params}
    return model.read_group(domain=[], groupby=[field], **columns)


@tagged('post_install', '-at_install', 'pns_acl_manager')
class TestAclSelector(TransactionCase):

    def setUp(self):
        super().setUp()
        self.acl_map = self.env['acl.map'].create({'name': 'ACME selectors'})
        self.profile = self.env['acl.profile'].create({
            'map_id': self.acl_map.id,
            'name': 'Office',
        })
        self.model = self.env['ir.model'].search([('model', '=', 'res.partner')])

    def _selector(self, domain=False):
        return self.env['acl.selector'].create({
            'profile_id': self.profile.id,
            'model_id': self.model.id,
            'domain_override': domain,
        })

    def test_selector_makes_its_pieces(self):
        selector = self._selector()
        group = selector.selector_group_id
        self.assertTrue(group)
        self.assertIn(group, self.profile.group_ids)
        row = self.profile.profile_group_ids.filtered(lambda r: r.group_id == group)
        self.assertTrue(row.is_selector)
        access = self.env['ir.model.access'].search([('group_id', '=', group.id)])
        self.assertTrue(access.perm_read)
        self.assertFalse(access.perm_write)
        self.assertFalse(selector.selector_rule_id,
                         'No domain, no rule: a rule "all of it" would undo '
                         'a limit of another group.')

    def test_domain_makes_the_rule_and_empty_takes_it_away(self):
        selector = self._selector("[('is_company', '=', True)]")
        rule = selector.selector_rule_id
        self.assertTrue(rule)
        self.assertIn('is_company', rule.domain_force)
        self.assertEqual(rule.groups, selector.selector_group_id)
        selector.domain_override = False
        self.assertFalse(selector.selector_rule_id)
        self.assertFalse(rule.exists())

    def test_selector_takes_its_pieces_away(self):
        selector = self._selector("[('is_company', '=', True)]")
        group = selector.selector_group_id
        rule = selector.selector_rule_id
        self.assertTrue(rule)
        selector.unlink()
        self.assertFalse(group.exists())
        self.assertFalse(rule.exists())
        self.assertNotIn(group, self.profile.group_ids)

    def test_inactive_selector_leaves_the_profile(self):
        selector = self._selector()
        group = selector.selector_group_id
        selector.active = False
        self.assertNotIn(group, self.profile.group_ids)

    def _picker(self):
        """A person who reads countries only through a selector of name and
        phone code."""
        country = self.env['ir.model']._get('res.country')
        selector = self.env['acl.selector'].create({
            'profile_id': self.profile.id,
            'model_id': country.id,
            'field_whitelist': 'name,phone_code',
        })
        user = self.env['res.users'].sudo().with_context(
            pns_skip_source_required=True,
        ).create({
            'name': 'ACME picker',
            'login': 'picker-%s@example.com' % self.env.cr.dbname,
            USER_GROUPS_FIELD: [(6, 0, [
                self.env.ref('base.group_user').id,
                # Odoo lets only this group export: without it the export
                # stops before the selector is asked.
                self.env.ref('base.group_allow_export').id,
                selector.selector_group_id.id,
            ])],
        })
        return self.env['res.country'].with_user(user)

    def test_selector_only_reads_its_fields(self):
        Country = self._picker()
        row = Country.search([], limit=1).read()[0]
        self.assertIn('name', row)
        self.assertNotIn('code', row)
        self.assertNotIn('code', Country.fields_get())

    def test_selector_only_cannot_group_by_other_fields(self):
        Country = self._picker()
        self.assertTrue(_group(Country, 'phone_code'),
                        'No columns: only theirs are summed (Odoo 14 to 16).')
        with self.assertRaises(AccessError):
            _group(Country, 'code')

    def test_selector_only_cannot_export_other_fields(self):
        Country = self._picker()
        rows = Country.search([], limit=2)
        self.assertTrue(rows.export_data(['name', 'phone_code'])['datas'])
        with self.assertRaises(AccessError):
            rows.export_data(['name', 'code'])

    def test_everybody_else_reads_as_before(self):
        Country = self.env['res.country']
        self.assertIn('code', Country.search([], limit=1).read()[0])
        self.assertTrue(_group(Country, 'code'))
        self.assertTrue(Country.search([], limit=1).export_data(['code'])['datas'])
