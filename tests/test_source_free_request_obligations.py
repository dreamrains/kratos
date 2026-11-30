"""Source-free duties use the current request and actual effects, without a data plan."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel
from data_agent.agent.operation_contracts import operation_spec


