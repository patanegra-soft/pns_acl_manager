# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Several companies: a member says the companies they work in, and putting
the map in force writes them as the user's companies. A person may sit in
one profile per company; each profile is narrowed to its companies."""

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.pns_acl_manager.utils import acl_state, company_rules, map_io
from odoo.addons.pns_base.utils.compat import USER_GROUPS_FIELD


class _Job:
    """Stands for ``pns.progress.job`` in a worker called directly."""

    def step(self, progress, label):
        return True


@tagged('post_install', '-at_install', 'pns_acl_manager')
class TestAclCompanies(TransactionCase):

    def setUp(self):
        super().setUp()
        suffix = self.env.cr.dbname
        Company = self.env['res.company'].sudo()
        self.main = self.env.company
        self.north = Company.create({'name': 'ACME North %s' % suffix})
        self.south = Company.create({'name': 'ACME South %s' % suffix})
        internal = self.env.ref('base.group_user')
        self.sales = self.env['res.groups'].create({'name': 'ACME sales %s' % suffix})
        Users = self.env['res.users'].sudo().with_context(pns_skip_source_required=True)

        def person(name, login, companies):
            return Users.create({
                'name': name,
                'login': '%s-%s@example.com' % (login, suffix),
                USER_GROUPS_FIELD: [(6, 0, [internal.id, self.sales.id])],
                'company_ids': [(6, 0, companies.ids)],
                'company_id': companies[:1].id,
            })

        self.juan = person('Juan Pérez', 'juan', self.main | self.north)
        self.ana = person('Ana Gómez', 'ana', self.main)

    # ── Helpers ─────────────────────────────────────────────────────────

    def _map(self, name, companies_of=None):
        """One profile with Juan and Ana; ``companies_of``: ``{user: companies}``."""
        companies_of = companies_of or {}
        acl_map = self.env['acl.map'].create({'name': name})
        profile = self.env['acl.profile'].create({
            'map_id': acl_map.id,
            'name': 'Sales',
            'group_ids': [(6, 0, self.sales.ids)],
        })
        for user in (self.juan, self.ana):
            self.env['acl.profile.member'].create({
                'profile_id': profile.id,
                'user_id': user.id,
                'company_ids': [(6, 0, companies_of.get(user, self.env['res.company']).ids)],
            })
        return acl_map

    def _member(self, acl_map, user):
        return acl_map.member_ids.filtered(lambda m: m.user_id == user)

    def _wizard(self, acl_map):
        wizard = self.env['acl.force.wizard'].create({'map_id': acl_map.id})
        if wizard.step == 'hand':
            for case in wizard.case_ids.filtered(lambda c: not c.choice_id):
                case.choice_id = case.option_ids.filtered(lambda o: o.key == 'add_extra')[:1] \
                    or case.option_ids[:1]
            wizard.action_next()
        return wizard

    def _companies(self, user):
        return self.env['res.users'].sudo().browse(user.id).company_ids

    # ── Putting in force ────────────────────────────────────────────────

    def test_put_in_force_writes_the_companies(self):
        acl_map = self._map('ACME companies', {
            self.juan: self.main | self.south,
            self.ana: self.main | self.north,
        })
        acl_map._put_in_force()
        self.assertEqual(self._companies(self.juan), self.main | self.south)
        self.assertEqual(self._companies(self.ana), self.main | self.north)
        # The company Juan works in now is still his: it stays.
        self.assertEqual(self.juan.sudo().company_id, self.main)

    def test_the_company_in_use_moves_when_it_is_taken_away(self):
        self.juan.sudo().company_id = self.north
        acl_map = self._map('ACME move', {self.juan: self.south})
        acl_map._put_in_force()
        self.assertEqual(self._companies(self.juan), self.south)
        self.assertEqual(self.juan.sudo().company_id, self.south)

    def test_empty_companies_keep_theirs(self):
        acl_map = self._map('ACME keep')
        acl_map._put_in_force()
        self.assertEqual(self._companies(self.juan), self.main | self.north)
        self.assertEqual(self._companies(self.ana), self.main)
        self.assertFalse(acl_map._planned_companies())

    def test_plan_shows_companies_gained_and_lost(self):
        acl_map = self._map('ACME plan', {self.juan: self.main | self.south})
        wizard = self._wizard(acl_map)
        line = wizard.line_ids.filtered(lambda l: l.user_id == self.juan)
        self.assertEqual(line.added_company_ids, self.south)
        self.assertEqual(line.removed_company_ids, self.north)
        self.assertFalse(wizard.line_ids.filtered(lambda l: l.user_id == self.ana))
        # Nothing reaches Odoo before the last button.
        self.assertEqual(self._companies(self.juan), self.main | self.north)

    def test_summary_lists_companies(self):
        acl_map = self._map('ACME summary', {self.juan: self.main | self.south})
        summary = self.env['acl.map']._put_in_force_job(_Job(), acl_map.id, {})
        columns = summary['table']['columns']
        self.assertEqual(len(columns), 5)
        row = [r for r in summary['table']['rows'] if r[0] == self.juan.name][0]
        self.assertEqual(row[3], self.south.name)
        self.assertEqual(row[4], self.north.name)

    def _flag(self, member, flag):
        """Read fresh: the search counts from the map, not from a cache."""
        return bool(self.env['acl.profile.member'].search([
            ('id', '=', member.id), (flag, '=', True),
        ]))

    def test_pending_and_changed_by_hand(self):
        acl_map = self._map('ACME flags', {self.juan: self.main | self.north})
        acl_map._put_in_force()
        juan = self._member(acl_map, self.juan)
        self.assertFalse(self._flag(juan, 'is_pending'))
        self.assertFalse(self._flag(juan, 'is_hand_changed'))
        juan.company_ids = [(4, self.south.id)]
        self.assertTrue(self._flag(juan, 'is_pending'))
        juan.company_ids = [(3, self.south.id)]
        self.assertFalse(self._flag(juan, 'is_pending'))
        self.juan.sudo().company_ids = [(4, self.south.id)]
        self.assertTrue(self._flag(juan, 'is_hand_changed'))
        # Putting it in force again writes what the map says.
        self._wizard(acl_map).action_confirm()
        self.assertEqual(self._companies(self.juan), self.main | self.north)

    # ── Snapshot, history, copy, export ─────────────────────────────────

    def test_snapshot_reads_the_companies(self):
        wizard = self.env['acl.snapshot.wizard'].create({})
        acl_map = self.env['acl.map'].browse(wizard.action_save()['res_id'])
        self.assertEqual(self._member(acl_map, self.juan).company_ids, self.main | self.north)
        self.assertEqual(self._member(acl_map, self.ana).company_ids, self.main)

    def test_history_keeps_companies_by_name(self):
        state = acl_state.capture(self.env)
        entry = [u for u in state['users'] if u['login'] == self.juan.login][0]
        self.assertEqual(entry['companies'], sorted([self.main.name, self.north.name]))
        companies, warnings = acl_state.companies_by_user(self.env, {'users': [
            dict(entry, companies=[self.south.name, 'ACME Nowhere']),
        ]})
        self.assertEqual(companies[self.juan.id], {self.south.id})
        self.assertTrue(warnings)
        # An old record without companies: they keep theirs.
        old = dict(entry)
        old.pop('companies')
        self.assertEqual(acl_state.companies_by_user(self.env, {'users': [old]})[0], {})

    def test_companies_travel_in_export_and_copy(self):
        acl_map = self._map('ACME travel', {self.juan: self.main | self.south})
        data = map_io.export_map(acl_map)
        imported = map_io.import_file(self.env, data).acl_map
        self.assertEqual(self._member(imported, self.juan).company_ids, self.main | self.south)
        self.assertFalse(self._member(imported, self.ana).company_ids)
        copy = self.env['acl.map'].create({'name': 'ACME copy'})
        acl_map._copy_onto(copy)
        self.assertEqual(self._member(copy, self.juan).company_ids, self.main | self.south)

    def test_import_says_a_company_that_is_not_here(self):
        data = map_io.export_map(self._map('ACME away', {self.juan: self.north}))
        for entry in data['profiles'][0]['members']:
            if entry['login'] == self.juan.login:
                entry['companies'] = ['ACME Nowhere']
        result = map_io.import_file(self.env, data)
        self.assertFalse(self._member(result.acl_map, self.juan).company_ids)
        self.assertTrue([w for w in result.warnings if 'ACME Nowhere' in w])


@tagged('post_install', '-at_install', 'pns_acl_manager')
class TestAclProfilePerCompany(TransactionCase):
    """Juan sells in North and keeps the books in South."""

    def setUp(self):
        super().setUp()
        suffix = self.env.cr.dbname
        Company = self.env['res.company'].sudo()
        self.north = Company.create({'name': 'ACME North %s' % suffix})
        self.south = Company.create({'name': 'ACME South %s' % suffix})
        internal = self.env.ref('base.group_user')
        Group = self.env['res.groups']
        self.sales = Group.create({'name': 'ACME sales %s' % suffix})
        self.books = Group.create({'name': 'ACME books %s' % suffix})
        Users = self.env['res.users'].sudo().with_context(pns_skip_source_required=True)
        self.juan = Users.create({
            'name': 'Juan Pérez',
            'login': 'juan-%s@example.com' % suffix,
            USER_GROUPS_FIELD: [(6, 0, [internal.id])],
            'company_ids': [(6, 0, (self.env.company | self.north | self.south).ids)],
            'company_id': self.env.company.id,
        })
        # A model with a company that nobody may delete in yet: only Sales
        # will (an access row of its own).
        self.model = self._free_model()
        self.env['ir.model.access'].sudo().create({
            'name': 'ACME sales delete %s' % suffix,
            'model_id': self.env['ir.model'].sudo().search(
                [('model', '=', self.model)], limit=1,
            ).id,
            'group_id': self.sales.id,
            'perm_read': False, 'perm_write': False,
            'perm_create': False, 'perm_unlink': True,
        })
        self.map = self.env['acl.map'].create({'name': 'ACME per company'})
        Profile = self.env['acl.profile']
        self.sales_profile = Profile.create({
            'map_id': self.map.id, 'name': 'Sales',
            'group_ids': [(6, 0, self.sales.ids)],
        })
        self.books_profile = Profile.create({
            'map_id': self.map.id, 'name': 'Accounting',
            'group_ids': [(6, 0, self.books.ids)],
        })
        Member = self.env['acl.profile.member']
        self.in_sales = Member.create({
            'profile_id': self.sales_profile.id, 'user_id': self.juan.id,
            'company_ids': [(6, 0, self.north.ids)],
        })
        self.in_books = Member.create({
            'profile_id': self.books_profile.id, 'user_id': self.juan.id,
            'company_ids': [(6, 0, self.south.ids)],
        })

    def _free_model(self):
        floor = self.env['acl.map']._floor_group_ids()
        opened = company_rules.openers(self.env)
        for name in sorted(self.env.registry.models):
            if not company_rules.narrowable(self.env, name):
                continue
            groups = opened.get(name, {}).get('perm_unlink', set())
            if groups is not None and not groups & floor:
                return name
        self.skipTest('No model with a company is free to try on.')

    def _rule(self):
        return company_rules.rules(self.env).filtered(
            lambda r: r.model_id.model == self.model,
        )

    def _domain_for(self, rule, user):
        return safe_eval(rule.domain_force, {'user': self.env['res.users'].sudo().browse(user.id)})

    def test_each_profile_reaches_only_its_companies(self):
        self.map._put_in_force()
        user = self.env['res.users'].sudo().browse(self.juan.id)
        self.assertEqual(user.company_ids, self.north | self.south)
        self.assertTrue(user.has_group('base.group_user'))
        self.assertIn(self.sales, user[USER_GROUPS_FIELD])
        self.assertIn(self.books, user[USER_GROUPS_FIELD])
        rule = self._rule()
        self.assertEqual(len(rule), 1)
        self.assertTrue(rule.perm_unlink)
        self.assertFalse(rule.perm_read or rule.perm_write or rule.perm_create)
        self.assertFalse(rule.groups, 'One rule for everybody: a rule of a group only adds.')
        self.assertEqual(
            self._domain_for(rule, self.juan),
            ['|', ('company_id', '=', False), ('company_id', 'in', self.north.ids)],
        )
        # Everybody else: all of it.
        self.assertEqual(self._domain_for(rule, self.env.user), [])

    def test_a_model_both_profiles_open_is_not_narrowed(self):
        self.env['ir.model.access'].sudo().create({
            'name': 'ACME books delete',
            'model_id': self._rule_model_id(),
            'group_id': self.books.id,
            'perm_unlink': True,
        })
        self.map._put_in_force()
        self.assertFalse(self._rule())

    def _rule_model_id(self):
        return self.env['ir.model'].sudo().search([('model', '=', self.model)], limit=1).id

    def test_one_company_in_two_profiles_is_refused(self):
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.in_books.company_ids = [(4, self.north.id)]
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.in_books.company_ids = [(5, 0, 0)]

    def test_another_profile_needs_its_companies(self):
        self.in_books.unlink()
        Member = self.env['acl.profile.member'].with_context(acl_another_profile=True)
        with self.assertRaises(UserError), self.cr.savepoint():
            Member.create({'profile_id': self.books_profile.id, 'user_id': self.juan.id})
        with self.assertRaises(UserError), self.cr.savepoint():
            Member.create({
                'profile_id': self.books_profile.id, 'user_id': self.juan.id,
                'company_ids': [(6, 0, self.north.ids)],
            })
        made = Member.create({
            'profile_id': self.books_profile.id, 'user_id': self.juan.id,
            'company_ids': [(6, 0, self.south.ids)],
        })
        self.assertNotEqual(made, self.in_sales)
        self.assertEqual(len(self.map.member_ids), 2)
        # Without the companies of the first profile, no second one.
        made.unlink()
        self.in_sales.company_ids = [(5, 0, 0)]
        with self.assertRaises(UserError), self.cr.savepoint():
            Member.create({
                'profile_id': self.books_profile.id, 'user_id': self.juan.id,
                'company_ids': [(6, 0, self.south.ids)],
            })

    def test_a_move_from_the_board_still_moves(self):
        Member = self.env['acl.profile.member']
        self.in_books.unlink()
        moved = Member.create({'profile_id': self.books_profile.id, 'user_id': self.juan.id})
        self.assertEqual(moved, self.in_sales)
        self.assertEqual(moved.profile_id, self.books_profile)

    def test_pending_when_the_profiles_swap_companies(self):
        self.map._put_in_force()
        self.assertNotIn(self.juan.id, self.map._pending_user_ids())
        self.in_sales.company_ids = [(6, 0, (self.env.company).ids)]
        self.assertIn(self.juan.id, self.map._pending_user_ids())

    def test_back_to_one_profile_drops_the_rules(self):
        self.map._put_in_force()
        self.assertTrue(self._rule())
        self.in_books.unlink()
        self.map._put_in_force()
        self.assertFalse(company_rules.rules(self.env))

    def test_rules_come_back_from_what_was_put_in_force(self):
        self.map._put_in_force()
        domain_force = self._rule().domain_force
        company_rules.rules(self.env).unlink()
        # An edit not put in force yet does not reach the rules.
        self.in_sales.company_ids = [(6, 0, self.env.company.ids)]
        self.assertTrue(self.env['acl.map']._resync_company_rules())
        self.assertEqual(self._rule().domain_force, domain_force)
        self.assertFalse(self.env['acl.map']._resync_company_rules())

    def test_history_leaves_the_rules_out(self):
        self.map._put_in_force()
        names = [rule['name'] for rule in acl_state.capture(self.env)['rules']]
        self.assertFalse([n for n in names if n.startswith(company_rules.PREFIX)])

    def test_plan_counts_the_models_narrowed(self):
        wizard = self.env['acl.force.wizard'].create({'map_id': self.map.id})
        if wizard.step == 'hand':
            for case in wizard.case_ids.filtered(lambda c: not c.choice_id):
                case.choice_id = case.option_ids[:1]
            wizard.action_next()
        self.assertGreaterEqual(wizard.company_rule_count, 1)
        self.assertFalse(company_rules.rules(self.env), 'Nothing before the last button.')

    def test_undo_gives_back_a_profile_per_company(self):
        acl_map = self.env['acl.map'].create({'name': 'ACME undo'})
        Profile, Member = self.env['acl.profile'], self.env['acl.profile.member']
        for name, company in (('Sales', self.north), ('Books', self.south)):
            profile = Profile.create({'map_id': acl_map.id, 'name': name})
            Member.create({
                'profile_id': profile.id,
                'user_id': self.juan.id,
                'company_ids': [(6, 0, company.ids)],
            })
        self.assertEqual(len(acl_map.member_ids), 2)
        acl_map._accept_changes()
        acl_map.member_ids.filtered(lambda m: m.profile_id.name == 'Books').unlink()
        acl_map.member_ids.company_ids = [(6, 0, (self.north | self.south).ids)]
        acl_map._discard_changes()
        self.assertEqual(
            {m.profile_id.name: m.company_ids for m in acl_map.member_ids},
            {'Sales': self.north, 'Books': self.south},
        )
        self.assertFalse(acl_map._original_changes())
