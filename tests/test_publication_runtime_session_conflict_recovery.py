"""Confirmation conflict, stale versions, and recovery through the HTTP entry point."""
from data_agent.agent.confirmation import runtime as confirmation_runtime

import hashlib
import io
import json
from copy import deepcopy

import pytest

from data_agent.agent.publication.contracts import encode

from tests.support.publication_runtime import _NativeProductModel, read_sse_events as _askq_events
from tests.support.session_publication import (
    _comparison_products,
    _s3_assert_exact_evidence,
)
from tests.test_shared_contract_normal_chains import engine
