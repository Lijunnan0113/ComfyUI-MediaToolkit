"""LoadPSD 文件身份缓存：固定 SDK 排队、同长度覆盖、目录成员与失败恢复回归。"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import mediatoolkit.nodes.psd.load_psd as load_psd_module
import pytest
import torch
from mediatoolkit.nodes.psd.load_psd import LoadPSD
from mediatoolkit.nodes.psd.save_psd import SavePSD

from tests.unit.test_video_ancestor_cache import official_cache_types, official_cache_types_with_hidden


def _layer(name, rgb, width=2, height=2, x=0, y=0):
    image = torch.zeros(height, width, 3, dtype=torch.float32)
    for channel, value in enumerate(rgb):
        image[..., channel] = value
    return {
        "__haigc_layer_uid": f"uid-{name}-{rgb}",
        "image": image,
        "mask": None,
        "name": name,
        "opacity": 255,
        "blend_mode": "normal",
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }


def _write_psd(directory: Path, layers, prefix="same"):
    directory.mkdir(parents=True, exist_ok=True)
    SavePSD.execute(prefix, None, None, [layers], None, str(directory))
    files = sorted(directory.glob("*.psd"))
    assert len(files) == 1
    return files[0]


def _single_psd(directory: Path, rgb, name="层", prefix="same"):
    return _write_psd(directory, [_layer(name, rgb)], prefix=prefix)


def _psd_bytes(tmp_path: Path, key: str, rgb) -> bytes:
    return _single_psd(tmp_path / f"source_{key}", rgb).read_bytes()


def _prepare_replaceable(tmp_path: Path):
    red_bytes = _psd_bytes(tmp_path, "red", (1.0, 0.0, 0.0))
    blue_bytes = _psd_bytes(tmp_path, "blue", (0.0, 0.0, 1.0))
    assert len(red_bytes) == len(blue_bytes)
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    target = target_dir / "same_00001_.psd"
    target.write_bytes(red_bytes)
    stat = target.stat()
    return target, red_bytes, blue_bytes, stat


def _overwrite(path: Path, data: bytes, stat):
    path.write_bytes(data)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    updated = path.stat()
    assert updated.st_size == stat.st_size
    assert updated.st_mtime_ns == stat.st_mtime_ns


def _layer_colors(result):
    _, layer_images, _, _ = result
    colors = []
    for tensor in layer_images:
        means = [float(tensor[..., channel].mean()) for channel in range(3)]
        if means[0] > 0.5:
            colors.append("red")
        elif means[1] > 0.5:
            colors.append("green")
        elif means[2] > 0.5:
            colors.append("blue")
        else:
            colors.append("other")
    return colors


class _PathProducer:
    NOT_IDEMPOTENT = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"value": ("STRING", {})}, "optional": {}, "hidden": {}}


class _Counter:
    NOT_IDEMPOTENT = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}


class _Graph:
    def __init__(self, nodes):
        self.nodes = nodes

    def has_node(self, node_id):
        return node_id in self.nodes

    def get_node(self, node_id):
        return self.nodes[node_id]


def _is_link(value):
    return isinstance(value, list) and len(value) == 2 and isinstance(value[0], str)


class _QueueFingerprints:
    def __init__(self, graph):
        self.graph = graph
        self.inputs = []
        self.digests = []
        self.cache = {}

    async def get(self, node_id):
        if node_id in self.cache:
            return self.cache[node_id]
        node = self.graph.get_node(node_id)
        if node["class_type"] != "LoadPSD" or "fingerprint_inputs" not in LoadPSD.__dict__:
            self.cache[node_id] = False
            return False
        values = {key: (None if _is_link(value) else value) for key, value in node["inputs"].items()}
        digest = LoadPSD.fingerprint_inputs(**values)
        self.inputs.append(values)
        self.digests.append(digest)
        self.cache[node_id] = [digest]
        return self.cache[node_id]


def _make_graph(psd_input, directory_input, *, value_nodes=None, mode="完整原图层", index=-1):
    nodes = {}
    order = []
    for node_id, value in (value_nodes or {}).items():
        nodes[node_id] = {"class_type": "PathProducer", "inputs": {"value": value}}
        order.append(node_id)
    nodes["load"] = {
        "class_type": "LoadPSD",
        "inputs": {
            "psd_path": psd_input,
            "directory": directory_input,
            "layer_output_mode": mode,
            "layer_index": index,
        },
    }
    nodes["counter"] = {"class_type": "Counter", "inputs": {"value": ["load", 0]}}
    order.extend(["load", "counter"])
    return _Graph(nodes), order


def _sdk_types():
    _, cache_type = official_cache_types()
    namespace = official_cache_types_with_hidden()
    namespace["nodes"].NODE_CLASS_MAPPINGS.update(
        {"LoadPSD": LoadPSD, "Counter": _Counter, "PathProducer": _PathProducer}
    )
    return namespace["CacheKeySetInputSignature"], cache_type


def _resolve(value, outputs):
    if _is_link(value):
        return outputs[value[0]][value[1]]
    return value


async def _simulate_queues(key_type, cache_type, graphs, *, before_queue=None, after_key=None):
    cache = cache_type(key_type)
    totals = {"load": 0, "counter": 0}
    records = []
    for index, (graph, order) in enumerate(graphs):
        if before_queue is not None:
            before_queue(index)
        fingerprints = _QueueFingerprints(graph)
        await cache.set_prompt(graph, order, fingerprints)
        cache.clean_unused()
        if after_key is not None:
            after_key(index)
        executed = []
        outputs = {}
        error = None
        for node_id in order:
            cached = cache.get_local(node_id)
            if cached is not None:
                outputs[node_id] = cached
                continue
            executed.append(node_id)
            node = graph.get_node(node_id)
            class_type = node["class_type"]
            try:
                if class_type == "PathProducer":
                    result = (node["inputs"]["value"],)
                elif class_type == "LoadPSD":
                    totals["load"] += 1
                    args = {key: _resolve(value, outputs) for key, value in node["inputs"].items()}
                    result = LoadPSD.execute(**args).result
                elif class_type == "Counter":
                    totals["counter"] += 1
                    result = _resolve(node["inputs"]["value"], outputs)
                else:
                    raise AssertionError(class_type)
            except Exception as exc:
                error = exc
                break
            cache.set_local(node_id, result)
            outputs[node_id] = result
        records.append(
            {
                "executed": executed,
                "error": error,
                "outputs": outputs,
                "load_total": totals["load"],
                "counter_total": totals["counter"],
                "fingerprints": list(fingerprints.digests),
                "fingerprint_inputs": list(fingerprints.inputs),
                "key": cache.cache_key_set.get_data_key("load"),
            }
        )
    return records


def _run(graphs, **kwargs):
    key_type, cache_type = _sdk_types()
    return asyncio.run(_simulate_queues(key_type, cache_type, graphs, **kwargs))


def _count_identity_checks(monkeypatch):
    stats = {"count": 0}
    original = getattr(load_psd_module, "file_identity", None)
    if original is not None:

        def counting_identity(path):
            stats["count"] += 1
            return original(path)

        monkeypatch.setattr(load_psd_module, "file_identity", counting_identity)
    return stats, original is not None


@pytest.mark.parametrize(
    "scenario,expected_counts,expected_checks",
    [
        ("known_file", [1, 1, 2, 2], 4),
        ("known_file_unresolved_backup_dir", [1, 1, 2, 2], 4),
        ("unresolved_file_known_dir", [1, 2, 3, 4], 0),
        ("empty_path_unresolved_dir", [1, 2, 3, 4], 0),
    ],
    ids=["known-file", "known-file-unresolved-dir", "unresolved-file", "empty-path-unresolved-dir"],
)
def test_queue_reloads_and_downstream_executions(tmp_path, monkeypatch, scenario, expected_counts, expected_checks):
    target, _red_bytes, blue_bytes, stat = _prepare_replaceable(tmp_path)
    backup_dir = tmp_path / "backup"
    backup_dir.mkdir()
    _single_psd(backup_dir, (0.0, 1.0, 0.0))

    if scenario == "known_file":
        psd_input, directory_input, value_nodes = str(target), "", None
    elif scenario == "known_file_unresolved_backup_dir":
        psd_input, directory_input, value_nodes = str(target), ["dir_source", 0], {"dir_source": str(backup_dir)}
    elif scenario == "unresolved_file_known_dir":
        psd_input, directory_input, value_nodes = ["file_source", 0], str(target.parent), {"file_source": str(target)}
    else:
        psd_input, directory_input, value_nodes = "", ["dir_source", 0], {"dir_source": str(target.parent)}

    stats, patched = _count_identity_checks(monkeypatch)
    graphs = [_make_graph(psd_input, directory_input, value_nodes=value_nodes) for _ in range(4)]

    def before_queue(index):
        if index == 2:
            _overwrite(target, blue_bytes, stat)

    records = _run(graphs, before_queue=before_queue)
    assert [record["error"] for record in records] == [None, None, None, None]
    assert [_layer_colors(record["outputs"]["load"]) for record in records] == [
        ["red"],
        ["red"],
        ["blue"],
        ["blue"],
    ]
    assert [record["load_total"] for record in records] == expected_counts
    assert [record["counter_total"] for record in records] == expected_counts
    digests = [record["fingerprints"][0] for record in records]
    if expected_counts == [1, 1, 2, 2]:
        assert digests[0] == digests[1]
        assert digests[2] == digests[3]
        assert digests[0] != digests[2]
    else:
        assert len({repr(digest) for digest in digests}) == 4
    if patched:
        assert stats["count"] == expected_checks


def test_same_size_same_mtime_replacement_changes_fingerprint_and_readback(tmp_path):
    target, _red_bytes, blue_bytes, stat = _prepare_replaceable(tmp_path)
    first = LoadPSD.fingerprint_inputs(str(target), "", "完整原图层", -1)
    assert LoadPSD.fingerprint_inputs(str(target), "", "完整原图层", -1) == first
    assert _layer_colors(LoadPSD.execute(str(target), "", "完整原图层", -1).result) == ["red"]

    _overwrite(target, blue_bytes, stat)
    second = LoadPSD.fingerprint_inputs(str(target), "", "完整原图层", -1)
    assert second != first
    assert LoadPSD.fingerprint_inputs(str(target), "", "完整原图层", -1) == second
    assert _layer_colors(LoadPSD.execute(str(target), "", "完整原图层", -1).result) == ["blue"]


def test_directory_fingerprint_tracks_members_rename_replacement_and_ignores_unrelated(tmp_path):
    red_bytes = _psd_bytes(tmp_path, "red", (1.0, 0.0, 0.0))
    blue_bytes = _psd_bytes(tmp_path, "blue", (0.0, 0.0, 1.0))
    green_bytes = _psd_bytes(tmp_path, "green", (0.0, 1.0, 0.0))
    directory = tmp_path / "psd_dir"
    directory.mkdir()
    (directory / "a.PSD").write_bytes(red_bytes)
    (directory / "b.psd").write_bytes(blue_bytes)

    def fingerprint(directory_value):
        return LoadPSD.fingerprint_inputs("", directory_value, "完整原图层", -1)

    base = fingerprint(str(directory))
    assert fingerprint(f'  "{directory}"  ') == base

    (directory / "note.txt").write_text("ignored", encoding="utf-8")
    subdir = directory / "sub"
    subdir.mkdir()
    (subdir / "inner.psd").write_bytes(green_bytes)
    (subdir / "data.txt").write_text("ignored", encoding="utf-8")
    assert fingerprint(str(directory)) == base

    (directory / "c.psd").write_bytes(green_bytes)
    with_extra = fingerprint(str(directory))
    assert with_extra != base
    (directory / "c.psd").unlink()
    assert fingerprint(str(directory)) == base

    (directory / "b.psd").rename(directory / "z.psd")
    renamed = fingerprint(str(directory))
    assert renamed != base
    (directory / "z.psd").rename(directory / "b.psd")
    assert fingerprint(str(directory)) == base

    (directory / "b.psd").write_bytes(red_bytes)
    replaced = fingerprint(str(directory))
    assert replaced != base
    (directory / "b.psd").write_bytes(blue_bytes)
    assert fingerprint(str(directory)) == base

    (directory / "c.psd").write_bytes(green_bytes)
    result = LoadPSD.execute("", str(directory), "完整原图层", -1).result
    assert _layer_colors(result) == ["red", "blue", "green"]
    info = json.loads(result[3])
    assert [entry["filename"] for entry in info] == ["a.PSD", "b.psd", "c.psd"]
    assert [line.split("：", 1)[0] for line in result[2].splitlines()] == ["a.PSD", "b.psd", "c.psd"]


def test_directory_fingerprint_ignores_listdir_enumeration_order(tmp_path, monkeypatch):
    directory = tmp_path / "ordered"
    directory.mkdir()
    (directory / "b.psd").write_bytes(_psd_bytes(tmp_path, "blue", (0.0, 0.0, 1.0)))
    (directory / "A.PSD").write_bytes(_psd_bytes(tmp_path, "red", (1.0, 0.0, 0.0)))
    base = LoadPSD.fingerprint_inputs("", str(directory), "完整原图层", -1)
    original_listdir = os.listdir
    monkeypatch.setattr(os, "listdir", lambda path: list(reversed(original_listdir(path))))
    assert LoadPSD.fingerprint_inputs("", str(directory), "完整原图层", -1) == base
    result = LoadPSD.execute("", str(directory), "完整原图层", -1).result
    assert _layer_colors(result) == ["red", "blue"]


def test_nonempty_file_path_takes_priority_and_invalid_path_never_falls_back(tmp_path, monkeypatch):
    target = tmp_path / "target.psd"
    target.write_bytes(_psd_bytes(tmp_path, "red", (1.0, 0.0, 0.0)))
    other = tmp_path / "other"
    other.mkdir()
    (other / "x.psd").write_bytes(_psd_bytes(tmp_path, "blue", (0.0, 0.0, 1.0)))

    base = LoadPSD.fingerprint_inputs(str(target), str(other), "完整原图层", -1)
    assert LoadPSD.fingerprint_inputs(f'  "{target}"  ', str(other), "完整原图层", -1) == base
    assert LoadPSD.fingerprint_inputs(str(target), None, "完整原图层", -1) == base

    (other / "x.psd").write_bytes(_psd_bytes(tmp_path, "green", (0.0, 1.0, 0.0)))
    (other / "y.psd").write_bytes(_psd_bytes(tmp_path, "red2", (1.0, 0.0, 0.0)))
    assert LoadPSD.fingerprint_inputs(str(target), str(other), "完整原图层", -1) == base

    missing = tmp_path / "missing.psd"
    # 文件不可用时检查真实的访问范围，不能靠复用同一失败标记判断优先级。
    def forbid_listdir(*args):
        raise AssertionError("非空文件路径不得枚举备用目录")

    with monkeypatch.context() as guard:
        guard.setattr(os, "listdir", forbid_listdir)
        for backup in (str(other), "", None):
            assert LoadPSD.fingerprint_inputs(str(missing), backup, "完整原图层", -1) != base
            with pytest.raises(ValueError, match="PSD文件路径无效"):
                LoadPSD.execute(str(missing), backup or "", "完整原图层", -1)


def test_unresolved_paths_use_unique_fingerprints_without_scanning(tmp_path, monkeypatch):
    target = tmp_path / "target.psd"
    target.write_bytes(_psd_bytes(tmp_path, "red", (1.0, 0.0, 0.0)))
    stats, patched = _count_identity_checks(monkeypatch)

    first = LoadPSD.fingerprint_inputs(None, str(tmp_path), "完整原图层", -1)
    second = LoadPSD.fingerprint_inputs(None, str(tmp_path), "完整原图层", -1)
    third = LoadPSD.fingerprint_inputs("", None, "完整原图层", -1)
    fourth = LoadPSD.fingerprint_inputs("   ", None, "完整原图层", -1)
    assert len({first, second, third, fourth}) == 4
    if patched:
        assert stats["count"] == 0

    stable = LoadPSD.fingerprint_inputs(str(target), None, "完整原图层", -1)
    assert stable == LoadPSD.fingerprint_inputs(str(target), None, "完整原图层", -1)
    if patched:
        assert stats["count"] == 2


def test_failure_and_recovery_do_not_reuse_stale_success(tmp_path):
    target, red_bytes, blue_bytes, stat = _prepare_replaceable(tmp_path)
    graphs = [_make_graph(str(target), "") for _ in range(5)]

    def mutate(index):
        if index == 1:
            corrupt = b"not-a-psd" + b"\0" * (len(red_bytes) - len(b"not-a-psd"))
            _overwrite(target, corrupt, stat)
        elif index == 2:
            target.unlink()
        elif index == 3:
            _overwrite(target, blue_bytes, stat)

    records = _run(graphs, before_queue=mutate)
    assert records[0]["error"] is None
    assert _layer_colors(records[0]["outputs"]["load"]) == ["red"]
    assert isinstance(records[1]["error"], Exception)
    assert "load" not in records[1]["outputs"]
    assert isinstance(records[2]["error"], ValueError)
    assert "load" not in records[2]["outputs"]
    assert records[3]["error"] is None
    assert _layer_colors(records[3]["outputs"]["load"]) == ["blue"]
    assert records[4]["error"] is None
    assert _layer_colors(records[4]["outputs"]["load"]) == ["blue"]
    assert [record["load_total"] for record in records] == [1, 2, 3, 4, 4]
    assert [record["counter_total"] for record in records] == [1, 1, 1, 2, 2]


def test_directory_failure_and_recovery_change_key_without_stale_success(tmp_path):
    directory = tmp_path / "dir"
    directory.mkdir()
    target = directory / "a.psd"
    target.write_bytes(_psd_bytes(tmp_path, "red", (1.0, 0.0, 0.0)))
    base = LoadPSD.fingerprint_inputs("", str(directory), "完整原图层", -1)

    target.unlink()
    empty_dir = LoadPSD.fingerprint_inputs("", str(directory), "完整原图层", -1)
    assert empty_dir != base
    with pytest.raises(ValueError, match="未找到PSD文件"):
        LoadPSD.execute("", str(directory), "完整原图层", -1)

    target.write_bytes(_psd_bytes(tmp_path, "blue", (0.0, 0.0, 1.0)))
    restored = LoadPSD.fingerprint_inputs("", str(directory), "完整原图层", -1)
    assert restored != base and restored != empty_dir
    assert _layer_colors(LoadPSD.execute("", str(directory), "完整原图层", -1).result) == ["blue"]

    missing_dir = tmp_path / "missing_dir"
    missing_fp = LoadPSD.fingerprint_inputs("", str(missing_dir), "完整原图层", -1)
    with pytest.raises(ValueError, match="目录路径无效"):
        LoadPSD.execute("", str(missing_dir), "完整原图层", -1)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert LoadPSD.fingerprint_inputs("", str(empty), "完整原图层", -1) != missing_fp
    with pytest.raises(ValueError, match="未找到PSD文件"):
        LoadPSD.execute("", str(empty), "完整原图层", -1)


def test_fingerprint_handles_unreadable_identity(tmp_path, monkeypatch):
    target = tmp_path / "target.psd"
    target.write_bytes(_psd_bytes(tmp_path, "red", (1.0, 0.0, 0.0)))
    original = getattr(load_psd_module, "file_identity")
    ok = LoadPSD.fingerprint_inputs(str(target), "", "完整原图层", -1)

    def deny(_path):
        raise PermissionError("denied")

    monkeypatch.setattr(load_psd_module, "file_identity", deny)
    denied = LoadPSD.fingerprint_inputs(str(target), "", "完整原图层", -1)
    assert denied != ok
    monkeypatch.setattr(load_psd_module, "file_identity", original)
    assert LoadPSD.fingerprint_inputs(str(target), "", "完整原图层", -1) == ok


def test_mode_and_index_change_full_key_and_preserve_read_semantics(tmp_path):
    target = tmp_path / "target.psd"
    target.write_bytes(_psd_bytes(tmp_path, "red", (1.0, 0.0, 0.0)))
    graphs = [
        _make_graph(str(target), "", mode="完整原图层", index=-1),
        _make_graph(str(target), "", mode="完整原图层", index=-1),
        _make_graph(str(target), "", mode="按PSD原位置", index=-1),
        _make_graph(str(target), "", mode="完整原图层", index=0),
    ]
    records = _run(graphs)
    assert [record["error"] for record in records] == [None, None, None, None]
    assert [len(record["executed"]) for record in records] == [2, 0, 2, 2]
    keys = [record["key"] for record in records]
    assert keys[0] == keys[1]
    assert keys[0] != keys[2] and keys[0] != keys[3]
    assert all(_layer_colors(record["outputs"]["load"]) == ["red"] for record in records)
    with pytest.raises(IndexError, match="图层索引超出范围"):
        LoadPSD.execute(str(target), "", "完整原图层", 5)


def test_error_messages_and_index_bounds_are_preserved(tmp_path):
    with pytest.raises(ValueError, match="请提供PSD文件路径或目录路径"):
        LoadPSD.execute("", "", "完整原图层", -1)
    with pytest.raises(ValueError, match="目录路径无效"):
        LoadPSD.execute("", str(tmp_path / "missing"), "完整原图层", -1)
    with pytest.raises(ValueError, match="PSD文件路径无效"):
        LoadPSD.execute(str(tmp_path / "missing.psd"), "", "完整原图层", -1)


def test_fingerprint_does_not_decode_psd_or_require_decoder(tmp_path, monkeypatch):
    corrupt = tmp_path / "corrupt.psd"
    corrupt.write_bytes(b"not-a-psd")
    first = LoadPSD.fingerprint_inputs(str(corrupt), "", "完整原图层", -1)
    assert first == LoadPSD.fingerprint_inputs(str(corrupt), "", "完整原图层", -1)

    def fail(*_args, **_kwargs):
        raise AssertionError("fingerprint must not decode PSD")

    monkeypatch.setattr(load_psd_module, "import_psd_image", fail)
    corrupt.write_bytes(b"not-a-psd-changed")
    second = LoadPSD.fingerprint_inputs(str(corrupt), "", "完整原图层", -1)
    assert second != first


def test_fingerprint_streams_identity_without_read_bytes(tmp_path, monkeypatch):
    target = tmp_path / "target.psd"
    target.write_bytes(_psd_bytes(tmp_path, "red", (1.0, 0.0, 0.0)))

    def forbid_read_bytes(_self):
        raise AssertionError("file identity must stream instead of reading whole file")

    monkeypatch.setattr(Path, "read_bytes", forbid_read_bytes)
    assert LoadPSD.fingerprint_inputs(str(target), "", "完整原图层", -1)


def test_schema_description_documents_reload_and_billing_risk():
    description = LoadPSD.define_schema().description
    assert "路径未知" in description
    assert "重新读取" in description
    assert "重复计费" in description


@pytest.mark.parametrize("scenario", ["missing-file", "missing-directory", "empty-directory"])
def test_recovery_after_cache_check_cannot_hide_next_missing_input(tmp_path, scenario):
    """检查缓存后才落盘的文件，在下一次排队前又被删除。"""
    target, red, blue, _ = _prepare_replaceable(tmp_path)
    inputs = (str(target), "") if scenario == "missing-file" else ("", str(target.parent))

    def change_before_check(index):
        if index in (0, 1):
            target.unlink()
            if scenario == "missing-directory":
                target.parent.rmdir()
        elif index == 2:
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(blue)

    def restore_after_check(index):
        if index == 0:
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(red)

    records = _run(
        [_make_graph(*inputs) for _ in range(4)],
        before_queue=change_before_check,
        after_key=restore_after_check,
    )
    assert _layer_colors(records[0]["outputs"]["load"]) == ["red"]
    assert isinstance(records[1]["error"], ValueError)
    assert "load" not in records[1]["outputs"] and "counter" not in records[1]["outputs"]
    assert [_layer_colors(r["outputs"]["load"]) for r in records[2:]] == [["blue"], ["blue"]]
    assert [r["load_total"] for r in records] == [1, 2, 3, 3]
    assert [r["counter_total"] for r in records] == [1, 1, 2, 2]


@pytest.mark.parametrize("scenario", ["file", "member", "listing"])
def test_unreadable_fingerprint_cannot_reuse_previous_success(tmp_path, monkeypatch, scenario):
    """模拟文件被短时占用。缓存检查无法确认内容，实际执行时已经可以读。"""
    target, _, blue, stat = _prepare_replaceable(tmp_path)
    inputs = (str(target), "") if scenario == "file" else ("", str(target.parent))
    blocked = False
    owner, attr = (os, "listdir") if scenario == "listing" else (load_psd_module, "file_identity")
    original = getattr(owner, attr)

    def temporarily_blocked(path):
        if blocked:
            raise PermissionError("busy")
        return original(path)

    monkeypatch.setattr(owner, attr, temporarily_blocked)

    def before(index):
        nonlocal blocked
        blocked = index < 2
        if index == 1:
            _overwrite(target, blue, stat)

    def after(_index):
        nonlocal blocked
        blocked = False

    records = _run([_make_graph(*inputs) for _ in range(4)], before_queue=before, after_key=after)
    assert [r["error"] for r in records] == [None] * 4
    assert [_layer_colors(r["outputs"]["load"]) for r in records] == [["red"], ["blue"], ["blue"], ["blue"]]
    assert [r["load_total"] for r in records] == [1, 2, 3, 3]
    assert [r["counter_total"] for r in records] == [1, 2, 3, 3]
