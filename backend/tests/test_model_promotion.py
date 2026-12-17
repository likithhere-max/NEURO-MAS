"""A served model is only replaced on purpose, only by a sound candidate, and can be put back."""
import hashlib
import json

import pytest

from ml.research import registry


def _model(folder, content: bytes, **card):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "weights.npz").write_bytes(content)
    fields = {"model_sha256": hashlib.sha256(content).hexdigest(), "data_kind": "synthetic",
              "quality_gate": {"passed": True}, "version": card.pop("version", "1"), **card}
    (folder / "model_card.json").write_text(json.dumps(fields))


def test_promotion_keeps_the_old_model_and_rollback_restores_it(tmp_path):
    served, candidates = tmp_path / "served", tmp_path / "candidates"
    _model(served / "t", b"old", version="1")
    _model(candidates / "t", b"new", version="2")
    entry = registry.promote(candidates, "t", reason="better", root=served)
    assert (served / "t" / "weights.npz").read_bytes() == b"new" and entry["replaced"]
    assert registry.rollback("t", root=served)["version"] == "1"
    assert (served / "t" / "weights.npz").read_bytes() == b"old"
    log = json.loads((served / registry.LEDGER).read_text())
    assert [e["action"] for e in log] == ["promote", "rollback"]
    assert registry.verify(served) == {"t": "ok"}


@pytest.mark.parametrize("change, why", [
    ({"model_sha256": "0" * 64}, "does not match"),
    ({"data_kind": "patient"}, "only synthetic"),
    ({"quality_gate": {"passed": False}}, "quality gate"),
])
def test_an_unsound_candidate_changes_nothing(tmp_path, change, why):
    served, candidates = tmp_path / "served", tmp_path / "candidates"
    _model(served / "t", b"old")
    _model(candidates / "t", b"new", **change)
    with pytest.raises(registry.Refused, match=why):
        registry.promote(candidates, "t", reason="better", root=served)
    assert (served / "t" / "weights.npz").read_bytes() == b"old" and not (served / registry.LEDGER).exists()


def test_an_unfinished_training_run_is_refused(tmp_path):
    _model(tmp_path / "c" / "t", b"new")
    (tmp_path / "c" / "t" / "TRAINING").write_text("in progress")
    with pytest.raises(registry.Refused, match="did not finish"):
        registry.promote(tmp_path / "c", "t", reason="better", root=tmp_path / "s")


def test_training_from_the_command_line_does_not_overwrite_served_models():
    from ml.research import train
    import inspect
    assert 'default=Path("ml/research_artifacts/_candidates/latest")' in inspect.getsource(train)


def test_every_served_model_passes_the_checks():
    assert set(registry.verify().values()) == {"ok"}
