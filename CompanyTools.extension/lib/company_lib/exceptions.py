# -*- coding: utf-8 -*-
"""Exception hierarchy for company_lib."""

from __future__ import absolute_import, division, unicode_literals


class CompanyLibError(Exception):
    """Base exception for every company_lib error."""


class RevitDataError(CompanyLibError):
    """Invalid Revit model data — missing parameters and the like."""
