# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""What a person may read of a model: everything, or only the fields of
their selectors.

Both answer the same three questions, so the code that reads, groups or
exports asks without knowing which one it holds.
"""

import re

# ``amount:sum``, ``date:month``, ``partner_id.country_id``, ``__count``
# and, on Odoo 14 to 16, ``total:sum(amount)``: the field is in brackets
# when there are brackets, otherwise the first word.
_IN_BRACKETS = re.compile(r'\((\w+)\)')
_FIRST_WORD = re.compile(r'\w+')


def field_of(spec):
    """The field a group-by or aggregate spec names."""
    return (_IN_BRACKETS.findall(spec) or _FIRST_WORD.findall(spec) or [''])[0]


def specs(value):
    """A spec argument as a list: Odoo 14 to 16 also take one string."""
    return [value] if isinstance(value, str) else list(value or ())


class Everything:
    """No selector limits this person on this model."""

    def __contains__(self, name):
        return True

    def keep(self, names, model):
        return names

    def fill(self, names, model):
        return names

    def hidden(self, names, model):
        return set()


class Only:
    """This person reads the model only through selectors: these fields."""

    def __init__(self, names):
        self.names = frozenset(names)

    def __contains__(self, name):
        return name in self.names

    def keep(self, names, model):
        """The asked fields they may read; all of those when none asked."""
        asked = names or model._fields
        return [name for name in asked if name in self.names]

    def fill(self, names, model):
        """The asked columns of a grouping, or theirs when none asked: on
        Odoo 14 to 16 no columns means every stored field."""
        return names or [
            name for name, field in model._fields.items()
            if field.store and name in self.names
        ]

    def hidden(self, names, model):
        """Fields of the model among ``names`` they may not read."""
        return {name for name in names if name in model._fields} - self.names
