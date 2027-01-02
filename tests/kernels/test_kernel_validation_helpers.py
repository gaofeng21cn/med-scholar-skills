"""Direct unit tests for shared Pydantic v2/jsonschema helpers and shapely geometry."""

from __future__ import annotations

import math

import pytest

from runtime.kernel_validation import (
    DispositionModel,
    ExactRefModel,
    ValidationError,
    build_candidate_audit_result,
    canonical_json_bytes,
    canonical_json_sha256,
    is_exact_ref,
    is_exact_ref_or_disposition,
    is_non_bool_int,
    is_non_str_sequence,
    make_finding,
    parse_exact_ref,
    parse_finite_number,
    parse_number_sequence,
    sha256_file,
    validate_against_schema,
    validate_exact_ref_or_disposition_finding,
)
from tests.kernels._loader import load_kernel


VALID_SHA = "sha256:" + "a" * 64


def test_exact_ref_model_enforces_strict_types_and_forbids_extra_keys() -> None:
    valid = {
        "kind": "final_png_export",
        "ref": "artifact://figure-1.png",
        "size_bytes": 128,
        "sha256": VALID_SHA,
    }
    parsed = ExactRefModel.model_validate(valid)
    assert parsed.size_bytes == 128
    assert is_exact_ref(valid)
    assert parse_exact_ref(valid) == parsed

    # Strict: bool must not coerce to int, extra keys are forbidden, size_bytes >= 1
    with pytest.raises(ValidationError):
        ExactRefModel.model_validate({**valid, "size_bytes": True})
    with pytest.raises(ValidationError):
        ExactRefModel.model_validate({**valid, "size_bytes": 0})
    with pytest.raises(ValidationError):
        ExactRefModel.model_validate({**valid, "extra": "nope"})
    assert not is_exact_ref({**valid, "sha256": "sha256:not-hex"})


def test_disposition_and_union_validator() -> None:
    disp = {"status": "not_applicable", "ref": None, "reason": "single center cohort"}
    assert DispositionModel.model_validate(disp).status == "not_applicable"
    assert is_exact_ref_or_disposition(disp, allowed_dispositions=("not_applicable",))
    assert not is_exact_ref_or_disposition(disp, allowed_dispositions=("missing",))
    exact = {
        "kind": "metric_ref",
        "ref": "artifact://m.json",
        "size_bytes": 10,
        "sha256": VALID_SHA.upper(),
    }
    assert is_exact_ref_or_disposition(
        exact, allowed_dispositions=(), normalize_case=True
    )
    assert not is_exact_ref_or_disposition(
        exact, allowed_dispositions=("not_applicable",), require_disposition=True
    )


def test_numeric_and_jsonschema_helpers() -> None:
    assert parse_finite_number(3) == 3.0
    assert parse_finite_number(True) is None
    assert parse_finite_number(math.nan) is None
    assert parse_number_sequence([1, 2.5], 2) == [1.0, 2.5]
    assert parse_number_sequence([1, True], 2) is None
    assert parse_number_sequence([1], 2) is None

    schema = {
        "type": "object",
        "required": ["name"],
        "properties": {"name": {"type": "string", "minLength": 1}},
        "additionalProperties": False,
    }
    assert validate_against_schema(schema, {"name": "ok"}) == []
    assert validate_against_schema(schema, {"name": "", "extra": 1})


def test_display_qc_shapely_geometry_primitives() -> None:
    qc = load_kernel("medical-display-qc")
    assert qc._bbox_inside((2, 2, 8, 8), (0, 0, 10, 10)) is True
    assert qc._bbox_inside((0, 0, 12, 8), (0, 0, 10, 10)) is False
    assert math.isclose(qc._bbox_overlap_area((0, 0, 4, 4), (2, 2, 6, 6)), 4.0)
    assert math.isclose(qc._bbox_overlap_area((0, 0, 2, 2), (4, 4, 6, 6)), 0.0)
    assert math.isclose(qc._bbox_gap((0, 0, 2, 2), (5, 6, 7, 8)), 5.0)
    assert qc._segments_intersect(((0, 0), (10, 10)), ((0, 10), (10, 0))) is True
    assert qc._segments_intersect(((0, 0), (10, 0)), ((0, 5), (10, 5))) is False
    assert qc._point_on_segment((5, 0), ((0, 0), (10, 0))) is True
    assert qc._point_on_segment((5, 2), ((0, 0), (10, 0))) is False
    assert qc._segment_intersects_bbox_interior(((0, 5), (10, 5)), (2, 2, 8, 8)) is True
    assert qc._segment_intersects_bbox_interior(((0, 0), (10, 0)), (2, 2, 8, 8)) is False
    assert qc._point_on_bbox_boundary((2.0, 5.0), (2, 2, 8, 8)) is True
    assert qc._point_on_bbox_boundary((5.0, 5.0), (2, 2, 8, 8)) is False


def test_shared_kernel_boilerplate_helpers(tmp_path) -> None:
    assert is_non_bool_int(3, min_value=1, max_value=5) is True
    assert is_non_bool_int(True) is False
    assert is_non_bool_int(0, min_value=1) is False
    assert is_non_bool_int(6, max_value=5) is False

    assert is_non_str_sequence([1, 2]) is True
    assert is_non_str_sequence((1,)) is True
    assert is_non_str_sequence("abc") is False
    assert is_non_str_sequence(b"abc") is False
    assert is_non_str_sequence(bytearray(b"abc")) is False

    payload = {"b": 2, "a": 1}
    assert canonical_json_bytes(payload) == b'{"a":1,"b":2}'
    digest = canonical_json_sha256(payload)
    assert canonical_json_sha256(payload, prefixed=True) == f"sha256:{digest}"

    sample = tmp_path / "sample.bin"
    sample.write_bytes(b"hello")
    assert sha256_file(sample) == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"

    assert make_finding("CODE", field="x", ignored=None, omit_none=True) == {
        "code": "CODE",
        "field": "x",
        "writes_authority": False,
    }
    findings: list[dict[str, object]] = []
    validate_exact_ref_or_disposition_finding(
        "bad",
        "ref_field",
        findings,
        code="BAD_REF",
        allowed_dispositions=("not_applicable",),
        severity="quality_debt",
    )
    assert len(findings) == 1 and findings[0]["code"] == "BAD_REF"
    envelope = build_candidate_audit_result(
        "sample_surface", findings, route="medical-statistical-review", row_count=1
    )
    assert envelope["machine_check_status"] == "route_back_required"
    assert envelope["route_back_candidate"]["route"] == "medical-statistical-review"
    assert envelope["authority"] is False
