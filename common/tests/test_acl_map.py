# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Permission maps: snapshot, put in force, history, copy, export, boards."""

from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.pns_acl_manager.utils import map_io, map_original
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

    def test_the_key_follows_the_profile_of_an_exempt_person(self):
        """The one group a map writes on an exempt person: the key of the
        confidential information, as their profile says. Nothing else."""
        key = self.env.ref('pns_acl_manager.group_confidential')
        before = self._held(self.boss)
        self.assertNotIn(key.id, before)
        acl_map = self._map('ACME key', [('Management', self.books | key, self.boss)])
        self.assertIn(self.boss, acl_map.member_ids.user_id, 'An exempt card goes in a profile.')
        self._put_in_force(acl_map)
        self.assertEqual(self._held(self.boss), before | {key.id}, 'The key only.')
        self.assertNotIn(self.books.id, self._held(self.boss))
        self.assertFalse(acl_map._planned_key())
        # The profile drops the key: pending until applied, then gone.
        acl_map.profile_ids.group_ids = [(3, key.id)]
        (getattr(acl_map, 'invalidate_recordset', None) or acl_map.invalidate_cache)()
        self.assertIn(self.boss.id, acl_map._pending_user_ids())
        self.assertIn(key.id, self._held(self.boss), 'Nothing written until applied.')
        self._put_in_force(acl_map)
        self.assertEqual(self._held(self.boss), before)
        # Out of every profile: they keep what they hold, unless the map is
        # strict with them.
        acl_map.profile_ids.group_ids = [(4, key.id)]
        self._put_in_force(acl_map)
        self.assertIn(key.id, self._held(self.boss))
        acl_map.member_ids.filtered(lambda m: m.user_id == self.boss).unlink()
        self._put_in_force(acl_map)
        self.assertIn(key.id, self._held(self.boss))
        self.assertNotIn(self.boss.id, acl_map._pending_user_ids())
        acl_map.confidential_strict = True
        (getattr(acl_map, 'invalidate_recordset', None) or acl_map.invalidate_cache)()
        self.assertIn(self.boss.id, acl_map._pending_user_ids())
        self.assertIn(key.id, self._held(self.boss), 'Nothing written until applied.')
        self._put_in_force(acl_map)
        self.assertEqual(self._held(self.boss), before, 'The key only.')

    def test_strict_is_part_of_the_map(self):
        """Copied, exported, imported and undone with it; a file or an
        original from before is not strict."""
        acl_map = self._map('ACME strict', [('Office', self.sales, self.juan)])
        acl_map._keep_original()
        self.assertFalse(acl_map.confidential_strict)
        self.assertNotIn('strict', map_original.take(acl_map))
        acl_map.confidential_strict = True
        self.assertEqual(len(acl_map._original_changes()), 1)
        self.assertTrue(acl_map.copy().confidential_strict)
        data = map_io.export_map(acl_map)
        self.assertTrue(map_io.Importer(self.env).run(data).acl_map.confidential_strict)
        del data['map']['confidential_strict']
        self.assertFalse(map_io.Importer(self.env).run(data).acl_map.confidential_strict)
        acl_map._discard_changes()
        self.assertFalse(acl_map.confidential_strict)
        self.assertFalse(acl_map._original_changes())

    # ── Order of the profiles ───────────────────────────────────────────

    def test_the_order_a_person_gives_stays(self):
        """Empty profiles too, and those the screen did not show."""
        nobody = self.env['res.users']
        acl_map = self._map('ACME order', [
            ('First', self.sales, self.juan),
            ('Second', self.books, nobody),
            ('Third', self.stock, self.ana),
        ])
        Profile = self.env['acl.profile']
        first, second, third = [
            acl_map.profile_ids.filtered(lambda p, n=name: p.name == n)
            for name in ('First', 'Second', 'Third')
        ]
        Profile.board_resequence([second.id, third.id, first.id])
        domain = [('map_id', '=', acl_map.id)]
        self.assertEqual(Profile.search(domain), second | third | first)
        board = self.env['acl.profile.member']._expand_profiles(first | third, domain)
        self.assertEqual(board.ids, [second.id, third.id, first.id],
                         'The empty profile is not sent to the end.')
        # The left panel does not show the empty one: it stays in its place.
        Profile.board_resequence([first.id, third.id])
        self.assertEqual(Profile.search(domain).ids, [second.id, first.id, third.id])

    def test_the_first_profile_travels_first(self):
        acl_map = self._map('ACME order', [
            ('First', self.sales, self.juan), ('Second', self.books, self.ana),
        ])
        first = acl_map.profile_ids.filtered(lambda p: p.name == 'First')
        first.sequence = 0
        (acl_map.profile_ids - first).sequence = 1
        data = map_io.export_map(acl_map)
        imported = map_io.Importer(self.env).run(data).acl_map
        self.assertEqual(
            self.env['acl.profile'].search([('map_id', '=', imported.id)]).mapped('name'),
            ['First', 'Second'],
        )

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
            'history_part': 'odoo',
        })
        action = wizard.action_confirm()
        back = self.env['acl.map'].browse(action['res_id'])
        member = back.member_ids.filtered(lambda m: m.user_id == self.juan)
        self.assertTrue(member)
        given = member.profile_id.group_ids | member.extra_group_ids
        self.assertNotIn(self.books, given,
                         'Copying the history brings what Odoo held then.')
        self.assertEqual(back.history_id, history)

    def test_history_brings_the_map_with_its_profiles(self):
        acl_map = self._map('ACME test', [
            ('Office', self.sales, self.juan | self.ana),
            ('Store', self.stock, self.luis),
        ])
        acl_map.member_ids.filtered(
            lambda m: m.user_id == self.juan,
        ).extra_group_ids = [(4, self.books.id)]
        self._put_in_force(acl_map)
        history = self.env['acl.history'].search([('map_id', '=', acl_map.id)])
        self.assertEqual(history._state()['applied_map']['what'], 'acl.map')
        # Edited later: the history still says what was put in force.
        acl_map.profile_ids.filtered(lambda p: p.name == 'Store').unlink()
        wizard = self.env['acl.copy.wizard'].create({
            'source_history_id': history.id, 'name': 'ACME back',
        })
        self.assertEqual(wizard.history_part, 'map')
        back = self.env['acl.map'].browse(wizard.action_confirm()['res_id'])
        self.assertEqual(sorted(back.profile_ids.mapped('name')), ['Office', 'Store'])
        juan = back.member_ids.filtered(lambda m: m.user_id == self.juan)
        self.assertEqual(juan.profile_id.name, 'Office')
        self.assertIn(self.books, juan.extra_group_ids)
        self.assertFalse(back._original_changes(), 'A new map starts as its original.')

    # ── The original: undo and accept ───────────────────────────────────

    def _settle(self, acl_map, mode='discard'):
        action = self.env['acl.original.wizard']._open(acl_map, mode)
        wizard = self.env['acl.original.wizard'].browse(action['res_id'])
        wizard.action_confirm()

    def test_cancel_pending_changes(self):
        acl_map = self._map('ACME test', [
            ('Office', self.sales, self.juan | self.ana),
            ('Store', self.stock, self.luis),
        ])
        self._put_in_force(acl_map)
        before = map_original.take(acl_map)
        held = {user: self._held(user) for user in (self.juan, self.ana, self.luis)}
        self.assertFalse(acl_map._original_changes())
        office = acl_map.profile_ids.filtered(lambda p: p.name == 'Office')
        store = acl_map.profile_ids - office
        members = {m.user_id: m for m in acl_map.member_ids}
        members[self.juan].profile_id = store
        members[self.ana].unlink()
        members[self.luis].extra_group_ids = [(4, self.books.id)]
        office.group_ids = [(4, self.books.id)]
        extra = self.env['acl.profile'].create({'map_id': acl_map.id, 'name': 'Added'})
        self.env['acl.profile.member'].create({'profile_id': extra.id, 'user_id': self.boss.id})
        acl_map.confidential_account_ids = [(0, 0, {'code': '640'})]
        said = acl_map._original_changes()
        # Juan, Ana, Luis's extra, Marta; the group, the profile, the account.
        self.assertEqual(len(said), 7, said)
        self.assertTrue(acl_map._pending_user_ids())
        self._settle(acl_map)
        self.assertEqual(map_original.take(acl_map), before)
        self.assertEqual(acl_map.profile_ids, office | store, 'The same records.')
        self.assertFalse(acl_map._original_changes())
        self.assertFalse(acl_map._pending_user_ids())
        for user, groups in held.items():
            self.assertEqual(self._held(user), groups, 'Odoo is not written.')
        self.assertTrue(self.env['acl.event'].search([
            ('map_id', '=', acl_map.id), ('event_type', '=', 'discard'),
        ]))

    def test_a_deleted_profile_comes_back_whole(self):
        acl_map = self._map('ACME test', [
            ('Office', self.sales, self.juan),
            ('Store', self.stock, self.luis),
        ])
        office = acl_map.profile_ids.filtered(lambda p: p.name == 'Office')
        office.is_default = True
        self.env['acl.selector'].create({
            'profile_id': office.id,
            'model_id': self.env.ref('base.model_res_country').id,
        })
        self._put_in_force(acl_map)
        # Ana held its group and was in no profile: she joined the closest.
        people = office.member_ids.user_id
        self.assertEqual(people, self.juan | self.ana)
        office.unlink()
        self.assertTrue(acl_map._original_changes())
        self._settle(acl_map)
        office = acl_map.profile_ids.filtered(lambda p: p.name == 'Office')
        self.assertTrue(office.is_default)
        self.assertIn(self.sales, office.group_ids)
        self.assertEqual(office.selector_ids.model_name, 'res.country')
        self.assertEqual(office.member_ids.user_id, people)
        self.assertFalse(acl_map._original_changes())

    def test_a_window_asking_about_a_profile_goes_with_it(self):
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        office = acl_map.profile_ids
        wizard = self.env['acl.force.wizard'].create({'map_id': acl_map.id})
        case = self.env['acl.force.case'].create({
            'wizard_id': wizard.id,
            'kind': 'not_in_map',
            'user_id': self.ana.id,
            'member_id': office.member_ids.id,
            'profile_id': office.id,
        })
        case.choice_id = self.env['acl.force.option'].create({
            'case_id': case.id, 'key': 'profile', 'label': 'Office',
            'profile_id': office.id,
        })
        office.unlink()
        self.assertFalse(acl_map.profile_ids.exists())
        self.assertFalse(wizard.exists())

    def test_a_draft_is_discarded_back_to_what_was_accepted(self):
        acl_map = self._map('ACME draft', [('Office', self.sales, self.juan)])
        self._settle(acl_map, 'accept')
        self.assertFalse(acl_map._original_changes())
        acl_map.profile_ids.group_ids = [(4, self.books.id)]
        self._settle(acl_map)
        self.assertEqual(acl_map.profile_ids.group_ids, self.sales)
        self.assertEqual(acl_map.member_ids.user_id, self.juan)

    def test_the_map_in_force_is_accepted_by_applying(self):
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        self._put_in_force(acl_map)
        acl_map.profile_ids.group_ids = [(4, self.books.id)]
        with self.assertRaises(UserError):
            self._settle(acl_map, 'accept')
        self._put_in_force(acl_map)
        self.assertFalse(acl_map._original_changes())

    def test_the_list_shown_is_what_is_undone(self):
        acl_map = self._map('ACME draft', [('Office', self.sales, self.juan)])
        action = self.env['acl.original.wizard']._open(acl_map, 'discard')
        wizard = self.env['acl.original.wizard'].browse(action['res_id'])
        self.assertIn('Office', wizard.changes_html)
        acl_map.profile_ids.group_ids = [(4, self.books.id)]
        with self.assertRaises(UserError):
            wizard.action_confirm()

    def test_a_new_user_is_no_change_to_undo(self):
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        acl_map.profile_ids.is_default = True
        self._put_in_force(acl_map)
        eva = self.env['res.users'].sudo().with_context(pns_skip_source_required=True).create({
            'name': 'Eva Ejemplo',
            'login': 'eva-%s@example.com' % self.env.cr.dbname,
            USER_GROUPS_FIELD: [(6, 0, [self.internal.id])],
        })
        self.assertIn(eva, acl_map.member_ids.mapped('user_id'))
        self.assertFalse(acl_map._original_changes())

    def test_maps_from_before_get_their_original(self):
        in_force = self._map('ACME test', [('Office', self.sales, self.juan)])
        self._put_in_force(in_force)
        in_force.profile_ids.group_ids = [(4, self.books.id)]
        draft = self._map('ACME draft', [('Office', self.sales, self.juan)])
        (in_force | draft).sudo().write({'original_json': False})
        self.env['acl.map']._keep_missing_originals()
        self.assertTrue(draft._original())
        self.assertFalse(draft._original_changes())
        self.assertIsNone(in_force._original(), 'What it held before is not known.')
        self.assertFalse(in_force._original_changes())

    def test_tools_offers_undo_only_with_changes(self):
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        self._put_in_force(acl_map)
        Tools = self.env['acl.tools.wizard']
        self.assertEqual(Tools.create({'map_id': acl_map.id}).map_edits, 0)
        acl_map.profile_ids.group_ids = [(4, self.books.id)]
        tools = Tools.create({'map_id': acl_map.id})
        self.assertEqual(tools.map_edits, 1)
        self.assertEqual(tools.action_map_discard()['res_model'], 'acl.original.wizard')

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

    def test_an_exempt_person_travels(self):
        source = self._map('ACME test', [('Office', self.sales, self.boss)])
        imported = map_io.import_file(self.env, map_io.export_map(source)).acl_map
        self.assertEqual(imported.member_ids.user_id, self.boss)
        self.assertFalse(imported._original_changes())

    def test_a_copy_onto_a_map_can_be_undone(self):
        source = self._map('ACME source', [('Store', self.stock, self.luis)])
        target = self._map('ACME target', [('Office', self.sales, self.juan)])
        self._settle(target, 'accept')
        self.env['acl.copy.wizard'].create({
            'source_map_id': source.id, 'target_map_id': target.id,
        }).action_confirm()
        self.assertTrue(target._original_changes())
        self._settle(target)
        self.assertEqual(target.profile_ids.mapped('name'), ['Office'])
        self.assertEqual(target.profile_ids.group_ids, self.sales)
        self.assertEqual(target.member_ids.user_id, self.juan)

    def _copy(self, target, **source):
        wizard = self.env['acl.copy.wizard'].create(dict(source, target_map_id=target.id))
        wizard.action_confirm()
        return wizard

    def test_a_map_with_work_is_saved_before_copying_onto_it(self):
        Map = self.env['acl.map']
        source = self._map('ACME source', [('Store', self.stock, self.luis)])
        target = self._map('ACME target', [('Office', self.sales, self.juan)])
        before = Map.search([])
        wizard = self._copy(target, source_map_id=source.id)
        saved = Map.search([]) - before
        self.assertEqual(len(saved), 1)
        self.assertFalse(saved.in_force)
        self.assertEqual(saved.profile_ids.mapped('name'), ['Office'])
        self.assertEqual(saved.member_ids.user_id, self.juan)
        self.assertIn(saved.name, wizard.result_text)
        self.assertEqual(target.profile_ids.mapped('name'), ['Store'])
        # The copy, not edited, is nobody's work: no other map is made.
        self._copy(target, source_map_id=source.id)
        self.assertEqual(Map.search([]) - before, saved)
        # Edited, it is.
        target.profile_ids.name = 'Shop'
        self._copy(target, source_map_id=source.id)
        self.assertEqual(len(Map.search([]) - before), 2)

    def test_a_map_as_its_original_is_not_saved_again(self):
        source = self._map('ACME source', [('Store', self.stock, self.luis)])
        target = self._map('ACME target', [('Office', self.sales, self.juan)])
        target._accept_changes()
        before = self.env['acl.map'].search([])
        self._copy(target, source_map_id=source.id)
        self.assertEqual(self.env['acl.map'].search([]), before)
        target._discard_changes()
        self.assertEqual(target.profile_ids.mapped('name'), ['Office'])

    def test_copying_onto_the_map_in_force_says_what_is_pending(self):
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        self._put_in_force(acl_map)
        same = acl_map.copy()
        wizard = self._copy(acl_map, source_map_id=same.id)
        self.assertFalse(acl_map._pending_lines())
        self.assertNotIn(self.juan.name, wizard.result_text)
        same.profile_ids.group_ids = [(6, 0, self.books.ids)]
        wizard = self._copy(acl_map, source_map_id=same.id)
        lines = [line for line in acl_map._pending_lines() if self.juan.name in line]
        self.assertEqual(len(lines), 2, 'What Juan gets, and what he loses.')
        self.assertTrue([line for line in lines if self.books.name in line])
        self.assertTrue([line for line in lines if self.sales.name in line])
        self.assertIn(lines[0], wizard.result_text)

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

    def test_import_says_the_fields_it_does_not_know(self):
        source = self._map('ACME source', [('Office', self.sales, self.juan)])
        data = map_io.export_map(source)
        told = ' not known here'
        result = map_io.import_file(self.env, data)
        self.assertFalse([w for w in result.warnings if told in w], 'Our own file.')
        data.update(version=7, colour='blue')
        data['map']['shape'] = 'round'
        data['profiles'][0].update(function='Old name of the description', floor=3)
        data['profiles'][0]['members'][0]['shift'] = 'night'
        data['safeguards'][0]['weight'] = 1
        result = map_io.import_file(self.env, data)
        self.assertEqual(
            sorted((w.split(':')[0], w.split(': ')[-1]) for w in result.warnings if told in w),
            [('file', 'colour'), ('map', 'shape'), ('members', 'shift'),
             ('profiles', 'floor'), ('safeguards', 'weight')],
        )
        self.assertEqual(result.acl_map.member_ids.user_id, self.juan)

    def test_a_refused_row_leaves_the_others_in(self):
        data = {
            'what': 'acl.map',
            'map': {'name': 'ACME elsewhere'},
            'profiles': [
                {'name': 'Office', 'is_default': True, 'members': [
                    'not a record', {'login': self.juan.login}]},
                {'name': 'Twin', 'is_default': True, 'members': [{'login': self.ana.login}]},
                {'name': 'Store', 'members': [{'login': self.luis.login}]},
            ],
        }
        result = map_io.import_file(self.env, data)
        self.assertEqual(
            sorted(result.acl_map.profile_ids.mapped('name')), ['Office', 'Store'])
        self.assertEqual(result.acl_map.member_ids.user_id, self.juan | self.luis)
        self.assertEqual([name for name in result.skipped if 'Twin' in name], ['Profile "Twin"'])
        self.assertFalse([name for name in result.created if 'Twin' in name])
        self.assertTrue([w for w in result.warnings if w.startswith('members:')])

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
        self.assertTrue(row.exists(), 'The board reads the card it moved once it is saved.')
        self.assertEqual(row.profile_id, office)
        self.assertFalse(Row.search([('profile_id', '=', store.id), ('group_id', '=', self.sales.id)]))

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

    def test_a_profile_warns_only_with_something_pending(self):
        acl_map = self._map('ACME test', [('Office', self.sales, self.juan)])
        office = acl_map.profile_ids

        def pending():
            office.invalidate_cache() if hasattr(office, 'invalidate_cache') else (
                office.env.invalidate_all())
            # Other users of the database may have joined the profile.
            self.assertEqual(
                office.pending_count, len(office.member_ids.filtered('is_pending')))
            return office.member_ids.filtered(lambda m: m.user_id == self.juan).is_pending

        self._put_in_force(acl_map)
        self.assertFalse(pending(), 'Applied: nothing to warn about.')
        office.group_ids = [(4, self.books.id)]
        self.assertTrue(pending())
        self._put_in_force(acl_map)
        self.assertFalse(pending())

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
