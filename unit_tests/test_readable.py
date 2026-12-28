# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""What a selector-only person reads: the field of each group-by or
aggregate spec, and the two answers (everything, only these fields)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / 'common' / 'utils' / 'readable.py'
SPEC = importlib.util.spec_from_file_location('readable', PATH)
readable = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(readable)


class Model:
    _fields = {'id': 1, 'display_name': 1, 'name': 1, 'code': 1, 'phone_code': 1}


def test_field_of_every_series_spec():
    assert readable.field_of('code') == 'code'
    assert readable.field_of('date:month') == 'date'
    assert readable.field_of('amount:sum') == 'amount'
    assert readable.field_of('total:sum(amount)') == 'amount'
    assert readable.field_of('partner_id.country_id') == 'partner_id'
    assert readable.field_of('__count') == '__count'


def test_specs_takes_one_string_or_a_list():
    assert readable.specs('code') == ['code']
    assert readable.specs(['code', 'name']) == ['code', 'name']
    assert readable.specs(None) == []


def test_everything_keeps_and_hides_nothing():
    every = readable.Everything()
    assert 'code' in every
    assert every.keep(None, Model) is None
    assert every.keep(['code'], Model) == ['code']
    assert every.hidden(['code'], Model) == set()


def test_only_keeps_its_fields_and_names_the_rest():
    only = readable.Only({'id', 'display_name', 'name'})
    assert 'code' not in only
    assert only.keep(['name', 'code'], Model) == ['name']
    assert only.keep(None, Model) == ['id', 'display_name', 'name']
    assert only.hidden(['name', 'code', '__count'], Model) == {'code'}


class Field:
    def __init__(self, store):
        self.store = store


class StoredModel:
    _fields = {'id': Field(True), 'display_name': Field(False), 'name': Field(True), 'code': Field(True)}


def test_fill_gives_their_stored_fields_when_none_asked():
    only = readable.Only({'id', 'display_name', 'name'})
    assert only.fill([], StoredModel) == ['id', 'name']
    assert only.fill(['__count'], StoredModel) == ['__count']
    assert readable.Everything().fill([], StoredModel) == []
