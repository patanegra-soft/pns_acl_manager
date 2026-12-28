# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Permission maps: snapshot, put in force, history, copy, export, boards."""

from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.pns_acl_manager.utils import map_io
from odoo.addons.pns_base.utils.compat import USER_GROUPS_FIELD


@tagged('post_install', '-at_install', 'pns_acl_manager')
class TestAclMap(TransactionCase):

    def setUp(self):
        super().setUp()
        suffix = self.env.cr.dbname
        Group = self.env['res.groups']
        self.internal = self.env.ref('base.group_user')
        self.sales = Group.create({'name': 'ACME sales %s' % suffix})
        self.stock = Group.create({'name': 'ACME stock %s' % suffix})
        self.books = Group.create({'name': 'ACME books %s' % suffix})
        # The contact may need an origin (pns_partner_ext); the key only counts under sudo().
        Users = self.env['res.users'].sudo().with_context(pns_skip_source_required=True)

        def person(name, login, groups):
            return Users.create({
                'name': name,
                'login': '%s-%s@example.com' % (login, suffix),
                USER_GROUPS_FIELD: [(6, 0, [self.internal.id] + groups.ids)],
            })

        self.juan = person('Juan Pérez', 'juan', self.sales)
        self.ana = person('Ana Gómez', 'ana', self.sales)
        self.luis = person('Luis Ejemplo', 'luis', self.sales | self.stock)
        self.boss = person(
            'Marta Ejemplo', 'marta', self.env.ref('base.group_system'),
        )

    # ── Helpers ─────────────────────────────────────────────────────────

    def _held(self, user):
        Users = self.env['res.users']
        return Users._acl_groups_closure(
            Users.browse(user.id)[USER_GROUPS_FIELD].ids,
        )

    def _map(self, name, profiles):
        """``profiles``: ``[(profile name, groups, people)]``."""
        acl_map = self.env['acl.map'].create({'name': name})
        for profile_name, groups, people in profiles:
            profile = self.env['acl.profile'].create({
                'map_id': acl_map.id,
                'name': profile_name,
                'group_ids': [(6, 0, groups.ids)],
            })
            for user in people:
                self.env['acl.profile.member'].create({
                    'profile_id': profile.id,
                    'user_id': user.id,
                })
        return acl_map

    def _put_in_force(self, acl_map, answer=None):
        wizard = self.env['acl.force.wizard'].create({'map_id': acl_map.id})
        if wizard.step == 'hand':
            if answer:
                answer(wizard)
            for case in wizard.case_ids.filtered(lambda c: not c.choice_id):
                case.choice_id = case.option_ids.filtered(lambda o: o.key == 'add_extra')
            wizard.action_next()
        wizard.action_confirm()
        return wizard

    def _snapshot(self):
        wizard = self.env['acl.snapshot.wizard'].create({})
        action = wizard.action_save()
        return self.env['acl.map'].browse(action['res_id'])

    # ── Snapshot ────────────────────────────────────────────────────────

    def test_snapshot_takes_nothing_away(self):
        before = {user.id: self._held(user) for user in (self.juan, self.ana, self.luis)}
        acl_map = self._snapshot()
        self.assertFalse(acl_map.in_force)
        members = acl_map.member_ids.mapped('user_id')
        self.assertIn(self.juan, members)
        self.assertIn(self.luis, members)
        self.assertNotIn(self.boss, members, 'An exempt person is left out.')
        self._put_in_force(acl_map)
        for user in (self.juan, self.ana, self.luis):
            self.assertEqual(self._held(user), before[user.id])

    def test_snapshot_keeps_the_difference_as_own_extras(self):
        acl_map = self._snapshot()
        member = acl_map.member_ids.filtered(lambda m: m.user_id == self.luis)
        given = member.profile_id.group_ids | member.extra_group_ids
        self.assertIn(self.stock, given)
        self.assertIn(self.sales, given)

    # ── Put in force and history ────────────────────────────────────────

    def test_history_keeps_what_odoo_held_before(self):
        acl_map = self._map('ACME test', [
            ('Office', self.sales | self.books, self.juan),
        ])
        self._put_in_force(acl_map)
        self.assertTrue(acl_map.in_force)
        self.assertIn(self.books.id, self._held(self.juan))
        history = acl_map.history_id or self.env['acl.history'].search(
            [('map_id', '=', acl_map.id)], limit=1,
        )
        self.assertTrue(history)
        people = {p['login']: p for p in history._state()['users']}
        refs = people[self.juan.login]['groups']
        self.assertNotIn({'custom': self.books.name}, refs,
                         'The history holds Odoo before writing, not the map.')
        self.assertIn(self.boss.login, people, 'Exempt people are kept too.')

    def test_history_is_never_changed_nor_deleted(self):
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        self._put_in_force(acl_map)
        history = self.env['acl.history'].search([('map_id', '=', acl_map.id)])
        self.assertTrue(history)
        with self.assertRaises(UserError):
            history.write({'name': 'Other'})
        with self.assertRaises(UserError):
            history.unlink()

    def test_exempt_is_never_rewritten(self):
        before = self._held(self.boss)
        acl_map = self._map('ACME test', [('Office', self.books, self.boss)])
        self._put_in_force(acl_map)
        self.assertEqual(self._held(self.boss), before)

    def test_one_map_in_force(self):
        first = self._map('ACME one', [('Office', self.sales, self.juan)])
        second = self._map('ACME two', [('Office', self.sales, self.juan)])
        self._put_in_force(first)
        self._put_in_force(second)
        self.assertFalse(first.in_force)
        self.assertTrue(second.in_force)
        with self.assertRaises(ValidationError):
            first.write({'in_force': True})

    def test_map_in_force_cannot_be_deleted(self):
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        self._put_in_force(acl_map)
        with self.assertRaises(UserError):
            acl_map.unlink()

    def test_change_on_the_map_in_force_waits(self):
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        self._put_in_force(acl_map)
        acl_map.profile_ids.group_ids = [(4, self.books.id)]
        self.assertNotIn(self.books.id, self._held(self.juan))
        self.assertGreaterEqual(acl_map.pending_count, 1)
        Member = self.env['acl.profile.member']
        self.assertEqual(
            Member.search([('map_id', '=', acl_map.id), ('is_pending', '=', True)]),
            acl_map.member_ids.filtered('is_pending'),
            'Filtering by pending finds who is pending, not everybody.',
        )
        self.assertEqual(acl_map.pending_state, 'pending', 'The list says it too.')
        self._put_in_force(acl_map)
        self.assertIn(self.books.id, self._held(self.juan))
        acl_map.invalidate_cache() if hasattr(acl_map, 'invalidate_cache') else acl_map.invalidate_recordset()
        self.assertFalse(acl_map.pending_state)

    # ── Changes made by hand ────────────────────────────────────────────

    def test_gained_by_hand_is_asked_and_can_be_taken_away(self):
        acl_map = self._map('ACME test', [
            ('Office', self.sales, self.juan),
            ('Store', self.stock, self.luis),
        ])
        self._put_in_force(acl_map)
        self.env['res.users'].sudo().browse(self.juan.id).write({
            USER_GROUPS_FIELD: [(4, self.stock.id)],
        })
        self.assertIn(self.juan.id, acl_map._hand_user_ids())

        def take_it_away(wizard):
            case = wizard.case_ids.filtered(
                lambda c: c.user_id == self.juan and c.group_id == self.stock,
            )
            self.assertEqual(case.kind, 'gained')
            self.assertIn(case.choice_id, case.option_ids)
            case.choice_id = case.option_ids.filtered(lambda o: o.key == 'remove')

        self._put_in_force(acl_map, take_it_away)
        self.assertNotIn(self.stock.id, self._held(self.juan))

    def test_gained_by_hand_kept_as_own_extra(self):
        acl_map = self._map('ACME test', [
            ('Office', self.sales, self.juan),
            ('Store', self.stock, self.luis),
        ])
        self._put_in_force(acl_map)
        self.env['res.users'].sudo().browse(self.juan.id).write({
            USER_GROUPS_FIELD: [(4, self.stock.id)],
        })

        def keep_it(wizard):
            case = wizard.case_ids.filtered(lambda c: c.user_id == self.juan)
            case.choice_id = case.option_ids.filtered(lambda o: o.key == 'add_extra')

        self._put_in_force(acl_map, keep_it)
        member = acl_map.member_ids.filtered(lambda m: m.user_id == self.juan)
        self.assertIn(self.stock, member.extra_group_ids)
        self.assertIn(self.stock.id, self._held(self.juan))

    # ── Copy, history onto a map, export and import ─────────────────────

    def test_group_outside_the_map_is_asked_and_can_be_taken_away(self):
        chief = self.env['res.groups'].create({
            'name': 'ACME chief %s' % self.env.cr.dbname,
            'implied_ids': [(4, self.books.id)],
        })
        self.env['res.users'].sudo().browse(self.juan.id).write({
            USER_GROUPS_FIELD: [(4, chief.id)],
        })
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        self.assertEqual(acl_map._outside(), {chief.id: {self.juan.id}},
                         'One case for the group, not for what it implies.')

        def take_it_away(wizard):
            case = wizard.case_ids.filtered(lambda c: c.kind == 'outside')
            self.assertEqual(case.group_id, chief)
            self.assertEqual(case.user_ids, self.juan)
            self.assertFalse(case.choice_id, 'Nothing marked: a person picks.')
            with self.assertRaises(UserError):
                wizard.action_next()
            case.choice_id = case.option_ids.filtered(lambda o: o.key == 'remove')

        self._put_in_force(acl_map, take_it_away)
        held = self._held(self.juan)
        self.assertNotIn(chief.id, held, 'The first put in force asks too.')
        self.assertNotIn(self.books.id, held, 'What came only with it goes too.')
        self.assertFalse(acl_map.outside_count)
        self.assertFalse(acl_map.pending_count, 'The count agrees with the button.')

    def test_group_outside_the_map_kept_as_extra(self):
        self.env['res.users'].sudo().browse(self.juan.id).write({
            USER_GROUPS_FIELD: [(4, self.books.id)],
        })
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        self.assertEqual(acl_map.outside_count, 1)
        wizard = self._put_in_force(acl_map)
        member = acl_map.member_ids.filtered(lambda m: m.user_id == self.juan)
        self.assertIn(self.books, member.extra_group_ids, 'Now the map shows it.')
        self.assertIn(self.books.id, self._held(self.juan))
        (getattr(acl_map, 'invalidate_recordset', None) or acl_map.invalidate_cache)()
        self.assertFalse(acl_map.outside_count)
        applied, wanted = acl_map._applied(), acl_map._wanted()
        names = lambda gids: sorted(self.env['res.groups'].browse(list(gids)).mapped('name'))
        self.assertFalse(acl_map.pending_count, {
            self.env['res.users'].browse(uid).name: {
                'left': names(applied.get(uid, ())),
                'wanted': names(wanted.get(uid, ())),
                'managed': names(acl_map._managed_before()),
                'rows': [
                    (row.profile_id.name, row.map_id.id)
                    for row in self.env['acl.profile.member'].search([('user_id', '=', uid)])
                ],
                'cases': [
                    (case.kind, case.choice_id.key)
                    for case in wizard.case_ids
                    if case.user_id.id == uid or uid in case.user_ids.ids
                ],
                'map': acl_map.id,
            }
            for uid in acl_map._pending_user_ids()
        })

    def test_copy_map_onto_new_map(self):
        source = self._map('ACME source', [
            ('Office', self.sales, self.juan | self.ana),
            ('Store', self.stock, self.luis),
        ])
        wizard = self.env['acl.copy.wizard'].create({
            'source_map_id': source.id, 'name': 'ACME copy',
        })
        action = wizard.action_confirm()
        copy = self.env['acl.map'].browse(action['res_id'])
        self.assertNotEqual(copy, source)
        self.assertEqual(
            sorted(copy.profile_ids.mapped('name')), ['Office', 'Store'],
        )
        self.assertEqual(
            copy.member_ids.mapped('user_id'), source.member_ids.mapped('user_id'),
        )

    def test_duplicate_is_copy(self):
        source = self._map('ACME source', [
            ('Office', self.sales, self.juan | self.ana),
        ])
        twin = source.copy()
        self.assertNotEqual(twin, source)
        self.assertFalse(twin.in_force)
        self.assertEqual(twin.profile_ids.mapped('name'), ['Office'])
        self.assertEqual(
            twin.member_ids.mapped('user_id'), source.member_ids.mapped('user_id'),
            "Odoo's Duplicate copies the whole map, like Copy.",
        )

    def test_profile_has_one_name(self):
        acl_map = self._map('ACME labels', [('Sales desk', self.sales, self.juan)])
        profile = acl_map.profile_ids
        self.assertEqual(profile.display_name, 'Sales desk')
        self.assertNotIn('function', profile._fields, 'Name and description.')
        self.assertNotIn('profile_label', acl_map._fields)

    def test_name_fallback_lists_categories(self):
        service = self.env['acl.naming.service']
        self.assertTrue(service._name_for_groups(self.sales))
        self.assertTrue(service._name_for_groups(self.env['res.groups']))

    def test_snapshot_names_from_groups_not_people(self):
        wizard = self.env['acl.snapshot.wizard'].create({})
        people = wizard.line_ids.mapped('user_ids').mapped('name')
        for line in wizard.line_ids:
            self.assertEqual(line.name_source, 'heuristic')
            self.assertNotIn(line.name, people, 'Named after its groups.')

    def test_copy_onto_itself_is_refused(self):
        source = self._map('ACME source', [('Office', self.sales, self.juan)])
        wizard = self.env['acl.copy.wizard'].create({
            'source_map_id': source.id, 'target_map_id': source.id,
        })
        with self.assertRaises(UserError):
            wizard.action_confirm()

    def test_history_onto_a_map(self):
        acl_map = self._map('ACME test', [('Office', self.books, self.juan)])
        self._put_in_force(acl_map)
        history = self.env['acl.history'].search([('map_id', '=', acl_map.id)])
        wizard = self.env['acl.copy.wizard'].create({
            'source_history_id': history.id, 'name': 'ACME back',
        })
        action = wizard.action_confirm()
        back = self.env['acl.map'].browse(action['res_id'])
        member = back.member_ids.filtered(lambda m: m.user_id == self.juan)
        self.assertTrue(member)
        given = member.profile_id.group_ids | member.extra_group_ids
        self.assertNotIn(self.books, given,
                         'Copying the history brings what Odoo held then.')
        self.assertEqual(back.history_id, history)

    def test_export_import_round_trip(self):
        source = self._map('ACME source', [
            ('Office', self.sales, self.juan),
            ('Store', self.stock, self.luis),
        ])
        source.member_ids.filtered(
            lambda m: m.user_id == self.juan,
        ).extra_group_ids = [(4, self.books.id)]
        data = map_io.export_map(source)
        self.assertEqual(data['what'], 'acl.map')
        self.assertNotIn('version', data)
        result = map_io.import_file(self.env, data)
        imported = result.acl_map
        self.assertNotEqual(imported, source)
        self.assertFalse(imported.in_force)
        self.assertEqual(
            sorted(imported.profile_ids.mapped('name')), ['Office', 'Store'],
        )
        juan = imported.member_ids.filtered(lambda m: m.user_id == self.juan)
        self.assertEqual(juan.profile_id.name, 'Office')
        self.assertIn(self.books, juan.extra_group_ids)

    def test_import_leaves_unknown_people_out_and_says_so(self):
        data = {
            'what': 'acl.map',
            'map': {'name': 'ACME elsewhere'},
            'profiles': [{
                'name': 'Office',
                'groups': [{'custom': self.sales.name}],
                'members': [{'login': 'nobody@example.com', 'extras': []}],
            }],
            'unknown_key': 'ignored',
        }
        result = map_io.import_file(self.env, data)
        self.assertFalse(result.acl_map.member_ids)
        self.assertTrue(result.warnings)

    # ── Boards ──────────────────────────────────────────────────────────

    def test_one_profile_per_person_moves(self):
        acl_map = self._map('ACME test', [
            ('Office', self.sales, self.juan),
            ('Store', self.stock, self.env['res.users']),
        ])
        store = acl_map.profile_ids.filtered(lambda p: p.name == 'Store')
        self.env['acl.profile.member'].create({
            'profile_id': store.id, 'user_id': self.juan.id,
        })
        member = acl_map.member_ids.filtered(lambda m: m.user_id == self.juan)
        self.assertEqual(len(member), 1)
        self.assertEqual(member.profile_id, store)

    def test_group_in_several_profiles_but_once_per_profile(self):
        acl_map = self._map('ACME test', [
            ('Office', self.sales, self.juan),
            ('Store', self.sales | self.stock, self.luis),
        ])
        office, store = (
            acl_map.profile_ids.filtered(lambda p: p.name == name)
            for name in ('Office', 'Store')
        )
        Row = self.env['acl.profile.group']
        Row.create({'profile_id': office.id, 'group_id': self.sales.id})
        self.assertEqual(
            Row.search_count([('profile_id', '=', office.id), ('group_id', '=', self.sales.id)]),
            1,
        )
        row = Row.search([('profile_id', '=', store.id), ('group_id', '=', self.sales.id)])
        row.write({'profile_id': office.id})
        self.assertEqual(
            Row.search_count([('profile_id', '=', office.id), ('group_id', '=', self.sales.id)]),
            1,
            'Moving a group onto a profile that has it does not double it.',
        )

    def test_plus_of_a_column_does_not_double_a_group(self):
        """The + of a board column gives the profile in the context."""
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        office = acl_map.profile_ids
        Row = self.env['acl.profile.group'].with_context(default_profile_id=office.id)
        row = Row.create({'group_id': self.sales.id})
        self.assertEqual(row.profile_id, office)
        self.assertEqual(
            Row.search_count([('profile_id', '=', office.id), ('group_id', '=', self.sales.id)]),
            1,
        )

    def test_plus_of_a_column_moves_a_person(self):
        acl_map = self._map('ACME test', [
            ('Office', self.sales, self.juan),
            ('Store', self.stock, self.ana),
        ])
        store = acl_map.profile_ids.filtered(lambda p: p.name == 'Store')
        Member = self.env['acl.profile.member'].with_context(default_profile_id=store.id)
        Member.create({'user_id': self.juan.id})
        member = acl_map.member_ids.filtered(lambda m: m.user_id == self.juan)
        self.assertEqual(len(member), 1)
        self.assertEqual(member.profile_id, store)

    def test_group_card_added_on_the_map_in_force_is_pending(self):
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        self._put_in_force(acl_map)
        office = acl_map.profile_ids
        Row = self.env['acl.profile.group']
        row = Row.create({'profile_id': office.id, 'group_id': self.books.id})
        old = Row.search([('profile_id', '=', office.id), ('group_id', '=', self.sales.id)])
        self.assertTrue(row.is_pending)
        self.assertFalse(old.is_pending)
        self._put_in_force(acl_map)
        row.invalidate_cache() if hasattr(row, 'invalidate_cache') else row.invalidate_recordset()
        self.assertFalse(row.is_pending)

    # ── Boards: one map, said in the title ──────────────────────────────

    def test_board_is_one_map_and_says_which(self):
        acl_map = self._map('ACME map', [('Office', self.sales, self.juan)])
        other = self._map('ACME other', [('Store', self.stock, self.ana)])
        office = acl_map.profile_ids
        for action in (acl_map.action_open_members(), acl_map.action_open_groups()):
            self.assertEqual(action['domain'], [('map_id', '=', acl_map.id)])
            self.assertIn(acl_map.name, action['name'])
            self.assertNotIn(other.name, action['name'])
        on_profile = office.action_open_members()
        self.assertEqual(on_profile['domain'], [('map_id', '=', acl_map.id)])
        self.assertEqual(
            on_profile['context']['searchpanel_default_profile_id'], [office.id],
        )

    def test_board_plus_offers_only_who_is_not_in_the_map(self):
        acl_map = self._map('ACME map', [('Office', self.sales, self.juan)])
        self._map('ACME other', [('Store', self.stock, self.ana)])
        Users = self.env['res.users']
        outside = Users.search([('acl_in_map_ids', '!=', acl_map.id)])
        self.assertNotIn(self.juan, outside)
        self.assertIn(self.ana, outside, 'In another map, not in this one.')
        self.assertIn(self.luis, outside, 'In no map at all.')
        inside = Users.search([('acl_in_map_ids', '=', acl_map.id)])
        self.assertEqual(inside & (self.juan | self.ana | self.luis), self.juan)

    # ── Names and descriptions: the agent keeps what is written ────────

    def test_propose_keeps_what_a_person_wrote(self):
        acl_map = self._map('ACME names', [
            ('Sales desk', self.sales, self.juan),
            ('Inventory', self.stock, self.luis),
        ])
        written, machine = acl_map.profile_ids.sorted('sequence')
        self.assertEqual(written.name_source, 'person', 'Written by hand.')
        written.description = 'Quotes and orders; no accounting'
        machine.name_source = 'heuristic'
        asked = []

        def answer(service, profiles):
            asked.extend(profiles.ids)
            return {
                profile.id: {'name': 'Store team', 'description': 'Moves stock'}
                for profile in profiles
            }, 'ai'

        Naming = type(self.env['acl.naming.service'])
        with patch.object(Naming, '_propose_for_profiles', answer):
            acl_map.profile_ids.action_propose()
        self.assertEqual(asked, [machine.id], 'Named by hand and described: not asked.')
        self.assertEqual(written.name, 'Sales desk')
        self.assertEqual(written.description, 'Quotes and orders; no accounting')
        self.assertEqual(machine.name, 'Store team')
        self.assertEqual(machine.name_source, 'ai')
        self.assertEqual(machine.description, 'Moves stock')
        machine.name = 'Warehouse'
        self.assertEqual(machine.name_source, 'person', 'Corrected by hand.')

    def test_propose_describes_a_profile_a_person_named(self):
        acl_map = self._map('ACME describe', [('Sales desk', self.sales, self.juan)])
        profile = acl_map.profile_ids

        def answer(service, profiles):
            return {profiles.id: {'name': 'Sales', 'description': 'Sells'}}, 'ai'

        Naming = type(self.env['acl.naming.service'])
        with patch.object(Naming, '_propose_for_profiles', answer):
            profile.action_propose()
        self.assertEqual(profile.name, 'Sales desk', 'A name a person wrote stays.')
        self.assertEqual(profile.description, 'Sells')

    def test_propose_goes_back_to_the_map(self):
        acl_map = self._map('ACME back', [('Sales desk', self.sales, self.juan)])
        self.env['pns.progress.job'].sudo().create({
            'name': 'Propose', 'key': acl_map.JOB_KEY % ('propose', acl_map.id),
            'user_id': self.env.uid,
        })
        action = self.env['acl.map']._back_to_map()
        self.assertEqual(action['res_model'], 'acl.map')
        self.assertEqual(action['res_id'], acl_map.id, 'The map, read again.')

    def test_name_source_travels_in_export_and_copy(self):
        acl_map = self._map('ACME travel', [('Sales desk', self.sales, self.juan)])
        acl_map.profile_ids.name_source = 'ai'
        data = map_io.export_map(acl_map)
        self.assertEqual(data['profiles'][0]['name_source'], 'ai')
        imported = map_io.import_file(self.env, data).acl_map
        self.assertEqual(imported.profile_ids.name, 'Sales desk')
        self.assertEqual(imported.profile_ids.name_source, 'ai')
        twin = acl_map.copy()
        self.assertEqual(twin.profile_ids.name_source, 'ai')

    def test_old_file_function_is_the_description(self):
        acl_map = self._map('ACME old file', [('Sales desk', self.sales, self.juan)])
        data = map_io.export_map(acl_map)
        entry = data['profiles'][0]
        entry.pop('name_source')
        entry['description'] = ''
        entry['function'] = 'Quotes and orders; no accounting'
        entry['function_source'] = 'ai'
        imported = map_io.import_file(self.env, data).acl_map
        self.assertEqual(imported.profile_ids.name, 'Sales desk')
        self.assertEqual(imported.profile_ids.name_source, 'person')
        self.assertEqual(
            imported.profile_ids.description, 'Quotes and orders; no accounting',
            'An old file brings the description as function.',
        )

    def test_board_header_says_the_map_and_whether_it_is_in_force(self):
        acl_map = self._map('ACME header', [('Office', self.sales, self.juan)])
        header = self.env['acl.map'].board_header(acl_map.id)
        self.assertEqual(header['name'], acl_map.name)
        self.assertFalse(header['in_force'])
        self.assertEqual(acl_map.force_state, 'not_in_force')
        self._put_in_force(acl_map)
        self.assertTrue(self.env['acl.map'].board_header(acl_map.id)['in_force'])
        self.assertEqual(acl_map.force_state, 'in_force')
        self.assertFalse(self.env['acl.map'].board_header(False))
