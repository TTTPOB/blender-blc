from blc.blender import info


def test_info_returns_blender_result(fake_blender):
    result = dict(version="Release Ω", version_tuple=[5, 9, 1], background=True,
                  language="zh_HANS", online_access=False, pid=123, is_dirty=True,
                  filepath="场景 文件.blend")
    fake_blender.set_handler(lambda req: {"status": "ok", "result": result})

    assert info(fake_blender, timeout=2) == result
    assert fake_blender.requests[0]["strict_json"] is True
